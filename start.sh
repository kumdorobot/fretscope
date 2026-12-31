#!/usr/bin/env bash
# One command from a fresh WSL checkout. Install only when requirements change.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
command -v ffmpeg >/dev/null || { echo "Install FFmpeg with sudo apt install ffmpeg"; exit 1; }
if [[ ! -x .venv/bin/python ]]; then
  if command -v uv >/dev/null; then uv venv --python 3.12 .venv
  else python3 -m venv .venv; fi
fi
if ! cmp -s requirements.txt .venv/installed.txt; then
  if command -v uv >/dev/null; then uv pip install --python .venv/bin/python -r requirements.txt
  else .venv/bin/python -m pip install -r requirements.txt; fi
  cp requirements.txt .venv/installed.txt
fi
if [[ -x .stems/bin/demucs ]]; then export FRETSCOPE_DEMUCS="${FRETSCOPE_DEMUCS:-$PWD/.stems/bin/demucs}"; fi
# Detect the optional pitch worker without importing PyTorch on every start.
if [[ -x .stems/bin/python ]] && .stems/bin/python -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("torchcrepe") is None)'; then
  export FRETSCOPE_PITCH_PYTHON="${FRETSCOPE_PITCH_PYTHON:-$PWD/.stems/bin/python}"
fi
if [[ -x .stems/bin/python && -f "${FRETSCOPE_GAPS_MODEL:-.stems/guitar-gaps.pth}" ]]; then
  export FRETSCOPE_GUITAR_PYTHON="${FRETSCOPE_GUITAR_PYTHON:-$PWD/.stems/bin/python}"
fi
echo "FretScope is starting at http://127.0.0.1:8765"
if [[ "${1:-}" == --open ]]; then
  # Open the Windows browser only when the demo and database are ready.
  .venv/bin/python -c '
import time,subprocess,urllib.request
for _ in range(120):
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/api/takes",timeout=1).close()
    except OSError:
        time.sleep(0.5)
        continue
    subprocess.run(["explorer.exe","http://127.0.0.1:8765/"])
    break' &
fi
exec .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8765
