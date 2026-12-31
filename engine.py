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


# Two notes per string, high e to low E, in the five movable pentatonic
# boxes. Offsets are relative to the index finger. The third box reaches
# back one fret on G. Moving the whole shape covers any key.
PENTATONIC_BOXES = (
    ((0,3), (0,3), (0,2), (0,2), (0,2), (0,3)),
    ((1,3), (1,3), (0,2), (0,3), (0,3), (1,3)),
    ((0,2), (0,3), (-1,2), (0,2), (0,2), (0,2)),
    ((0,3), (1,3), (0,2), (0,2), (0,3), (0,3)),
    ((1,3), (1,3), (0,3), (0,3), (1,3), (1,3)),
)


def hand_positions(string, fret, extra):
    """Offer each way to reach this exact note from a nearby box."""
    for shape, pairs in enumerate(PENTATONIC_BOXES):
        pair = pairs[string]
        # Leave room for the upper trill fret in a four-fret span. Wider
        # trills can still stretch from the index finger. Bends need no room.
        for offset in range(min(0, pair[0]), max(1, 4-extra)):
            anchor = fret-offset
            if 0 <= anchor <= MAX_FRET:
                # A passing tone costs less than changing boxes mid-run.
                inside = offset in pair and offset+extra in pair
                yield anchor, shape, 0 if inside else .4


HOME_WEIGHT = .21


def picking_targets(events, home):
    """Suggest local fret preferences for shapes that can stay under the fingers."""
    targets = {}
    for i in range(len(events)-2):
        first, middle, last = events[i:i+3]
        # Look for connected picks at most a beat apart. A rest or a
        # technique can mean the hand is doing something quite different.
        if any(n['fx']!='pick' for n in (first, middle, last)):
            continue
        if any(a['d']>4 or a['t']+a['d']!=b['t'] for a,b in ((first,middle), (middle,last))):
            continue
        pitches = sorted({first['m'], middle['m'], last['m']}, reverse=True)
        span = pitches[0]-pitches[-1]
        # Major and minor triads spanning a major sixth can form a small
        # barre across D-G-B or G-B-e. For a third picked back and forth,
        # try holding both notes on adjacent strings. Leave rapid one-cell
        # alternations to the usual run scoring.
        if len(pitches)==3 and span==9:
            reach = 0
        elif first['m']==last['m'] and span in (3,4) and last['t']-first['t']>2:
            reach = 2
        else:
            continue
        options = []
        for s in range(len(TUNING)-len(pitches)+1):
            frets = [m-TUNING[s+j] for j,m in enumerate(pitches)]
            # A grip farther than a hand span from the user's preference
            # shouldn't pull the whole phrase to the other end of the neck.
            if max(frets)-min(frets) <= reach and all(
                    0 <= f <= MAX_FRET and abs(f-home) <= 3 for f in frets):
                options.append(frets)
        if not options:
            continue
        best = min(options, key=lambda fs: sum(abs(f-home) for f in fs))
        grip = dict(zip(pitches,best))
        # A specific finger placement carries more weight than the normal
        # home fret. Keep nearby passing tones centered on the same hand
        # for up to a beat, without overriding another recognized grip.
        for j in range(i, i+3):
            targets[j] = (grip[events[j]['m']], .35)
        center = sum(best)/len(best)
        for side in (range(i-1,-1,-1), range(i+3,len(events))):
            for j in side:
                n = events[j]
                gap = first['t']-n['t']-n['d'] if j<i else n['t']-last['t']-last['d']
                if gap >= 4 or n['fx']!='pick':
                    break
                targets.setdefault(j, (center, HOME_WEIGHT))
    return targets


def positions(events, home=10, *, playable=False):
    """Dynamic programming keeps a locally easy note from causing a huge jump.

    In Playable, keep separate paths for different hand positions even when
    they play the same fret. The next few notes can reveal which box fits.
    """
    if not events:
        return []
    targets = picking_targets(events, home) if playable else {}
    paths = []
    previous = []
    for i, ev in enumerate(events):
        choices = []
        target, weight = targets.get(i, (home, HOME_WEIGHT))
        extra = ev['amount'] if ev['fx']=='trill' else 0
        ticks = ev['t']-events[i-1]['t'] if i else 1
        fast = playable and ticks == 1
        # Use a rest to arrive at a picked shape in one move. Otherwise
        # splitting a large shift across its first two notes looks cheaper.
        rest = max(0,ticks-events[i-1]['d']) if i and weight>HOME_WEIGHT else 0
        shift_cost = 1.1/(1+rest)
        # A continuous glide is easier to play on one string. Allow a
        # crossing if keeping it would force a large shift elsewhere.
        sliding = playable and i and ev.get('slide_from') == events[i-1]['m']
        for string, base in enumerate(TUNING):
            fret = min(ev['m'], TOP_NOTE) - base
            if not 0 <= fret <= MAX_FRET-extra:
                continue
            cost = weight*abs(fret-target) + .6*max(0, fret-19)
            # Score the string crossing once per previous path. A fast skip
            # still costs extra, but can save a whole hand shift.
            moves = [(price + .35*abs(s-string) + .19*abs(f-fret)
                      + (.5*max(0, abs(s-string)-1) if fast else 0)
                      + (2 if sliding and s!=string else 0)
                      + shift_cost*max(0, abs(f-fret)-3), a, b, j)
                     for j, (s, f, price, _, a, b) in enumerate(previous)]
            hands = hand_positions(string, fret, extra) if playable else [(0, None, 0)]
            for anchor, shape, penalty in hands:
                # Charge for leaving the box plus the distance moved. More
                # ticks between attacks give the hand time to reposition.
                movement, parent = min(
                    ((price + (abs(a-anchor) + (a!=anchor or b!=shape))/ticks, j)
                     for price, a, b, j in moves), default=(0, None))
                choices.append((string, fret, cost+penalty+movement, parent, anchor, shape))
        paths.append(choices)
        previous = choices
    idx = min(range(len(previous)), key=lambda j: previous[j][2])
    result = []
    for ev, row in zip(reversed(events), reversed(paths)):
        string, fret, _, idx, _, _ = row[idx]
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


def ringing_octaves(curve, strong_lower, attacks):
    """Find short octave jumps where the preceding fundamental keeps ringing."""
    ringing = np.zeros(len(curve), dtype=bool)
    threshold = np.percentile(attacks, 90)
    for start in np.flatnonzero(abs(np.diff(curve)-12) <= .5)+1:
        lower = curve[start]-12
        # Require 40 ms of the lower note and no fresh attack near the
        # crossover. A real octave pick can overlap a ringing string.
        if (start < 4 or np.any(abs(curve[start-4:start]-lower) > .5)
                or max(attacks[start-3:start+3]) >= threshold):
            continue
        # Only follow a brief overtone (up to 150 ms) to its end. Avoid
        # lowering the first part of a sustained change of register. Allow
        # some pitch drift so vibrato alone doesn't end the upper note.
        exits = np.flatnonzero(abs(curve[start:start+16]-curve[start]) > 1.5)
        if not len(exits):
            continue
        end = start+exits[0]
        # The lower peak should persist through most of the upper note,
        # allowing for mixed frames at the edges of the analysis window.
        if np.mean(strong_lower[start:end]) >= .8:
            ringing[start:end] = True
    return ringing


def harmonic_peaks(spec):
    """Suppress broad noise such as snare hits and cymbals around each peak."""
    return np.maximum(0, spec - .8*ndimage.uniform_filter1d(spec, 45, axis=1))


def track(samples, low, playable=False):
    """Measure harmonic support every 10 ms, in chunks to bound memory use."""
    # Quarter-semitone spacing lets us see vibrato and moving pitches.
    grid = np.arange(low, 88.01, .25)
    freq = hz(grid)
    curves, strengths, attacks = [], [], []
    octave_evidence = []
    strong_lower = []
    for spec, flux in spectra(samples):
        attacks.extend(flux)
        # A large peak alone may be an overtone. Check multiples of each
        # candidate and suppress broad noise (snare hits, cymbals, etc.).
        clean = harmonic_peaks(spec)
        bins = np.rint(freq*4096/SR).astype(int)
        score = clean[:, bins]**.72
        for harmonic, weight in [(2,.62), (3,.53), (4,.36), (5,.25)]:
            index = np.rint(freq*harmonic*4096/SR).astype(int)
            score += weight*clean[:, index]**.72
        score *= np.minimum(1, (freq/320)**.42)
        score = ndimage.gaussian_filter1d(score, 1, axis=0)
        best = np.argmax(score, axis=1)
        strength = score.max(axis=1)
        if playable:
            # Even hiss has a "best" pitch. When energy is spread almost
            # uniformly across the band, withhold this frame's vote. The
            # ratio of geometric to arithmetic mean measures spectral flatness.
            band = spec[:,20:1000] + 1e-8  # about 80 Hz to 3.9 kHz
            flatness = np.exp(np.log(band).mean(axis=1)) / band.mean(axis=1)
            strength[flatness > .78] = 0
            # An octave has 48 quarter-semitone bins. A loud second harmonic
            # alone also boosts the score of the pitch below it. Require an
            # actual peak at half the frequency before considering a switch.
            rows = np.arange(len(best))
            lower = np.maximum(0, best-48)
            fundamental, upper = clean[rows,bins[lower]], clean[rows,bins[best]]
            plausible = (best >= 48) & (score[rows,lower] > .70*score[rows,best])
            octave_evidence.extend(plausible & (fundamental > .10*upper))
            # Outside the local register, require a much clearer fundamental
            # so that faint leakage from another instrument cannot decide.
            strong_lower.extend(plausible & (fundamental > .30*upper))
        curves.extend(grid[best])
        strengths.extend(strength)
    curve = np.array(curves)
    if playable:
        # Look across chunk boundaries. Keep sustained register changes and
        # real octave jumps where the lower note has stopped sounding.
        register = ndimage.median_filter(curve, 41)
        nearby = np.array(octave_evidence) & (abs(curve-12-register) < 3)
        curve[nearby | ringing_octaves(curve, strong_lower, attacks)] -= 12
    return curve, np.array(strengths), np.array(attacks)


def supported_octaves(samples, chosen, midi, octave):
    """Check brief, stable octave disagreements between two lower notes."""
    # At 10 ms per frame, 100–300 ms is long enough to check a harmonic
    # pattern but short enough to avoid moving a sustained upper phrase.
    edges = np.flatnonzero(np.diff(np.r_[False, octave, False]))
    for start, end in edges.reshape(-1, 2):
        if not 10 <= end-start <= 30 or np.ptp(midi[start:end]) > .5:
            continue
        lower = np.median(midi[start:end])
        # The disputed note can dominate the centered median. Check the
        # quarter-second on either side separately, allowing a major third.
        sides = (chosen[max(0,start-25):start], chosen[end:end+25])
        if any(len(side)<10 or abs(np.median(side)-lower)>4.5 for side in sides):
            continue
        # The upper note alone cannot produce the lower note's fundamental
        # or third harmonic. Require both above leakage levels through most
        # of the run. Only these short candidates need a second spectrum.
        hop = SR//100  # Pitch frames are 10 ms apart.
        clip = samples[start*hop:end*hop]
        spec, _ = next(spectra(clip))
        bins = np.rint(hz(lower)*np.arange(1,4)*4096/SR).astype(int)
        base, upper, third = harmonic_peaks(spec)[:,bins].T
        if np.mean((upper > 0) & (base > .10*upper) & (third > .25*upper)) >= .7:
            yield slice(start,end)


def combine_pitch(curve, neural, low, playable=False, *, samples=None):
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
    if playable:
        # Revisit short octave disagreements after the main register pass.
        # Require both a strong neural estimate and nearby accepted pitches
        # at that same lower note. CREPE alone often follows rhythm guitar.
        chosen = np.where(use, midi, curve)
        local = ndimage.median_filter(chosen, 35)
        octave = valid & (reliability >= .65) & (abs(curve-midi-12) < .7)
        use |= octave & (abs(midi-local) < 1)
        if samples is not None:
            for region in supported_octaves(samples, chosen, midi, octave & ~use):
                use[region] = True
    return np.where(use, np.clip(midi,low,88), curve), (valid & ~agree) | (reliability < .18)


def pitch_ramp(frames, start, end):
    """Look for ordered movement over several 10 ms frames, in either direction."""
    # Normalize a semitone and a whole-step bend to the same 0..1 range.
    # Two slightly different estimates of a steady pitch are not a ramp.
    progress = (frames-start)/(end-start)
    origins = np.flatnonzero(progress <= .18)
    targets = np.flatnonzero(progress >= .82)
    if (not len(origins) or not len(targets) or targets[0]-origins[-1] < 3
            or progress.min() < -.35 or progress.max() > 1.35):
        return False
    delta = np.diff(progress[origins[-1]:targets[0]+1])
    return bool(delta.min() >= -.12 and delta.max() <= .55 and
                np.count_nonzero(delta > .06) >= 3)


def playable_phrase(events, curve, chatter, attacks, threshold, step):
    """Remove isolated guesses and check the fine pitch trace for fast trills."""
    phrase = []
    for i, ev in enumerate(events):
        t = ev['t']
        a = round(t*step*100)
        isolated = ((not i or events[i-1]['t']+events[i-1]['d'] < t) and
                    (i+1 == len(events) or events[i+1]['t'] > t+ev['d']))
        # One surviving cell surrounded by rejected pitches can sound like
        # a random pluck. Preserve clear attacks and notes in quiet passages.
        if (isolated and ev['d']==1 and chatter[a] > .10 and
                max(attacks[max(0,a-2):a+3]) < threshold):
            continue
        phrase.append(ev)
        if len(phrase) < 5:
            continue
        run = phrase[-5:]
        base = run[0]['m']
        span = run[1]['m']-base
        if not 1 <= span <= 2 or base+span > TOP_NOTE:
            continue
        if any(n['fx']!='pick' or n['m']!=base+span*(j%2) for j,n in enumerate(run)):
            continue
        duration = sum(n['d'] for n in run)
        if duration*step > .9 or run[0]['t']+duration != t+ev['d']:
            continue
        # Five alternating tab notes alone can be ordinary picking. Require
        # extra oscillation faster than the grid before combining them.
        start, end = round(run[0]['t']*step*100), round((t+ev['d'])*step*100)
        trace = ndimage.median_filter(curve[start:end], 3)
        peaks = signal.find_peaks(trace, height=base+.75*span, distance=5,
                                  prominence=.65*span)[0]
        if len(peaks)>=3 and np.max(abs(trace-base-span/2)) <= span/2+.75:
            phrase[-5:] = [dict(run[0],fx='trill',amount=span,d=duration)]
    return phrase


def local_scales(events, support, center):
    """Keep plausible pitch sets near a bar, without guessing a single tonic."""
    # Four bars on either side allow the harmony to change in longer takes.
    # Repeated notes help, but one repeated riff shouldn't decide the key.
    weights = np.zeros(12)
    for ev in events:
        t, d = ev['t'], ev['d']
        if abs(t-center) > 64:
            continue
        quality = sum(support[i] for i in range(t,t+d))/d
        if quality >= .65:
            weights[ev['m']%12] += np.sqrt(d)*quality
    if np.count_nonzero(weights) < 5:
        return []
    weights = np.sqrt(weights)
    weights /= weights.sum()
    # Each natural minor shares its notes with its relative major. Nearby
    # scales can also agree about one particular note even if the key is fuzzy.
    scales = [{(root+d)%12 for d in (0,2,3,5,7,8,10)} for root in range(12)]
    scores = [sum(weights[list(scale)]) for scale in scales]
    best = max(scores)
    if best < .80:
        return []
    return [scale for scale,score in zip(scales,scores) if score >= best-.05]


def resolve_pitches(events, support, curve, strength, step, low):
    """Use scale agreement only to break close calls on short, plain notes."""
    result = []
    contexts = {}
    for ev in events:
        t, midi = ev['t'], ev['m']
        if ev['fx'] != 'pick' or ev['d'] != 1:
            result.append(ev)
            continue
        region = slice(round(t*step*100)+1, round((t+1)*step*100))
        pitches, weights = curve[region], strength[region]

        # Split each frame's vote between the two nearest frets. A pitch
        # 40 cents sharp contributes 60% here and 40% one semitone higher.
        def evidence(target):
            return np.average(np.maximum(0,1-abs(pitches-target)),weights=weights)

        direct = evidence(midi)
        # A slide can spend half the cell in transit. Check the whole
        # descent from the preceding pick and require a settled endpoint
        # for 30 ms before discarding or rounding a short target note.
        prev = result[-1] if result else None
        if (prev and prev['fx']=='pick' and prev['t']+prev['d']==t
                and 2 <= prev['m']-midi <= 4 and len(pitches)>=3
                and np.all((abs(pitches[-3:]-midi)<.35) & (weights[-3:]>0))
                and pitch_ramp(curve[region.start-2:region.stop],prev['m'],midi)):
            result.append(dict(ev,slide_from=prev['m']))
            continue
        if direct >= .65:
            result.append(ev)  # Preserve clearly played chromatic notes.
            continue
        bar = t//16
        if bar not in contexts:
            contexts[bar] = local_scales(events, support, bar*16+8)
        scales = contexts[bar]
        if scales and all(midi%12 not in scale for scale in scales):
            # Correct by at most one fret, and only to a pitch actually
            # heard across several frames. Never round to a scale by default.
            candidates = [m for m in (midi-1,midi+1)
                          if low <= m <= TOP_NOTE and all(m%12 in scale for scale in scales)
                          and evidence(m) >= .35
                          and np.count_nonzero((abs(pitches-m) <= .35) & (weights>0)) >= 2]
            if len(candidates)==1:
                result.append(dict(ev,m=candidates[0],corrected=True))
        elif direct >= .55 and scales and all(midi%12 in scale for scale in scales):
            result.append(ev)
        # Otherwise leave this cell empty. Its neighbours keep their timing.
    return result


def ringing_fundamental(samples, spectral, midi, quality, a, b, lower):
    """Did a short upper peak interrupt a continuous lower note?"""
    # The spectral winner must start low and return there near the end.
    # Require CREPE to confirm that return for 30 ms, and veto even a
    # brief voiced estimate of the octave above.
    if np.any(abs(spectral[a-4:a]-lower)>.65):
        return False
    voiced = quality[a:b]>=.25
    if np.any(voiced & (abs(midi[a:b]-lower-12)<.65)):
        return False
    back = voiced & (abs(midi[a:b]-lower)<.65) & (abs(spectral[a:b]-lower)<.65)
    if np.count_nonzero(back[-8:])<3:
        return False
    # The lower peak must persist *during* the upper pitch too. Exclude
    # a real leap followed by a return, even if the second pick was soft.
    hop = SR//100
    bins = np.rint(hz(lower)*np.arange(1,3)*4096/SR).astype(int)
    partials, _ = partial_strengths(samples[a*hop:b*hop],bins)
    base, octave = partials[:b-a].T
    return np.mean((octave>0) & (base>.15*octave)) >= .85


def ringing_third(samples, spectral, start, end):
    """Does an odd harmonic follow the loud octave through the gap?"""
    # Track vibrato with the octave peak. Its own harmonic series
    # cannot account for a peak at 1.5 times its frequency.
    hop = SR//100
    clip = samples[start*hop:end*hop]
    clean = np.concatenate([harmonic_peaks(spec) for spec,_ in spectra(clip)])[:end-start]
    bins = hz(spectral[start:end])*4096/SR
    rows = np.arange(len(bins))
    octave, third = (clean[rows,np.rint(bins*h).astype(int)] for h in (1,1.5))
    # A weak third (~22 dB down) counts only if it persists through
    # most of a continuous, dominant octave. Don't sustain over silence.
    peak = clean[:,55:500].max(axis=1)
    return (octave.min() > .2*octave.max()
            and np.mean((octave>.7*peak) & (third>.08*peak)) >= .75)


def resolve_octave_splits(events, spectral, neural, attacks, threshold, step, *, samples=None):
    """Check whether an apparent octave switch has a separate attack."""
    frequency, periodicity = neural
    midi = 69 + 12*np.log2(np.maximum(frequency, 1)/440)
    result = []
    for ev in events:
        prev = result[-1] if result else None
        if (not prev or prev['fx']!='pick' or ev['fx']!='pick'
                or abs(prev['m']-ev['m'])!=12):
            result.append(ev)
            continue
        upper = max(prev['m'], ev['m'])
        gap = ev['t'] - (prev['t']+prev['d'])
        a = round(ev['t']*step*100)
        b = round((ev['t']+ev['d'])*step*100)
        if gap > 1 or a < 5 or max(attacks[a-2:a+3]) >= threshold:
            result.append(ev)
            continue
        lower = upper-12
        if (samples is not None and gap==0 and ev['m']==upper and ev['d']*step<=.3
                and prev['d']+ev['d']<=64
                and ringing_fundamental(samples,spectral,midi,periodicity,a,b,lower)):
            result[-1] = dict(prev,d=prev['d']+ev['d'],recovered=True)
            continue
        # For the remaining cases a single upper partial must continue
        # across the boundary, even when the neural estimate changes.
        if np.any(abs(spectral[a-5:a+5]-upper) > .75):
            result.append(ev)
            continue
        if gap==0 and prev['m']==upper and prev['d']==1 and ev['d']<64:
            # CREPE can lock on late. Join the first cell only when it
            # already tracks the lower pitch near the boundary, never backs
            # the upper one, and then confirms the lower for at least 40 ms.
            first = slice(round(prev['t']*step*100),a)
            second = slice(a,min(b,round((ev['t']+1)*step*100)))
            high = (abs(midi[first]-upper)<.5) & (periodicity[first]>.5)
            low = (abs(midi[second]-lower)<.5) & (periodicity[second]>.65)
            if (np.all(abs(midi[a-3:a]-lower)<.5) and not high.any()
                    and np.count_nonzero(low)>=4):
                result[-1] = dict(ev,t=prev['t'],d=ev['d']+1)
                continue
        if gap==1 and ev['m']==upper and ev['d']*step <= .3:
            # After an ambiguous cell, a vibrating overtone can reappear
            # as a new high pick. Suppress it when the lower pitch persists
            # into the gap and returns during the supposed upper note.
            gap_start = round((ev['t']-1)*step*100)
            before = (abs(midi[gap_start:a]-lower)<.75) & (periodicity[gap_start:a]>.65)
            after = (abs(midi[a:b]-lower)<.75) & (periodicity[a:b]>.5)
            if (np.all(abs(spectral[gap_start:b]-upper)<.75)
                    and before.mean()>.5 and np.count_nonzero(after)>=3):
                duration = prev['d']+gap+ev['d']
                if samples is not None and duration<=64 and ringing_third(samples,spectral,gap_start,b):
                    result[-1] = dict(prev,d=duration,recovered=True)
                continue
        result.append(ev)
    return result


def repeated_attack(midi, frame, curve, strength, attacks, conflict, threshold, step):
    """Separate a second pick from a continuous change in brightness."""
    peak = max(attacks[max(0,frame-2):frame+3])
    # Look about 50 ms either side of a sixteenth boundary. At high tempos
    # shorten the window so we don't borrow the next note's attack.
    radius = min(5, round(step*50))
    start, end = frame-radius, frame+radius+1
    if start < 0 or end > len(curve) or radius < 3 or threshold <= 0:
        return peak > threshold
    if np.any(abs(curve[start:end]-midi) > .5):
        return peak > threshold
    # Broadband flux can stay high for an entire distorted note. A new
    # pick should stand out locally or follow a dip in harmonic strength.
    valley = min(strength[frame-1:frame+3])
    shoulders = min(max(strength[start:frame-1]), max(strength[frame+3:end]))
    dip = valley < .8*shoulders
    if peak > threshold:
        return dip or peak > 1.25*threshold or peak > 1.25*np.mean(attacks[start:end])
    # A softer pick can peak a few frames late. Require a clear rebound,
    # stable pitch and a distinct rise above the preceding background.
    rebound = max(attacks[frame:end])
    return (dip and not np.any(conflict[start:end]) and rebound > .65*threshold
            and rebound > 1.5*np.mean(attacks[start:frame]))


def partial_strengths(clip, bins, *, first_bin=20):
    """Keep only the requested harmonics and the local peak for each frame."""
    frames, peaks = [], []
    for spec, _ in spectra(clip):
        clean = harmonic_peaks(spec)
        peaks.append(clean[:,first_bin:500].max(axis=1))  # up to ~2 kHz
        frames.append(clean[:,bins])
    return np.concatenate(frames), np.concatenate(peaks)[:,None,None]


def partial_matches(partials, peak, width):
    # Consecutive partials include odd ones that a loud octave alone
    # cannot supply. Require a dominant peak so a faint background
    # instrument cannot set the pitch.
    groups = np.lib.stride_tricks.sliding_window_view(partials,width,axis=2)
    return (groups.min(axis=3) > .20*peak) & (groups.max(axis=3) > .85*peak)


def harmonic_attack(samples, mix, midi, tick, step, *, repeat):
    """Look for a fresh rise in the same harmonics in both recordings."""
    # A sixteenth can start a little late. Find a trough within 20 ms
    # of the grid and allow most of the cell for the note to ring out.
    a, b = round(tick*step*100), round((tick+1)*step*100)
    radius = min(2, round((b-a)*.2))
    start = a-round((b-a)*.5)
    end = a+round((b-a)*.7)
    hop = SR//100
    if start<0 or b*hop>min(len(samples),len(mix)):
        return False
    bins = np.rint(hz(midi)*np.arange(1,7)*4096/SR).astype(int)
    # Pad by half an FFT window to avoid creating a dip at the cut.
    offset = max(0,start-4)
    shared = np.ones(len(bins), dtype=bool)
    for track in (samples, mix):
        parts, peak = partial_strengths(track[offset*hop:(b+4)*hop], bins, first_bin=55)
        level = peak[a-offset:b-offset].mean()
        parts = parts[start-offset:end-offset]
        energy = parts.sum(axis=1)
        center = a-start
        dip = center-radius + energy[center-radius:center+radius+1].argmin()
        high = dip+1 + energy[dip+1:].argmax()
        # A repeat needs a dip as well as a rebound of at least 3 dB.
        # Require substantial energy relative to the local lead so that
        # faint backing pulses cannot chop up a sustained note.
        if repeat and energy[dip]>=.95*energy[:dip].max():
            return False
        if energy[dip]>=.7*energy[high] or energy[high]-energy[dip]<.8*level:
            return False
        shared &= parts[high]-parts[dip] > .10*level
    return shared.sum()>=2


def isolated_repeat(midi, tick, step, strength, neural):
    """Confirm a single re-pick when the broadband onset was weak."""
    if neural is None:
        return False
    # Look about half a cell either side of the pick. Demand a deep
    # dip between steady shoulders to avoid splitting a change in tone.
    center = round(tick*step*100)
    radius = min(6, round(step*50))
    a, b = center-radius, center+radius+2
    if radius<4 or a<0 or b>len(strength):
        return False
    valley = strength[center-2:center+4].min()
    shoulders = min(strength[a:center-2].max(),strength[center+4:b].max())
    freq, quality = (v[a:b] for v in neural)
    stable = (abs(freq/hz(midi)-1)<.03) & (quality>=.5)
    return valley < .5*shoulders and stable.mean() >= .8


def recover_repeated_picks(events, candidates, samples, mix, spectral, neural, step, strength):
    """Revisit quiet sixteenths inside held notes."""
    repeats = {}
    for n in events:
        if n['fx']!='pick' or n['m']<52:
            continue
        for t in range(n['t']+1,n['t']+n['d']):
            if harmonic_attack(samples,mix,n['m'],t,step,repeat=True):
                repeats[t] = n['m']
    # Two consecutive reattacks establish a run. Extend it in both
    # directions across up to a beat, even if the detectors disagree on
    # the octave. Keep the original register of each accepted note.
    runs = set()
    for t in repeats:
        if repeats.get(t-1)==repeats[t]:
            runs.update((t-1,t))
    for ticks in (repeats, reversed(repeats)):
        for t in ticks:
            if any(u in runs and (repeats[t]-repeats[u])%12==0 for u in range(t-4,t+5)):
                runs.add(t)

    # An isolated re-pick cannot justify filling nearby gaps as a run.
    splits = runs | {t for t,m in repeats.items() if t not in runs
                     and isolated_repeat(m,t,step,strength,neural)}
    if not splits:
        return events
    result = []
    for n in events:
        start, end = n['t'], n['t']+n['d']
        # The scale check may have rejected a brief note between two
        # picks. Keep its original pitch only with at least 40 ms of
        # detector agreement plus an independent attack in both sources.
        t = start-1
        if (neural is not None and result and t in candidates and n['fx']=='pick'
                and result[-1]['fx']=='pick' and result[-1]['t']+result[-1]['d']==t
                and any(u in runs for u in range(t-4,t+5))):
            m = candidates[t]['m']
            a, b = round(t*step*100), round(start*step*100)
            freq, quality = (v[a:b] for v in neural)
            agree = (abs(spectral[a:b]-m)<.65) & (abs(freq/hz(m)-1)<.03) & (quality>=.5)
            if np.count_nonzero(agree)>=4 and harmonic_attack(samples,mix,m,t,step,repeat=False):
                result.append(dict(candidates[t],recovered=True))
        result.append(n)
        for t in range(start+1,end):
            if t in splits:
                result[-1] = dict(result[-1],d=t-result[-1]['t'])
                result.append(dict(n,t=t,d=end-t,recovered=True))
    return result


def bend_pickup(samples, mix, neural, low, tick, step):
    """Check for a high pick masked by a fading lower octave before a bend."""
    # The apparent octave change divides the pickup in two. Require
    # CREPE to find the high pitch for 40 ms at the next actual pick.
    a,b,c,d = [round(t*step*100) for t in range(tick,tick+4)]
    hop = SR//100
    if d*hop>min(len(samples),len(mix)):
        return False
    freq, quality = (v[c:d] for v in neural)
    if np.count_nonzero((abs(freq/hz(low+12)-1)<.03) & (quality>=.5))<4:
        return False
    bins = np.rint(hz(low)*np.array([1,2,3,5])*4096/SR).astype(int)
    offset = max(0,a-8)
    split, next_pick = b-a,c-a
    radius = round((d-c)/4)
    for track in (samples,mix):
        parts, peak = partial_strengths(track[offset*hop:(d+4)*hop],bins,first_bin=55)
        base, upper, third, fifth = parts[a-offset:c-offset].T
        level = peak[a-offset:d-offset,0,0]
        # The upper peak must already dominate most of the first cell
        # and ring across the split while the low fundamental fades.
        # Sustained odd harmonics would support a genuine low pick.
        dominant = upper>.7*level[:next_pick]
        if (parts[a-offset-4:a-offset,1].min()>.4*upper.max()
                or dominant[:split].mean()<.6 or dominant[split:].mean()<.8
                or upper[split-3:split+3].min()<.6*upper.max()
                or base[-3:].mean()>=.4*base[:split].max()
                or third.mean()>.3*upper.mean()
                or fifth.mean()>.1*upper.mean()):
            return False
        # Look for a dip and rebound within a quarter-cell of the next
        # boundary. Use the band peak so vibrato drifting away from a
        # single FFT bin cannot create an attack.
        dip = level[next_pick-radius:next_pick+radius+1].min()
        if dip >= .65*min(upper[split:].max(),level[next_pick+radius+1:].max()):
            return False
    return True


def resolve_register_dips(events, samples, spectral, neural, attacks, threshold, step, *, mix=None):
    """Check isolated octave dips in a higher lead phrase."""
    result = events.copy()
    for i in range(1,len(events)-1):
        prev, note, following = events[i-1:i+2]
        t, d, low = note['t'], note['d'], note['m']
        if (mix is not None and d==1 and note['fx']=='pick'
                and not note.get('corrected') and not note.get('recovered')
                and prev['t']+prev['d']==t and abs(prev['m']-low-12)<=5
                and following['t']==t+1 and following['m']==low+12
                and following['fx']=='bend' and following['d']>=3
                and bend_pickup(samples,mix,neural,low,t,step)):
            # Keep the picked note separate from the bend and preserve
            # the bend's target and end time.
            result[i] = dict(note,m=low+12,d=2,recovered=True)
            result[i+1] = dict(following,t=t+2,d=following['d']-1,recovered=True)
            continue
        # Only revisit isolated dips bracketed by the same lead register.
        # Leave short attacks and sustained changes of register alone.
        if (note['fx']!='pick' or note.get('recovered') or low+12>TOP_NOTE
                or not .15 <= d*step <= .6 or d<2
                or t-prev['t']-prev['d']>2 or following['t']-t-d>2
                or any(abs(n['m']-(low+12))>7 for n in (prev,following))):
            continue
        a, b = round(t*step*100), round((t+d)*step*100)
        freq, quality = (v[a:b] for v in neural)
        # CREPE can follow a quieter instrument in the same pitch class.
        # Require simultaneous disagreement for most of the note.
        bass = (abs(freq/hz(low)-1)<.03) & (quality>=.5)
        distance = spectral[a:b]-low
        single_octave = np.count_nonzero(bass & (abs(distance-12)<.65)) >= .6*(b-a)
        if single_octave:
            # Both neighbours should stay high. Look just before the
            # disputed onset for 40 ms of the upper pitch in both tracks.
            # Without that lead-in a real low note can look identical.
            before = slice(max(0,a-round(step*100)),a)
            high = (abs(neural[0][before]/hz(low+12)-1)<.03) & (neural[1][before]>=.5)
            if (min(prev['m'],following['m'])<=low+12
                    or max(attacks[a-2:a+3])>=threshold
                    or np.count_nonzero(high & (abs(spectral[before]-low-12)<.65))<4):
                continue
        elif (np.count_nonzero(bass & (abs(distance-24)<.65)) < .6*(b-a)
              or any(abs(n['m']-(low+12))>4 for n in (prev,following))):
            continue
        bins = np.rint(hz(low)*np.arange(1,12)*4096/SR).astype(int)
        hop = SR//100
        partials, peak = partial_strengths(samples[a*hop:b*hop],bins)
        levels = partials.mean(axis=0)
        floor = .20*peak.mean()
        if single_octave:
            # The preceding fifth can ring over the third harmonic.
            # Require the upper note's first three harmonics, with a
            # weak lower fundamental and no strong higher odd partials.
            third_limit = .5*peak.mean() if prev['m']==low+19 else floor
            supported = (levels[1:6:2].min()>floor and levels[0]<floor
                         and levels[2]<third_limit and levels[4::2].max()<floor)
        else:
            # Harmonics 4,6,8,10 of the bass are 2–5 of the middle note.
            # Require all four, including both odd ones the upper pitch
            # cannot produce. Protect a strong bass or its own odd series.
            supported = (levels[3::2].min()>floor and levels[2::2].max()<floor
                         and levels[0]<.5*peak.mean())
        if supported:
            result[i] = dict(note,m=low+12,recovered=True)
    return result


def recover_low_notes(events, samples, low, step, count, strength, silence, neural):
    """Revisit rests in Full Neck without displacing the accepted melody."""
    # Distortion can bury the first five harmonics scored by track().
    # Look higher for evidence of pitches below the standard E3 cutoff.
    pitches = np.arange(low, 52)
    bins = np.rint(hz(pitches)[:,None]*np.arange(3,11)*4096/SR).astype(int)
    hop = SR//100
    recovered = []
    for prev, following in zip([None, *events], [*events, None]):
        start = prev['t']+prev['d'] if prev else 0
        end = following['t'] if following else count
        if end-start < 2:
            continue
        # Keep the same 10 ms clock when a gap begins between frames.
        a, b = round(start*step*100), round(end*step*100)
        partials, peak = partial_strengths(samples[a*hop:b*hop], bins)
        votes = partial_matches(partials, peak, 4).any(axis=2)
        candidates = []
        for t in range(start,end):
            i, j = round(t*step*100), round((t+1)*step*100)
            # A unique pitch must cover most of a full cell, even at a
            # clipped end. Also reject silence and noise as in the lead pass.
            good = pitches[votes[i-a:j-a].sum(axis=0) > (j-i)/2]
            if len(good)!=1 or np.median(strength[i:j]) < silence:
                continue
            midi = int(good[0])
            if neural is not None:
                # Require independent confirmation for at least a quarter
                # of the cell, allowing dropouts as the loudest partial shifts.
                freq, confidence = neural
                near = abs(freq[i:j]/hz(midi)-1) < .03  # about half a semitone
                if np.count_nonzero(near & (confidence[i:j] >= .25)) < (j-i)/4:
                    continue
            if (candidates and candidates[-1]['m']==midi and
                    candidates[-1]['t']+candidates[-1]['d']==t):
                candidates[-1]['d'] += 1
            else:
                candidates.append(dict(t=t,d=1,m=midi,fx='pick',amount=2,recovered=True))
        for n in candidates:
            # Ignore single-cell coincidences, respect the duration limit
            # and never suggest a re-pick next to the same accepted note.
            if not 2 <= n['d'] <= 64:
                continue
            if n['t']==start and prev and prev['m']==n['m']:
                continue
            if n['t']+n['d']==end and following and following['m']==n['m']:
                continue
            recovered.append(n)
    return sorted(events+recovered, key=lambda n:n['t'])


def fast_partial_matches(values, peak, rising, width):
    """Require the same series across the boundary for at least half a cell."""
    match = partial_matches(values, peak, width)
    mid = len(values)//2
    across = match[mid-1] & match[mid] & (match.sum(axis=0) >= mid)
    # Two partials in that series must rise together. A sustained chord
    # can change its loudest partial without a new note being played.
    groups = np.lib.stride_tricks.sliding_window_view(rising,width,axis=1)
    return (across & (groups.sum(axis=2) >= 2)).any(axis=1)


def recover_fast_notes(events, samples, low, step, count, strength, silence, neural):
    """Look across grid boundaries for short runs missed by whole-cell voting."""
    # Keep the bottom octave on the stricter sustained-note path. Seven
    # partials fit below Nyquist even at high e fret 21.
    pitches = np.arange(max(52,low), TOP_NOTE+1)
    frequencies = hz(pitches)
    bins = np.rint(frequencies[:,None]*np.arange(1,8)*4096/SR).astype(int)
    hop = SR//100
    radius = round(step*50)  # half a sixteenth in 10 ms frames
    recovered = []
    for prev, following in zip([None, *events], [*events, None]):
        start = prev['t']+prev['d'] if prev else 0
        end = following['t'] if following else count
        if end-start < 2:
            continue
        # Include the preceding cell for the attack comparison and pad
        # the edges by half an FFT window to avoid manufacturing onsets.
        a = max(0,round(start*step*100)-2*radius-4)
        b = round(end*step*100)+4
        if not np.any(strength[a:b] >= silence):
            continue
        partials, peak = partial_strengths(samples[a*hop:b*hop], bins)
        candidates = {}
        for t in range(start,end):
            center = round(t*step*100)
            i, j = center-radius, center+radius
            if i < radius or j > len(strength) or np.median(strength[i:j]) < silence:
                continue
            window = slice(i-a,j-a)
            values, level = partials[window], peak[window]
            # Compare with the preceding half-cell. Require a rise of
            # about 5 dB and ignore changes in faint background peaks.
            before = partials[i-a-radius:i-a].mean(axis=0)
            now = values.mean(axis=0)
            rising = (now > 1.8*before) & (now > .20*level.mean())
            if not (rising.sum(axis=1) >= 2).any():
                continue
            # Hybrid can accept three when CREPE independently confirms
            # the pitch for a quarter cell. Respect a clear disagreement.
            good = fast_partial_matches(values, level, rising, 4)
            if neural is not None:
                freq, confidence = neural
                near = abs(freq[i:j,None]/frequencies-1) < .03
                confirmed = (near & (confidence[i:j,None] >= .25)).sum(axis=0) >= radius/2
                disputed = (~near & (confidence[i:j,None] >= .65)).sum(axis=0) >= radius
                good |= confirmed & fast_partial_matches(values, level, rising, 3)
                good &= ~disputed
            if good.sum()!=1:
                continue
            midi = int(pitches[good][0])
            if t==start and prev and prev['m']==midi:
                continue
            if t==end-1 and following and following['m']==midi:
                continue
            candidates[t] = midi
        # Require another distinct pitch within an eighth note. Neither
        # an isolated hit nor alternating octaves establish a fast run.
        for t, midi in candidates.items():
            if any(u in candidates and (candidates[u]-midi)%12 for u in (t-2,t-1,t+1,t+2)):
                recovered.append(dict(t=t,d=1,m=midi,fx='pick',amount=2,recovered=True))
    return sorted(events+recovered, key=lambda n:n['t'])


def shared_attack(stem, mix, before, cell):
    """Find a missing fundamental when separation weakens some harmonics."""
    def evidence(track):
        partials, peak = track
        now = partials[cell].mean(axis=0)
        # About 3 dB above the preceding cell in both recordings. The
        # series in the mix must also include an odd harmonic, which
        # rules out inferring a low pitch from an octave alone.
        return now / max(1e-8,peak[cell].mean()), now > 1.4*partials[before].mean(axis=0)

    guitar, picked = evidence(stem)
    full, rising = evidence(mix)
    # Bins are harmonics 2 through 6. Allow a weaker third peak in
    # the mix but require two of them to rise in the guitar as well.
    present = full > .12
    shared = present & (guitar > .12) & picked & rising
    good = ((shared.sum(axis=1) >= 2) & (present.sum(axis=1) >= 3)
            & present[:,1::2].any(axis=1) & (full.max(axis=1) > .55))
    if not good.any():
        return None
    # Prefer the series that explains the most energy in the mix.
    # Weight lower harmonics more and leave close calls unresolved.
    scores = good * (full / np.sqrt(np.arange(2,7))).sum(axis=1)
    best = scores.argmax()
    if np.count_nonzero(scores > .9*scores[best]) == 1:
        return int(best)


def lower_run_octave(note, neural, support, step):
    """Check for a short, uncertain octave jump at the end of a run."""
    t,d = note['t'],note['d']
    if (neural is None or note['fx']!='pick' or note.get('recovered') or note.get('corrected')
            or d*step > .3 or any(support.get(u,0) >= .65 for u in range(t,t+d))):
        return False
    i,j = round(t*step*100),round((t+d)*step*100)
    freq, quality = (v[i:j] for v in neural)
    near = abs(freq/hz(note['m']-12)-1) < .03
    high = abs(freq/hz(note['m'])-1) < .03
    # Require 40 ms of independent support for the lower pitch. Even a
    # brief voiced estimate of the upper one can indicate a real jump.
    return (near & (quality >= .45)).sum() >= 4 and not (high & (quality >= .25)).any()


def bridge_short_gap(result, following, candidate, samples, mix, step, neural, support):
    """Look for one eighth note split or lost by the single-cell filter."""
    prev = result[-1]
    start, end = prev['t']+prev['d'], following['t']
    m = candidate(start)
    if m is None or following['fx']!='pick':
        return following

    def confirmed(t):
        a,b = round(t*step*100), round((t+1)*step*100)
        freq, quality = (v[a:b] for v in neural)
        return np.count_nonzero((abs(freq/hz(m)-1)<.03) & (quality>=.45)) >= 4

    # Require the same rising harmonic series in both cells, with at
    # least 40 ms of neural support in each missing cell. Keep separate
    # attacks separate, even when the two pitches match.
    if not confirmed(start):
        return following
    if end-start==1 and prev['d']==1 and prev['m']==m+12:
        # The first cell kept the overtone. Check the full pair for
        # evidence of a real high note before joining the late lock.
        pair = dict(prev,d=2)
        if (len(result)>1 and abs(result[-2]['m']-m)<=5 and abs(following['m']-m)<=5
                and lower_run_octave(pair,neural,support,step) and candidate(start-1)==m
                and not harmonic_attack(samples,mix,m,start,step,repeat=True)):
            result[-1] = dict(pair,m=m,recovered=True)
    elif (0 < abs(prev['m']-m) <= 5 and abs(following['m']-m)<=5
          and candidate(start+1)==m
          and not harmonic_attack(samples,mix,m,start+1,step,repeat=True)):
        if end-start==2 and following['m']!=m and confirmed(start+1):
            result.append(dict(t=start,d=2,m=m,fx='pick',amount=2,recovered=True))
        elif end-start==1 and following['m']==m and following['d']<64:
            return dict(following,t=start,d=following['d']+1,recovered=True)
    return following


def finish_run(events, samples, mix, step, strength, silence, neural, pitches, bins):
    """Check a short octave jump followed by an unresolved clip ending."""
    if neural is None or len(events)<2:
        return events
    prev, last = events[-2:]
    t = last['t']
    lower = last['m']-12
    # The last accepted pick may be a loud second harmonic. Only
    # revisit it within half a bar of a pick in the lower register.
    if (last['fx']!='pick' or last['d']!=1 or last.get('recovered') or last.get('corrected')
            or prev['fx']!='pick' or t-prev['t']-prev['d']>8
            or not 1<=abs(lower-prev['m'])<=3):
        return events
    a,b,c = [round(k*step*100) for k in (t-1,t,t+1)]
    hop = SR//100
    length = min(len(samples),len(mix))
    end = length//hop
    remaining = length/(SR*step)-(t+1)
    # There is no following note to bound the search. Pool up to an
    # eighth note of remaining audio, including a partial last cell.
    # Require at least half a cell and reject a fade into silence.
    if not .5<=remaining<=2+1e-6 or np.median(strength[c:end])<silence:
        return events
    freq, quality = neural
    if np.any((abs(freq[b:c]/hz(last['m'])-1)<.03) & (quality[b:c]>=.5)):
        return events
    offset = max(0,a-4)
    tracks = [partial_strengths(y[offset*hop:length],bins,first_bin=55) for y in (samples,mix)]
    before, first, tail = slice(a-offset,b-offset),slice(b-offset,c-offset),slice(c-offset,None)
    i = shared_attack(*tracks,before,first)
    j = shared_attack(*tracks,first,tail)
    if i is None or pitches[i]!=lower or j is None:
        return events
    final = int(pitches[j])
    if not 1 <= (final-lower)*np.sign(lower-prev['m']) <= 3:
        return events
    # The neural track can follow the upper partial too, but a clear
    # sustained high pitch is evidence for a real register change.
    high = abs(freq[c:end]/hz(final+12)-1)<.03
    if np.mean(high & (quality[c:end]>=.65))>=.5:
        return events
    # Use the same tolerance as transcribe for exact grid boundaries.
    duration = int(np.ceil(remaining-1e-6))
    return [*events[:-1], dict(last,m=lower,recovered=True),
            dict(last,t=t+1,d=duration,m=final,recovered=True)]


def continue_runs(events, samples, mix, low, step, strength, silence, neural, support):
    """Check for a stepwise line through a gap in a separated guitar take."""
    pitches = np.arange(max(low,52),TOP_NOTE+1)
    bins = np.rint(hz(pitches)[:,None]*np.arange(2,7)*4096/SR).astype(int)
    hop = SR//100
    frames = min(len(samples),len(mix))//hop
    result = []
    for following in events:
        prev = result[-1] if result else None
        end = following['t']
        if not prev or prev['fx']!='pick' or end<=prev['t']+prev['d']:
            result.append(following)
            continue
        start = prev['t']+prev['d']
        short = end-start<=2
        if short and neural is None:
            result.append(following)
            continue
        # Include the cell before a possible one-cell octave mistake.
        a = max(0,round((start-2)*step*100)-4)
        b = round((end+1)*step*100)+4
        # Normalize above ~215 Hz so kick and bass in the full
        # recording don't drown out the guitar's upper partials.
        tracks = [partial_strengths(y[a*hop:b*hop],bins,first_bin=55)
                  for y in (samples,mix)]

        def candidate(t):
            i,j,k = [round(u*step*100) for u in (t-1,t,t+1)]
            if k > frames or np.median(strength[j:k]) < silence:
                return None
            index = shared_attack(*tracks,slice(i-a,j-a),slice(j-a,k-a))
            return int(pitches[index]) if index is not None else None

        if short:
            following = bridge_short_gap(result,following,candidate,samples,mix,step,neural,support)
            result.append(following)
            continue
        run = []
        last = prev['m']
        direction = 0
        # Select each pitch independently before testing continuity.
        # Never interpolate a missing step or impose a particular scale.
        for t in range(start,end):
            midi = candidate(t)
            if (midi is None or not 1 <= abs(midi-last) <= 3
                    or (midi-last)*direction < 0):
                break
            run.append(dict(t=t,m=midi,d=1,fx='pick',amount=2,recovered=True))
            direction, last = midi-last, midi
        if len(run) >= 3:
            result.extend(run)
            # Only revisit the following octave if it would continue the
            # run within an eighth note and both recordings support it.
            lower = following['m']-12
            if (end-run[-1]['t'] <= 2 and 0 < (lower-last)*np.sign(direction) <= 3
                    and lower_run_octave(following, neural, support, step) and candidate(end)==lower):
                following = dict(following,m=lower,recovered=True)
        result.append(following)
    return finish_run(result, samples, mix, step, strength, silence, neural, pitches, bins)


def transcribe(samples, bpm, low=52, home=10, neural=None, *, mode='playable', mix=None):
    """Pick the most persistent pitch in each cell, then join sustained cells."""
    playable = mode == 'playable'
    spectral, strength, attacks = track(samples, low, playable)
    curve, conflict = combine_pitch(spectral, neural, low, playable, samples=samples)
    step = 15/bpm
    count = max(1, int(np.ceil(len(samples)/SR/step - 1e-6)))
    reference = np.percentile(strength, 93)
    silence = max(.002, .125*reference)
    if playable:
        # Count large pitch jumps over half a second. A muddy chord can
        # produce a different winner every few frames, even at high volume.
        jumps = abs(np.diff(curve, prepend=curve[0])) > 5
        chatter = ndimage.uniform_filter1d(jumps.astype(float), 51)
    threshold = np.percentile(attacks, 90)
    events = []
    support = {}
    soft_attacks = set()
    for i in range(count):
        a, b = round(i*step*100), round((i+1)*step*100)
        region = slice(a+1, b)
        values = curve[region]
        if not len(values):
            continue
        level = np.median(strength[region])
        if level < silence:
            continue
        votes = np.bincount(np.rint(values).astype(int), weights=strength[region])
        midi = int(votes.argmax())
        # This is a review hint, not a calibrated probability. Count nearby
        # pitches as supporting evidence for vibrating or slightly flat notes.
        stability = np.average(abs(values-midi)<.7, weights=strength[region])
        if playable:
            # Prefer a rest to a string of guesses. Clean, stable notes can
            # still pass, including fast alternate picking and quiet leads.
            unstable = chatter[region].mean() > .12 and stability < .80
            weak = level < .55*reference or (neural is not None and
                                            np.median(neural[1][region]) < .25)
            if (unstable and weak) or (stability < .45 and level < .5*reference):
                continue
        support[i] = float(stability * (1-.45*conflict[region].mean()))
        prev = events[-1] if events else None
        connected = prev and prev['t']+prev['d'] == i
        attack = np.max(attacks[max(a-2, 0):a+3]) > threshold
        if playable and connected and prev['fx']=='pick' and prev['m']==midi:
            repeat = repeated_attack(midi, a, curve, strength, attacks, conflict, threshold, step)
            if repeat and not attack:
                soft_attacks.add(i)
            attack = repeat
        if (connected and prev['m'] == midi and not attack and prev['d'] < 64
                and not (playable and prev['fx']=='bend')):
            prev['d'] += 1
            continue
        # A rising contour through intermediate pitches suggests a bend.
        # These are performance guesses, so the editor always exposes them.
        if connected and prev['fx']=='pick' and prev['d']<64 and 1 <= midi-prev['m'] <= 3:
            middle = curve[max(a-5,0):a+6]
            # A changing pitch itself increases spectral flux. Allow a modest
            # attack if there are multiple distinct steps along the ramp.
            if playable:
                rising = pitch_ramp(middle,prev['m'],midi)
            else:
                between=middle[(middle>prev['m']+.12) & (middle<midi-.12)]
                rising = len(np.unique(between))>=2
            if rising and max(attacks[max(0,a-2):a+3]) < threshold*1.35:
                prev.update(fx='bend', amount=midi-prev['m'], d=prev['d']+1)
                continue
        if connected and prev['fx']=='bend' and prev['d']<64:
            if midi == prev['m']+prev['amount'] and not attack:
                prev['d'] += 1
                continue
            if (midi == prev['m'] and max(attacks[max(a-2,0):a+3]) < threshold*1.4
                    and (not playable or pitch_ramp(curve[max(a-5,0):a+6],midi+prev['amount'],midi))):
                prev['fx']='release'
                prev['d']+=1
                continue
        # A verified bend may sustain above fret 21. An isolated target
        # cannot tell us how it was reached. Skip it before fit_neck can
        # invent a bend, leaving the old behavior for Original and old saves.
        if playable and midi > TOP_NOTE:
            continue
        events.append(dict(m=midi,t=i,d=1,fx='pick',amount=2))
    if playable:
        phrase = playable_phrase(events, curve, chatter, attacks, threshold, step)
        events = resolve_pitches(phrase, support, curve, strength, step, low)
        if neural is not None:
            events = resolve_octave_splits(events, spectral, neural, attacks, threshold, step,
                                           samples=samples)
            events = resolve_register_dips(events, samples, spectral, neural, attacks, threshold, step,
                                           mix=mix)
        if mix is not None:
            candidates = {n['t']:n for n in phrase if n['d']==1 and n['fx']=='pick' and n['m']>=52}
            events = recover_repeated_picks(events, candidates, samples, mix, spectral, neural, step, strength)
        if low < 52:
            events = recover_low_notes(events, samples, low, step, count, strength, silence, neural)
        events = recover_fast_notes(events, samples, low, step, count, strength, silence, neural)
        if mix is not None:
            events = continue_runs(events, samples, mix, low, step, strength, silence, neural, support)
    notes = positions(events, home, playable=playable)
    for j, n in enumerate(notes):
        if events[j].get('recovered'):
            # The lead contour can belong to the upper partials. Do not
            # use it to infer a technique for a recovered note.
            n['confidence'] = .5
            continue
        a, b = round(n['t']*step*100), round((n['t']+n['d'])*step*100)
        score = np.mean([support[i] for i in range(n['t'],n['t']+n['d'])])
        # Later sustain can confirm pitch, but not the softer attack itself.
        if n['t'] in soft_attacks:
            score = min(score, .64)
        if n['fx']=='bend' and n['f']==MAX_FRET:
            score = min(score, .5)
        n['confidence'] = round(float(score), 2)
        if events[j].get('corrected'):
            # Keep it easy to audition the alternative with Review next.
            n['confidence'] = min(n['confidence'], .64)
            n['scale_corrected'] = True
            continue
        if n['fx']!='pick':
            continue
        if n['d']*step >= .32:
            contour = ndimage.median_filter(curve[a+1:b-1], 3)
            # Reject isolated pitch spikes and require repeated oscillation.
            peaks = signal.find_peaks(contour, distance=8, prominence=.25)[0]
            width = np.percentile(contour,95)-np.percentile(contour,5)
            if len(peaks)>=2 and .28<=width<=1.75:
                n['fx']='vibrato'
        if not j or n['fx']!='pick' or events[j-1].get('recovered'):
            continue
        prev=notes[j-1]
        if prev['s']!=n['s'] or prev['t']+prev['d']!=n['t']:
            continue
        if events[j].get('slide_from')==pitch(prev):
            n['fx']='slide'
            n['confidence']=min(n['confidence'],.64)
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


def with_previous(project):
    """A polyphonic slide starts on its own string. Preserve legacy lead slides."""
    previous = {}
    for n in project['notes']:
        voice = n['s'] if project.get('part','lead') != 'lead' else 0
        yield n, previous.get(voice)
        previous[voice] = n


def guide(project):
    """Synthesize the current edit. Integrating frequency avoids phase jumps."""
    rate=24000
    y=np.zeros(round((project['end']-project['start'])*rate), dtype='f')
    step=15/project['bpm']
    for n, prev in with_previous(project):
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
    # Leave single notes at their usual level. Attenuate the whole take
    # only when summing ringing strings would overflow the 16-bit output.
    gain = min(20500, 32000/max(1, float(np.max(np.abs(y), initial=0))))
    stream=io.BytesIO()
    wavfile.write(stream,rate,(y*gain).astype('<i2'))
    return stream.getvalue()
