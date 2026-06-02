# speak-tts

A system-level TTS CLI for macOS/Linux using [Volcengine Doubao Speech](https://www.volcengine.com/docs/6561/1598757).

- **Streaming playback** — first audio chunk in ~0.5s, no waiting for full synthesis
- **Serial queue** — multiple callers enqueue; daemon plays them one at a time, no overlapping audio
- **Auto start/stop** — daemon launches on demand, exits after 5 minutes idle
- **Media ducking** — pauses system media (Spotify, Apple Music, browser video…) while speaking, resumes after
- **Zero-friction API** — any shell or agent calls `speak "text"` with no setup per call
- **Claude Code skill** — drop `SKILL.md` into `~/.claude/skills/speak-tts/` to let Claude use it

## Prerequisites

| Requirement | Install |
|-------------|---------|
| Python 3.8+ | ships with macOS / `brew install python` |
| [httpx](https://www.python-httpx.org/) | `pip install httpx` |
| ffplay (ffmpeg) | `brew install ffmpeg` / `sudo apt install ffmpeg` |
| Volcengine API key | [console.volcengine.com/speech](https://console.volcengine.com/speech/new/setting/apikeys) |
| [nowplaying-cli](https://github.com/kirtan-shah/nowplaying-cli) *(optional)* | `brew install nowplaying-cli` — enables media ducking |

## Install

```bash
git clone https://github.com/YOUR_USERNAME/speak-tts.git ~/speak-tts
cd ~/speak-tts
./install.sh
```

The installer:
1. Checks Python and httpx, installs httpx if missing
2. Creates state directories at `~/.speak-tts/`
3. Copies `.env.example` → `.env` (chmod 600)
4. Symlinks `speak.py` → `/opt/homebrew/bin/speak` (or `/usr/local/bin/speak`)

Then fill in your API key:

```bash
# Get a key at https://console.volcengine.com/speech/new/setting/apikeys
echo 'MODEL_SPEECH_API_KEY=your_key_here' > ~/speak-tts/.env
chmod 600 ~/speak-tts/.env
```

## Usage

```bash
# Basic — non-blocking, prints task ID immediately
speak "Hello, world!"

# Block until playback finishes
speak --wait "This call returns when audio ends."

# Pipe from stdin
echo "Piped text" | speak
cat essay.txt | speak

# Options
speak --voice zh_male_xxxxx "男声示例"
speak --rate 20 "稍快一点"
speak --wait --pitch -3 "稍低一点"

# Queue management
speak --status     # daemon: running  queue: 2
speak --stop       # clear queue + kill current playback

# Session label — prefix spoken before text
speak --label "会议记录" "第一条内容"
SPEAK_LABEL="会议记录" speak "第一条内容"   # same via env var

# History — review recent playback
speak --history          # show last 20 entries
speak --history --tail 5 # show last 5 entries
```

### All options

| Flag | Default | Description |
|------|---------|-------------|
| `--wait` | off | block until this item finishes playing |
| `--voice ID` | `zh_female_vv_uranus_bigtts` | [voice/speaker ID](https://www.volcengine.com/docs/6561/1257544) |
| `--rate N` | 0 | speech rate, -50 (slow) to 100 (fast) |
| `--pitch N` | 0 | pitch, -12 to +12 |
| `--volume N` | 0 | loudness, -50 to +100 |
| `--label TEXT` | `$SPEAK_LABEL` | prefix spoken before text, useful for session identification |
| `--stop` | — | clear queue + stop current playback |
| `--status` | — | print daemon status and queue depth |
| `--history` | — | show recent playback history (from `~/.speak-tts/logs/history.jsonl`) |
| `--tail N` | 20 | number of history entries to show (used with `--history`) |

## Configuration

All config lives in `.env` (auto-loaded, no `source` needed):

```bash
MODEL_SPEECH_API_KEY=your_key_here

# Optional
SPEAK_VOICE=zh_female_vv_uranus_bigtts
SPEAK_IDLE_TIMEOUT=300        # seconds before daemon auto-exits
SPEAK_STATE_DIR=~/.speak-tts  # where queue/logs/pid live
SPEAK_FFPLAY=/opt/homebrew/bin/ffplay
SPEAK_DUCK=0                  # set to 0 to disable media ducking (default: 1/enabled)
```

### Media ducking

When `nowplaying-cli` is installed, the daemon automatically pauses whatever is playing in Now Playing–compatible apps (Spotify, Apple Music, podcasts, browser video…) before each utterance and resumes it after. Works with any app that implements the macOS Now Playing protocol.

To disable: `SPEAK_DUCK=0 speak "text"` or add `SPEAK_DUCK=0` to `.env`.

## Claude Code integration

Copy `SKILL.md` into your Claude skills directory so Claude can call `speak` on demand:

```bash
mkdir -p ~/.claude/skills/speak-tts
cp SKILL.md ~/.claude/skills/speak-tts/SKILL.md
```

Then say "读一下" / "read that aloud" and Claude will run `speak --wait "..."`.

## How it works

```
speak "text"
  │
  ├─ write task JSON → queue/  (atomic rename, crash-safe)
  │
  ├─ ensure_daemon()
  │     └─ if no daemon: spawn speak.py --__daemon (detached)
  │
  └─ print task_id  (or wait for done/ sentinel if --wait)

daemon (speak.py --__daemon)
  ├─ holds fcntl LOCK_EX on daemon.pid (second daemon exits immediately)
  ├─ pop_next_task(): rename queue/→processing/, parse, delete
  ├─ synth_stream_to_ffplay(): SSE chunks → ffplay stdin (~0.5s first audio)
  ├─ write done/ sentinel for --wait callers
  └─ exit after SPEAK_IDLE_TIMEOUT seconds with empty queue
```

## License

Apache 2.0. API request logic adapted from [bytedance/agentkit-samples](https://github.com/bytedance/agentkit-samples) (Apache 2.0).
