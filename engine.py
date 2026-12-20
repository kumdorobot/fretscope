"""Audio -> one melodic line -> playable guitar positions.

The shared time unit is one sixteenth note. Only at the edges (audio and
playback) do we convert to seconds. This keeps editing and export consistent.
"""
import io
import numpy as np
from scipy import signal, ndimage
from scipy.io import wavfile

TUNING = (64, 59, 55, 50, 45, 40)  # MIDI pitches, high e down to low E
MAX_FRET = 21
TOP_NOTE = TUNING[0] + MAX_FRET
SR = 16000  # enough for several harmonics, light enough for CPU analysis


def pitch(note):
    return TUNING[note['s']] + note['f']


def hz(midi):
    return 440 * 2.0 ** ((midi - 69) / 12)


def guess_bpm(samples):
    """Look for a repeating drum pulse in increases of bass and treble energy."""
    frames = len(samples) // 80
    if frames < 400:
        return 120.0
    pulse = np.zeros(frames)
    for band in [(35, 160), (2000, 7000)]:
        filtered = signal.sosfilt(signal.butter(3, band, fs=SR, btype='band', output='sos'), samples)
        env = np.sqrt(np.mean(filtered[:frames*80].reshape(-1, 80)**2, axis=1))
        attack = np.maximum(0, np.diff(env, prepend=0))
        pulse += attack / (attack.std() + 1e-8)
    pulse = ndimage.gaussian_filter1d(pulse, 1.3)
    pulse -= pulse.mean()
    ac = signal.correlate(pulse, pulse, method='fft')[frames-1:]
    if ac[0] < 1e-6:
        return 120.0
    # A beat is more credible if later multiples of its lag line up too.
    tempos = np.arange(65, 201, .1)
    lag = 60 * 200 / tempos
    score = sum(np.interp(lag*i, np.arange(frames), ac, right=0)/np.sqrt(i)
                for i in range(1, 7))
    score *= np.exp(-.25*np.log2(tempos/120)**2)
    return round(float(tempos[score.argmax()]), 1)


def fit_neck(n):
    """Refinger older takes without rewriting the saved project on load."""
    extra = n['amount'] if n['fx']=='trill' else 0
    if n['f'] + extra <= MAX_FRET:
        return n
    # First try a higher string. A trill needs both frets on that string.
    midi = pitch(n)
    for s in range(n['s']-1, -1, -1):
        f = midi-TUNING[s]
        if 0 <= f <= MAX_FRET-extra:
            return dict(n, s=s, f=f)
    # An unreachable trill becomes a bend. For notes entirely above the
    # last fret, show the pitch as a suggested bend from high e 21.
    if midi <= TOP_NOTE:
        return dict(n, s=0, f=midi-TUNING[0], fx='bend')
    return dict(n, s=0, f=MAX_FRET, fx='bend', amount=midi-TOP_NOTE)


def positions(events, home=10):
    """Dynamic programming keeps a locally easy note from causing a huge jump.

    Each row lists all ways to play a pitch. For each position keep the cheapest
    path leading there, then walk back from the cheapest final position.
    """
    if not events:
        return []
    paths = []
    previous = []
    for ev in events:
        choices = []
        for string, base in enumerate(TUNING):
            fret = min(ev['m'], TOP_NOTE) - base
            if not 0 <= fret <= MAX_FRET:
                continue
            cost = .21*abs(fret-home) + .6*max(0, fret-19)
            if previous:
                # Prefer neighbouring strings and shifts of at most three frets.
                movement, parent = min(
                    (price + .35*abs(s-string) + .19*abs(f-fret)
                     + 1.1*max(0, abs(f-fret)-3), j)
                    for j, (s, f, price, _) in enumerate(previous))
                cost += movement
            else:
                parent = None
            choices.append((string, fret, cost, parent))
        paths.append(choices)
        previous = choices
    idx = min(range(len(previous)), key=lambda j: previous[j][2])
    result = []
    for ev, row in zip(reversed(events), reversed(paths)):
        string, fret, _, idx = row[idx]
        # Keep the target pitch for bends, even above the physical neck.
        result.append(fit_neck(dict(t=ev['t'], d=ev['d'], s=string, f=ev['m']-TUNING[string],
                                    fx=ev['fx'], amount=ev['amount'])))
    return result[::-1]


def spectra(samples):
    """Share centered 10 ms frames between beat alignment and note detection."""
    window = np.hanning(1024).astype('f')
    padded = np.pad(samples, (512, 512))
    frames = np.lib.stride_tricks.sliding_window_view(padded, 1024)[::160]
    last = np.zeros(800)
    for pos in range(0, len(frames), 256):
        spec = abs(np.fft.rfft(frames[pos:pos+256]*window, n=4096))
        flux = np.diff(spec[:, :800], axis=0, prepend=last[None,:])
        yield spec, np.maximum(flux, 0).sum(axis=1)
        last = spec[-1,:800]


def grid_delay(samples, bpm):
    """Find the next sixteenth boundary from the mix, even for a stem take.

    Wrap attack times around one sixteenth. If their weighted directions
    cancel, there isn't a dependable pulse and the user's start wins.
    Never include audio outside the selection or move a well-aligned cut.
    """
    step = 15 / bpm
    if len(samples) < SR * max(2, 16*step):
        return 0.
    flux = np.concatenate([attacks for _, attacks in spectra(samples)])
    if flux.sum() < 1e-5 or flux.max() > .15*flux.sum():
        return 0.
    angle = 2*np.pi*np.arange(len(flux)) / (100*step)
    phase = np.average(np.exp(1j*angle), weights=flux)
    shift = np.angle(phase)*step/(2*np.pi)
    if abs(phase) < .12 or abs(shift) < min(.015, .15*step):
        return 0.
    return round(float(shift % step), 3)


def track(samples, low):
    """Measure harmonic support every 10 ms, in chunks to bound memory use."""
    # Quarter-semitone spacing lets us see vibrato and moving pitches.
    grid = np.arange(low, 88.01, .25)
    freq = hz(grid)
    curves, strengths, attacks = [], [], []
    for spec, flux in spectra(samples):
        attacks.extend(flux)
        # A large peak alone may be an overtone. Check multiples of each
        # candidate and suppress broad noise (snare hits, cymbals, etc.).
        clean = np.maximum(0, spec - .8*ndimage.uniform_filter1d(spec, 45, axis=1))
        bins = np.rint(freq*4096/SR).astype(int)
        score = clean[:, bins]**.72
        for harmonic, weight in [(2,.62), (3,.53), (4,.36), (5,.25)]:
            index = np.rint(freq*harmonic*4096/SR).astype(int)
            score += weight*clean[:, index]**.72
        score *= np.minimum(1, (freq/320)**.42)
        score = ndimage.gaussian_filter1d(score, 1, axis=0)
        best = np.argmax(score, axis=1)
        curves.extend(grid[best])
        strengths.extend(score.max(axis=1))
    return np.array(curves), np.array(strengths), np.array(attacks)


def combine_pitch(curve, neural, low):
    """Use neural periodicity and the local register to resolve overtones.

    Never average two competing pitches. Preserve large, well-supported
    string skips and fall back to harmonic tracking for unvoiced frames.
    """
    if neural is None:
        return curve, np.zeros(len(curve), dtype=bool)
    frequency, periodicity = neural
    midi = 69 + 12*np.log2(np.maximum(frequency, 1)/440)
    reliability = ndimage.median_filter(periodicity, 5)
    valid = (reliability >= .25) & (midi >= low-.5) & (midi < 88.5)
    # A roughly half-second neighbourhood votes on the likely octave.
    register = ndimage.median_filter(np.where(valid, midi, curve), 51)
    closer = abs(midi-register) + 3 < abs(curve-register)
    agree = abs(curve-midi) <= .65
    # A single octave dip amid fast picking can be a subharmonic. Require
    # persistent disagreement before switching registers for a whole phrase.
    lower = ndimage.uniform_filter1d((valid & (curve-midi>7)).astype(float), 61)
    use = valid & (agree | (closer & (lower > .55)) | (curve > TOP_NOTE))
    return np.where(use, np.clip(midi,low,88), curve), (valid & ~agree) | (reliability < .18)


def transcribe(samples, bpm, low=52, home=10, neural=None):
    """Pick the most persistent pitch in each cell, then join sustained cells."""
    spectral, strength, attacks = track(samples, low)
    curve, conflict = combine_pitch(spectral, neural, low)
    step = 15/bpm
    count = max(1, int(np.ceil(len(samples)/SR/step - 1e-6)))
    silence = max(.002, .125*np.percentile(strength, 93))
    threshold = np.percentile(attacks, 90)
    events = []
    support = {}
    for i in range(count):
        a, b = round(i*step*100), round((i+1)*step*100)
        region = slice(a+1, b)
        values = curve[region]
        if not len(values) or np.median(strength[region]) < silence:
            continue
        votes = np.bincount(np.rint(values).astype(int), weights=strength[region])
        midi = int(votes.argmax())
        # This is a review hint, not a calibrated probability. Count nearby
        # pitches as supporting evidence for vibrating or slightly flat notes.
        stability = np.average(abs(values-midi)<.7, weights=strength[region])
        support[i] = float(stability * (1-.45*conflict[region].mean()))
        prev = events[-1] if events else None
        connected = prev and prev['t']+prev['d'] == i
        attack = np.max(attacks[max(a-2, 0):a+3]) > threshold
        if connected and prev['m'] == midi and not attack and prev['d'] < 64:
            prev['d'] += 1
            continue
        # A rising contour through intermediate pitches suggests a bend.
        # These are performance guesses, so the editor always exposes them.
        if connected and prev['fx']=='pick' and prev['d']<64 and 1 <= midi-prev['m'] <= 3:
            middle = curve[max(a-5,0):a+6]
            # A changing pitch itself increases spectral flux. Allow a modest
            # attack if there are multiple distinct steps along the ramp.
            between=middle[(middle>prev['m']+.12) & (middle<midi-.12)]
            if len(np.unique(between))>=2 and max(attacks[max(0,a-2):a+3]) < threshold*1.35:
                prev.update(fx='bend', amount=midi-prev['m'], d=prev['d']+1)
                continue
        if connected and prev['fx']=='bend' and prev['d']<64:
            if midi == prev['m']+prev['amount'] and not attack:
                prev['d'] += 1
                continue
            if midi == prev['m'] and max(attacks[max(a-2,0):a+3]) < threshold*1.4:
                prev['fx']='release'
                prev['d']+=1
                continue
        events.append(dict(m=midi,t=i,d=1,fx='pick',amount=2))
    notes = positions(events, home)
    for j, n in enumerate(notes):
        a, b = round(n['t']*step*100), round((n['t']+n['d'])*step*100)
        score = np.mean([support[i] for i in range(n['t'],n['t']+n['d'])])
        if n['fx']=='bend' and n['f']==MAX_FRET:
            score = min(score, .5)
        n['confidence'] = round(float(score), 2)
        if n['fx']!='pick':
            continue
        if n['d']*step >= .32:
            contour = ndimage.median_filter(curve[a+1:b-1], 3)
            # Reject isolated pitch spikes and require repeated oscillation.
            peaks = signal.find_peaks(contour, distance=8, prominence=.25)[0]
            width = np.percentile(contour,95)-np.percentile(contour,5)
            if len(peaks)>=2 and .28<=width<=1.75:
                n['fx']='vibrato'
        if not j or n['fx']!='pick':
            continue
        prev=notes[j-1]
        if prev['s']!=n['s'] or prev['t']+prev['d']!=n['t']:
            continue
        change=n['f']-prev['f']
        if not change or max(attacks[max(0,a-2):a+3]) >= threshold*.83:
            continue
        ramp=curve[max(0,a-5):a+6]
        # Neural pitch has sub-cent jitter even on steady notes. Only count
        # meaningful moves between the two endpoints, not every tiny wiggle.
        delta=np.diff(ramp)*np.sign(change)
        moving=((delta>.16) & (delta<1.6)).sum()
        if abs(change)>=2 and moving>=4:
            n['fx']='slide'
        # Reserve legato labels for a weak attack inside a connected phrase.
        # Rapid alternate picking otherwise gets labelled hammer/pull throughout.
        elif abs(change)<=4 and max(attacks[max(0,a-2):a+3]) < threshold*.45:
            n['fx']='hammer' if change>0 else 'pull'
    return notes


def contour(n, u, prev=None):
    """Pitch deviation, in semitones. u is the fraction of this note elapsed."""
    fx, amount = n['fx'], n['amount']
    if fx in ('bend','release'):
        return np.interp(u,[0,.3,.59,.8,1],[0,0,amount,amount,0 if fx=='release' else amount])
    if fx=='slide' and prev is not None:
        return (pitch(prev)-pitch(n))*np.maximum(0,1-u*4)
    if fx=='trill':
        return amount*((u*8).astype(int)%2)
    return np.zeros_like(u)


def guide(project):
    """Synthesize the current edit. Integrating frequency avoids phase jumps."""
    rate=24000
    y=np.zeros(round((project['end']-project['start'])*rate), dtype='f')
    step=15/project['bpm']
    prev=None
    for n in project['notes']:
        start=round(n['t']*step*rate)
        size=min(round(n['d']*step*rate),len(y)-start)
        if size<=0:
            continue
        t=np.arange(size)/rate
        shift=contour(n,t/(size/rate),prev)
        if n['fx']=='vibrato':
            shift += .23*np.sin(2*np.pi*5.8*t)
        phase=np.cumsum(2*np.pi*hz(pitch(n)+shift)/rate)
        voice=np.tanh(np.sin(phase)+.36*np.sin(2*phase)+.21*np.sin(3*phase))
        fade=.016 if n['fx'] in ('hammer','pull') else .003
        env=np.minimum(1,t/fade)*np.minimum(1,(size/rate-t)/.009)*np.exp(-.54*t)
        y[start:start+size] += voice*env
        prev=n
    stream=io.BytesIO()
    wavfile.write(stream,rate,(y*20500).astype('<i2'))
    return stream.getvalue()
