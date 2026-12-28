"""One-shot Guitar-GAPS worker. Keep Torch and the weights outside the web server."""
import hashlib
import os
from pathlib import Path
import sys

import numpy as np

MODEL = Path(os.environ.get('FRETSCOPE_GAPS_MODEL',
             Path(__file__).resolve().parent/'.stems'/'guitar-gaps.pth'))
REVISION = 'b7bec65a2b860aca72856b0feef58b5df407b777'
DIGEST = '65483e7c0e340a90415b15b520687587698c8c728f5fa470a205f13ee45c6513'


def verify(path):
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != DIGEST:
            raise ValueError('Guitar-GAPS checksum mismatch. Move the invalid file aside and rerun bash setup-guitar.sh.')


def install():
    import tempfile
    import urllib.request

    if MODEL.is_file():
        verify(MODEL)
        return
    url = f'https://huggingface.co/xavriley/midi-transcription-models/resolve/{REVISION}/guitar-gaps.pth'
    with tempfile.TemporaryDirectory(dir=MODEL.parent) as tmp:
        path = Path(tmp)/'weights'
        urllib.request.urlretrieve(url, path)
        verify(path)
        path.replace(MODEL)


def predict(audio, device):
    import torch
    from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN
    from piano_transcription_inference.utilities import RegressionPostProcessor

    verify(MODEL)
    # The pinned checkpoint includes NumPy sampler state. Restrict deserialization
    # to weights and the array types required to read that metadata.
    with torch.serialization.safe_globals([np.core.multiarray._reconstruct, np.ndarray,
            np.dtype, np.dtypes.Float64DType, np.dtypes.Float32DType,
            np.dtypes.Int64DType, np.dtypes.UInt32DType]):
        weights = torch.load(MODEL, map_location='cpu', weights_only=True)['model']
    model = Regress_onset_offset_frame_velocity_CRNN(100, 88)
    model.load_state_dict(weights)
    model.to(device).eval()

    # 16 kHz, 100 frames/sec. Keep the middle five seconds of each ten-second
    # window so both ends (including tick zero) have context for peak picking.
    hop = 5*16000
    padded = np.pad(audio, (hop//2, hop//2 + (-len(audio)) % hop))
    outputs = {}
    with torch.inference_mode():
        for start in range(0, len(audio), hop):
            clip = torch.from_numpy(padded[start:start+2*hop]).to(device)
            for key, values in model(clip[None, :]).items():
                outputs.setdefault(key, []).append(values[0].cpu().numpy())
    # Leave ten frames of silence on either side for the onset/offset detector.
    frames = {}
    for key, windows in outputs.items():
        middle = [window[250:750] for window in windows]
        joined = np.concatenate([windows[0][240:250], *middle, windows[-1][750:760]])
        frames[key] = joined[:(len(audio)+159)//160+20]
    # Keep the reference attack/offset thresholds but require a majority
    # activity score to sustain a note. At .1, quiet tails often overlap
    # the next chord and consume strings needed by the next attack.
    decoder = RegressionPostProcessor(100, 88, .3, .3, .5, .2)
    events, _ = decoder.output_dict_to_note_pedal_arrays(frames)
    result = []
    for onset, end, midi, _ in events:
        # The attack peak is a review hint, independent of note velocity.
        strength = frames['reg_onset_output'][round(onset*100), int(midi)-21]
        result.append((onset-.1, end-.1, midi, strength))
    return np.asarray(result, dtype=float).reshape(-1, 4)


if __name__ == '__main__':
    if sys.argv[1:] == ['--install']:
        install()
    else:
        import torch
        src, dest = sys.argv[1:]
        device = os.environ.get('FRETSCOPE_DEVICE') or ('cuda' if torch.cuda.is_available() else 'cpu')
        torch.set_num_threads(min(torch.get_num_threads(), 4))
        samples = np.load(src, allow_pickle=False).astype('float32')
        np.savez(dest, events=predict(samples, device), device=device)
