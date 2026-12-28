// A lightweight Node harness for the actual front-end code. It simulates the
// media clock and DOM, not a browser's audio engine or rendering pipeline.
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm');
const demo=JSON.parse(fs.readFileSync('demo/solo.json','utf8'));
Object.assign(demo,{duration:demo.end,id:'demo',version:0,peaks:[1,2,1]});
class Element {
  constructor(){
    this.value='';this.style={};this.children=[];this.scrollLeft=0;this.options=[]; this.firstChild={setAttribute(){}};
    this.classList={toggle(){},remove(){},add(){}};
    this.clientWidth=600;this.clientHeight=100;
  }
  get ownerDocument(){return ctx.document;}
  appendChild(el){this.child=el;}
  append(...items){this.children.push(...items);}
  cloneNode(){return new Element();}
  setAttribute(k,v){this[k]=String(v);}
  add(v){this.options.push(v);}
  replaceChildren(...items){this.options=items;this.children=items;}
  getContext(){return {setTransform(){},fillRect(){},clearRect(){}};}
  getBoundingClientRect(){return {top:300,bottom:450,left:10,width:this.clientWidth};}
  setPointerCapture(id){this.captured=id;}
  showModal(){this.open=true;}
  close(){this.open=false;this.onclose?.();}
  focus(){}select(){}setCustomValidity(v){this.error=v;}reportValidity(){return !this.error;}
  set innerHTML(svg){
    for(const m of svg.matchAll(/id="([^"]+)"/g))nodes[m[1]]=new Element();
    this.children=Array.from(svg.matchAll(/<b title=/g),()=>new Element());
    this.svg=svg;
  }
}
class Audio{
  constructor(src){this.src=src;this.paused=true;this.currentTime=0;this.readyState=4;}
  pause(){this.paused=true;}
  async play(){this.paused=false;}
  getAttribute(key){return this[key];}
}
let nodes={};
for(const m of fs.readFileSync('static/index.html','utf8').matchAll(/id="([^"]+)"/g))nodes[m[1]]=new Element();
nodes.rate.value='100';nodes.fret.max='21';nodes.source.options=[{},{}];nodes.detector.options=[{},{},{}];
const ctx={
  Element,console,assert,Audio,Option:class{},URL,innerHeight:900,Blob,window:{addEventListener(){},scrollTo(){},scrollBy(){}},
  document:{getElementById:id=>nodes[id],createElement:()=>new Element(),querySelectorAll:()=>[],addEventListener(){}},
  confirm:()=>false,
  requestAnimationFrame(){},
  fetch:async url=>({ok:true,json:async()=>url==='/api/takes'?{items:[demo]}:structuredClone(demo),
                      blob:async()=>new Blob(['hello'])})
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('static/neck.js','utf8'),ctx);
vm.runInContext(fs.readFileSync('static/app.js','utf8'),ctx);
setImmediate(async()=>{
  await vm.runInContext(`(async()=>{
    assert.equal(bars(),8);
    const savedList=savedTakes;
    savedTakes=[
      {id:'one',name:'Jam · Take 10',source:'guitar',asset:'a',mode:'playable',start:3,end:9},
      {id:'two',name:'Jam · Take 2',source:'mix',asset:'a',mode:'original',start:0,end:12},
      {id:'three',name:'Etude',source:'blank',asset:'b',start:0,end:3}
    ];
    take.asset='a';
    $('takeFilter').value='all';
    const ids=()=>matchingTakes().map(item=>item.id).join(',');
    for(const [order,expected] of Object.entries({
      az:'three,two,one',za:'one,two,three',old:'three,two,one',
      short:'three,one,two',long:'two,one,three',new:'one,two,three'})){
      $('takeSort').value=order;assert.equal(ids(),expected);
    }
    $('takeFilter').value='song';assert.equal(ids(),'one,two');
    $('takeSearch').value=' JAM ';$('takeFilter').value='guitar';assert.equal(ids(),'one');
    $('takeFilter').value='original';assert.equal(ids(),'two');
    $('takeFilter').value='blank';assert.equal(ids(),'');
    $('takeSearch').value='';$('takeFilter').value='all';savedTakes=savedList;
    console.log('Passed take sorting, search and filters.');
    // Simulate a five-minute recording on a 600px waveform, offset by 10px.
    take.duration=300;
    $('region').onclick();
    assert.equal($('mode').value,'playable');
    assert.match($('modeInfo').textContent,/overtones/);
    $('source').value='blank';$('source').onchange();
    assert.equal($('mode').disabled,true);
    $('source').value='mix';$('source').onchange();
    assert.equal($('mode').disabled,false);
    const start=$('start'),end=$('end'),run=$('run');
    const savedNotes=take.notes, savedEnd=take.end;
    take.end=60;take.notes=[];
    $('selection').close();$('region').onclick();
    // A full import defaults to 0:00–1:00. Entering a later Start first
    // should move only the suggested End, never a manually chosen one.
    document.activeElement=start;
    for(const partial of ['2','2:','2:0','2:01']){
      start.value=partial;start.oninput();
      assert.equal($('regionHint').textContent,'');
    }
    document.activeElement=null;start.onblur();
    assert.equal(run.disabled,false);
    assert.equal(end.value,'3:01.000');
    end.value='2:29';end.oninput();
    assert.equal(passage.start,121);assert.equal(passage.end,149);
    await $('previewEnd').onclick();
    assert.equal(preview.currentTime,146);
    preview.currentTime=149;frame();assert(preview.paused);
    start.value='2:01.451';start.oninput();
    assert.equal(end.value,'2:29');
    assert.equal(passage.start,121.451);
    document.activeElement=start;
    start.value='2:30';start.oninput();
    document.activeElement=null;start.onblur();
    assert.match($('regionHint').textContent,/End must be later/);
    assert.equal(end.value,'2:29');
    assert(run.disabled&&$('previewEnd').disabled);
    start.value='2:1';start.oninput();
    assert.equal(passage.start,121);
    assert.equal(parseTime('00:02:29,595'),149.595);
    take.end=savedEnd;take.notes=savedNotes;
    function draw(id,from,to){
      const el=$(id),event={button:0,pointerId:5,clientX:from};
      el.onpointerdown(event);
      assert.equal(el.captured,5);
      el.onpointermove({...event,clientX:to});
      el.onpointerup({...event,clientX:to});
      el.onpointermove({...event,clientX:to+8});
    }
    draw('overview',308,252);
    assert.equal(start.value,'2:01.000');assert.equal(end.value,'2:29.000');
    draw('startHandle',245,249);
    assert.equal(start.value,'2:03.000');assert.equal(end.value,'2:29.000');
    draw('endHandle',315,310);
    assert.equal(end.value,'2:26.500');assert.equal(start.value,'2:03.000');
    $('endHandle').onkeydown({key:'ArrowRight',preventDefault(){}});
    assert.equal(end.value,'2:26.600');
    $('startHandle').onkeydown({key:'ArrowLeft',shiftKey:true,preventDefault(){}});
    assert.equal(start.value,'2:02.000');
    draw('overview',10,610);
    assert.equal(end.value,'3:00.000');
    draw('startHandle',10,610);
    assert.equal(start.value,'2:59.750');
    for(const bad of ['','0:60','1:99','foo','-2','301','190','179.9']){
      start.value=bad;start.oninput();
      assert(run.disabled&&$('preview').disabled&&$('regionHint').textContent);
    }
    start.value='121.5';end.value='2:29.25';end.oninput();
    assert.equal(passage.start,121.5);assert.equal(passage.end,149.25);
    assert.equal(run.disabled,false);
    await $('preview').onclick();assert.equal(preview.currentTime,121.5);
    preview.currentTime=149;frame();assert(!preview.paused);
    preview.currentTime=149.25;frame();assert(preview.paused);
    start.value='2:01';end.value='2:29';end.oninput();
    const originalApi=api;
    $('mode').value='original';$('mode').onchange();
    assert.match($('modeInfo').textContent,/above fret 21/);
    let submitted;
    api=async(path,options)=>{
      if(path.endsWith('/analyze'))submitted=JSON.parse(options.body);
      return originalApi(path,options);
    };
    await $('analysis').onsubmit({preventDefault(){}});
    api=originalApi;
    assert.equal(submitted.detector,'auto');assert.equal(submitted.align,true);
    assert.equal(submitted.mode,'original');
    assert.equal(submitted.start,121);assert.equal(submitted.end,149);
    assert.equal($('selection').open,false);
    $('region').onclick();assert.equal($('mode').value,'playable');$('selection').close();
    take.detector='spectral';take.mode='playable';
    assert.match(analysisLabel(),/Playable · Spectral/);
    delete take.mode;
    assert.match(analysisLabel(),/Original · Spectral/);
    delete take.detector;
    console.log('Passed region, handle, keyboard, time entry, preview and submission tests.');
    $('neckToggle').onclick();
    assert.equal($('neckPanel').hidden,false);
    assert.match($('neckMap').svg,/open to fret 21/);
    assert.match($('neckMap').svg,/>21</);
    assert.doesNotMatch($('neckMap').svg,/>(22|23|24)</);
    assert.equal($('waveBox').hidden,true);
    assert.equal($('neckKey').options[0].textContent,'Auto · Cm');
    assert.match($('neckNow').textContent,/C5.*B 13/);
    assert.match($('scaleNotes').svg,/E♭/);
    assert.equal($('scaleNotes').children.length,7);
    seek(18.5*step());
    assert.match($('neckNow').textContent,/F5 → G5/);
    assert.equal(($('liveFret').svg.match(/circle/g)||[]).length,2);
    neck.show({s:0,f:21,t:500,d:2,fx:'bend',amount:2},501);
    assert.equal(($('liveFret').svg.match(/circle/g)||[]).length,1);
    assert.match($('neckNow').textContent,/→ .*e 21/);
    seek((7*16+8.1)*step());
    assert.match($('neckNow').textContent,/B3.*Outside scale/);
    $('neckScale').value='harmonic';$('neckScale').onchange();
    assert.match($('neckNow').textContent,/B3.*7/);
    $('neckLabels').value='degree';$('neckLabels').onchange();
    assert.match($('neckMap').svg,/♭3/);
    $('neckKey').value='auto';$('neckKey').onchange();
    seek(29*step());assert.equal($('neckNow').textContent,'Rest');
    window.open=()=>null;
    $('neckPop').onclick();
    assert.match($('neckAdvice').textContent,/Allow pop-ups/);
    const win={document:{head:new Element(),body:new Element()},focus(){},close(){this.closed=true;},addEventListener(){}};
    window.open=()=>win;
    $('neckPop').onclick();
    assert.equal(win.document.body.child,$('neckPanel'));
    assert($('neckReturn').hidden===false);
    assert.equal($('waveBox').hidden,false);
    $('neckReturn').onclick();assert(win.closed);
    assert.equal($('neckSlot').child,$('neckPanel'));
    seek(0);
    await play();
    assert.equal(player.paused,false);
    for(let rate=25;rate<=150;rate++){
      speed(rate);
      assert.equal(player.playbackRate,rate/100);
      assert.equal(player.preservesPitch,true);
    }
    for(let i=0;i<1024;i++){
      player.currentTime=take.start+i/8*step();frame();
      const b=Math.floor(i/128);
      assert.equal(previousBar,b);
      const x=parseFloat($('line'+b).transform.slice(10));
      assert(Math.abs(x-(31+(i%128)/8*29))<.001);
    }
    $('hi').value='8';$('lo').value='7';setLoop(true);
    player.currentTime=take.start+128*step()+.02;frame();
    assert.equal(previousBar,6);
    $('audio').value='guide';stop();await play();
    assert.equal(offset(),0);
    assert.equal(player.playbackRate,1.5);
    selectCell(0,1);$('fret').value='14';change(false);
    assert.equal(take.notes[0].f,14);assert(guideDirty);
    assert.match($('neckNow').textContent,/B 14/);
    $('undo').onclick();assert.equal(take.notes[0].f,13);
    $('redo').onclick();assert.equal(take.notes[0].f,14);
    selectCell(1,2);$('fret').value='8';change(false);
    assert.equal(take.notes[0].d,1);assert.equal(take.notes[1].f,8);
    selectCell(1,2);change(true);assert.equal(take.notes[1].t,2);
    $('fret').value='21';$('amount').value='2';$('fx').value='trill';pitchInfo();
    assert.match($('amount').error,/trill/);
    $('fx').value='bend';pitchInfo();assert.equal($('amount').error,'');
    take.notes[1].confidence=.35;
    take.notes[1].scale_corrected=true;
    drawScore();
    assert.equal($('review').hidden,false);
    assert.match($('score').svg,/Check this note by ear/);
    assert.match($('score').svg,/Scale correction/);
    seek(0);$('review').onclick();
    assert.match($('position').textContent,/Scale correction/);
    assert.equal(selection,take.notes[1].t);
    change(false);
    assert.equal($('review').hidden,true);
    assert.equal(take.notes[1].scale_corrected,undefined);
    $('undo').onclick();assert.equal($('review').hidden,false);
    assert.equal(take.notes[1].scale_corrected,true);
    console.log('Passed confidence highlighting, review and undo.');
    console.log('Passed speed, cursor, loop, guide, edit, undo, redo and deletion tests.');

    const study=take;
    take={...study,part:'chords',detector:'gaps',device:'cpu',notes:[
      {t:0,s:1,f:8,d:4,fx:'pick',amount:2,confidence:.4},
      {t:0,s:2,f:8,d:2,fx:'pick',amount:2,confidence:.5}
    ]};
    drawScore();seek(0);
    assert.match(analysisLabel(),/Polyphonic guitar.*Guitar-GAPS/);
    assert.equal(grid[0].length,2);
    assert.equal($('liveFret').svg.match(/<circle/g).length,2);
    assert.match($('score').svg,/note0-1/);
    assert.match($('score').svg,/note0-2/);
    $('review').onclick();assert.equal(selectedNote.s,1);
    $('review').onclick();assert.equal(selectedNote.s,2);
    selectCell(0,3);$('fret').value='8';change(false);
    assert.equal(grid[0].length,3);
    selectCell(1,1);$('fret').value='10';change(false);
    assert.equal(take.notes[0].d,1);
    assert.equal(take.notes[1].d,2);
    selectCell(0,2);change(true);
    assert.equal(grid[0].length,2);
    assert.deepEqual(grid[0].map(n=>n.s),[1,3]);
    $('undo').onclick();assert.equal(grid[0].length,3);
    $('redo').onclick();assert.equal(grid[0].length,2);
    take.part='double';
    selectCell(0,2);change(false);
    assert.match($('duration').error,/two strings/);
    assert.equal(grid[0].length,2);
    toggleEdit(false);
    take=study;drawScore();
    console.log('Passed simultaneous notes, review, independent sustains, edits and voice limits.');

    take={...study,id:'a',asset:'jam',name:'Jam 1',version:2};
    mark(true);
    let entries=[take,{...take,id:'b',name:'Jam 2',version:3},
      {...take,id:'c',name:'Other',asset:'other'},{...take,id:'d',name:'Keeper'},study];
    let requests=0, allow=false, conflict=true;
    api=async(path,options)=>{
      if(path==='/api/takes')return {items:entries.map(p=>({...p,notes:p.notes.length}))};
      if(path==='/api/takes/delete'){
        requests++;
        assert.equal(options.method,'POST');
        assert.deepEqual(JSON.parse(options.body),{a:2,b:3});
        if(conflict)throw Error('Changed in another tab');
        entries=entries.slice(2);
        return {cleanup_failed:0};
      }
      assert.equal(path,'/api/takes/d');
      return entries[1];
    };
    confirm=message=>{
      assert.match(message,/2 selected takes/);
      assert.match(message,/Unsaved edits/);
      return allow;
    };
    await $('manage').onclick();
    const all=$('selectTakes'), bulk=$('deleteSelected');
    assert(bulk.disabled);
    const firstBox=$('takeRows').children[0].children[0].children[0];
    firstBox.checked=true;firstBox.onchange();
    assert(all.indeterminate);
    $('takeSort').value='old';$('takeSort').onchange();
    assert(selectedTakes.has('a'));
    all.checked=true;all.onchange();
    assert.equal(bulk.textContent,'Delete selected (4)');
    $('takeSearch').value='jam';$('takeSearch').oninput();
    assert.equal(bulk.textContent,'Delete selected (2)');
    $('clearTakes').onclick();
    assert(all.indeterminate);
    await bulk.onclick();
    assert.equal(requests,0);
    allow=true;await bulk.onclick();
    assert.match($('takeStatus').textContent,/Changed/);
    assert.equal($('manager').inert,false);
    assert(dirty&&selectedTakes.size===2);
    conflict=false;await bulk.onclick();
    assert.equal(requests,2);
    assert.equal(take.id,'d');
    assert(!dirty&&bulk.disabled&&!all.checked&&!all.indeterminate);
    assert.equal($('takeStatus').textContent,'Deleted 2 takes.');
    console.log('Passed take selection, bulk deletion, cancellation, conflicts and reopening tests.');
  })()`,ctx);
});
