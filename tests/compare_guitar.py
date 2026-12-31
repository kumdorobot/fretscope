"""Optional local detector comparison with synthetic plucks. Run from the repo root.

PYTHONPATH=. .venv/bin/python tests/compare_guitar.py
"""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import app
import engine
import polyphony

# At 120 BPM each sixteenth lasts 125 ms. Include attacks on both sides
# of the worker's five-second window boundary and a silent ending.
PROBES = [
    (0, 'single', [64]), (6, 'third', [60, 64]), (12, 'fifth', [55, 62]),
    (18, 'octave', [52, 64]), (24, 'triad', [55, 60, 64]),
    (30, 'six strings', [40, 47, 52, 56, 59, 64]), (36, 'third', [59, 62]),
    (42, 'bend', [64]), (48, 'distortion', [67, 71]),
    (54, 'fast', [60]), (55, 'fast', [62]), (56, 'fast', [64]), (57, 'fast', [65])
]


def plucks():
    rate = engine.SR
    audio = np.zeros(11*rate)
    for tick, kind, pitches in PROBES:
        start = round(rate*tick/8)
        t = np.arange(int(rate*(.12 if kind=='fast' else .58)))/rate
        clip = audio[start:start+len(t)]
        envelope = np.minimum(1,t*450)*np.minimum(1,(t[-1]-t)*125)
        for midi in pitches:
            # Faster decay of upper harmonics approximates a picked string.
            cycles = engine.hz(midi)*t
            if kind == 'bend':
                cycles = np.cumsum(engine.hz(midi+2*np.clip((t-.15)*5,0,1)))/rate
            for h in range(1,11):
                wave = np.sin(2*np.pi*h*cycles)*np.sin(1.25*h)/h**.8
                clip += .16*wave*np.exp(-t*(1+h*.85))*envelope
        if kind == 'distortion':
            clip[:] = .3*np.tanh(clip*10)
    return audio.astype('float32')


def compare():
    app.PITCH_PYTHON = app.GUITAR_PYTHON = str(app.ROOT/'.stems'/'bin'/'python')
    audio = plucks()
    neural, device = app.neural_frames(audio, 40)
    lead = engine.transcribe(audio, 120, 40, neural=neural)
    result = app.predictions(app.GUITAR_PYTHON, 'neural_guitar.py', audio)
    print(f"Hybrid on {device}, Guitar-GAPS on {result['device']}")
    parts = [lead] + [polyphony.transcribe(result['events'],120,40,10,88,part,'playable')
                      for part in ('double','chords')]
    print('Tick  Case          Expected MIDI          Hybrid / Double stops / Chords')
    for tick, kind, pitches in PROBES:
        groups = [sorted(engine.pitch(n) for n in notes if n['t']==tick) for notes in parts]
        print(f'{tick:4}  {kind:12}  {str(pitches):24}', ' / '.join(map(str,groups)))
    starts = {tick for tick, _, _ in PROBES}
    print('Extra attacks (tick, pitch) by detector')
    for notes in parts:
        print([(n['t'],engine.pitch(n)) for n in notes if n['t'] not in starts])


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        app.DATA = Path(tmp)
        compare()
