"""Convert local multi-pitch predictions into playable groups on the tab grid."""
from collections import defaultdict
from itertools import combinations

from engine import TUNING, MAX_FRET, TOP_NOTE, pitch

VOICES = {'lead': 1, 'double': 2, 'chords': 6}


def reachable(shape):
    # Open strings need no finger. Allow a short barre where no lower fret
    # or open string would have to ring underneath it.
    frets = [f for f in shape.values() if f]
    if not frets:
        return True
    if max(frets)-min(frets) > 4:
        return False
    fingers = 0
    for fret in set(frets):
        barred = False
        for s in sorted(shape):
            if shape[s] < fret:
                barred = False
            elif shape[s] == fret and not barred:
                fingers += 1
                barred = True
    return fingers <= 4


def fingerings(pitches, held):
    """Enumerate only distinct strings and reachable shapes."""
    shape = {n['s']: n['f'] for n in held}

    def place(index):
        if index == len(pitches):
            yield shape.copy()
            return
        for s, base in enumerate(TUNING):
            f = pitches[index]-base
            if s in shape or not 0 <= f <= MAX_FRET:
                continue
            shape[s] = f
            if reachable(shape):
                yield from place(index+1)
            del shape[s]

    yield from place(0)


def shape_cost(shape, home, previous):
    frets = [f for f in shape.values() if f]
    span = max(frets)-min(frets) if frets else 0
    center = sum(frets)/len(frets) if frets else 0
    skips = max(shape)-min(shape)+1-len(shape)
    # A high-position grip mixed with open strings can invert the normal
    # string order. Prefer a movable shape when both are within reach.
    pitches = [TUNING[s]+shape[s] for s in sorted(shape)]
    crossings = sum(a < b for a, b in zip(pitches, pitches[1:]))
    opens = len(shape)-len(frets)
    return (span + .6*skips + .45*abs(center-home) + .35*abs(center-previous)
            + 3*crossings + .4*opens*max(0, center-4))


def transcribe(events, bpm, low, home, cells, part, mode):
    """Quantize each endpoint independently, leaving the passage clock intact."""
    step = 15/bpm
    limit = VOICES[part]
    groups = defaultdict(dict)
    for onset, end, midi, score in events:
        # The decoder accepts peaks above .3. Playable leaves the weakest
        # attacks out, especially useful when other instruments bleed through.
        if not low <= midi <= TOP_NOTE or (mode == 'playable' and score < .5):
            continue
        t = round(float(onset)/step)
        if not 0 <= t < cells or end <= 0 or end <= onset:
            continue
        d = min(64, cells-t, max(1, round(float(end)/step)-t))
        # Two attacks of the same pitch can round to one sixteenth.
        m = int(midi)
        groups[t][m] = max(groups[t].get(m, (0, 0)), (float(score), d))

    notes, ringing = [], []
    previous = home
    for t, group in sorted(groups.items()):
        # Admit attacks in order of support. Reject impossible combinations
        # instead of changing their pitches or inventing a bend.
        pitches = []
        for m in sorted(group, key=group.get, reverse=True):
            if next(fingerings(pitches+[m], []), None):
                pitches.append(m)
            if len(pitches) == limit:
                break

        # An onset takes priority over an estimated sustain. Keep the largest
        # compatible subset of ringing notes in their original positions.
        live = [n for n in ringing if n['t']+n['d'] > t and pitch(n) not in pitches]
        for count in range(min(limit-len(pitches), len(live)), -1, -1):
            options = ((shape, kept) for kept in combinations(live, count)
                       for shape in fingerings(pitches, kept))
            best = min(options, key=lambda item: shape_cost(item[0], home, previous), default=None)
            if best:
                break
        shape, kept = best
        for n in ringing:
            if n not in kept:
                n['d'] = min(n['d'], t-n['t'])
        ringing = list(kept)
        for s, f in sorted(shape.items()):
            m = TUNING[s]+f
            if m not in pitches:
                continue
            score, d = group[m]
            # A crowded attack can include backing guitar. Make the reduced
            # voicing easy to find with Review next, even for strong peaks.
            if len(pitches) < len(group):
                score = min(score, .64)
            note = dict(t=t, d=d, s=s, f=f, fx='pick', amount=2, confidence=score)
            notes.append(note)
            ringing.append(note)
        frets = [f for f in shape.values() if f]
        if frets:
            previous = sum(frets)/len(frets)
    return notes
