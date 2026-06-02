#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
speak — system-wide TTS CLI with a serializing queue daemon.

Usage:
  speak "text"              enqueue (non-blocking), print task ID
  speak --wait "text"       block until audio finishes
  echo "text" | speak       read from stdin
  speak --stop              clear queue + kill current playback
  speak --status            show daemon status and queue depth

Options:
  --voice ID      speaker voice ID (default: zh_female_vv_uranus_bigtts)
  --rate  N       speech rate  -50..100
  --pitch N       pitch rate   -12..12
  --volume N      loudness     -50..100
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
import uuid

# ── Paths ─────────────────────────────────────────────────────────────────────

_INSTALL_DIR = os.path.dirname(os.path.abspath(__file__))
_STATE_DIR = os.path.expanduser(
    os.getenv("SPEAK_STATE_DIR", "~/.speak-tts")
)
_SPOOL   = os.path.join(_STATE_DIR, "var/speak")
_QUEUE   = os.path.join(_SPOOL, "queue")
_DONE    = os.path.join(_SPOOL, "done")
_PROC    = os.path.join(_SPOOL, "processing")
_PID     = os.path.join(_SPOOL, "daemon.pid")
_LOG     = os.path.join(_STATE_DIR, "logs/speakd.log")
_HISTORY = os.path.join(_STATE_DIR, "logs/history.jsonl")
_THIS    = os.path.abspath(__file__)

_IDLE_TIMEOUT = int(os.getenv("SPEAK_IDLE_TIMEOUT", "300"))  # seconds


# ── Daemon singleton lock ─────────────────────────────────────────────────────

def _open_pid_file():
    os.makedirs(_SPOOL, exist_ok=True)
    return open(_PID, "a+")


def daemon_alive() -> bool:
    """Return True if a daemon holds the exclusive lock."""
    try:
        f = _open_pid_file()
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()
        return False
    except BlockingIOError:
        return True
    except Exception:
        return False


def ensure_daemon():
    """Start daemon if none is running."""
    if not daemon_alive():
        subprocess.Popen(
            [sys.executable, _THIS, "--__daemon"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(0.15)


# ── Queue operations ──────────────────────────────────────────────────────────

def enqueue(text: str, wait: bool, voice, rate: int, pitch: int, volume: int, label: str = "", session_id: str = "") -> str:
    os.makedirs(_QUEUE, exist_ok=True)
    task_id = f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    payload = json.dumps({
        "id": task_id, "text": text, "wait": wait,
        "voice": voice, "rate": rate, "pitch": pitch, "volume": volume,
        "label": label, "session_id": session_id,
    }, ensure_ascii=False)
    tmp   = os.path.join(_QUEUE, f".{task_id}.tmp")
    final = os.path.join(_QUEUE, f"{task_id}.json")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.rename(tmp, final)
    return task_id


def queue_depth() -> int:
    try:
        return sum(1 for e in os.scandir(_QUEUE) if e.name.endswith(".json"))
    except Exception:
        return 0


def pop_next_task():
    try:
        entries = sorted(
            [e for e in os.scandir(_QUEUE) if e.name.endswith(".json")],
            key=lambda e: e.name,
        )
    except Exception:
        return None
    for e in entries:
        dst = os.path.join(_PROC, e.name)
        try:
            os.rename(e.path, dst)
        except Exception:
            continue
        try:
            with open(dst, encoding="utf-8") as f:
                task = json.load(f)
            os.unlink(dst)
            return task
        except Exception:
            try:
                os.unlink(dst)
            except Exception:
                pass
    return None


def clear_queue():
    for d in (_QUEUE, _PROC):
        try:
            for e in os.scandir(d):
                try:
                    os.unlink(e.path)
                except Exception:
                    pass
        except Exception:
            pass


def write_done(task_id: str, result: str):
    os.makedirs(_DONE, exist_ok=True)
    with open(os.path.join(_DONE, f"{task_id}.done"), "w") as f:
        f.write(result)


def wait_done(task_id: str, timeout: float = 120.0) -> str:
    path = os.path.join(_DONE, f"{task_id}.done")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not daemon_alive():
            return "error:daemon_gone"
        if os.path.exists(path):
            try:
                with open(path) as f:
                    result = f.read().strip()
                os.unlink(path)
                return result
            except Exception:
                pass
        time.sleep(0.1)
    return "error:timeout"


# ── Daemon main loop ──────────────────────────────────────────────────────────

def _write_history(task_id: str, label: str, text: str, ok: bool, info: str, session_id: str = ""):
    entry = json.dumps({
        "ts":         time.strftime("%Y-%m-%d %H:%M:%S"),
        "session_id": session_id,
        "label":      label,
        "text":       text,
        "ok":         ok,
        "info":       info,
    }, ensure_ascii=False)
    try:
        os.makedirs(os.path.dirname(_HISTORY), exist_ok=True)
        with open(_HISTORY, "a") as f:
            f.write(entry + "\n")
    except Exception:
        pass


def _log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        os.makedirs(os.path.dirname(_LOG), exist_ok=True)
        with open(_LOG, "a") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _try_exit() -> bool:
    if queue_depth() > 0:
        return False
    time.sleep(0.2)
    return queue_depth() == 0


# ── Media ducking (pause/resume system media around TTS) ─────────────────────

_NOWPLAYING = "nowplaying-cli"
_DUCK_ENABLED = os.getenv("SPEAK_DUCK", "1") not in ("0", "false", "off")


def _media_pause() -> bool:
    """Pause Now Playing media. Returns True if something was playing."""
    if not _DUCK_ENABLED:
        _log("duck: disabled")
        return False
    try:
        import shutil
        cli = shutil.which(_NOWPLAYING)
        if not cli:
            _log("duck: nowplaying-cli not found in PATH")
            return False
        r = subprocess.run(
            [cli, "get", "playbackRate"],
            capture_output=True, text=True, timeout=2,
        )
        rate = r.stdout.strip()
        _log(f"duck: playbackRate={rate!r}")
        if rate == "1":
            subprocess.run([cli, "pause"], capture_output=True, timeout=2)
            _log("duck: paused")
            return True
    except Exception as e:
        _log(f"duck: error {e}")
    return False


def _media_resume():
    """Resume Now Playing media."""
    try:
        import shutil
        cli = shutil.which(_NOWPLAYING) or _NOWPLAYING
        subprocess.run([cli, "play"], capture_output=True, timeout=2)
        _log("duck: resumed")
    except Exception as e:
        _log(f"duck: resume error {e}")


def run_daemon():
    # Grab exclusive lock — second daemon exits immediately.
    lock_f = _open_pid_file()
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os._exit(0)

    lock_f.seek(0)
    lock_f.truncate()
    lock_f.write(str(os.getpid()))
    lock_f.flush()

    _log(f"daemon started pid={os.getpid()}")

    os.makedirs(_QUEUE, exist_ok=True)
    os.makedirs(_PROC,  exist_ok=True)
    os.makedirs(_DONE,  exist_ok=True)

    # Import tts_core from the same directory as speak.py
    if _INSTALL_DIR not in sys.path:
        sys.path.insert(0, _INSTALL_DIR)
    from tts_core import synth_stream_to_ffplay, load_env
    load_env()

    idle_since = time.monotonic()

    while True:
        task = pop_next_task()
        if task is None:
            if time.monotonic() - idle_since >= _IDLE_TIMEOUT:
                if _try_exit():
                    _log("idle exit")
                    break
                idle_since = time.monotonic()
            time.sleep(0.3)
            continue

        idle_since = time.monotonic()
        text = task.get("text", "").strip()
        if not text:
            if task.get("wait"):
                write_done(task["id"], "error:empty text")
            continue

        label      = task.get("label", "").strip()
        session_id = task.get("session_id", "").strip()
        if label:
            text = f"{label}：{text}"

        _log(f"playing id={task['id']!r} label={label!r} session={session_id!r} len={len(text)}")
        was_playing = _media_pause()
        ok, info = synth_stream_to_ffplay(
            text=text,
            speaker=task.get("voice"),
            speech_rate=task.get("rate", 0),
            pitch_rate=task.get("pitch", 0),
            loudness_rate=task.get("volume", 0),
        )
        if was_playing:
            _media_resume()
        _log(f"done id={task['id']!r} ok={ok} {info}")
        _write_history(task["id"], label, task.get("text", ""), ok, info, session_id)
        if task.get("wait"):
            write_done(task["id"], "ok" if ok else f"error:{info}")

    fcntl.flock(lock_f, fcntl.LOCK_UN)
    lock_f.close()


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="speak",
        description="Volcengine Doubao TTS — queue-serialized, streaming playback (~0.5s latency)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("text", nargs="?", default=None)
    parser.add_argument("--wait",   action="store_true", help="block until playback finishes")
    parser.add_argument("--voice",  default=None,        help="voice/speaker ID")
    parser.add_argument("--rate",   type=int, default=0, help="speech rate -50..100")
    parser.add_argument("--pitch",  type=int, default=0, help="pitch -12..12")
    parser.add_argument("--volume", type=int, default=0, help="volume -50..100")
    parser.add_argument("--label",   default=None, help="prefix spoken before text, e.g. session name (overrides $SPEAK_LABEL)")
    parser.add_argument("--session", default=None, help="caller session ID recorded in history (overrides $CLAUDE_SESSION_ID)")
    parser.add_argument("--stop",    action="store_true", help="clear queue and stop playback")
    parser.add_argument("--status",  action="store_true", help="show daemon status and queue depth")
    parser.add_argument("--history", action="store_true", help="show recent playback history")
    parser.add_argument("--tail",    type=int, default=20, help="number of history entries to show (default 20)")
    parser.add_argument("--__daemon", action="store_true", help=argparse.SUPPRESS)

    args = parser.parse_args()

    if args.__dict__["__daemon"]:
        run_daemon()
        return

    if args.stop:
        clear_queue()
        subprocess.run(["pkill", "-f", "ffplay.*pipe:0"],       capture_output=True)
        subprocess.run(["pkill", "-f", r"speak(\.py)?.*--__daemon"], capture_output=True)
        print("stopped")
        return

    if args.status:
        print(f"daemon: {'running' if daemon_alive() else 'stopped'}  queue: {queue_depth()}")
        return

    if args.history:
        if not os.path.exists(_HISTORY):
            print("(no history yet)")
            return
        with open(_HISTORY) as f:
            lines = f.readlines()
        for line in lines[-args.tail:]:
            try:
                e = json.loads(line)
                prefix  = f"[{e['label']}] " if e.get("label") else ""
                session = f"({e['session_id']}) " if e.get("session_id") else ""
                status  = "✓" if e.get("ok") else "✗"
                print(f"{e['ts']}  {status}  {session}{prefix}{e['text']}")
            except Exception:
                pass
        return

    text = args.text
    if text is None:
        if sys.stdin.isatty():
            parser.print_help()
            sys.exit(1)
        text = sys.stdin.read().strip()

    if not text:
        print("error: empty text", file=sys.stderr)
        sys.exit(1)

    if _INSTALL_DIR not in sys.path:
        sys.path.insert(0, _INSTALL_DIR)
    from tts_core import load_env
    load_env()

    voice      = args.voice or os.environ.get("SPEAK_VOICE")
    label      = args.label   if args.label   is not None else os.environ.get("SPEAK_LABEL", "")
    session_id = args.session if args.session is not None else os.environ.get("CLAUDE_SESSION_ID", "")
    task_id    = enqueue(text, args.wait, voice, args.rate, args.pitch, args.volume, label, session_id)
    ensure_daemon()

    if args.wait:
        result = wait_done(task_id)
        if result.startswith("error:"):
            print(f"error: {result[6:]}", file=sys.stderr)
            sys.exit(1)
    else:
        print(task_id)


if __name__ == "__main__":
    main()
