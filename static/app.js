'use strict';
// TIME MODEL: UI time is relative to the selected passage. The full mix has
// an offset into the song. The guide and Demucs files already start at zero.
const $ = id => document.getElementById(id);
const strings = ['e','B','G','D','A','E'], tuning = [64,59,55,50,45,40];
const mix = new Audio(), preview = new Audio();
let take, player=mix, guideURL, hasDemucs=false, hasNeural=false, hasGaps=false, editing=false, selection=-1, selectedNote=null;
let dirty=false, looping=false, guideDirty=true;
let past=[], future=[], previousBar=-1, lastHit=-1, cursorTime=0;
const seconds = () => take.end-take.start;
const step = () => 15/take.bpm;
const cells = () => Math.ceil(seconds()/step()-1e-6);
const bars = () => Math.ceil(cells()/16);
const offset = () => player===mix ? take.start : 0;
const base = () => '/api/takes/'+take.id;
const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
const stamp = t => Math.floor((t+.005)/60)+':'+((Math.round(t*100)%6000)/100).toFixed(2).padStart(5,'0');
const changed = () => ({name:$('title').value.trim()||'Untitled',notes:take.notes,version:take.version});
const body = data => ({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
const warn = text => $('notice').textContent=text;
const askLeave = () => !dirty || confirm('Discard unsaved edits to this take?');
async function api(path,options={},binary=false){
  const response=await fetch(path,{...options,headers:{'X-FretScope':'1',...options.headers}});
  if(!response.ok){
    let msg=await response.text();
    try {const detail=JSON.parse(msg).detail;msg=typeof detail==='string'?detail:detail[0].msg;} catch {}
    throw Error(msg||'Request failed');
  }
  return binary ? response.blob() : response.json();
}
async function task(text,fn){
  warn('');$('busy').hidden=false;$('busy').textContent=text;
  try {await fn();} catch(e){warn(e.message);$('notice').scrollIntoView({block:'center'});}
  finally {$('busy').hidden=true;}
}
function mark(d){
  dirty=d;$('saved').textContent=d?'Unsaved changes':'Saved locally';
  $('save').disabled=!d;
  $('undo').disabled=!past.length;$('redo').disabled=!future.length;
}
// Keep the server's creation order intact. Searching only narrows the
// manager, so the open take is always reachable in the header.
let savedTakes=[];
const selectedTakes=new Set();
function sortedTakes(){
  const items=savedTakes.slice(), order=$('takeSort').value;
  if(order==='old')return items.reverse();
  if(order==='az'||order==='za'){
    const names=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
    items.sort((a,b)=>names.compare(a.name,b.name)*(order==='az'?1:-1));
  }
  if(order==='short'||order==='long')
    items.sort((a,b)=>((a.end-a.start)-(b.end-b.start))*(order==='short'?1:-1));
  return items;
}
function fillSelector(){
  $('takes').replaceChildren(...sortedTakes().map(item=>new Option(item.name,item.id)));
  if(take)$('takes').value=take.id;
}
async function list(){
  const data=await api('/api/takes');
  savedTakes=data.items;
  hasDemucs=data.demucs;hasNeural=data.neural;hasGaps=data.gaps;
  fillSelector();
}
function matchingTakes(){
  const query=$('takeSearch').value.trim().toLowerCase(), filter=$('takeFilter').value;
  return sortedTakes().filter(item=>item.name.toLowerCase().includes(query)&&
    (filter==='all'||filter===item.source||filter===item.mode||filter===(item.part||'lead')||
      (filter==='song'&&item.asset===take.asset)));
}
function showTakes(){
  const items=matchingTakes(), rows=$('takeRows');
  const all=$('selectTakes'), removeSelected=$('deleteSelected'), boxes=[];
  function updateSelection(){
    // Only visible rows can be deleted, even after narrowing a search.
    selectedTakes.clear();
    for(const box of boxes)if(box.checked)selectedTakes.add(box.value);
    const count=selectedTakes.size;
    all.disabled=!boxes.length;
    all.checked=count>0&&count===boxes.length;
    all.indeterminate=count>0&&!all.checked;
    removeSelected.disabled=!count;
    removeSelected.textContent='Delete selected'+(count?' ('+count+')':'');
  }
  all.onchange=()=>{
    for(const box of boxes)box.checked=all.checked;
    updateSelection();
  };
  removeSelected.onclick=()=>deleteTakes(items.filter(item=>selectedTakes.has(item.id)));
  $('matchCount').textContent=items.length+' of '+savedTakes.length+(savedTakes.length===1?' take':' takes');
  rows.replaceChildren();
  if(!items.length)rows.textContent='No matches. Try another name or clear the filters.';
  for(const item of items){
    const current=take.id===item.id;
    const row=document.createElement('div'), details=document.createElement('span');
    row.className=current?'takeRow current':'takeRow';row.setAttribute('role','listitem');
    // Names are editable and may come straight from a filename.
    const name=document.createElement('strong'), meta=document.createElement('small');
    name.textContent=item.name;
    const source={mix:'Original mix',guitar:'Demucs guitar',blank:'Manual tab'}[item.source];
    const mode={playable:'Playable',original:'Original'}[item.mode];
    meta.textContent=[item.id==='demo'?'Built-in study':source,partLabel(item),mode,
      stamp(item.start)+' – '+stamp(item.end),item.notes+(item.notes===1?' note':' notes')].filter(Boolean).join(' · ');
    details.append(name,meta);
    if(item.id==='demo')row.append(details);
    else{
      const label=document.createElement('label'), box=document.createElement('input');
      box.type='checkbox';box.value=item.id;box.checked=selectedTakes.has(item.id);
      box.onchange=updateSelection;
      boxes.push(box);label.append(box,details);row.append(label);
    }
    const open=document.createElement('button');
    open.textContent=current?'Current':'Open';open.disabled=current;
    open.setAttribute('aria-label',(current?'Current take ':'Open ')+item.name);
    open.onclick=()=>{
      if(!askLeave())return;
      $('manager').close();
      task('Opening take…',async()=>openTake(await api('/api/takes/'+item.id)));
    };
    row.append(open);
    if(item.id!=='demo'){
      const remove=document.createElement('button');
      remove.className='deleteTake';remove.textContent='Delete';
      remove.setAttribute('aria-label','Delete '+item.name);
      remove.onclick=()=>deleteTakes([item]);row.append(remove);
    }
    rows.append(row);
  }
  updateSelection();
}
$('manage').onclick=()=>task('Loading takes…',async()=>{
  stop();await list();$('takeStatus').textContent='';
  selectedTakes.clear();
  showTakes();$('manager').showModal();
});
$('doneTakes').onclick=()=>$('manager').close();
$('takeSearch').oninput=$('takeFilter').onchange=showTakes;
$('takeSort').onchange=()=>{fillSelector();showTakes();};
$('clearTakes').onclick=()=>{
  $('takeSearch').value='';$('takeFilter').value='all';showTakes();$('takeSearch').focus();
};
async function deleteTakes(items){
  if(!items.length)return;
  const current=items.find(item=>item.id===take.id), single=items.length===1;
  const describe=item=>'“'+item.name+'” ('+stamp(item.start)+' – '+stamp(item.end)+')';
  let message='Delete '+(single?describe(items[0]):items.length+' selected takes')+' permanently?';
  if(current&&dirty)message+=' Unsaved edits to the current take will also be lost.';
  if(!single){
    message+='\n\n'+items.slice(0,6).map(describe).join('\n');
    if(items.length>6)message+='\n… and '+(items.length-6)+' more';
  }
  message+='\n\nUnused local audio copies will be removed. Your original files stay untouched.';
  if(!confirm(message))return;
  const dialog=$('manager'), status=$('takeStatus');
  dialog.oncancel=e=>e.preventDefault();
  dialog.inert=true;
  status.textContent='Deleting…';
  try{
    const versions=Object.fromEntries(items.map(item=>[item.id,item===current?take.version:item.version]));
    const result=single?
      await api('/api/takes/'+items[0].id+'?version='+versions[items[0].id],{method:'DELETE'}):
      await api('/api/takes/delete',body(versions));
    await list();
    if(current){
      // Prefer another take of the same recording, then the newest entry.
      const next=savedTakes.find(p=>p.asset===current.asset)||savedTakes[0];
      await openTake(await api('/api/takes/'+next.id));
    }
    showTakes();
    status.textContent='Deleted '+(single?'“'+items[0].name+'”':items.length+' takes')+'.'+
      (result.cleanup_failed?' Some unused audio files could not be removed.':'');
  }catch(e){status.textContent=e.message;}
  finally{
    dialog.oncancel=null;dialog.inert=false;
  }
}
async function openTake(p){
  stop();take=p;past=[];future=[];editing=false;selection=-1;looping=false;
  $('audio').value='mix';player=mix;mix.src=base()+'/audio/mix';mix.preload='auto';
  if(guideURL)URL.revokeObjectURL(guideURL);
  guideURL=null;guideDirty=true;
  for(const item of $('audio').options)
    item.disabled=['guitar','backing'].includes(item.value)&&!take.stem;
  $('title').value=take.name;$('meta').textContent='4/4   ·   '+bars()+' bars   ·   '+(+take.bpm.toFixed(2))+' BPM   ·   E A D G B e';
  if(take.id!=='demo'&&take.notes.length&&take.source==='mix')$('meta').textContent+='   ·   Analyzed original mix';
  if(take.stem)$('meta').textContent+='   ·   Analyzed Demucs guitar';
  $('meta').textContent+=analysisLabel();
  $('loop').textContent='Off';$('loop').setAttribute('aria-pressed','false');
  for(const id of ['lo','hi']){
    $(id).replaceChildren(...Array.from({length:bars()},(_,i)=>new Option(i+1,i+1)));
  }
  $('hi').value=String(Math.min(2,bars()));
  $('from').textContent=stamp(p.start);$('to').textContent=stamp(p.end);
  $('takes').value=p.id;
  mark(false);toggleEdit(false);drawScore();speed(+$('rate').value);seek(0);warn('');
  if(take.fallback)warn('CREPE failed. Spectral detection was used instead. Select Hybrid to see the error.');
  if(take.refingered)warn('This older take has been adapted for 21 frets. Check high bends before saving. The saved take is unchanged.');
  if(!take.notes.length&&take.detector==='gaps')warn(take.stem?
    'No notes detected. Listen to Guitar stem. If the guitar is missing, try Original mix or adjust Lowest pitch.':
    'No notes detected. Try E2 for the full neck, check the passage or enter notes by hand.');
  else if(!take.notes.length)warn(take.mode==='playable'?
    'No clear notes found. Try Original mode, adjust the lowest pitch or add notes in Edit mode.':
    'No notes yet. Select a region to analyze, or add notes in Edit mode.');
  window.scrollTo(0,0);
}
$('takes').onchange=()=>{
  const key=$('takes').value;
  if(!askLeave()){$('takes').value=take.id;return;}
  task('Opening take…',async()=>openTake(await api('/api/takes/'+key)));
};
$('title').oninput=()=>mark(true);
$('save').onclick=()=>task('Saving…',async()=>{
  const changes=changed();
  const data=await api(base(),{...body(changes),method:'PUT'});
  take.version=data.version;take.name=changes.name;$('title').value=take.name;
  mark(false);await list();
});
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue='';}};
$('export').onchange=()=>{
  const fmt=$('export').value;$('export').value='';
  if(!fmt)return;
  task('Preparing download…',async()=>{
    const file=await api(base()+'/render/'+fmt,body(changed()),true);
    const link=document.createElement('a');
    link.href=URL.createObjectURL(file);
    link.download=changed().name.replace(/[^a-z0-9_-]+/gi,'-')+'.'+fmt;
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  });
};

// Waveform rendering uses the peak envelope, never a full song in JavaScript.
// Cache one peak per screen column. Only recalculate on resize or take change.
let cache=new Map();
function waveform(id,start,end,pos){
  const c=$(id), w=c.clientWidth, h=c.clientHeight;
  if(!w||!h)return;
  const ratio=window.devicePixelRatio||1;
  if(c.width!==Math.round(w*ratio)||c.height!==Math.round(h*ratio)){
    c.width=Math.round(w*ratio);c.height=Math.round(h*ratio);
  }
  const ctx=c.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);
  ctx.clearRect(0,0,w,h);
  const whole=id==='overview', left=whole?0:take.start, total=whole?take.duration:seconds();
  const x=t=>w*(t-left)/total;
  const key=take.id+'-'+w+'-'+id;
  let amps=cache.get(key);
  if(!amps){
    const src=take.peaks, max=Math.max(1,...src);
    amps=Array.from({length:w},(_,j)=>{
      const a=Math.floor((left+j*total/w)*src.length/take.duration);
      const b=Math.ceil((left+(j+1)*total/w)*src.length/take.duration);
      return Math.max(0,...src.slice(a,b))/max;
    });
    if(cache.size>10)cache.clear();
    cache.set(key,amps);
  }
  if(whole){
    ctx.fillStyle='#1d4b55';ctx.fillRect(x(start),0,x(end)-x(start),h);
  }
  for(let j=0;j<w;j++){
    const height=Math.max(1,amps[j]*h*.92);
    ctx.fillStyle=whole&&(j<x(start)||j>x(end))?'#517180':j<x(pos)?'#87f2cc':'#51a9b1';
    ctx.fillRect(j,(h-height)/2,1,height);
  }
  if(whole){
    ctx.fillStyle='#94ffe0';
    for(const t of [start,end])ctx.fillRect(x(t)-1,0,2,h);
  }
  ctx.fillStyle='#ff684c';ctx.fillRect(clamp(x(pos),1,w-1)-1,0,2,h);
}
function fraction(e){
  const r=e.currentTarget.getBoundingClientRect();
  return clamp((e.clientX-r.left)/r.width,0,1);
}
$('wave').onclick=e=>seek(fraction(e)*seconds());
function upload(file){
  if(!file||!askLeave())return;
  stop();
  task('Decoding your recording…',async()=>{
    const data=new FormData();data.append('file',file);
    const p=await api('/api/upload',{method:'POST',body:data});
    await list();await openTake(p);chooseRegion();
  });
}
$('upload').onclick=()=>$('file').click();
$('file').onchange=e=>{upload(e.target.files[0]);e.target.value='';};
window.ondragover=e=>{e.preventDefault();if(!$('selection').open&&!$('manager').open)$('drop').hidden=false;};
window.ondragleave=e=>{if(!e.relatedTarget)$('drop').hidden=true;};
window.ondrop=e=>{
  e.preventDefault();$('drop').hidden=true;
  if(!$('selection').open&&!$('manager').open&&$('busy').hidden)upload(e.dataTransfer.files[0]);
};
// Keep the last valid selection on the waveform while a time is half typed.
// All times in this dialog are absolute positions in the original recording.
let passage, drag=null, defaultEnd=false;
function parseTime(value){
  const text=value.trim().replace(',','.');
  if(/^(?:\d+\.?\d*|\.\d+)$/.test(text))return Number(text);
  const clock=/^(?:0+:)?(\d+):([0-5]?\d(?:\.\d+)?)$/.exec(text);
  return clock ? Number(clock[1])*60+Number(clock[2]) : NaN;
}
function clockTime(t){
  // Round before splitting so 59.9999 becomes 1:00.000.
  const ms=Math.round(t*1000);
  return Math.floor(ms/60000)+':'+((ms%60000)/1000).toFixed(3).padStart(6,'0');
}
function limits(edge){
  return edge==='start' ? [Math.max(0,passage.end-180),passage.end-.25]
                        : [passage.start+.25,Math.min(take.duration,passage.start+180)];
}
function showRegion(){
  const {start,end}=passage;
  waveform('overview',start,end,preview.paused?start:preview.currentTime);
  for(const edge of ['start','end']){
    const handle=$(edge+'Handle'),[min,max]=limits(edge);
    handle.style.left=100*passage[edge]/take.duration+'%';
    handle.setAttribute('aria-valuemin',min);
    handle.setAttribute('aria-valuemax',max);
    handle.setAttribute('aria-valuenow',passage[edge]);
    handle.setAttribute('aria-valuetext',clockTime(passage[edge]));
  }
  $('regionTime').textContent=(end-start).toFixed(2)+' s selected';
}
function setRegion(start,end,updateFields=true){
  endPreview();
  $('error').textContent='';
  let error='';
  if(!Number.isFinite(start)||!Number.isFinite(end))error='Enter each time as 2:01.5 or 121.5 seconds.';
  else if(end>take.duration||start>take.duration)error='Times must be within the song ('+clockTime(take.duration)+').';
  else if(end<=start)error='End must be later than Start.';
  else if(end-start<.25-1e-9||end-start>180+1e-9)error='Select between 0.25 and 180 seconds.';
  // Avoid announcing a false error between keystrokes (e.g. "2:" or
  // the first digit of End). Invalid times still block both actions.
  const typing=document.activeElement===$('start')||document.activeElement===$('end');
  $('regionHint').textContent=typing?'':error;
  $('previewEnd').disabled=$('preview').disabled=$('run').disabled=Boolean(error);
  $('regionTime').hidden=Boolean(error);
  if(!error){
    passage={start,end};
    if(updateFields){
      $('start').value=clockTime(start);
      $('end').value=clockTime(end);
    }
  }
  showRegion();
}
let previewTail=false;
function endPreview(){
  preview.pause();
  $('preview').textContent='▶ Preview';
  $('previewEnd').textContent='▶ Last 3 s';
}
function chooseRegion(){
  stop();endPreview();preview.src=base()+'/audio/mix';preview.preload='metadata';
  $('songLength').textContent=clockTime(take.duration);
  $('bpm').value=take.notes.length?+take.bpm.toFixed(4):'';
  $('source').value=take.stem?'guitar':'mix';
  $('align').checked=!take.alignment_ms;
  $('part').value=take.part||'lead';
  $('detector').value='auto';
  $('mode').value='playable';
  $('detector').options[2].disabled=!hasNeural;
  if(take.low!=null)$('low').value=String(take.low);
  if(take.home!=null)$('home').value=take.home;
  $('source').options[1].disabled=!hasDemucs&&!take.stem;
  // Only the untouched one-minute suggestion can move automatically.
  defaultEnd=take.start===0&&take.end===60&&!take.notes.length&&take.duration>60&&take.source!=='blank';
  $('source').onchange();
  $('selection').showModal();setRegion(take.start,take.end);
}
function detectorHint(){
  const mode=$('source').value, detector=$('detector').value;
  const poly=$('part').value!=='lead';
  $('mode').disabled=$('align').disabled=mode==='blank';
  $('leadPitch').hidden=poly;
  $('detector').disabled=poly||mode==='blank';
  if(poly){
    $('modeInfo').textContent=mode==='blank'?'':$('mode').value==='playable'?
      'Playable skips weak attacks. Review amber notes by ear and add bends manually.':
      'Original includes weaker attacks. Check for extra notes from the backing.';
    $('pitchInfo').textContent=mode==='blank'?'Enter simultaneous notes on separate strings.':
      hasGaps?'Guitar-GAPS · Local AI · '+($('part').value==='double'?'Two':'Six')+' strings at once. Choose E2 to include low strings.':
      'Run bash setup-guitar.sh and restart for Guitar-GAPS, or select Empty tab to enter notes by hand.';
    return;
  }
  $('modeInfo').textContent=mode==='blank'?'':$('mode').value==='playable'?
    'Playable filters overtones, checks bends and uses nearby scales to resolve close pitches. Unclear notes leave gaps.':
    'Original keeps more pitch changes and suggests bends for notes above fret 21.';
  const hybrid=detector==='hybrid'||(detector==='auto'&&hasNeural&&mode==='guitar');
  $('pitchInfo').textContent=mode==='blank'?'':hybrid?
    'Hybrid combines local CREPE and harmonic tracking. CUDA is used when available.':
    hasNeural?'Spectral tracking on CPU. Auto uses CREPE for Demucs guitar.':
    'Spectral tracking on CPU. To add CREPE, run bash setup-stems.sh once and restart.';
}
$('part').onchange=detectorHint;
$('detector').onchange=detectorHint;
$('mode').onchange=detectorHint;
$('source').onchange=()=>{
  detectorHint();
  const mode=$('source').value;
  $('stemInfo').textContent=mode==='blank'?'Start with an empty tab for manual entry.':
    mode==='guitar'?'Demucs isolates guitar locally before detecting notes. The first run downloads the model. Preview plays the original mix.':
    hasDemucs||take.stem?'The original mix includes vocals and other instruments. Choose Demucs guitar to isolate guitar before transcription.':
    'The original mix includes vocals and other instruments. Run bash setup-stems.sh in WSL and restart to enable Demucs guitar.';
};
$('region').onclick=chooseRegion;
$('close').onclick=()=>$('selection').close();
$('selection').onclose=()=>{drag=null;endPreview();};
function readTimes(){
  const start=parseTime($('start').value);
  let end=parseTime($('end').value);
  // On a fresh import a solo may begin well after the initial 0:00–1:00
  // window. Let the user type Start first, without overwriting a chosen End.
  if(defaultEnd){
    end=start>59.75&&start<=take.duration-.25 ? Math.min(take.duration,start+60) : 60;
    $('end').value=clockTime(end);
  }
  // The actual last sample may lie between two displayed milliseconds.
  const atEnd=Math.abs(end-Math.round(take.duration*1000)/1000)<1e-9;
  setRegion(start,atEnd?take.duration:end,false);
}
$('start').oninput=readTimes;
$('end').oninput=()=>{defaultEnd=false;readTimes();};
for(const field of [$('start'),$('end')]){
  field.onfocus=()=>field.select();
  field.onblur=()=>{if($('run').disabled&&!$('close').disabled)readTimes();};
}
function moveEdge(edge,time){
  defaultEnd=false;
  const [min,max]=limits(edge);
  const t=time<=min?min:time>=max?max:clamp(Math.round(time*1000)/1000,min,max);
  if(edge==='start')setRegion(t,passage.end);
  else setRegion(passage.start,t);
}
function bindRegionDrag(el,edge){
  el.onpointerdown=e=>{
    if(drag||e.button!==0||$('close').disabled)return;
    endPreview();
    el.setPointerCapture(e.pointerId);
    const {left,width}=$('overview').getBoundingClientRect();
    const scale=take.duration/width;
    // Use the distance dragged so grabbing the side of a handle won't jump.
    drag={id:e.pointerId,x:e.clientX,scale,anchor:edge?passage[edge]:(e.clientX-left)*scale};
  };
  el.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const {x,scale,anchor}=drag;
    const t=anchor+(e.clientX-x)*scale;
    if(edge)return moveEdge(edge,t);
    defaultEnd=false;
    // Drawing a new range works in either direction, anywhere in the song.
    const first=clamp(Math.round(anchor*1000)/1000,0,take.duration);
    const last=clamp(Math.round(t*1000)/1000,first-180,first+180);
    const start=clamp(Math.min(first,last),0,take.duration-.25);
    setRegion(start,clamp(Math.max(first,last),start+.25,take.duration));
  };
  el.onpointerup=el.onpointercancel=el.onlostpointercapture=e=>{
    if(drag?.id===e.pointerId)drag=null;
  };
  if(!edge)return;
  el.onkeydown=e=>{
    if($('close').disabled)return;
    const delta={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1}[e.key];
    const [min,max]=limits(edge);
    if(!delta&&e.key!=='Home'&&e.key!=='End')return;
    e.preventDefault();
    moveEdge(edge,e.key==='Home'?min:e.key==='End'?max:passage[edge]+delta*(e.shiftKey?1:.1));
  };
}
bindRegionDrag($('overview'));
bindRegionDrag($('startHandle'),'start');
bindRegionDrag($('endHandle'),'end');
preview.onended=()=>{endPreview();showRegion();};
$('preview').onclick=()=>previewRegion(false);
$('previewEnd').onclick=()=>previewRegion(true);
async function previewRegion(tail){
  if(!preview.paused){
    endPreview();
    if(previewTail===tail)return;
  }
  $('error').textContent='';
  try{
    previewTail=tail;
    preview.currentTime=tail?Math.max(passage.start,passage.end-3):passage.start;
    await preview.play();
    if(!preview.paused)$(tail?'previewEnd':'preview').textContent='Ⅱ Pause';
  }catch(e){
    if(e.name!=='AbortError')$('error').textContent=e.message;
  }
}
$('analysis').onsubmit=async e=>{
  e.preventDefault();endPreview();
  if($('run').disabled||!askLeave())return;
  drag=null;
  const data={...passage};
  for(const id of ['bpm','low','home'])data[id]=+$(id).value;
  data.source=$('source').value;
  data.align=$('align').checked;
  data.part=$('part').value;
  data.detector=data.part==='lead'?$('detector').value:'auto';
  data.mode=$('mode').value;
  const controls=['start','end','previewEnd','preview','run','close','source','bpm','low','home','part','mode','detector','align'];
  for(const id of controls)$(id).disabled=true;
  $('selection').oncancel=e=>e.preventDefault();
  $('error').textContent=data.source==='guitar'?'Separating guitar and analyzing…':'Building your take…';
  try{
    const p=await api(base()+'/analyze',body(data));
    await list();$('selection').close();await openTake(p);
    if(data.source==='blank')toggleEdit(true);
  }catch(e){$('error').textContent=e.message;}
  finally{
    for(const id of controls)$(id).disabled=false;
    $('selection').oncancel=null;detectorHint();
  }
};

// Each SVG bar is 16 equal columns. Use the same coordinates for drawing,
// click-to-seek, note entry and the moving line to avoid drift at any zoom.
const X=31, W=29, H=17, Y=58, width=504;
const text=(x,y,v,size=12,color='#456272',weight=600,anchor='middle')=>
  '<text x="'+x+'" y="'+y+'" text-anchor="'+anchor+'" fill="'+color+'" font-size="'+size+'" font-weight="'+weight+'">'+v+'</text>';
// This section is shared with the standalone practice player.
const partLabel=p=>({double:'Lead + double stops',chords:'Polyphonic guitar'}[p.part]||'');
function analysisLabel(){
  const part=partLabel(take)?' · '+partLabel(take):'';
  if(!take.detector||take.source==='blank')return part;
  const mode=take.detector==='gaps'?'Guitar-GAPS ('+take.device+')':
    take.detector==='hybrid'?'CREPE + spectral ('+take.device+')':'Spectral';
  const style=take.mode==='playable'?'Playable':'Original';
  return part+' · '+style+' · '+mode+(take.alignment_ms?' · Start +'+take.alignment_ms+' ms':'');
}
const uncertain=n=>n.confidence!=null&&n.confidence<.65;
function noteLabel(n){
  const f=n.f,target=f+n.amount;
  return {pick:String(f),bend:f+'b'+target,release:f+'b'+target+'r',vibrato:f+'~',
          hammer:'h'+f,pull:'p'+f,slide:'/'+f,trill:f+'tr'+target}[n.fx];
}
const noteId=n=>'note'+n.t+'-'+n.s;
function barSVG(b,grid){
  let html='<svg class="bar" viewBox="0 0 504 163" id="bar'+b+'" tabindex="0" role="button" aria-label="Bar '+(b+1)+'">';
  html+=text(12,18,'BAR '+String(b+1).padStart(2,'0'),12,'#007162',760,'start');
  html+=text(493,18,stamp(take.start+b*16*step()),12,'#536b79',600,'end');
  const count=Math.min(16,cells()-b*16);
  for(let j=0;j<count;j++){
    const x=X+j*W;
    if(j%8<4)html+='<rect x="'+x+'" y="26" width="29" height="128" fill="#eef5f5"/>';
    html+=text(x+W/2,41,j%4?['','e','&amp;','a'][j%4]:j/4+1,12,j%4?'#65808c':'#193044',j%4?480:780);
    if(j%4===0)html+='<path d="M'+x+' 49v101" stroke="#bdd1d6"/>';
  }
  html+='<rect id="sel'+b+'" width="29" height="125" y="27" fill="#ffdda1" visibility="hidden"/>';
  strings.forEach((s,j)=>{
    const y=Y+H*j;
    html+=text(14,y+4,s,12)+'<path d="M31 '+y+'h'+W*count+'" stroke="#92a8b1" stroke-width="'+(.75+j*.12)+'"/>';
  });
  html+='<path d="M31 58v85 M'+(X+W*count)+' 58v85" stroke="#203d4d"/>';
  for(let j=0;j<count;j++){
    const tick=b*16+j;
    for(const n of grid[tick]){
      const x=X+(j+.5)*W,y=Y+n.s*H;
      if(n.t!==tick){
        if(n.t>=b*16 && (tick-n.t)*W<noteLabel(n).length*9)continue;
        html+='<circle cx="'+x+'" cy="'+y+'" r="1.8" fill="#22887d"/>';
        continue;
      }
      const word=noteLabel(n), available=Math.min(count-j,n.d)*W-2;
      const size=Math.min(15,available/(word.length*.61)),w=Math.min(available,word.length*size*.61+5);
      const center=x+Math.max(0,(w-26)/2);
      html+='<g id="'+noteId(n)+'"><rect x="'+(center-w/2)+'" y="'+(y-8)+'" width="'+w+'" height="16" rx="3" fill="white"/>'+
        text(center,y+size*.34,word,size,n.fx==='pick'?'#142d3e':'#007062',738);
      if(uncertain(n)){
        const hint=n.scale_corrected?'Scale correction · Check this note by ear':'Check this note by ear';
        html+='<title>'+hint+'</title><path d="M'+(center-7)+' '+(y+7)+'h14" stroke="#c97d00" stroke-width="2.5"/>';
      }
      html+='</g>';
    }
  }
  return html+'<g id="line'+b+'" visibility="hidden" fill="#e43a23"><path d="M0 48V152" stroke="#e43a23" stroke-width="3" opacity=".83"/><path d="M-6 45H6L0 53Z M-6 158H6L0 150Z"/></g></svg>';
}
let grid=[];
function drawScore(){
  // Refresh the suggested scale on a new take or edit, never on every frame.
  neck.load(take);
  if($('review')){
    const count=take.notes.filter(uncertain).length;
    $('review').hidden=count===0;
    $('review').textContent='Review next · '+count;
  }
  grid=Array.from({length:cells()},()=>[]);
  for(const n of take.notes)
    for(let i=n.t;i<n.t+n.d&&i<grid.length;i++)grid[i].push(n);
  let score='';
  for(let b=0;b<bars();b+=2){
    score+='<div class="system">'+barSVG(b,grid)+(b+1<bars()?barSVG(b+1,grid):'')+'</div>';
  }
  $('score').innerHTML=score;previousBar=-1;lastHit=-1;
  for(let b=0;b<bars();b++){
    const bar=$('bar'+b);
    bar.onclick=e=>{
      const r=bar.getBoundingClientRect();
      const x=(e.clientX-r.left)*width/r.width,y=(e.clientY-r.top)*163/r.height;
      const tick=Math.min(cells()-1,b*16+clamp(Math.floor((x-X)/W),0,15));
      if(editing&&y>46){
        const noteGroup=e.target.closest('g[id^="note"]');
        if(noteGroup)selectCell(...noteGroup.id.slice(4).split('-').map(Number));
        else selectCell(tick,clamp(Math.round((y-Y)/H),0,5));
      }else seek(tick*step());
    };
    bar.onkeydown=e=>{if(e.key==='Enter')seek(b*16*step());};
  }
  paint();
}

// Edits operate on one string at a time in a multi-note take.
const voices=()=>({double:2,chords:6}[take.part]||1);
$('review').onclick=()=>{
  const flagged=take.notes.filter(uncertain);
  const current=flagged.indexOf(selectedNote);
  const next=current>=0?flagged[(current+1)%flagged.length]:
    flagged.find(n=>n.t>=cursorTime/step()-.001)||flagged[0];
  if(next)selectCell(next.t,next.s);
};
strings.forEach((s,i)=>$('string').add(new Option((i+1)+' · '+s,i)));
function toggleEdit(on){
  editing=on;$('edit').setAttribute('aria-pressed',on);
  $('score').classList.toggle('editing',on);
  $('help').textContent=on?'Click a fret to change it, or click a string to insert. Use Hear fret to preview.':'Click any beat to jump there. Press Space to play or pause.';
  if(selection>=0)$('sel'+Math.floor(selection/16))?.setAttribute('visibility','hidden');
  $('editor').hidden=true;selection=-1;selectedNote=null;
}
$('edit').onclick=()=>toggleEdit(!editing);
function pitchInfo(){
  const midi=tuning[+$('string').value]+(+$('fret').value);
  $('pitch').textContent=('C C♯ D E♭ E F F♯ G A♭ A B♭ B'.split(' ')[midi%12]||'')+(Math.floor(midi/12)-1);
  $('amountBox').hidden=!['trill','bend','release'].includes($('fx').value);
  $('amount').disabled=$('amountBox').hidden;
  // A trill needs a second real fret. A bend only needs a target pitch.
  $('amount').max=$('fx').value==='trill'?Math.min(5,+$('fret').max-Number($('fret').value)):5;
  $('amount').setCustomValidity($('fx').value==='trill' && +$('amount').value>+$('amount').max?
    'A trill needs two frets within 0–21. Choose a lower fret or a bend.':'');
}
$('string').onchange=$('fret').oninput=$('fx').onchange=$('amount').oninput=pitchInfo;
function selectCell(t,s){
  stop();toggleEdit(true);selection=t;
  const hit=take.notes.find(n=>n.t===t&&(voices()===1||n.s===s));
  selectedNote=hit;
  const n=hit||{s,f:0,d:1,fx:'pick',amount:2};
  const col=$('sel'+Math.floor(t/16));
  col.setAttribute('visibility','visible');col.setAttribute('x',X+(t%16)*W);
  $('slot').value=t%16+1;
  $('slot').max=Math.min(16,cells()-16*Math.floor(t/16));
  $('slot').setCustomValidity('');
  $('duration').setCustomValidity('');
  $('position').textContent='Bar '+(1+Math.floor(t/16))+' · '+(1+Math.floor((t%16)/4))+['','e','&','a'][t%4];
  if(hit?.scale_corrected)$('position').textContent+=' · Scale correction';
  $('editor').hidden=false;
  $('string').value=n.s;$('fret').value=n.f;$('duration').value=n.d;
  $('fx').value=n.fx;$('amount').value=n.amount;$('remove').disabled=!hit;
  $('apply').textContent=hit?'Apply':'Insert';pitchInfo();seek(t*step());
  const box=$('bar'+Math.floor(t/16)).getBoundingClientRect();
  const bottom=$('dock').getBoundingClientRect().bottom;
  if(box.top<bottom)window.scrollBy(0,box.top-bottom-12);
  $('fret').focus({preventScroll:true});$('fret').select();
}
function commit(next){
  stop();take.notes=next;guideDirty=true;
  toggleEdit(true);drawScore();mark(true);warn('');
}
function change(remove){
  if(selection<0)return;
  const t=16*Math.floor(selection/16)+Number($('slot').value)-1;
  const next=take.notes.filter(n=>n!==selectedNote).map(n=>({...n}));
  if(!remove){
    const sameVoice=next.filter(n=>voices()===1||n.s===+$('string').value);
    if(sameVoice.some(n=>n.t===t)){
      $('slot').setCustomValidity('This position already has a note. Choose a free position.');
      $('slot').reportValidity();return;
    }
    const n={t,s:+$('string').value,f:+$('fret').value,d:+$('duration').value,
             fx:$('fx').value,amount:+$('amount').value||2};
    const limit=sameVoice.find(v=>v.t>t)?.t??cells();
    if(t+n.d>limit){$('duration').setCustomValidity('At most '+(limit-t)+' sixteenths fit here.');$('duration').reportValidity();return;}
    for(const v of sameVoice)if(v.t<t&&v.t+v.d>t)v.d=t-v.t;
    if(voices()===2){
      // A third string can enter midway through the proposed sustain.
      for(let i=t;i<t+n.d;i++){
        if(grid[i].filter(v=>v!==selectedNote&&v.s!==n.s).length>=2){
          $('duration').setCustomValidity('Only two strings can ring together in this take.');
          $('duration').reportValidity();return;
        }
      }
    }
    next.push(n);next.sort((a,b)=>a.t-b.t||a.s-b.s);
  }
  past.push(take.notes);if(past.length>100)past.shift();future=[];
  commit(next);
}
$('string').oninput=$('slot').oninput=$('duration').oninput=()=>{
  $('duration').setCustomValidity('');
  $('slot').setCustomValidity('');
};
// Audition just the proposed fret before committing it to the lead line.
let audition;
$('listen').onclick=async()=>{
  if(!$('fret').reportValidity())return;
  audition??=new AudioContext();
  await audition.resume();
  const osc=audition.createOscillator(),gain=audition.createGain();
  const midi=tuning[+$('string').value]+Number($('fret').value);
  osc.type='triangle';osc.frequency.value=440*2**((midi-69)/12);
  const now=audition.currentTime;
  gain.gain.setValueAtTime(.001,now);
  gain.gain.exponentialRampToValueAtTime(.23,now+.008);
  gain.gain.exponentialRampToValueAtTime(.001,now+.72);
  osc.connect(gain).connect(audition.destination);
  osc.start();osc.stop(now+.75);
};
$('editor').onsubmit=e=>{e.preventDefault();change(false);};
$('remove').onclick=()=>change(true);
$('undo').onclick=()=>{if(past.length){future.push(take.notes);commit(past.pop());}};
$('redo').onclick=()=>{if(future.length){past.push(take.notes);commit(future.pop());}};

// The audio clock is authoritative. Multiplying it by playbackRate here would
// double-count the speed change and throw the playhead out of sync.
function bounds(){
  return looping?[(+$('lo').value-1)*16*step(),Math.min(seconds(),+$('hi').value*16*step())]:[0,seconds()];
}
function speed(value){
  const n=clamp(Math.round(value),25,150);
  $('rate').value=n;$('percent').textContent=n+'%';
  $('tempo').textContent=Math.round(take.bpm*n/100)+' BPM';
  $('rate').setAttribute('aria-valuetext',n+' percent');
  document.querySelectorAll('[data-rate]').forEach(b=>b.classList.toggle('chosen',+b.dataset.rate===n));
  player.preservesPitch=true;player.playbackRate=n/100;
}
$('rate').oninput=e=>speed(+e.target.value);
$('minus').onclick=()=>speed(+$('rate').value-5);
$('plus').onclick=()=>speed(+$('rate').value+5);
document.querySelectorAll('[data-rate]').forEach(b=>b.onclick=()=>speed(+b.dataset.rate));
function stop(){
  player.pause();$('play').textContent='▶ Play';
}
function seek(t){
  cursorTime=clamp(t,0,seconds());
  const [lo,hi]=bounds();
  if(looping&&(cursorTime<lo-.00001||cursorTime>=hi))setLoop(false);
  if(player.readyState>=1)player.currentTime=offset()+cursorTime;
  paint();
}
function setLoop(on){
  looping=on;$('loop').textContent=on?'On':'Off';$('loop').setAttribute('aria-pressed',on);
  if(on)seek(bounds()[0]);
}
$('loop').onclick=()=>setLoop(!looping);
$('lo').onchange=()=>{if(+$('lo').value>+$('hi').value)$('hi').value=$('lo').value;setLoop(true);};
$('hi').onchange=()=>{if(+$('hi').value<+$('lo').value)$('lo').value=$('hi').value;setLoop(true);};
$('restart').onclick=()=>seek(bounds()[0]);

// Wait for metadata before setting currentTime. This is especially important
// for large source WAVs fetched with HTTP byte ranges.
async function ready(audio){
  if(audio.error)throw Error('Unable to load the audio file.');
  if(audio.readyState>=1)return;
  await new Promise((resolve,reject)=>{
    const done=()=>{
      audio.removeEventListener('loadedmetadata',ok);audio.removeEventListener('error',bad);
    };
    function ok(){done();resolve();}
    function bad(){done();reject(Error('Could not decode audio.'));}
    audio.addEventListener('loadedmetadata',ok);audio.addEventListener('error',bad);
  });
}
async function prepare(){
  const source=$('audio').value;
  if(source==='guide'&&guideDirty){
    const file=await api(base()+'/render/wav',body(changed()),true);
    if(guideURL)URL.revokeObjectURL(guideURL);
    guideURL=URL.createObjectURL(file);guideDirty=false;
  }
  const url=source==='guide'?guideURL:base()+'/audio/'+source;
  if(source==='mix')player=mix;
  else if(player.getAttribute('src')!==url)player=new Audio(url);
  await ready(player);
  speed(+$('rate').value);
  player.currentTime=offset()+cursorTime;
  const track=player;
  player.onended=()=>{
    if(player!==track)return;
    if(looping){seek(bounds()[0]);play();}
    else {cursorTime=seconds();stop();paint();}
  };
}
async function play(){
  if(!take)return;
  const [lo,hi]=bounds();
  if(cursorTime>=hi-.003||cursorTime<lo)cursorTime=lo;
  await task('Preparing audio…',async()=>{
    await prepare();
    await player.play();
    $('play').textContent='Ⅱ Pause';paint();followBar();
  });
}
$('play').onclick=()=>player.paused?play():stop();
$('audio').onchange=()=>{
  const resume=!player.paused;stop();
  if(resume)play();
};
document.addEventListener('keydown',e=>{
  if(e.code==='Space'&&!$('selection').open&&!$('manager')?.open&&$('busy').hidden&&!/INPUT|SELECT|BUTTON/.test(e.target.tagName)){
    e.preventDefault();$('play').click();
  }
});
function followBar(){
  if(!$('follow').checked||player.paused||previousBar<0)return;
  const r=$('bar'+previousBar).getBoundingClientRect();
  const top=$('dock').getBoundingClientRect().bottom;
  if(r.bottom>innerHeight-8||r.top<top+2)
    window.scrollBy({top:r.top-$('dock').offsetHeight-28,behavior:'smooth'});
}
function paint(){
  if(!take||!grid.length)return;
  const exact=Math.min(cells(),cursorTime/step()+1e-8);
  const tick=clamp(Math.floor(exact),0,cells()-1),bar=Math.floor(tick/16);
  if(previousBar!==bar){
    if(previousBar>=0){
      $('bar'+previousBar).classList.remove('active');
      $('line'+previousBar).setAttribute('visibility','hidden');
    }
    previousBar=bar;$('bar'+bar).classList.add('active');followBar();
  }
  const line=$('line'+bar);
  line.setAttribute('visibility','visible');
  line.setAttribute('transform','translate('+(X+(exact-16*bar)*W).toFixed(3)+' 0)');
  const hit=cursorTime>=seconds()?-1:tick;
  // The same sounding notes drive the neck and the tab, including sustains.
  neck.show(grid[hit]||[],exact);
  if(hit!==lastHit){
    for(const n of grid[lastHit]||[])$(noteId(n)).firstChild.setAttribute('fill','white');
    for(const n of grid[hit]||[])$(noteId(n)).firstChild.setAttribute('fill','#83ead1');
    lastHit=hit;
  }
  $('clock').textContent=stamp(cursorTime+take.start);
  $('location').textContent='Bar '+(bar+1)+' · Beat '+(1+Math.floor(tick%16/4));
  waveform('wave',take.start,take.end,cursorTime+take.start);
}
function syncPlayer(){
  if(!player.paused&&take){
    const [lo,hi]=bounds();
    cursorTime=clamp(player.currentTime-offset(),0,seconds());
    if(cursorTime>=hi){
      if(looping)seek(lo);
      else {cursorTime=hi;stop();}
    }
    paint();
  }
}
function frame(){
  syncPlayer();
  if($('selection').open&&!preview.paused){
    if(preview.currentTime>=passage.end)endPreview();
    waveform('overview',passage.start,passage.end,preview.paused?passage.start:preview.currentTime);
  }
  requestAnimationFrame(frame);
}
window.onresize=()=>{paint();if($('selection').open)showRegion();};
task('Loading FretScope…',async()=>{
  await list();await openTake(await api('/api/takes/'+$('takes').value));frame();
});
