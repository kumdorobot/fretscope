#!/usr/bin/env bash
# Optional polyphonic transcription shares the isolated Torch environment.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if [[ ! -x .stems/bin/python ]]; then bash setup-stems.sh; fi
uv pip install --python .stems/bin/python 'numpy>=1.26,<2' torch==2.5.1 torchlibrosa==0.1.0 \
  'git+https://github.com/xavriley/piano_transcription_inference.git@7568dc7f78b625e40cf9776e2806d164006610e3'
.stems/bin/python -c 'from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN'
.stems/bin/python neural_guitar.py --install
echo "Guitar-GAPS ready. Restart FretScope to transcribe double stops and chords."
