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
  cloneNode(){return new Element();}
  setAttribute(k,v){this[k]=String(v);}
  add(v){this.options.push(v);}
  replaceChildren(...items){this.options=items;}
  getContext(){return {setTransform(){},fillRect(){},clearRect(){}};}
  getBoundingClientRect(){return {top:300,bottom:450,left:10,width:this.clientWidth};}
  setPointerCapture(id){this.captured=id;}
  showModal(){this.open=true;}
  close(){this.open=false;this.onclose?.();}
  focus(){}select(){}setCustomValidity(v){this.error=v;}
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
nodes.rate.value='100';nodes.source.options=[{},{}];
const ctx={
  Element,console,assert,Audio,Option:class{},URL,innerHeight:900,Blob,window:{addEventListener(){},scrollTo(){},scrollBy(){}},
  document:{getElementById:id=>nodes[id],querySelectorAll:()=>[],addEventListener(){}},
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
    // Simulate a five-minute recording on a 600px waveform, offset by 10px.
    take.duration=300;
    $('region').onclick();
    const start=$('start'),end=$('end'),run=$('run');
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
    for(const bad of ['','0:60','1:2','foo','-2','301','190','179.9']){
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
    let submitted;
    api=async(path,options)=>{
      if(path.endsWith('/analyze'))submitted=JSON.parse(options.body);
      return originalApi(path,options);
    };
    await $('analysis').onsubmit({preventDefault(){}});
    api=originalApi;
    assert.equal(submitted.start,121);assert.equal(submitted.end,149);
    assert.equal($('selection').open,false);
    console.log('Passed region, handle, keyboard, time entry, preview and submission tests.');
    $('neckToggle').onclick();
    assert.equal($('neckPanel').hidden,false);
    assert.equal($('waveBox').hidden,true);
    assert.equal($('neckKey').options[0].textContent,'Auto · Cm');
    assert.match($('neckNow').textContent,/C5.*B 13/);
    assert.match($('scaleNotes').svg,/E♭/);
    assert.equal($('scaleNotes').children.length,7);
    seek(18.5*step());
    assert.match($('neckNow').textContent,/F5 → G5/);
    assert.equal(($('liveFret').svg.match(/circle/g)||[]).length,2);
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
    console.log('Passed speed, cursor, loop, guide, edit, undo, redo and deletion tests.');
  })()`,ctx);
});
