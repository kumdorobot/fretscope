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
from engine import SR, combine_pitch, grid_delay, guide, hz, pitch, positions, transcribe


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

    def test_guide(self):
        demo=json.loads((app.ROOT/'demo/solo.json').read_text())
        with wave.open(io.BytesIO(guide(demo))) as wav:
            self.assertAlmostEqual(wav.getnframes()/wav.getframerate(),demo['end']-demo['start'],4)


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
        r=c.put(path,json=change).raise_for_status()
        self.assertEqual(c.get(path).json()['notes'][0]['f'],7)
        self.assertEqual(c.put(path,json=change).status_code,409)
        change['version']=r.json()['version']
        for fmt,head in [('pdf',b'%PDF'),('mid',b'MThd'),('wav',b'RIFF'),('musicxml',b'<?xml'),('json',b'{'),('html',b'<!doctype html>')]:
            raw=c.post(path+'/render/'+fmt,json=change).raise_for_status().content
            self.assertTrue(raw.startswith(head))
            if fmt=='html':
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
        self.assertNotIn(p['stem'].encode(),html)
        for track in ('guitar','backing'):
            r=self.client.get('/api/takes/'+p['id']+'/audio/'+track)
            self.assertTrue(r.content.startswith(b'RIFF'))
