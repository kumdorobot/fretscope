"""Run with python -m unittest discover -s tests. No network or real user DB."""
import io
import json
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from xml.etree import ElementTree as ET
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient

import app
from engine import (SR, combine_pitch, grid_delay, guide, hz, picking_targets, pitch, pitch_ramp,
                    playable_phrase, positions, resolve_octave_splits, resolve_pitches,
                    transcribe)


class SignalTests(unittest.TestCase):
    def test_grid_delay(self):
        self.assertEqual(grid_delay(np.zeros(4*SR),120),0.)
        for delay in (0, .045, .1):
            audio=np.zeros(5*SR)
            for t in np.arange(delay,4.95,.25):
                i=round(t*SR)
                audio[i:i+320]=np.hanning(320)*np.sin(np.arange(320)*.71)
            self.assertAlmostEqual(grid_delay(audio,120),delay,delta=.006)

    def test_neural_octave_evidence(self):
        harmonic=np.full(150,76.)
        neural=np.full(150,hz(64))
        # A sustained correction is useful. An isolated subharmonic should
        # neither flatten a string skip nor be presented as a confident note.
        fixed,conflict=combine_pitch(harmonic,(neural,np.ones(150)),52)
        np.testing.assert_allclose(fixed,64.)
        self.assertTrue(conflict.all())
        neural[:]=hz(76)
        neural[68:80]=hz(64)
        fixed,conflict=combine_pitch(harmonic,(neural,np.ones(150)),52)
        np.testing.assert_allclose(fixed,76.)
        self.assertTrue(conflict[72])
        self.assertFalse(conflict[30])

    def test_silence(self):
        self.assertEqual(transcribe(np.zeros(SR), 120), [])

    def test_noise_alone_is_not_a_lead(self):
        hiss = np.random.default_rng(32).standard_normal(3*SR)
        self.assertEqual(transcribe(hiss,120),[])

    @staticmethod
    def distorted_low(midi, harmonics=range(6,11)):
        # A distorted low string with a missing fundamental. The loudest
        # partial changes several times per cell, but the spacing persists.
        t = np.arange(SR//2)/SR
        return sum((1+.65*np.sin(2*np.pi*13*t+2*h))*np.sin(2*np.pi*hz(midi)*t*h)
                   for h in harmonics)/len(harmonics)

    def test_low_note_under_changing_upper_harmonics(self):
        audio = self.distorted_low(40)
        recovered = transcribe(audio,120,40)
        self.assertEqual([(n['t'],pitch(n),n['d'],n['fx']) for n in recovered],
                         [(0,40,4,'pick')])
        self.assertLess(recovered[0]['confidence'],.65)
        self.assertNotIn(40,[pitch(n) for n in transcribe(audio,120,40,mode='original')])
        self.assertNotIn(40,[pitch(n) for n in transcribe(audio,120,52)])
        for other in (self.distorted_low(40,[6,8,10]), audio[:SR//8], np.zeros(SR)):
            self.assertNotIn(40,[pitch(n) for n in transcribe(other,120,40)])
        hiss = np.random.default_rng(32).standard_normal(3*SR)
        self.assertEqual(transcribe(hiss,120,40),[])

    def test_hybrid_low_gap_needs_confirmation(self):
        # CREPE drops out intermittently. A low estimate on its own should
        # not fill a gap, nor should a harmonic series CREPE contradicts.
        audio = self.distorted_low(47)
        quality = np.resize([.45,.4,.1,.1,.1],51)
        def notes(midi):
            neural = (np.full(51,hz(midi)),quality)
            return transcribe(audio,120,40,neural=neural)
        self.assertEqual([(pitch(n),n['d']) for n in notes(47)],[(47,4)])
        self.assertFalse({47,42}.intersection(pitch(n) for n in notes(42)))

    def test_low_recovery_respects_held_notes_and_attacks(self):
        # The same partials keep ringing under the accepted high melody.
        # Only the three empty cells can be filled, with no re-pick when
        # the next note already has the candidate pitch.
        audio = np.tile(self.distorted_low(42),3)
        first = dict(t=0,d=5,m=75,fx='pick',amount=2)
        last = dict(first,t=8,d=4,m=77)
        def recover():
            return app.engine.recover_low_notes([first,last],audio,40,.125,12,
                                                np.ones(151),.1,None)
        self.assertEqual([(n['t'],n['d'],n['m']) for n in recover()],
                         [(0,5,75),(5,3,42),(8,4,77)])
        last['m'] = 42
        self.assertEqual(recover(),[first,last])

    @staticmethod
    def short_attacks(pitches, harmonics):
        # At 125 BPM each 70 ms burst straddles two 120 ms cells.
        # The fundamental is missing and neither cell has a majority.
        t = np.arange(SR)/SR
        audio = np.zeros_like(t)
        frames = np.arange(101)/100
        freq = np.zeros_like(frames)
        for tick,midi in enumerate(pitches,2):
            center = tick*.12
            envelope = np.clip((.035-abs(t-center))/.01,0,1)
            audio += envelope*sum(np.sin(2*np.pi*hz(midi)*t*h) for h in harmonics)/len(harmonics)
            freq[abs(frames-center)<.035] = hz(midi)
        return audio, (freq, .85*(freq>0))

    def test_fast_notes_across_cell_boundaries(self):
        audio, neural = self.short_attacks([57,62], [2,3,4])
        notes = transcribe(audio,125,40,neural=neural)
        self.assertEqual([(n['t'],pitch(n),n['d'],n['fx']) for n in notes],
                         [(2,57,1,'pick'),(3,62,1,'pick')])
        self.assertTrue(all(n['confidence']<.65 for n in notes))
        # Three partials alone are insufficient. Keep the pitch floor
        # and the earlier algorithm for comparisons.
        self.assertEqual(transcribe(audio,125),[])
        self.assertEqual(transcribe(audio,125,58,neural=neural),[])
        original = transcribe(audio,125,40,neural=neural,mode='original')
        self.assertFalse({57,62}.intersection(pitch(n) for n in original))

    def test_fast_recovery_needs_a_distinct_run(self):
        audio,_ = self.short_attacks([57,62], [3,4,5,6])
        self.assertEqual([pitch(n) for n in transcribe(audio,125)],[57,62])
        conflict = (np.full(101,440.),np.ones(101))
        self.assertEqual(transcribe(audio,125,neural=conflict),[])
        for pitches in ([57], [57,69]):
            clip,_ = self.short_attacks(pitches, [3,4,5,6])
            self.assertEqual(transcribe(clip,125),[])
        # Never split a held note to make room for a pair of attacks.
        held = dict(t=1,d=3,m=66,fx='pick',amount=2)
        recovered = app.engine.recover_fast_notes([held],audio,52,.12,9,
                                                  np.ones(101),.1,None)
        self.assertEqual(recovered,[held])

    def test_separated_run_needs_attacks_in_both_recordings(self):
        # Separation removed the third harmonic. The two surviving
        # even peaks on their own also fit a note an octave higher.
        t = np.arange(round(.12*SR))/SR
        def probe(midi, harmonics):
            return sum(np.sin(2*np.pi*hz(midi)*h*t) for h in harmonics)/len(harmonics)

        for pitches in ([54,56,58,60,62], [62,60,58,56,54]):
            stem = np.concatenate([probe(m,[2,4]) for m in pitches])
            mix = np.concatenate([probe(m,[2,3,4]) for m in pitches])
            first = dict(t=0,d=1,m=pitches[0],fx='pick',amount=2)
            last = dict(first,t=4,m=pitches[-1]+12)
            events = [first,last]

            def recover(audio=stem, full=mix, voiced=pitches[-1], quality=.4, low=52):
                neural = np.full(61,hz(voiced)),np.ones(61)
                return app.engine.continue_runs(events,audio,full,low,.12,np.ones(61),
                                                .1,neural,{4:quality})

            result = recover()
            self.assertEqual([(n['t'],n['m']) for n in result],list(enumerate(pitches)))
            self.assertTrue(all(n['recovered'] for n in result[1:]))
            # A genuine jump or a confident upper note must stay high.
            self.assertEqual(recover(voiced=last['m'])[-1],last)
            self.assertEqual(recover(quality=.9)[-1],last)
            self.assertEqual(recover(full=stem),events)
            self.assertEqual(recover(low=59),events)
            # Don't interpolate a scale step that is only in the mix.
            missing = stem.copy()
            missing[2*len(t):3*len(t)] = 0
            self.assertEqual(recover(audio=missing),events)

    def test_run_ending_in_a_partial_cell_needs_two_shared_attacks(self):
        # Separation favors the second harmonic of the penultimate
        # pitch. The last pick rings past the last complete grid cell.
        for start,delta in ((60,2),(67,-2)):
            middle, final = start+delta,start+2*delta
            first = dict(t=0,d=2,m=start,fx='pick',amount=2)
            high = dict(first,t=2,d=1,m=middle+12)
            events = [first,high]
            def clip(harmonics):
                def tone(m,d):
                    phase = 2*np.pi*hz(m)*np.arange(round(SR*d))/SR
                    return sum(np.sin(h*phase) for h in harmonics)/len(harmonics)
                return np.concatenate([tone(start,.2),tone(middle,.1),tone(final,.17)])
            stem,mix = clip([2,4]),clip([2,3,4])
            level = np.ones(48)
            freq = np.zeros(48)
            def recover(audio=stem,full=mix,low=52):
                return app.engine.continue_runs(events,audio,full,low,.1,level,.1,
                                                (freq,np.ones(48)),{})
            self.assertEqual(recover(),[first,dict(high,m=middle,recovered=True),
                                        dict(high,t=3,d=2,m=final,recovered=True)])
            self.assertEqual(recover(full=stem),events)
            self.assertEqual(recover(low=middle+1),events)
            self.assertEqual(recover(audio=stem[:round(.33*SR)]),events)
            for section in (slice(SR//5,3*SR//10),slice(3*SR//10,None)):
                missing = stem.copy()
                missing[section] = 0
                self.assertEqual(recover(audio=missing),events)
            level[30:] = 0
            self.assertEqual(recover(),events)
            level[:] = 1
            freq[20:30] = hz(middle+12)
            self.assertEqual(recover(),events)
            freq[:30] = 0
            freq[30:] = hz(final+12)
            self.assertEqual(recover(),events)

    def test_short_gaps_need_two_cells_of_shared_harmonics(self):
        # A swelling note loses its fundamental in the separated stem.
        # The mix retains the odd partial that distinguishes the octave.
        t = np.arange(round(.6*SR))/SR
        level = np.clip((t-.12)/.24,0,1)*(t<.36)
        def partial(h):
            return level*np.sin(2*np.pi*hz(64)*h*t)
        stem = partial(2)+partial(4)
        mix = stem+partial(3)
        first = dict(t=0,d=1,m=62,fx='pick',amount=2)
        last = dict(first,t=3,m=65)
        middle = dict(first,t=1,m=64,d=2,recovered=True)
        high = dict(first,t=1,m=76)
        late = dict(first,t=2,m=64)
        freq = np.full(61,hz(64))
        neural = freq,np.ones(61)
        def recover(events, full=mix, frames=neural, support=.5, low=52):
            return app.engine.continue_runs(events,stem,full,low,.12,np.ones(61),
                                            .1,frames,{1:support})

        expected = [first,middle,last]
        for events in ([first,last], [first,late,last], [first,high,last]):
            self.assertEqual(recover(events),expected)
            self.assertEqual(recover(events,frames=None),events)
            self.assertEqual(recover(events,full=stem),events)
            self.assertEqual(recover(events,low=65),events)
        events = [first,high,last]
        self.assertEqual(recover(events,support=.9),events)
        # A late lower lock cannot overrule a voiced high attack.
        freq[12:24] = hz(76)
        self.assertEqual(recover(events),events)
        freq[12:24] = 0
        self.assertEqual(recover(events),expected)
        self.assertEqual(recover([first,last]),[first,last])

    def test_overtone_vs_real_octave_jump(self):
        # Same loud high C in both clips. Only the first keeps the low C.
        t = np.arange(SR)/SR
        high = (t>=.375) & (t<.5)
        low_c, high_c = (np.sin(2*np.pi*hz(m)*t) for m in (72,84))
        distorted = .25*low_c + np.where(high,1.,.05)*high_c
        self.assertIn(84, [pitch(n) for n in transcribe(distorted,120,mode='original')])
        self.assertEqual({pitch(n) for n in transcribe(distorted,120)}, {72})
        jump = np.where(high,high_c,low_c)
        self.assertEqual([pitch(n) for n in transcribe(jump,120)], [72,84,72])

    def test_overtone_at_the_end_of_a_short_note(self):
        # G and Bb put the local register above Eb. Its second and fourth
        # harmonics grow louder halfway through, before the next G arrives.
        t = np.arange(2*SR)/SR
        backing = np.repeat([67,70]*4 + [70,67]*4, SR//8)
        outside = np.sin(2*np.pi*hz(backing)*t)
        low, high, fourth = (np.sin(2*np.pi*hz(m)*t) for m in (63,75,87))

        def phrase(rise=.1, hold=True, end=9, mode='playable'):
            blend = np.clip((t-1)/rise+.5,0,1)
            base = low*(1-.5*blend)
            if not hold:
                base[t>=1] = 0
            eb = base + high*(.32+.68*blend) + fourth*(.25+1.35*blend)
            audio = .25*np.where((t>=7/8) & (t<end/8),eb,outside)
            return [(n['t'],pitch(n),n['d']) for n in transcribe(audio,120,mode=mode)
                    if 7<=n['t']<=9]

        self.assertEqual(phrase(),[(7,63,2),(9,67,1)])
        picked = [(7,63,1),(8,75,1),(9,67,1)]
        self.assertEqual(phrase(mode='original'),picked)
        # Keep a fresh attack over a ringing lower string, a jump where
        # that string stops sounding, and a sustained register change.
        self.assertEqual(phrase(rise=.01),picked)
        self.assertEqual(phrase(hold=False),picked)
        self.assertEqual(phrase(end=12),[(7,63,1),(8,75,4)])

    def test_high_bend_requires_a_rise(self):
        t = np.arange(SR)/SR
        high = np.sin(2*np.pi*hz(87)*t)
        self.assertEqual(transcribe(high,120), [])
        self.assertEqual(transcribe(high,120,mode='original')[0]['fx'],'bend')
        # Integrate the frequency to keep the waveform continuous as the
        # pitch crosses the last fret. Playable must still allow this bend.
        midi = np.interp(t,[0,.45,.55,1],[85,85,87,87])
        bent = np.sin(2*np.pi*np.cumsum(hz(midi))/SR)
        n = transcribe(bent,120)[0]
        self.assertEqual((n['s'],n['f'],n['fx'],n['amount']),(0,21,'bend',2))
        self.assertFalse(pitch_ramp(np.array([74.,74.1,74.11,74.14,74.9,75.]),74,75))
        self.assertTrue(pitch_ramp(np.array([75.,74.75,74.5,74.25,74.]),75,74))

    def test_playable_uses_neural_evidence_in_context(self):
        upper = np.full(150,72.)
        upper[65:75] = 84.
        lower = (np.full(150,hz(72)), np.ones(150))
        normal,_ = combine_pitch(upper,lower,52)
        playable,_ = combine_pitch(upper,lower,52,playable=True)
        self.assertEqual(normal[70],84.)
        self.assertEqual(playable[70],72.)
        # A sustained high part should not be lowered just because it is high.
        np.testing.assert_allclose(combine_pitch(upper,None,52,playable=True)[0],upper)

    def test_hybrid_octave_between_different_neighbours(self):
        # The second harmonic dominates long enough to win the centered
        # median. A lower Eb fits between F and G, provided we can hear
        # both its fundamental and its third harmonic under the loud octave.
        t = np.arange(SR)/SR
        def tone(m):
            return np.sin(2*np.pi*hz(m)*t)

        def phrase(base=.18, third=.45, register=0, reliability=.9, mode='playable'):
            left, right = 65+register, 67+register
            eb = base*tone(63) + tone(75) + third*tone(82) + .7*tone(87)
            audio = .25*np.where(t<.4,tone(left),np.where(t<.6,eb,tone(right)))
            neural = hz(np.repeat([left,63,right],[40,20,41])), np.full(101,reliability)
            notes = transcribe(audio,150,neural=neural,mode=mode)
            return [(n['t'],pitch(n),n['d']) for n in notes]

        self.assertEqual(phrase(),[(0,65,4),(4,63,2),(6,67,4)])
        for options in (dict(base=0),dict(third=0),dict(register=12),
                        dict(reliability=.45),dict(mode='original')):
            with self.subTest(**options):
                self.assertEqual(phrase(**options)[1],(4,75,2))

    def test_playable_trill_requires_extra_oscillation(self):
        events = [dict(m=72+2*(t%2),t=t,d=1,fx='pick',amount=2) for t in range(5)]
        slow = np.repeat([72,74,72,74,72],10)
        fast = np.repeat([72,74,72,74,72,74,72],7)
        def phrase(trace):
            return playable_phrase(events,trace,np.zeros(50),np.ones(50),1,.1)
        self.assertEqual(phrase(slow),events)
        self.assertEqual(phrase(fast),[dict(events[0],fx='trill',d=5)])
        # A preferred position at the top of the neck must still leave room.
        n = positions(phrase(fast),home=21,playable=True)[0]
        self.assertEqual((n['fx'],pitch(n)),('trill',72))
        self.assertLessEqual(n['f']+n['amount'],21)

    def test_slide_into_two_octave_disagreement(self):
        # Simulate the two detectors on a short descent. The second
        # note spends most of its cell moving. On the third note CREPE
        # follows the bass while the spectral detector follows an overtone.
        def phrase(low=49, bass=.2, partials=(4,6,8,10), tail=8, quality=.9,
                   octaves=2, mode='playable'):
            t = np.arange(11*SR//10)/SR
            phase = 2*np.pi*hz(low)*t
            audio = bass*np.sin(phase) + sum((1 if h==8 else .45)*np.sin(h*phase)
                                             for h in partials)
            trace = np.repeat([16,0,0,tail],[30,10,40,31]).astype(float)
            trace[30:40] = [16,15.65,15.2,14.9,14.6,14.45,14.2,14,14,14]
            trace += low
            neural = hz(trace),np.full(111,quality)
            trace[40:80] += 12*octaves
            with patch.object(app.engine,'track',return_value=(trace,np.ones(111),np.zeros(111))):
                return transcribe(audio,150,40,neural=neural,mode=mode)

        for low in (49,53):
            notes = phrase(low)
            self.assertEqual([(n['t'],n['d'],pitch(n)-low) for n in notes],
                             [(0,3,16),(3,1,14),(4,4,12),(8,3,8)])
            self.assertEqual(notes[1]['fx'],'slide')
            self.assertEqual(notes[0]['s'],notes[1]['s'])
            self.assertTrue(all(n['confidence']<.65 for n in notes[1:3]))
        # Protect a real low fundamental or odd harmonic, a series with
        # no middle register evidence, and a phrase that stays low.
        for options in (dict(bass=.7),dict(partials=(4,5,6,8,10)),dict(partials=(4,8)),
                        dict(tail=3),dict(quality=.4),dict(octaves=1),dict(mode='original')):
            with self.subTest(**options):
                self.assertEqual(pitch(next(n for n in phrase(**options) if n['t']==4)),49)

    def test_repeated_pick_needs_a_distinct_attack(self):
        # One steady note. Flux stays high for two cells, while the only
        # real re-pick is a softer transient just after a dip in strength.
        curve = np.full(101,69.)
        levels = np.ones_like(curve)
        attacks = np.full_like(curve,.2)
        attacks[24:47] = 1.
        attacks[[30,40]] = 1.1
        levels[70:73] = [.8,.65,.8]
        attacks[74] = .8
        audio = np.zeros(SR)
        def notes(mode='playable'):
            with patch.object(app.engine,'track',return_value=(curve,levels,attacks)):
                return transcribe(audio,150,mode=mode)
        self.assertEqual([n['t'] for n in notes('original')],[0,3,4])
        played = notes()
        self.assertEqual([(n['t'],n['d']) for n in played],[(0,7),(7,3)])
        self.assertLess(played[1]['confidence'],.65)
        # A swell alone should not add a pick. Keep a sharp new attack
        # even if the preceding note hasn't died away.
        attacks[74] = .2
        attacks[40] = 2.
        self.assertEqual([n['t'] for n in notes()],[0,4])

    @staticmethod
    def picked_tone(midi, ticks, *, harmonics=(1,2,3)):
        # Smooth 19 ms dips and recoveries under a sustained tone.
        t = np.arange(SR)/SR
        tone = sum(np.sin(2*np.pi*hz(midi)*t*h) for h in harmonics)/len(harmonics)
        for tick in ticks:
            tone *= 1-.95*np.exp(-((t-tick*.125)/.019)**2)
        return tone

    def test_quiet_repeated_picks_need_a_run_in_both_sources(self):
        # The broadband attack detector sees no peaks. Only the narrow
        # band around the lead and its harmonics pulses on the grid.
        def phrase(audio, mix, mode='playable'):
            track = np.full(101,69.), np.ones(101), np.zeros(101)
            with patch.object(app.engine,'track',return_value=track):
                return transcribe(audio,120,mix=mix,mode=mode)

        audio = self.picked_tone(69,[1,2,3,5])
        notes = phrase(audio,.6*audio)
        self.assertEqual([(n['t'],n['d']) for n in notes],[(0,1),(1,1),(2,1),(3,2),(5,3)])
        self.assertTrue(all(pitch(n)==69 and n['confidence']<.65 for n in notes[1:]))
        # No extra notes for an isolated dip, a single fluctuating
        # harmonic, or pulses introduced by separation alone.
        for other in (self.picked_tone(69,[]), self.picked_tone(69,[2]),
                      self.picked_tone(69,[1,2,3,5],harmonics=(1,))):
            self.assertEqual(len(phrase(audio,other)),1)
        self.assertEqual(len(phrase(audio,None)),1)
        self.assertEqual(len(phrase(audio,audio,'original')),1)

    def test_isolated_pick_needs_stable_pitch_and_a_deep_dip(self):
        audio = self.picked_tone(64,[2])
        held = [dict(t=0,m=64,d=8,fx='pick',amount=2)]
        strength = np.ones(101)
        freq = np.full(101,hz(64))
        def recover(full=audio):
            return app.engine.recover_repeated_picks(
                held,{},audio,full,np.full(101,64.),(freq,np.ones(101)),.125,strength)

        self.assertEqual(recover(),held)
        strength[25] = .35
        result = recover()
        self.assertEqual([(n['t'],n['d']) for n in result],[(0,2),(2,6)])
        self.assertTrue(result[1]['recovered'])
        self.assertEqual(recover(self.picked_tone(64,[])),held)
        freq[21:26] = hz(66)
        self.assertEqual(recover(),held)

    def test_pitch_in_repeated_run_needs_confirmation(self):
        held = dict(t=0,m=72,d=3,fx='pick',amount=2)
        short = dict(held,t=3,m=67,d=1)
        events = [held,dict(held,t=4,d=4)]
        audio = self.picked_tone(72,[1,2])
        audio[3*SR//8:4*SR//8] = self.picked_tone(67,[3])[3*SR//8:4*SR//8]
        spectral = np.full(101,72.)
        spectral[40:46] = 67
        neural = hz(spectral), np.ones(101)
        def recover(frames, candidates):
            return app.engine.recover_repeated_picks(
                events,candidates,audio,audio,spectral,frames,.125,np.ones(101))

        notes = recover(neural,{3:short})
        self.assertEqual(notes[3],dict(short,recovered=True))
        self.assertEqual(notes[-1],events[-1])
        self.assertEqual(events[0]['d'],3)
        for frames,candidates in ((None,{3:short}), (neural,{}),
                                  ((np.full(101,hz(72)),np.ones(101)),{3:short})):
            self.assertNotIn(3,[n['t'] for n in recover(frames,candidates)])

    def test_late_lower_pitch_confirmation(self):
        high = dict(t=0,m=76,d=1,fx='pick',amount=2)
        low = dict(high,t=1,m=64)
        spec = np.full(20,76.)
        freq = np.full(20,hz(64))
        quality = np.repeat([.15,.9],10)
        attacks = np.zeros(20)
        def phrase():
            return resolve_octave_splits([high,low],spec,(freq,quality),attacks,1,.1)
        self.assertEqual(phrase(),[dict(low,t=0,d=2)])
        attacks[10] = 1.5
        self.assertEqual(phrase(),[high,low])
        attacks[10] = 0
        freq[:6] = hz(76)
        quality[:6] = .9
        self.assertEqual(phrase(),[high,low])

    def test_neural_drop_under_continuing_upper_line(self):
        # Both tracks start on the lead, then CREPE follows a lower
        # instrument. A fading fifth overlaps the low third harmonic.
        def phrase(low, *, base=.1, fifth=.05, lead=True, attack=False, tail=4):
            note = dict(t=0,d=2,m=low+19,fx='pick',amount=2)
            events = [note,dict(note,t=3,m=low,d=3),dict(note,t=6,m=low+12+tail)]
            phase = 2*np.pi*hz(low)*np.arange(8*SR//10)/SR
            audio = (base*np.sin(phase) + np.sin(2*phase) + .3*np.sin(3*phase)
                     + .7*np.sin(4*phase) + fifth*np.sin(5*phase) + .4*np.sin(6*phase))
            spectral = np.full(81,low+12.)
            freq = np.full(81,hz(low))
            if lead:
                freq[20:26] = hz(low+12)
            attacks = np.zeros(81)
            if attack:
                attacks[30] = 2
            result = app.engine.resolve_register_dips(
                events,audio,spectral,(freq,np.ones(81)),attacks,1,.1)
            self.assertEqual((result[0],result[2]),(events[0],events[2]))
            return result[1]

        for low in (56,61,65):
            adjusted = phrase(low)
            self.assertEqual((adjusted['m'],adjusted['d']),(low+12,3))
            self.assertTrue(adjusted['recovered'])
        for options in (dict(base=.6),dict(fifth=.45),dict(lead=False),
                        dict(attack=True),dict(tail=-10)):
            with self.subTest(**options):
                self.assertEqual(phrase(61,**options)['m'],61)

    def test_pick_masked_by_lower_octave_before_bend(self):
        # The lead is already ringing while a lower tone fades. The
        # actual second attack is a sixteenth after the octave switch.
        t = np.arange(SR)/SR
        for low in (58,65):
            prior = dict(t=0,d=2,m=low+14,fx='pick',amount=2)
            pick = dict(prior,t=2,d=1,m=low)
            bend = dict(prior,t=3,d=4,m=low+12,fx='bend')
            events = [prior,pick,bend]
            phase = 2*np.pi*hz(low)*t
            fade = .65*np.clip((.4-t)/.2,0,1)*(t>=.2)
            high = self.picked_tone(low+12,[],harmonics=(1,))
            lead = high*(t>=.2)*(1-.96*np.exp(-((t-.4)/.021)**2))
            audio = fade*np.sin(phase)+lead
            spectral = np.full(101,low+12.)
            spectral[20:27] = low
            freq = np.full(101,hz(low+12))
            freq[20:40] = hz(low)
            def resolve(stem=audio, mix=audio):
                return app.engine.resolve_register_dips(
                    events,stem,spectral,(freq,np.ones(101)),np.zeros(101),1,.1,mix=mix)

            self.assertEqual(resolve(),[prior,dict(pick,d=2,m=low+12,recovered=True),
                                        dict(bend,t=4,d=3,recovered=True)])
            # Keep real low picks, sustained odd harmonics and a
            # separate attack at the original bend boundary intact.
            for other in (fade*np.sin(phase)+lead*(t>=.3),
                          audio+.4*np.sin(5*phase),lead+.5*np.sin(phase),
                          audio*(1-.99*np.exp(-((t-.3)/.021)**2)),
                          fade*np.sin(phase)+high*(t>=.2)):
                self.assertEqual(resolve(stem=other),events)
                self.assertEqual(resolve(mix=other),events)
            self.assertEqual(resolve(mix=None),events)
            freq[40:50] = hz(low)
            self.assertEqual(resolve(),events)

    def test_octave_swell_over_a_held_fundamental(self):
        # The spectral peak moves up for 160 ms, longer than the
        # short-overtone check. The lower string continues underneath.
        low = dict(t=0,m=64,d=1,fx='pick',amount=2)
        high = dict(low,t=1,m=76,d=2)
        phase = 2*np.pi*hz(64)*np.arange(3*SR//10)/SR
        def phrase(*, base=.3, attack=False, upper=False, returns=True):
            audio = base*np.sin(phase) + np.sin(2*phase)
            spec = np.full(31,64.)
            spec[10:26 if returns else 31] = 76
            freq = np.full(31,hz(64))
            if upper:
                freq[13:17] = hz(76)
            attacks = np.zeros(31)
            if attack:
                attacks[10] = 2
            return resolve_octave_splits([low,high],spec,(freq,np.ones(31)),attacks,1,.1,
                                         samples=audio)
        self.assertEqual(phrase(),[dict(low,d=3,recovered=True)])
        for options in (dict(base=.02),dict(attack=True),dict(upper=True),dict(returns=False)):
            with self.subTest(**options):
                self.assertEqual(phrase(**options),[low,high])

    def test_continuous_harmonic_over_an_uncertain_cell(self):
        low = dict(t=0,m=60,d=2,fx='pick',amount=2)
        high = dict(low,t=3,m=72)
        spec = np.full(50,72.)
        freq = np.full(50,hz(60))
        freq[30:45] = hz(72)
        attacks = np.zeros(50)
        def phrase(audio=None):
            return resolve_octave_splits([low,high],spec,(freq,np.ones(50)),attacks,1,.1,
                                         samples=audio)
        self.assertEqual(phrase(),[low])
        t = np.arange(SR//2)/SR
        octave = np.sin(2*np.pi*hz(72)*t)
        ringing = octave+.2*np.sin(2*np.pi*hz(60)*3*t)
        self.assertEqual(phrase(octave),[low])
        self.assertEqual(phrase(ringing),[dict(low,d=5,recovered=True)])
        interrupted = ringing.copy()
        interrupted[SR//4:SR//3] = 0
        self.assertEqual(phrase(interrupted),[low])
        attacks[30] = 1.5
        self.assertEqual(phrase(ringing),[low,high])
        attacks[30] = 0
        freq[45:] = hz(72)
        self.assertEqual(phrase(),[low,high])

    def test_lonely_cell_in_unstable_phrase(self):
        event = dict(m=75,t=2,d=1,fx='pick',amount=2)
        attacks = np.zeros(50)
        def phrase(rate):
            return playable_phrase([event],np.full(50,75),np.full(50,rate),attacks,1,.1)
        self.assertEqual(phrase(.2),[])
        self.assertEqual(phrase(0),[event])
        attacks[20] = 2
        self.assertEqual(phrase(.2),[event])

    def test_frets_match_known_fundamentals(self):
        # Use tones absent from the demo so this also tests a new melody.
        t = np.arange(SR//2)/SR
        melody=np.concatenate([np.sin(2*np.pi*f*t) for f in (440,493.88,554.37)])
        notes=transcribe(melody,120,52)
        for tick, expected in ((1,69),(5,71),(9,73)):
            found=next(n for n in notes if n['t']<=tick<n['t']+n['d'])
            self.assertEqual(pitch(found),expected)

    def test_positions_on_21_frets(self):
        events=[dict(m=m,t=m-40,d=1,fx='pick',amount=2) for m in range(40,89)]
        notes=positions(events,home=21)
        self.assertEqual(len(notes),len(events))
        for event,n in zip(events,notes):
            self.assertTrue(0<=n['f']<=21)
            if event['m']>85:
                self.assertEqual((n['s'],n['f'],n['fx']),(0,21,'bend'))
                self.assertEqual(pitch(n)+n['amount'],event['m'])
            else:
                self.assertEqual(pitch(n),event['m'])

    def test_playable_keeps_repeated_pitch_in_pentatonic_position(self):
        # C–F–Eb–C–Eb–F. Each step via high e 8 looks easy on its own,
        # but the run spans five frets. B 13 keeps both Cs under the pinky.
        melody = [72,77,75,72,75,77,75]
        for shift in (-5,0,2):
            events = [dict(t=i,d=1,m=m+shift,fx='pick',amount=2)
                      for i,m in enumerate(melody)]
            notes = positions(events,home=10+shift,playable=True)
            self.assertEqual([(n['s'],n['f']-shift) for n in notes],
                             [(1,13),(0,13),(0,11),(1,13),(0,11),(0,13),(0,11)])
            original = positions(events,home=10+shift)
            self.assertEqual((original[3]['s'],original[3]['f']-shift),(0,8))

    def test_playable_can_use_the_lower_box_and_keep_passing_tones(self):
        # A descending run fits under the hand at fret 8, including the
        # chromatic Db between Eb and C. Here both Cs belong on high e.
        melody = [72,75,73,72,70,67,65,63,60,58,55,53,51,48]
        events = [dict(t=i,d=1,m=m,fx='pick',amount=2) for i,m in enumerate(melody)]
        notes = positions(events,home=8,playable=True)
        self.assertEqual([pitch(n) for n in notes],melody)
        self.assertTrue(all(8<=n['f']<=11 for n in notes))
        self.assertEqual([(n['s'],n['f']) for n in notes if pitch(n)==72],[(0,8),(0,8)])

    def test_picked_triad_after_register_drop(self):
        # The high pickup makes the old path stay up the neck. A mini-barre
        # lets the next four picks ring and leaves the upper neighbour in reach.
        for fret in (4, 9, 13):
            events = [dict(t=5+2*i,d=2,m=base+fret,fx='pick',amount=2)
                      for i,base in enumerate((71,50,55,59,50,57,55))]
            notes = positions(events, home=fret+2, playable=True)
            self.assertEqual([(n['s'],n['f']-fret) for n in notes],
                             [(0,7),(3,0),(2,0),(1,0),(3,0),(2,2),(2,0)])
            self.assertEqual([(n['t'],n['d'],pitch(n)) for n in notes],
                             [(e['t'],e['d'],e['m']) for e in events])
            original = positions(events, home=fret+2)
            self.assertEqual(original[1]['s'],4)
            higher = positions(events, home=fret+6, playable=True)
            self.assertEqual(higher[1]['s'],4)

    def test_minor_barre_and_alternating_thirds(self):
        # Descending minor inversion on the top strings, then a third
        # alternating around a passing tone on the middle strings.
        events = [dict(t=i*2,d=2,m=m,fx='pick',amount=2)
                  for i,m in enumerate((74,69,65,74,61,64,61,62,64,61,64))]
        notes = positions(events, home=12, playable=True)
        self.assertEqual([(n['s'],n['f']) for n in notes],
                         [(0,10),(1,10),(2,10),(0,10),(3,11),(2,9),
                          (3,11),(3,12),(2,9),(3,11),(2,9)])

    def test_rest_allows_shift_to_first_note_of_barre(self):
        events = [dict(t=t,d=d,m=m,fx='pick',amount=2) for t,d,m in
                  [(0,4,78),(5,3,63),(8,2,54),(10,2,59),(12,2,63),(14,2,54)]]
        notes = positions(events,home=6,playable=True)
        self.assertEqual([(n['s'],n['f']) for n in notes[1:]],
                         [(1,4),(3,4),(2,4),(1,4),(3,4)])

    def test_grip_evidence_needs_connected_picks(self):
        events = [dict(t=i*2,d=2,m=m,fx='pick',amount=2)
                  for i,m in enumerate((60,65,69))]
        self.assertTrue(picking_targets(events,12))
        for change in (dict(d=1),dict(fx='trill'),dict(fx='bend'),dict(m=64)):
            altered = [events[0],dict(events[1],**change),events[2]]
            self.assertFalse(picking_targets(altered,12))
        fast = [dict(t=i,d=1,m=m,fx='pick',amount=2) for i,m in enumerate((61,64,61))]
        self.assertFalse(picking_targets(fast,12))

    def test_guide(self):
        demo=json.loads((app.ROOT/'demo/solo.json').read_text())
        with wave.open(io.BytesIO(guide(demo))) as wav:
            self.assertAlmostEqual(wav.getnframes()/wav.getframerate(),demo['end']-demo['start'],4)


class ScaleTests(unittest.TestCase):
    def resolve(self, frames, *, context=(72,74,75,77,79,80,82), midi=76, low=52):
        # With a grid step of 0.11 seconds, each cell has ten inner
        # frames. Keep the input pitches independent of the audio detector.
        events = [dict(t=i,d=1,m=m,fx='pick',amount=2) for i,m in enumerate((*context,midi))]
        support = {i:1. for i in range(len(events))}
        support[len(context)] = .55
        curve = np.repeat([*context,midi],11).astype(float)
        curve[-10:] = frames
        result = resolve_pitches(events,support,curve,np.ones_like(curve),.11,low)
        return [n['m'] for n in result if n['t']==len(context)]

    def test_nearby_scales_agree_on_one_fret_correction(self):
        frames = [75]*3 + [75.85]*7
        # Both C minor and G minor fit these six pitches and agree on Eb.
        self.assertEqual(self.resolve(frames,context=(72,74,75,77,79,82)),[75])
        self.assertEqual(self.resolve(frames,context=(72,74,75)),[])
        self.assertEqual(self.resolve(frames,low=76),[])
        self.assertEqual(self.resolve([76.2]*7+[77]*3),[77])

    def test_keep_chromatic_pitches_and_omit_unresolved_cells(self):
        self.assertEqual(self.resolve([76]*10),[76])
        self.assertEqual(self.resolve([76]*6+[80]*4),[])
        self.assertEqual(self.resolve([75]*4+[76]*2+[77]*4),[])
        self.assertEqual(self.resolve([75]*5+[82]*5,midi=75),[])

    def test_modes_and_timing_with_mixed_pitches(self):
        # The ambiguous cell sits between two clear notes. Removing a note
        # must not move the following attack or extend the preceding one.
        melody = [72,74,75,77,79,80,82,74,76,74,76,77,76,76]
        audio = np.zeros(len(melody)*SR//10)
        curve = np.repeat(melody,10).astype(float)
        curve[81:90] = [75]*3+[75.85]*6
        curve[101:110] = [76]*5+[80]*4
        with patch.object(app.engine,'track',return_value=(curve,np.ones_like(curve),np.zeros_like(curve))):
            played = {n['t']:n for n in transcribe(audio,150)}
            original = {n['t']:n for n in transcribe(audio,150,mode='original')}
        self.assertEqual(pitch(played[8]),75)
        self.assertTrue(played[8]['scale_corrected'])
        self.assertLess(played[8]['confidence'],.65)
        self.assertNotIn(10,played)
        self.assertEqual(played[9]['d'],1)
        self.assertEqual(pitch(played[11]),77)
        self.assertEqual((pitch(played[12]),played[12]['d']),(76,2))
        self.assertEqual([pitch(original[i]) for i in (8,10)],[76,76])


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=tempfile.TemporaryDirectory()
        cls.saved=app.DATA
        app.DATA=Path(cls.folder.name)
        cls.client=TestClient(app.app,base_url='http://127.0.0.1',
                              headers={'X-FretScope':'1'}).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        app.DATA=cls.saved
        cls.folder.cleanup()

    def test_favicon(self):
        self.assertIn('href="/favicon.ico"',self.client.get('/').text)
        icon=self.client.get('/favicon.ico').raise_for_status()
        self.assertTrue(icon.content.startswith(b'\x00\x00\x01\x00'))

    def test_take_list_and_shared_audio_cleanup(self):
        # An import shares the mix with two analyses. The two analyses
        # also share a guitar/backing pair independently of the mix.
        asset,stem='a'*32,'b'*32
        mix=app.DATA/(asset+'.wav')
        stems=[app.DATA/(stem+suffix) for suffix in ['-backing.wav','-guitar.wav']]
        for path in [mix,*stems]:
            path.write_bytes(b'audio')
        info=dict(name='Test',asset=asset,stem=None,source='mix',notes=[],start=0,end=4)
        original=app.save_new(info)
        guitar=dict(info,stem=stem,source='guitar',detector='hybrid')
        first=app.save_new(guitar,parent=original['id'])
        second=app.save_new(dict(guitar,mode='playable'),parent=first['id'])
        items=self.client.get('/api/takes').json()['items']
        self.assertEqual([item['id'] for item in items[:3]],[second['id'],first['id'],original['id']])
        self.assertEqual([item['mode'] for item in items[:3]],['playable','original',None])
        self.assertEqual(items[0]['asset'],asset)
        self.assertEqual(items[0]['notes'],0)
        self.assertNotIn('peaks',items[0])
        def delete(item):
            return self.client.delete('/api/takes/'+item['id']+'?version=0')
        self.assertEqual(delete(first).raise_for_status().json()['cleanup_failed'],0)
        self.assertTrue(all(path.exists() for path in [mix,*stems]))
        self.assertEqual(delete(first).status_code,404)
        self.assertEqual(app.fetch(second['id']),second)
        delete(second).raise_for_status()
        self.assertTrue(mix.exists())
        self.assertFalse(any(path.exists() for path in stems))
        delete(original).raise_for_status()
        self.assertFalse(mix.exists())
        # A late analysis cannot reinsert a reference to deleted audio.
        with self.assertRaises(app.HTTPException) as error:
            app.save_new(info,parent=original['id'])
        self.assertEqual(error.exception.status_code,409)

    def test_bulk_delete_is_atomic_and_preserves_shared_audio(self):
        asset,stem='d'*32,'e'*32
        mix=app.DATA/(asset+'.wav')
        stems=[app.DATA/(stem+suffix) for suffix in ['-backing.wav','-guitar.wav']]
        for path in [mix,*stems]:
            path.write_bytes(b'audio')
        info=dict(name='Solo',asset=asset,source='mix',notes=[],start=0,end=4)
        keeper=app.save_new(info)
        first,second=[app.save_new(dict(info,stem=stem))['id'] for _ in range(2)]
        def delete(versions):
            return self.client.post('/api/takes/delete',json=versions)
        self.assertEqual(delete({}).status_code,422)
        for key,version,status in [('demo',0,409),('missing',0,404),(second,1,409)]:
            self.assertEqual(delete({first:0,key:version}).status_code,status)
            self.assertEqual(app.fetch(first)['version'],0)
            self.assertEqual(app.fetch(second)['version'],0)
            self.assertTrue(all(path.exists() for path in [mix,*stems]))
        result=delete({first:0,second:0}).raise_for_status().json()
        self.assertEqual(result,dict(deleted=[first,second],cleanup_failed=0))
        for key in [first,second]:
            self.assertEqual(self.client.get('/api/takes/'+key).status_code,404)
        self.assertEqual(app.fetch(keeper['id']),keeper)
        self.assertTrue(mix.exists())
        self.assertFalse(any(path.exists() for path in stems))

    def test_delete_protection_and_numbering(self):
        c=self.client
        self.assertEqual(c.delete('/api/takes/demo?version=0').status_code,409)
        info=dict(name='Etude',asset='c'*32,stem=None,source='mix',notes=[],start=0,end=4,bpm=120)
        root=app.save_new(info)
        middle=app.save_new(dict(info,name='Etude · Take 2'))
        app.save_new(dict(info,name='Etude · Take 3'))
        path='/api/takes/'+middle['id']
        c.put(path,json=dict(name='New name',version=0,notes=[])).raise_for_status()
        self.assertEqual(c.delete(path).status_code,422)
        self.assertEqual(c.delete(path+'?version=0').status_code,409)
        self.assertEqual(c.get(path).json()['name'],'New name')
        c.delete(path+'?version=1').raise_for_status()
        next_take=app.save_new(info,parent=root['id'])
        self.assertEqual(next_take['name'],'Etude · Take 4')

    def test_take_lifecycle(self):
        c=self.client
        self.assertEqual(c.get('/').status_code,200)
        origin=c.get('/api/takes/demo').json()
        self.assertEqual(c.get('/api/takes/demo/audio/mix',headers={'Range':'bytes=50-149'}).status_code,206)
        url='/api/takes/demo/analyze'
        data=dict(start=0,end=16,low=52,bpm=0,home=10,source='mix')
        new=c.post(url,json=data).raise_for_status().json()
        self.assertAlmostEqual(new['bpm'],120,delta=1)
        self.assertEqual([pitch(n) for n in new['notes'][:8]],[72,74,75,77,79,77,75,74])
        self.assertTrue(any(n['fx']=='bend' or n['fx']=='release' for n in new['notes']))
        self.assertNotEqual(new['id'],'demo')
        path='/api/takes/'+new['id']
        change=dict(name='Edited',notes=new['notes'],version=0)
        change['notes'][0]['f']=7
        change['notes'][1].update(confidence=.58,scale_corrected=True)
        r=c.put(path,json=change).raise_for_status()
        self.assertEqual(c.get(path).json()['notes'][0]['f'],7)
        self.assertEqual(c.put(path,json=change).status_code,409)
        change['version']=r.json()['version']
        for fmt,head in [('pdf',b'%PDF'),('mid',b'MThd'),('wav',b'RIFF'),('musicxml',b'<?xml'),('json',b'{'),('html',b'<!doctype html>')]:
            raw=c.post(path+'/render/'+fmt,json=change).raise_for_status().content
            self.assertTrue(raw.startswith(head))
            if fmt=='json':
                self.assertEqual(json.loads(raw)['mode'],'playable')
                self.assertTrue(json.loads(raw)['notes'][1]['scale_corrected'])
            if fmt=='html':
                self.assertIn(b'"scale_corrected":true',raw)
                self.assertNotIn(b'id="manager"',raw)
                self.assertNotIn(b'id="manage"',raw)
                self.assertNotIn(b'function deleteTake',raw)
                self.assertIn(b'href="data:image/x-icon;base64,',raw)
                self.assertNotIn(b'href="/favicon.ico"',raw)
            if fmt=='mid':
                self.assertEqual(struct.unpack('>I',raw[18:22])[0],len(raw)-22)
            if fmt=='musicxml':
                score=ET.fromstring(raw)
                self.assertEqual(score.findtext('.//fret'),'7')
                for bar in score.findall('.//measure'):
                    self.assertEqual(sum(int(el.text) for el in bar.findall('note/duration')),16)
        bad=dict(change,notes=[change['notes'][0]]*2)
        self.assertEqual(c.put(path,json=bad).status_code,422)
        self.assertEqual(origin,c.get('/api/takes/demo').json())
        self.assertEqual(c.post(url,json=dict(data,end=.1)).status_code,422)

    def test_legacy_frets_and_bend_targets(self):
        info=app.fetch('demo')
        del info['id'],info['version']
        info['notes']=[dict(t=t,d=1,s=s,f=f,fx=fx,amount=2) for t,(s,f,fx) in
                       enumerate([(1,23,'pick'),(0,23,'pick'),(1,20,'trill')])]
        key=app.save_new(info)['id']
        path='/api/takes/'+key
        take=self.client.get(path).raise_for_status().json()
        self.assertTrue(take['refingered'])
        notes=take['notes']
        self.assertEqual([(n['s'],n['f'],n['fx']) for n in notes],
                         [(0,18,'pick'),(0,21,'bend'),(0,15,'trill')])
        self.assertEqual(notes[1]['amount'],2)
        self.assertEqual(app.fetch(key)['notes'],info['notes'])
        data=dict(name='Short neck',notes=notes,version=0)
        for invalid in (dict(notes[1],f=22),dict(notes[1],fx='trill')):
            self.assertEqual(self.client.put(path,json=dict(data,notes=[invalid])).status_code,422)
        self.client.put(path,json=data).raise_for_status()
        self.assertEqual(app.fetch(key)['notes'],notes)

    def test_guitar_gaps_and_manual_chords(self):
        url='/api/takes/demo/analyze'
        data=dict(start=1,end=3,bpm=120,low=40,home=8,align=False,part='double')
        with patch.object(app,'GUITAR_PYTHON',None):
            self.assertEqual(self.client.post(url,json=data).status_code,422)
            manual=self.client.post(url,json=dict(data,source='blank',part='chords')).raise_for_status().json()
        events=np.array([[0,.5,67,.85],[.002,.25,63,.8],[.01,.25,58,.9]])
        with patch.object(app,'GUITAR_PYTHON','worker'), patch.object(app,'GUITAR_MODEL',Path(__file__)), \
             patch.object(app,'predictions',return_value=dict(events=events,device='cpu')) as worker:
            result=self.client.post(url,json=data).raise_for_status().json()
            self.assertEqual(worker.call_args.args[:2],('worker','neural_guitar.py'))
            self.assertEqual((result['part'],result['detector'],result['device']),('double','gaps','cpu'))
            self.assertEqual(len(result['notes']),2)
            worker.return_value=dict(events=np.array([[0,.5,65,np.nan]]),device='cuda')
            self.assertEqual(self.client.post(url,json=data).status_code,422)
        body=dict(name='Two strings',version=0,notes=result['notes'])
        path='/api/takes/'+result['id']
        self.client.put(path,json=body).raise_for_status()
        extra=dict(t=1,d=1,s=0,f=5,fx='pick',amount=2)
        body['notes'].append(extra)
        self.assertEqual(self.client.put(path,json=dict(body,version=1)).status_code,422)
        path='/api/takes/'+manual['id']
        self.client.put(path,json=body).raise_for_status()
        body['version']=1
        self.assertEqual(self.client.post(path+'/render/json',json=body).json()['part'],'chords')
        extra['s']=body['notes'][0]['s']
        self.assertEqual(self.client.put(path,json=body).status_code,422)
        self.assertEqual(self.client.get(path).json()['notes'][-1]['s'],0)

    def test_minimum_passage(self):
        # Subtracting these two floats gives slightly less than 0.25.
        data=dict(start=.032,end=.282,low=52,bpm=120,home=10,source='blank')
        url='/api/takes/demo/analyze'
        self.client.post(url,json=data).raise_for_status()
        self.assertEqual(self.client.post(url,json=dict(data,end=.281)).status_code,422)

    def test_alignment_and_detector_controls(self):
        url='/api/takes/demo/analyze'
        data=dict(start=0,end=5,bpm=120,low=52,home=10,source='mix')
        with patch.object(app.engine,'grid_delay',return_value=.049):
            new=self.client.post(url,json=data).raise_for_status().json()
            exact=self.client.post(url,json=dict(data,align=False)).raise_for_status().json()
        self.assertEqual((new['start'],new['end'],new['alignment_ms']),(.049,5,49))
        self.assertEqual(exact['start'],0)
        self.assertEqual(new['detector'],'spectral')
        self.assertEqual(new['mode'],'playable')
        original=self.client.post(url,json=dict(data,mode='original')).raise_for_status().json()
        self.assertEqual(original['mode'],'original')
        self.assertEqual(self.client.get('/api/takes/'+new['id']).json()['mode'],'playable')
        self.assertEqual(self.client.post(url,json=dict(data,mode='invalid')).status_code,422)
        blank=self.client.post(url,json=dict(data,source='blank')).raise_for_status().json()
        self.assertIsNone(blank['mode'])
        self.assertEqual(blank['notes'],[])
        self.assertTrue(all(0<=n['confidence']<=1 for n in new['notes']))
        with patch.object(app,'PITCH_PYTHON',None):
            response=self.client.post(url,json=dict(data,detector='hybrid'))
        self.assertEqual(response.status_code,422)
        self.assertIn('setup-stems',response.text)

    def test_import_formats(self):
        original=app.DATA/(self.client.get('/api/takes/demo').json()['asset']+'.wav')
        for fmt in ('mp3','wav','flac'):
            dst=app.DATA/('new.'+fmt)
            subprocess.run(['ffmpeg','-v','error','-i',str(original),'-t','2',str(dst)],check=True)
            result=self.client.post('/api/upload',files={'file':(dst.name,dst.read_bytes())})
            data=result.raise_for_status().json()
            self.assertAlmostEqual(data['duration'],2,delta=.05)
            self.assertTrue(max(data['peaks'])>0)
        self.assertEqual(self.client.post('/api/upload',files={'file':('test.txt',b'bad')}).status_code,422)

    def test_stem_routing_with_mock_separator(self):
        # This verifies stem file naming and API routing without buying a GPU
        # or downloading any weights. It is not an inference quality test.
        fake=app.DATA/'mock-demucs'
        fake.write_text("""#!/usr/bin/env python3
import sys,shutil,pathlib
out=pathlib.Path(sys.argv[sys.argv.index('-o')+1])/'htdemucs_6s'/'region'
out.mkdir(parents=True)
for stem in ('guitar','no_guitar'):
    shutil.copyfile(sys.argv[-1],out/(stem+'.wav'))
""")
        fake.chmod(0o755)
        data=dict(start=.226,end=5,low=52,bpm=132,home=10,source='guitar')
        with patch.object(app,'DEMUCS',str(fake)),patch.object(app,'PITCH_PYTHON',None):
            p=self.client.post('/api/takes/demo/analyze',json=data).raise_for_status().json()
        url='/api/takes/'+p['id']
        data.update(start=p['start'],align=False)
        with patch.object(app,'PITCH_PYTHON','worker'),patch.object(app,'neural_frames') as worker:
            worker.side_effect=app.HTTPException(422,'Simulated model failure')
            fallback=self.client.post(url+'/analyze',json=data).raise_for_status().json()
            self.assertTrue(fallback['fallback'])
            self.assertEqual(fallback['detector'],'spectral')
            self.assertEqual(self.client.post(url+'/analyze',json=dict(data,detector='hybrid')).status_code,422)
            worker.side_effect=lambda x,low: ((np.full(len(x)//160+1,440.),np.zeros(len(x)//160+1)),'cpu')
            new=self.client.post(url+'/analyze',json=data).raise_for_status().json()
            self.assertEqual((new['detector'],new['device']),('hybrid','cpu'))
            self.assertEqual(new['stem'],p['stem'])
        body=dict(name='Guitar',version=0,notes=p['notes'])
        html=self.client.post(url+'/render/html',json=body).raise_for_status().content
        self.assertIn(b'id="guitarFile"',html)
        self.assertIn(b'"mode":"playable"',html)
        self.assertNotIn(p['stem'].encode(),html)
        for track in ('guitar','backing'):
            r=self.client.get('/api/takes/'+p['id']+'/audio/'+track)
            self.assertTrue(r.content.startswith(b'RIFF'))
