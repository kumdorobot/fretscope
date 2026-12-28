"""The regular test suite needs no optional models or GPU."""
import io
import unittest
from xml.etree import ElementTree as ET

import numpy as np
from scipy.io import wavfile

import engine
import polyphony
import scores


def tab(events, part='chords', mode='playable'):
    return polyphony.transcribe(events, 120, 40, 8, 32, part, mode)


class PolyphonyTests(unittest.TestCase):
    def test_rounded_chord_with_independent_durations(self):
        notes = tab([(.004,.25,67,.88),(-.001,.375,63,.93),(.018,.5,58,.91)])
        self.assertEqual([(n['s'],n['f'],n['t'],n['d']) for n in notes],
                         [(1,8,0,2),(2,8,0,3),(3,8,0,4)])
        self.assertTrue(polyphony.reachable({0:1,1:1,2:2,3:3,4:3,5:1}))
        self.assertFalse(polyphony.reachable({0:1,1:7}))
        self.assertFalse(polyphony.reachable({0:1,1:2,2:3,3:4,4:5}))
        full = tab([(0,.5,m,.9) for m in (40,47,52,56,59,64)])
        self.assertEqual([n['s'] for n in full], list(range(6)))

    def test_double_stops_repeated_picks_and_crowded_attacks(self):
        events = [(0,1,67,.9),(0,.5,63,.85),(.25,.5,67,.9),
                  (.5,.75,60,.8),(.5,.75,64,.94),(.5,.75,55,.7)]
        notes = tab(events,'double')
        self.assertEqual([(n['t'],engine.pitch(n),n['d']) for n in notes],
                         [(0,67,2),(0,63,4),(2,67,2),(4,64,2),(4,60,2)])
        self.assertTrue(all(n['confidence']<.65 for n in notes[-2:]))
        self.assertEqual(tab([]), [])

    def test_playability_and_boundaries(self):
        # Both high pitches need the same string, so only the stronger fits.
        events = [(0,.2,85,.92),(0,.3,84,.8),(0,.1,90,.9),(.25,.4,39,.99),
                  (.5,.8,58,.38),(3.88,5,72,.72),(4,5,60,.8)]
        notes = tab(events)
        self.assertEqual([(n['t'],engine.pitch(n),n['d']) for n in notes],
                         [(0,85,2),(31,72,1)])
        self.assertEqual(notes[0]['fx'],'pick')
        self.assertEqual(engine.pitch(tab(events,mode='original')[1]),58)
        self.assertEqual(polyphony.transcribe(events,120,76,8,32,'double','original'),notes[:1])

    def test_polyphonic_exports(self):
        notes = tab([(1.75,2.5,67,.9),(1.75,2,63,.8),(2,2.375,65,.7)])
        notes[0]['fx']='bend'
        project = dict(name='Probe',part='chords',start=0,end=4,bpm=120,notes=notes)
        xml = ET.fromstring(scores.musicxml(project))
        for bar in xml.findall('.//measure'):
            rows=bar.findall('note')
            self.assertEqual(sum(int(n.findtext('duration')) for n in rows if n.find('chord') is None),16)
            self.assertIsNotNone(bar.find('note/chord'))
        self.assertIsNotNone(xml.find('.//tie[@type="stop"]'))
        self.assertEqual(len(xml.findall('.//bend')),1)
        midi = scores.midi(project)
        for n in notes:
            self.assertIn(bytes([144+n['s'],engine.pitch(n),102]),midi)
        self.assertIn(bytes([224+notes[0]['s'],0,64]),midi)
        # Six simultaneous notes add constructively early in the attack.
        project['notes']=tab([(0,.5,m,.9) for m in (40,47,52,56,59,64)])
        rate, guide=wavfile.read(io.BytesIO(engine.guide(project)))
        self.assertEqual(len(guide),4*rate)
        self.assertTrue(31000 < np.abs(guide.astype(float)).max() <= 32001)
        self.assertFalse(guide[rate:].any())
