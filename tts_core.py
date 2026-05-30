#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tts_core — Volcengine Doubao TTS core: load_env + streaming playback via ffplay.

API logic adapted from bytedance/agentkit-samples (Apache 2.0).
Ref: https://www.volcengine.com/docs/6561/1598757
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import uuid
from typing import Optional

# ── Volcengine API constants ──────────────────────────────────────────────────

TTS_API_BASE = os.getenv("MODEL_SPEECH_API_BASE", "openspeech.bytedance.com")
TTS_ENDPOINT = f"https://{TTS_API_BASE}/api/v3/tts/unidirectional/sse"
TTS_RESOURCE_ID = os.getenv("MODEL_SPEECH_TTS_RESOURCE_ID", "seed-tts-2.0")
DEFAULT_SPEAKER = "zh_female_vv_uranus_bigtts"

_FFPLAY = os.getenv("SPEAK_FFPLAY", "/opt/homebrew/bin/ffplay")
if not os.path.exists(_FFPLAY):
    _FFPLAY = "ffplay"  # fall back to PATH


# ── Credential loading ────────────────────────────────────────────────────────

def load_env(env_file: Optional[str] = None):
    """
    Parse a .env file and inject into os.environ (only if not already set).
    Looks for .env in the same directory as this script when not specified.
    Does NOT require python-dotenv.
    """
    if env_file is None:
        env_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_file):
        return
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


# ── Request builders (adapted from bytedance/agentkit-samples, Apache 2.0) ───

def _build_headers() -> dict:
    api_key = os.environ.get("MODEL_SPEECH_API_KEY", "").strip()
    if not api_key:
        raise PermissionError(
            "MODEL_SPEECH_API_KEY is not set. "
            "Get a key at https://console.volcengine.com/speech/new/setting/apikeys"
        )
    return {
        "Content-Type": "application/json",
        "X-Api-Resource-Id": TTS_RESOURCE_ID,
        "X-Api-Request-Id": str(uuid.uuid4()),
        "X-Api-Key": api_key,
    }


def _build_body(
    text: str,
    speaker: str,
    speech_rate: int = 0,
    pitch_rate: int = 0,
    loudness_rate: int = 0,
) -> dict:
    additions = json.dumps({
        "post_process": {"pitch": pitch_rate},
        "disable_markdown_filter": False,
        "enable_latex_tn": False,
        "latex_parser": "v2",
    })
    return {
        "user": {"uid": "speak_tts"},
        "req_params": {
            "text": text,
            "speaker": speaker,
            "sample_rate": 24000,
            "audio_params": {
                "format": "mp3",
                "speech_rate": speech_rate,
                "loudness_rate": loudness_rate,
                "bit_rate": 64000,
            },
            "additions": additions,
        },
    }


# ── Streaming playback ────────────────────────────────────────────────────────

def synth_stream_to_ffplay(
    text: str,
    speaker: Optional[str] = None,
    speech_rate: int = 0,
    pitch_rate: int = 0,
    loudness_rate: int = 0,
) -> tuple:
    """
    Stream-synthesize text and play immediately via ffplay stdin.
    Returns (ok: bool, info: str). Never raises.
    First audio chunk arrives in ~0.5s.
    """
    load_env()

    ffplay = _FFPLAY
    if not os.path.isabs(ffplay):
        import shutil
        if not shutil.which(ffplay):
            return False, "ffplay not found — install ffmpeg"
    elif not os.path.exists(ffplay):
        return False, f"ffplay not found: {ffplay}"

    try:
        import httpx
    except ImportError:
        return False, "httpx not installed — run: pip install httpx"

    spk = speaker or DEFAULT_SPEAKER

    try:
        headers = _build_headers()
        body = _build_body(text, spk, speech_rate, pitch_rate, loudness_rate)
    except Exception as e:
        return False, f"build request error: {e}"

    try:
        ff = subprocess.Popen(
            [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", "-i", "pipe:0"],
            stdin=subprocess.PIPE,
        )
    except Exception as e:
        return False, f"ffplay launch error: {e}"

    t0 = time.monotonic()
    first: Optional[float] = None
    nbytes = 0
    api_error = None

    try:
        with httpx.Client(timeout=60.0) as client:
            with client.stream("POST", TTS_ENDPOINT, headers=headers, json=body) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        d = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if d.get("code", 0) not in (0, 20000000):
                        api_error = d.get("message", "unknown API error")
                        break
                    if d.get("data"):
                        chunk = base64.b64decode(d["data"])
                        if first is None:
                            first = time.monotonic() - t0
                        nbytes += len(chunk)
                        try:
                            ff.stdin.write(chunk)
                            ff.stdin.flush()
                        except BrokenPipeError:
                            break
    except Exception as e:
        try:
            ff.kill()
        except Exception:
            pass
        return False, f"stream error: {e}"
    finally:
        try:
            ff.stdin.close()
        except Exception:
            pass
        ff.wait()

    if api_error:
        return False, f"API error: {api_error}"

    total = time.monotonic() - t0
    if first:
        info = f"first_chunk={first:.2f}s total={total:.2f}s bytes={nbytes}"
    else:
        info = f"no audio received total={total:.2f}s"
    return True, info
