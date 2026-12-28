"""Build a self-contained, read-only practice page using the same UI and clock."""
import base64
import json
import re
from pathlib import Path
from scipy.io import wavfile
import io
from engine import guide

STATIC = Path(__file__).parent/'static'


def uri(wav):
    return 'data:audio/wav;base64,'+base64.b64encode(wav).decode('ascii')


def player(info, source, guitar=None):
    # Trim the source before embedding. The rest of the song never goes into
    # an exported file, even if the selected solo is in the middle of it.
    rate, raw=wavfile.read(source, mmap=True)
    clip=raw[round(info['start']*rate):round(info['end']*rate)]
    buffer=io.BytesIO()
    wavfile.write(buffer,rate,clip)
    data={k:info[k] for k in ('name','notes','bpm','peaks','duration','start','end')}
    # The isolated WAV already starts at the passage. Never include local
    # paths, asset IDs, or the rest of the recording in an offline export.
    data.update({k:info.get(k) for k in ('source','part','detector','mode','device','alignment_ms','fallback')})
    data.update(id='portable',version=0,stem=None)
    stem_audio=''
    if guitar is not None:
        stem_audio=f'<audio id="guitarFile" preload="metadata" src="{uri(guitar.read_bytes())}"></audio>'
    # Escape '<' so a title containing HTML can never end the data script.
    payload=json.dumps(data,separators=(',',':')).replace('<',r'\u003c')
    html=(STATIC/'index.html').read_text()
    css=(STATIC/'style.css').read_text()
    js=(STATIC/'app.js').read_text()
    # Keep the tab icon available when the practice page is opened offline.
    icon=base64.b64encode((STATIC/'favicon.ico').read_bytes()).decode('ascii')
    html=html.replace('href="/favicon.ico"',f'href="data:image/x-icon;base64,{icon}"')
    html=html.replace('<link rel="stylesheet" href="/style.css">','<style>'+css+'</style>')
    html=html.replace('<script defer src="/app.js"></script>','')
    html=html.replace('<script defer src="/neck.js"></script>','')
    neck=(STATIC/'neck.js').read_text()
    html=html.replace('<head>','''<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src data: blob:">''')
    html=re.sub(r'<div class="brand">.*?</header>', '<div class="brand">FretScope</div><span>Guitar practice</span></div></header>',html,flags=re.S)
    html=html.replace('id="title"','id="title" readonly')
    html=html.replace('Click to seek · Drop MP3, WAV or FLAC to import','Click to seek')
    html=html.replace('id="saved"','id="saved" hidden')
    html=re.sub(r'<div class="line tools">.*?</form>', '<div style="height:4px"></div>',html,flags=re.S)
    html=re.sub(r'<dialog .*?</dialog>','',html,flags=re.S)
    html=html.replace('</body>',f'''<script id="takeData" type="application/json">{payload}</script>
<audio id="mixFile" preload="auto" src="{uri(buffer.getvalue())}"></audio>
{stem_audio}
<audio id="guideFile" preload="auto" src="{uri(guide(info))}"></audio>
<script>{neck}
{runtime(js)}</script></body>''')
    return html.encode('utf-8')


def runtime(js):
    """Reuse the score and playback functions. Exclude all server requests."""
    def part(begin,end):
        return js[js.index(begin):js.index(end,js.index(begin)+len(begin))]
    # Keep these boundary comments in app.js when refactoring the UI.
    return (part('const $ =','const mix =') + """
const mix=$('mixFile'),guideFile=$('guideFile');
const take=JSON.parse($('takeData').textContent);
let player=mix,cursorTime=0,previousBar=-1,lastHit=-1;
let editing=false, looping=false;
""" + part('const seconds =','const offset =') + """
const offset=()=>0;
""" + part('const clamp =','const changed =') + """
const task=async(label,fn)=>{try{await fn()}catch(e){$('notice').textContent=e.message}};
""" + part('let cache=','function upload(') + part('const X=','// Edits operate') +
        part('function bounds()','async function prepare()') + """
async function prepare(){
  player={mix,guide:guideFile,guitar:$('guitarFile')}[$('audio').value];
  await ready(player);speed(+$('rate').value);
  player.currentTime=cursorTime;
  player.onended=()=>{
    if(looping){seek(bounds()[0]);play();}
    else {cursorTime=seconds();stop();paint();}
  };
}
""" + part('async function play()', "  if($('selection').open&&!preview.paused)").replace("!$('selection').open&&","") + """
  requestAnimationFrame(frame);
}
$('audio').options.length=$('guitarFile')?3:2;
document.title=take.name+' • FretScope';
$('title').value=take.name;
$('meta').textContent='4/4 · '+bars()+' bars · '+take.bpm.toFixed(1)+' BPM · Standard tuning'+analysisLabel();
for(const id of ['lo','hi']){
  $(id).replaceChildren(...Array.from({length:bars()},(_,i)=>new Option(i+1,i+1)));
}
$('hi').value=String(Math.min(2,bars()));
$('from').textContent=stamp(take.start);$('to').textContent=stamp(take.end);
window.onresize=paint;
drawScore();speed(100);frame();
""")
