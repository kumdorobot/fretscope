"""Local CREPE worker. Only this process needs the optional PyTorch environment."""
import os
import sys

import numpy as np
import torch
import torchcrepe


def predict(audio, low, device):
    # Match engine.track's centered 10 ms frames. Decode locally so that
    # string skips aren't smoothed away by a second melody tracker.
    # torchcrepe dithers the bin centers with NumPy. Keep re-analysis stable.
    np.random.seed(0)
    with torch.inference_mode():
        frequency, periodicity = torchcrepe.predict(
            torch.from_numpy(audio).reshape(1, -1), 16000, hop_length=160,
            fmin=440 * 2 ** ((low - 69.5) / 12), fmax=1360,
            model='full', decoder=torchcrepe.decode.weighted_argmax,
            return_periodicity=True, batch_size=128, device=device)
    return frequency[0].cpu().numpy(), periodicity[0].cpu().numpy()


if __name__ == '__main__':
    src, dest, low = sys.argv[1:]
    samples = np.load(src, allow_pickle=False).astype('float32')
    device = os.environ.get('FRETSCOPE_DEVICE') or ('cuda' if torch.cuda.is_available() else 'cpu')
    torch.set_num_threads(min(torch.get_num_threads(), 4))
    frequency, strength = predict(samples, int(low), device)
    np.savez(dest, frequency=frequency, strength=strength, device=device)
