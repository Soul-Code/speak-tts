#!/usr/bin/env bash
# install.sh — install speak-tts
# Usage: ./install.sh [--prefix /usr/local]
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${1:-}"
if [[ -z "$PREFIX" ]]; then
  # macOS Homebrew path first, then /usr/local
  if [[ -d /opt/homebrew/bin ]]; then
    PREFIX=/opt/homebrew
  else
    PREFIX=/usr/local
  fi
fi
BIN_DIR="$PREFIX/bin"

echo "==> speak-tts installer"
echo "    repo:   $REPO_DIR"
echo "    bin:    $BIN_DIR/speak"

# ── Prerequisites ──────────────────────────────────────────────────────────────

if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found" >&2; exit 1
fi

if ! python3 -c "import httpx" 2>/dev/null; then
  echo "==> Installing httpx..."
  pip3 install --user httpx || python3 -m pip install httpx
fi

if ! command -v ffplay &>/dev/null && [[ ! -f /opt/homebrew/bin/ffplay ]]; then
  echo "WARNING: ffplay not found. Install ffmpeg:"
  echo "  macOS:  brew install ffmpeg"
  echo "  Ubuntu: sudo apt install ffmpeg"
fi

# ── State directories ──────────────────────────────────────────────────────────

STATE_DIR="${SPEAK_STATE_DIR:-$HOME/.speak-tts}"
mkdir -p "$STATE_DIR/var/speak/"{queue,done,processing} "$STATE_DIR/logs"
echo "==> State dir: $STATE_DIR"

# ── .env setup ─────────────────────────────────────────────────────────────────

if [[ ! -f "$REPO_DIR/.env" ]]; then
  cp "$REPO_DIR/.env.example" "$REPO_DIR/.env"
  chmod 600 "$REPO_DIR/.env"
  echo "==> Created $REPO_DIR/.env from .env.example"
  echo "    → Fill in MODEL_SPEECH_API_KEY before using speak"
else
  echo "==> $REPO_DIR/.env already exists, skipping"
fi

# ── Symlink ────────────────────────────────────────────────────────────────────

chmod +x "$REPO_DIR/speak.py"
ln -sf "$REPO_DIR/speak.py" "$BIN_DIR/speak"
hash -r 2>/dev/null || true
echo "==> Linked $BIN_DIR/speak -> $REPO_DIR/speak.py"

# ── Done ───────────────────────────────────────────────────────────────────────

echo ""
echo "✓ Installation complete!"
echo ""
echo "  1. Edit $REPO_DIR/.env and set MODEL_SPEECH_API_KEY"
echo "     Get a key: https://console.volcengine.com/speech/new/setting/apikeys"
echo ""
echo "  2. Try it:"
echo '     speak "Hello, world!"'
echo '     speak --wait "Blocking until done."'
echo '     speak --status'
