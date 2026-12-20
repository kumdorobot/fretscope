#!/usr/bin/env bash
# Optional: keep large Torch dependencies separate from the everyday player.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null; then echo "Install uv or use an existing Demucs executable as described in README.md"; exit 1; fi
if [[ ! -x .stems/bin/python ]]; then uv venv --python 3.12 --seed .stems; fi
# Use matching Torch and torchaudio versions with the SoundFile WAV backend.
uv pip install --python .stems/bin/python torch==2.5.1 torchaudio==2.5.1 soundfile 'numpy<2' demucs==4.0.1 torchcrepe==0.0.24
.stems/bin/python -c 'import torch, torchcrepe; print("CUDA available:", torch.cuda.is_available())'
.stems/bin/demucs --help >/dev/null
echo "CREPE installed. Restart FretScope and choose Demucs guitar with Auto pitch."
