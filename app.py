"""Local API. Run with ./start.sh from WSL, then open localhost:8765."""
import io
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import Body, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from scipy.io import wavfile
from scipy.signal import resample_poly
from starlette.middleware.trustedhost import TrustedHostMiddleware

import engine
import scores
import portable
import polyphony
from neural_guitar import MODEL as GUITAR_MODEL

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('FRETSCOPE_DATA', ROOT/'data')).expanduser().resolve()
DEMUCS = os.environ.get('FRETSCOPE_DEMUCS') or shutil.which('demucs')
PITCH_PYTHON = os.environ.get('FRETSCOPE_PITCH_PYTHON')
GUITAR_PYTHON = os.environ.get('FRETSCOPE_GUITAR_PYTHON')
RATE = 44100
LIMIT = 900  # maximum song length in seconds


class Note(BaseModel):
    # String 0 = high e. Tick 0 = start of the selected passage.
    t: int = Field(ge=0)
    d: int = Field(ge=1, le=64)
    s: int = Field(ge=0, le=5)
    f: int = Field(ge=0, le=engine.MAX_FRET)
    fx: Literal['pick','hammer','pull','slide','bend','release','vibrato','trill']
    amount: int = Field(ge=1, le=5, default=2)
    confidence: float | None = Field(default=None, ge=0, le=1)
    scale_corrected: bool | None = None


class Changes(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: list[Note] = Field(max_length=6*180*16)  # six strings at 240 BPM for three minutes
    version: int = Field(ge=0)


class Analysis(BaseModel):
    start: float = Field(ge=0, le=LIMIT)
    end: float = Field(gt=0, le=LIMIT)
    bpm: float = Field(ge=0, le=240)
    low: int = Field(ge=40, le=76)
    home: int = Field(ge=0, le=engine.MAX_FRET)
    source: Literal['mix','guitar','blank'] = 'mix'
    part: Literal['lead','double','chords'] = 'lead'
    detector: Literal['auto','spectral','hybrid'] = 'auto'
    mode: Literal['playable','original'] = 'playable'
    align: bool = True


@contextmanager
def db():
    # Each worker gets a short-lived connection. Never hold a write lock
    # while FFmpeg, inference, or a model download is running.
    conn=sqlite3.connect(DATA/'projects.sqlite', timeout=15)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def fetch(key):
    with db() as conn:
        row = conn.execute('SELECT body,version FROM tabs WHERE id=?',(key,)).fetchone()
    if not row:
        raise HTTPException(404,'Take not found')
    return dict(json.loads(row[0]), id=key, version=row[1])


def save_new(info, key=None, *, parent=None):
    key=key or uuid.uuid4().hex
    with db() as conn:
        if parent is not None:
            # Serialize only the final insert with deletion. A long analysis
            # can finish after another browser tab removed its source take.
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM tabs WHERE id=?',(parent,)).fetchone():
                raise HTTPException(409,'The source take was deleted during analysis.')
            # Counting rows alone would produce a second Take 4 after
            # deleting Take 2. Include older takes with only a name suffix.
            rows=conn.execute("""SELECT json_extract(body,'$.name'),json_extract(body,'$.number')
                                 FROM tabs WHERE json_extract(body,'$.asset')=?""",
                              (info['asset'],)).fetchall()
            last=len(rows)
            for name,number in rows:
                match=re.search(r' · Take ([0-9]+)$',name)
                last=max(last,number or 0,int(match[1]) if match else 0)
            info['number']=last+1
            info['name']=info['name'].split(' · Take ')[0][:105]+f' · Take {last+1}'
        conn.execute('INSERT OR IGNORE INTO tabs VALUES (?,?,0)',(key,json.dumps(info)))
    return fetch(key)


def run(cmd, timeout=180):
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HTTPException(422, 'Processing timed out. Try a shorter selection.')
    except (OSError, subprocess.CalledProcessError) as exc:
        msg=(getattr(exc,'stderr',None) or str(exc).encode()).decode(errors='replace')
        raise HTTPException(422, msg.strip()[-500:] or 'Audio processing failed.')


def decode(src, dst, fmt):
    # Explicit demuxer and protocol keep user uploads local. Decode once so
    # seeking, analysis and playback use the exact same sample positions.
    run(['ffmpeg','-nostdin','-v','error','-y','-protocol_whitelist','file',
         '-f',fmt,'-i',str(src),'-t',str(LIMIT+1),'-vn','-map_metadata','-1',
         '-ar',str(RATE),'-ac','2','-c:a','pcm_s16le',str(dst)])


def import_song(src, name, fmt, demo=None):
    asset=uuid.uuid4().hex
    audio=DATA/(asset+'.wav')
    try:
        decode(src,audio,fmt)
        _, samples=wavfile.read(audio,mmap=True)
        duration=len(samples)/RATE
        if not .25 <= duration <= LIMIT:
            raise HTTPException(422, 'Choose a song between 0.25 seconds and 15 minutes.')
        # A small peak envelope is enough to draw a whole song in the browser.
        stride=math.ceil(len(samples)/6000)
        # Slice before converting sample type to keep long recordings cheap.
        peaks=np.array([int(np.max(np.abs(samples[j:j+stride].astype('i4'))))
                        for j in range(0,len(samples),stride)])
        info=dict(asset=asset,duration=duration,peaks=peaks.tolist(),name=name[:120],
                  notes=[],start=0,end=min(60,duration),bpm=120,stem=None,source='mix')
        if demo:
            info.update(demo)
        return save_new(info,'demo' if demo else None)
    except Exception:
        audio.unlink(missing_ok=True)
        raise


def seed_demo():
    """Build a practice mix from the tab so a clone needs no recorded audio."""
    demo = json.loads((ROOT / 'demo/solo.json').read_text())
    rate, lead = wavfile.read(io.BytesIO(engine.guide(demo)))
    # Mix in a short click on each quarter note. Switching to Tab guide
    # removes the click, which makes the two playback modes easy to compare.
    mix = lead.astype('float32')
    beat = 60 / demo['bpm']
    t = np.arange(round(rate * .055)) / rate
    for i, sec in enumerate(np.arange(0, demo['end'], beat)):
        start = round(sec * rate)
        tone = 1250 if i % 4 == 0 else 900
        click = 6900 * np.sin(2 * np.pi * tone * t) * np.exp(-85 * t)
        mix[start:start + len(click)] += click[:len(mix) - start]
    with tempfile.TemporaryDirectory(dir=DATA) as folder:
        path = Path(folder) / 'study.wav'
        wavfile.write(path, rate, mix.clip(-32768, 32767).astype('int16'))
        import_song(path, demo['name'], 'wav', demo)


@asynccontextmanager
async def lifespan(_):
    DATA.mkdir(exist_ok=True,parents=True)
    with db() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS tabs(id TEXT PRIMARY KEY,body TEXT,version INTEGER)')
        first=not conn.execute("SELECT 1 FROM tabs WHERE id='demo'").fetchone()
    if first:
        seed_demo()
    yield


app=FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1'])


@app.middleware('http')
async def local_only(request: Request, call_next):
    # External web pages can't send this custom header without a CORS preflight.
    if request.method not in ('GET','HEAD') and request.headers.get('X-FretScope')!='1':
        return Response('Use the local FretScope page.',403)
    response=await call_next(request)
    response.headers['X-Frame-Options']='DENY'
    response.headers['Cache-Control']='no-store'
    return response


@app.get('/api/takes')
def takes():
    with db() as conn:
        # rowid gives old and new projects a consistent creation order.
        # Leave the much larger waveforms and note arrays on the server.
        conn.row_factory=sqlite3.Row
        rows=conn.execute("""SELECT id,version,json_extract(body,'$.name') AS name,
                             json_extract(body,'$.source') AS source, json_extract(body,'$.part') AS part,
                             COALESCE(json_extract(body,'$.mode'),
                               CASE WHEN json_extract(body,'$.detector') IS NOT NULL AND
                                 json_extract(body,'$.source')!='blank' THEN 'original' END) AS mode,
                             json_extract(body,'$.asset') AS asset,json_extract(body,'$.start') AS start,
                             json_extract(body,'$.end') AS end,json_array_length(body,'$.notes') AS notes
                             FROM tabs ORDER BY rowid DESC""")
        return dict(items=[dict(row) for row in rows],demucs=bool(DEMUCS),neural=bool(PITCH_PYTHON),
                    gaps=bool(GUITAR_PYTHON and GUITAR_MODEL.is_file()))


@app.delete('/api/takes/{key}')
def delete_take(key: str, version: int):
    return {'deleted':key,'cleanup_failed':remove_takes({key:version})}


@app.post('/api/takes/delete')
def delete_takes(versions: dict[str,int] = Body(min_length=1)):
    return {'deleted':list(versions),'cleanup_failed':remove_takes(versions)}


def remove_takes(versions):
    if 'demo' in versions:
        raise HTTPException(409,'The built-in study stays available for practice.')
    candidates=set()
    unused=[]
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        for key,version in versions.items():
            row=conn.execute("""SELECT version,json_extract(body,'$.asset'),json_extract(body,'$.stem')
                                FROM tabs WHERE id=?""",(key,)).fetchone()
            if not row:
                raise HTTPException(404,'Take not found')
            if row[0]!=version:
                raise HTTPException(409,'A take changed in another tab. Reload before deleting.')
            candidates.add(('asset',row[1]))
            candidates.add(('stem',row[2]))
        conn.executemany('DELETE FROM tabs WHERE id=?',((key,) for key in versions))
        # Mixes and stem pairs can have different sets of owners. Only
        # remove files created by FretScope, never a user-supplied path.
        for field,token in candidates:
            if not token or not re.fullmatch('[0-9a-f]{32}',token):
                continue
            shared=conn.execute('SELECT 1 FROM tabs WHERE json_extract(body,?)=? LIMIT 1',
                                ('$.'+field,token)).fetchone()
            if not shared:
                suffixes=['.wav'] if field=='asset' else ['-guitar.wav','-backing.wav']
                unused.extend(DATA/(token+suffix) for suffix in suffixes)
    # Commit the database change before touching files. An interrupted
    # cleanup can leave an unused WAV, but cannot break a surviving take.
    pending=0
    for path in unused:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pending+=1
    return pending


@app.post('/api/upload')
def upload(file: UploadFile):
    fmt=Path(file.filename or '').suffix.lower().lstrip('.')
    if fmt not in ('mp3','wav','flac'):
        raise HTTPException(422,'Use MP3, WAV or FLAC.')
    if file.size and file.size>350*1024**2:
        raise HTTPException(413,'Maximum file size is 350 MiB.')
    with tempfile.NamedTemporaryFile(suffix='.'+fmt) as tmp:
        shutil.copyfileobj(file.file,tmp)
        tmp.flush()
        return import_song(tmp.name,Path(file.filename).stem or 'New recording',fmt)


@app.get('/api/takes/{key}')
def read_take(key: str):
    info=fetch(key)
    # Adapt old tabs in memory. Only an explicit Save can change the database.
    fitted=[engine.fit_neck(n) for n in info['notes']]
    if fitted!=info['notes']:
        info.update(notes=fitted,refingered=True)
    return info


@app.get('/api/takes/{key}/audio/{track}')
def audio(key: str, track: Literal['mix','guitar','backing']):
    info=fetch(key)
    if track=='mix':
        path=DATA/(info['asset']+'.wav')
    else:
        if not info['stem']:
            raise HTTPException(404,'Separate this selection first.')
        path=DATA/(info['stem']+'-'+track+'.wav')
    return FileResponse(path, media_type='audio/wav')


def separate(audio, start, end):
    """Use a separate Demucs environment so PyTorch can be upgraded independently."""
    if not DEMUCS:
        raise HTTPException(422,'Set up Demucs with ./setup-stems.sh first.')
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        clip=Path(tmp)/'region.wav'
        run(['ffmpeg','-v','error','-ss',str(start),'-i',str(audio),'-t',str(end-start),str(clip)])
        cmd=[DEMUCS,'-n','htdemucs_6s','--two-stems','guitar','--segment','6',
             '-o',tmp]
        if os.environ.get('FRETSCOPE_DEVICE'):
            cmd.extend(['-d',os.environ['FRETSCOPE_DEVICE']])
        run([*cmd,str(clip)],timeout=3600)
        folder=Path(tmp)/'htdemucs_6s'/'region'
        token=uuid.uuid4().hex
        for src, dst in [('guitar','guitar'),('no_guitar','backing')]:
            shutil.copyfile(folder/(src+'.wav'), DATA/(token+'-'+dst+'.wav'))
    return token


def predictions(python, script, samples, *args):
    # Each detector owns its CUDA context only until the subprocess exits.
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        src, dest = Path(tmp)/'clip.npy', Path(tmp)/'predictions.npz'
        np.save(src, samples, allow_pickle=False)
        run([python, str(ROOT/script), str(src), str(dest), *args], timeout=1800)
        try:
            with np.load(dest, allow_pickle=False) as result:
                return dict(result)
        except (ValueError, OSError, EOFError) as exc:
            raise HTTPException(422, 'Failed to read pitch predictions.') from exc


def neural_frames(samples, low):
    if not PITCH_PYTHON:
        raise HTTPException(422, 'Run bash setup-stems.sh and restart to use CREPE.')
    result = predictions(PITCH_PYTHON, 'neural_pitch.py', samples, str(low))
    frames = result['frequency'], result['strength']
    expected = len(samples)//160 + 1
    if any(v.shape != (expected,) or not np.isfinite(v).all() for v in frames):
        raise HTTPException(422, 'CREPE returned invalid pitch frames.')
    return frames, str(result['device'])


def detect(body, x, mix, bpm, cells):
    if body.source == 'blank':
        return [], None, None, False
    if body.part != 'lead':
        result = predictions(GUITAR_PYTHON, 'neural_guitar.py', x)
        events = result.get('events')
        if (events is None or events.ndim != 2 or events.shape[1] != 4
                or not np.isfinite(events).all() or 'device' not in result
                or (events[:, 2] % 1 != 0).any()
                or (events[:, 3] < 0).any() or (events[:, 3] > 1).any()):
            raise HTTPException(422, 'Guitar-GAPS returned invalid notes.')
        notes = polyphony.transcribe(events, bpm, body.low, body.home, cells, body.part, body.mode)
        return notes, 'gaps', str(result['device']), False

    # Only automatic lead detection may fall back to Spectral. A failed
    # polyphonic request must never silently become a single-note take.
    neural, device, fallback = None, None, False
    auto = body.detector=='auto' and body.source=='guitar' and PITCH_PYTHON
    if auto or body.detector=='hybrid':
        try:
            neural, device = neural_frames(x,body.low)
        except (HTTPException, ValueError, OSError) as exc:
            if not auto:
                if isinstance(exc,HTTPException):
                    raise
                raise HTTPException(422,'Failed to read CREPE results.') from exc
            fallback=True
    notes = engine.transcribe(x,bpm,body.low,body.home,neural,mode=body.mode,mix=mix)
    return notes, 'hybrid' if neural else 'spectral', device, fallback


@app.post('/api/takes/{key}/analyze')
def analyze(key: str, body: Analysis):
    info=fetch(key)
    start,end=body.start,min(info['duration'],body.end)
    # Decimal times such as 0.032 to 0.282 can lose precision in subtraction.
    if not .25-1e-9<=end-start<=180.0001 or 0<body.bpm<40:
        raise HTTPException(422,'Select 0.25–180 seconds. Set 40–240 BPM or use Auto.')
    if body.part != 'lead' and body.source != 'blank':
        if body.detector != 'auto':
            raise HTTPException(422, 'Choose Auto pitch for Guitar-GAPS.')
        if not GUITAR_PYTHON or not GUITAR_MODEL.is_file():
            raise HTTPException(422, 'Run bash setup-guitar.sh and restart to enable Guitar-GAPS.')
    path=DATA/(info['asset']+'.wav')
    # Detect the tempo from the mix: isolated guitar may have no drums.
    _,raw=wavfile.read(path,mmap=True)
    mono=raw[round(start*RATE):round(end*RATE)].mean(axis=1,dtype='f')/32768
    x=resample_poly(mono,160,441)
    bpm=body.bpm or engine.guess_bpm(x)
    # Align before separation. This keeps the WAVs, guide, tab and all exports
    # on one clock and never adds audio outside the chosen range.
    delay = engine.grid_delay(x,bpm) if body.align and body.source!='blank' else 0.
    if delay:
        start=round(start+delay, 9)
        mono=raw[round(start*RATE):round(end*RATE)].mean(axis=1,dtype='f')/32768
        x=resample_poly(mono,160,441)
    stem=None
    # Keep the aligned mix on the stem's clock. Separation can attenuate
    # the odd harmonics that distinguish a note from its octave.
    mix = x if body.source=='guitar' and body.mode=='playable' and body.part=='lead' else None
    if body.source=='guitar':
        if info['stem'] and abs(info['start']-start)<.0001 and abs(info['end']-end)<.0001:
            stem=info['stem']
        else:
            stem=separate(path,start,end)
    new_stem=stem and stem!=info['stem']
    try:
        if stem:
            rate,guitar=wavfile.read(DATA/(stem+'-guitar.wav'))
            x=resample_poly(guitar.mean(axis=1,dtype='f')/32768,engine.SR,rate)
        cells=math.ceil((end-start)*bpm/15-1e-6)
        notes, detector, device, fallback = detect(body, x, mix, bpm, cells)
        notes=[n for n in notes if n['t']<cells]
        for n in notes:
            n['d']=min(n['d'],cells-n['t'],64)
        # An analysis always creates a sibling take. All takes share one source WAV.
        del info['id'], info['version']
        info.update(bpm=bpm,notes=notes,start=start,end=end,stem=stem,source=body.source,
                    part=body.part,mode=None if body.source=='blank' else body.mode,
                    alignment_ms=round(delay*1000),device=device,fallback=fallback,
                    detector=detector,low=body.low,home=body.home)
        return save_new(info,parent=key)
    except Exception:
        if new_stem:
            for part in ('guitar','backing'):
                (DATA/(stem+'-'+part+'.wav')).unlink(missing_ok=True)
        raise


def edited(key, body):
    info=fetch(key)
    if body.version!=info['version']:
        raise HTTPException(409,'Another tab saved changes. Reload before editing.')
    voices = polyphony.VOICES[info.get('part','lead')]
    ends = [0]*6
    previous = 0
    limit=math.ceil((info['end']-info['start'])*info['bpm']/15-1e-6)
    for n in body.notes:
        if n.fx=='trill' and n.f+n.amount>engine.MAX_FRET:
            raise HTTPException(422,'Both trill frets must be on the neck. Try a bend instead.')
        if n.t<previous or n.t+n.d>limit:
            raise HTTPException(422,'Notes must be ordered and fit inside this take.')
        if ends[n.s]>n.t or sum(end>n.t for end in ends)>=voices:
            raise HTTPException(422,'Notes overlap on one string or exceed the selected part.')
        ends[n.s]=n.t+n.d
        previous=n.t
    info.update(notes=[n.model_dump(exclude_none=True) for n in body.notes],name=body.name)
    return info


@app.put('/api/takes/{key}')
def update(key: str,body: Changes):
    info=edited(key,body)
    del info['id'],info['version']
    with db() as conn:
        result=conn.execute('UPDATE tabs SET body=?,version=version+1 WHERE id=? AND version=?',
                            (json.dumps(info),key,body.version))
        if not result.rowcount:
            raise HTTPException(409,'Another tab saved changes. Reload first.')
    return {'version':body.version+1}


@app.post('/api/takes/{key}/render/{fmt}')
def render(key: str, fmt: Literal['wav','pdf','mid','musicxml','json','html'], body: Changes):
    # Export the open editor, including unsaved changes.
    info=edited(key,body)
    if fmt=='html':
        guitar=DATA/(info['stem']+'-guitar.wav') if info.get('stem') else None
        return Response(portable.player(info,DATA/(info['asset']+'.wav'),guitar),media_type='text/html')
    if fmt=='wav':
        return Response(engine.guide(info),media_type='audio/wav')
    if fmt=='json':
        return {k:info[k] for k in ('name','start','end','bpm','notes','mode','part') if k in info}
    writer,mime=scores.FORMATS[fmt]
    return Response(writer(info),media_type=mime)


# Static files come last, so they cannot shadow the API routes.
app.mount('/',StaticFiles(directory=ROOT/'static',html=True))
