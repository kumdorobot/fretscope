// One fretboard shared by the editor, offline player and pop-out. All it needs
// from the player is the current tab and the position in sixteenth notes.
const neck = (() => {
  const get = id => document.getElementById(id);
  // Keep references when the panel moves into another document. Looking up an
  // element in the original page after it moves would return null.
  const panel=get('neckPanel'), slot=get('neckSlot'), toggle=get('neckToggle');
  const pop=get('neckPop'), dock=get('neckReturn'), key=get('neckKey');
  const scale=get('neckScale'), labels=get('neckLabels'), chips=get('scaleNotes');
  const map=get('neckMap'), scroll=get('neckScroll'), readout=get('neckNow');
  const advice=get('neckAdvice'), wave=get('waveBox');
  const openMidi=[64,59,55,50,45,40], strings=['e','B','G','D','A','E'];
  const flats='C D♭ D E♭ E F G♭ G A♭ A B♭ B'.split(' ');
  const roots='C C♯ D E♭ E F F♯ G A♭ A B♭ B'.split(' ');
  const pc=m=>((m%12)+12)%12;
  const midi=n=>openMidi[n.s]+n.f;
  // Degrees are relative to the major scale, even for five- and six-note sets.
  const scales={
    minor:['Natural minor',[0,2,3,5,7,8,10],'1 2 ♭3 4 5 ♭6 ♭7'],
    major:['Major',[0,2,4,5,7,9,11],'1 2 3 4 5 6 7'],
    harmonic:['Harmonic minor',[0,2,3,5,7,8,11],'1 2 ♭3 4 5 ♭6 7'],
    melodic:['Melodic minor ↑',[0,2,3,5,7,9,11],'1 2 ♭3 4 5 6 7'],
    minPent:['Minor pentatonic',[0,3,5,7,10],'1 ♭3 4 5 ♭7'],
    majPent:['Major pentatonic',[0,2,4,7,9],'1 2 3 5 6'],
    blues:['Minor blues',[0,3,5,6,7,10],'1 ♭3 4 ♭5 5 ♭7'],
    dorian:['Dorian',[0,2,3,5,7,9,10],'1 2 ♭3 4 5 6 ♭7'],
    mixolydian:['Mixolydian',[0,2,4,5,7,9,10],'1 2 3 4 5 6 ♭7'],
    phrygian:['Phrygian',[0,1,3,5,7,8,10],'1 ♭2 ♭3 4 5 ♭6 ♭7']
  };
  let current=null, guess=null, palette=[], popup=null, visible=false;
  let last=null, position=0, drawn='', root=0, prevByNote=new Map();
  let layer=null, chipRefs=[];
  const auto=new Option('Auto','auto');
  key.add(auto);
  roots.forEach((name,i)=>key.add(new Option(name,i)));
  Object.entries(scales).forEach(([id,s])=>scale.add(new Option(s[0],id)));
  key.value='auto';scale.value='minor';labels.value='name';

  function suggest(notes){
    // A major scale and its relative minor have exactly the same pitch classes.
    // Score the pair, without claiming a melody alone can identify the tonic.
    const weight=Array(12).fill(0);
    for(const n of notes){
      weight[pc(midi(n))]+=Math.sqrt(n.d);
      if(['bend','release','trill'].includes(n.fx))weight[pc(midi(n)+n.amount)]+=.6;
    }
    const distinct=weight.filter(Boolean).length;
    const candidates=roots.map((_,r)=>{
      const fit=scales.minor[1].reduce((total,d)=>total+Math.sqrt(weight[pc(r+d)]),0);
      return {r,fit};
    }).sort((a,b)=>b.fit-a.fit);
    return {r:candidates[0].r,uncertain:distinct<5 || candidates[0].fit-candidates[1].fit<.1,
            empty:!distinct};
  }

  function spell(tonic,degree,target){
    // A degree determines the letter. For example E-flat major contains
    // A-flat rather than G-sharp, and A harmonic minor uses G-sharp.
    const letters='CDEFGAB';
    const j=(letters.indexOf(roots[tonic][0])+Number(degree.slice(-1))-1)%7;
    const alter=pc(target-[0,2,4,5,7,9,11][j]+6)-6;
    return letters[j]+(alter>0?'♯':'♭').repeat(Math.abs(alter));
  }

  // Spread the 21 frets over the full neck, leaving column zero for open strings.
  const lastFret=21, spacing=1080/lastFret;
  const x=f=>84+(f-.5)*spacing, y=s=>35+s*26;
  const text=(cx,cy,word,size,color,bold=620)=>
    '<text text-anchor="middle" x="'+cx+'" y="'+cy+'" font-family="system-ui,sans-serif" font-size="'+size+'" fill="'+color+'" font-weight="'+bold+'">'+word+'</text>';
  function board(){
    let svg='<svg viewBox="0 0 1168 184" role="img" aria-label="Guitar neck, open to fret '+lastFret+', high e at top">';
    svg+='<rect x="84" y="22" width="1080" height="156" rx="5" fill="#172f40"/>';
    for(let f=0;f<=lastFret;f++){
      const marked=[3,5,7,9,12,15,17,19,21].includes(f);
      svg+=text(x(f),15,f||'0',13,marked?'#b7ede2':'#91aab8',marked?750:500);
      svg+='<path d="M'+(x(f)+spacing/2)+' 22v156" stroke="'+(f?'#4c6675':'#b8d0d6')+'" stroke-width="'+(f?1.1:3)+'"/>';
      if(marked)for(const cy of f%12?[100]:[74,126])
        svg+='<circle cx="'+x(f)+'" cy="'+cy+'" r="5" fill="#3a5665"/>';
    }
    for(let s=0;s<6;s++){
      svg+=text(15,y(s)+5,strings[s],15,'#dce8ef');
      svg+='<path d="M35 '+y(s)+'H1164" stroke="#738b9a" stroke-width="'+(.85+.22*s)+'"/>';
      for(let f=0;f<=lastFret;f++){
        const item=palette[pc(openMidi[s]+f)];
        if(!item)continue;
        const tonic=item.degree==='1';
        svg+='<circle cx="'+x(f)+'" cy="'+y(s)+'" r="11.5" fill="'+(tonic?'#80efd0':'#294b60')+'" stroke="'+(tonic?'#80efd0':'#6294a8')+'"/>';
        const label=labels.value==='degree'?item.degree:item.name;
        svg+=text(x(f),y(s)+4.3,label,label.length>2?10:12.8,tonic?'#092c32':'#e1f1f8',710);
      }
    }
    return svg+'<g id="liveFret"></g></svg>';
  }

  function rebuild(){
    if(!current)return;
    root=key.value==='auto'?guess.r:Number(key.value);
    const [,steps,formula]=scales[scale.value], degrees=formula.split(' ');
    palette=Array(12).fill(null);
    const pills=steps.map((d,i)=>{
      const target=pc(root+d), name=spell(root,degrees[i],target);
      palette[target]={name,degree:degrees[i],index:i};
      return '<b title="Degree '+degrees[i]+'">'+name+'</b>';
    });
    chips.innerHTML=pills.join('');
    chipRefs=Array.from(chips.children);
    map.innerHTML=board();
    layer=map.ownerDocument.getElementById('liveFret');
    advice.textContent=key.value==='auto'?
      (guess.empty?'No notes yet. Choose a root.':guess.uncertain?'Several scales fit. Choose a root to compare.':
       'Suggested from the tab · '+roots[root]+' minor / '+flats[pc(root+3)]+' major'):
      'Fret 0 is the open string';
    drawn='';show(last,position);
  }

  function load(take){
    if(current!==take){
      key.value='auto';scale.value='minor';
    }
    current=take;
    prevByNote=new Map();
    const previous=[];
    for(const n of take.notes){
      const voice=take.part&&take.part!=='lead'?n.s:0;
      prevByNote.set(n,previous[voice]);
      previous[voice]=n;
    }
    guess=suggest(take.notes);
    if(guess.empty)guess.r=9;
    auto.textContent='Auto · '+roots[guess.r]+'m';
    last=null;drawn='';
    if(visible)rebuild();
  }

  function finger(n,tick){
    // A bend changes pitch without changing the fret under the finger.
    // Keep the orange finger at the source and show a ring at the target.
    const u=Math.min(1,Math.max(0,(tick-n.t)/n.d));
    const bend=['bend','release'].includes(n.fx);
    const trill=n.fx==='trill'&&Math.floor(8*u)%2===1;
    const raised=bend&&u>=.45&&(n.fx!=='release'||u<.9);
    const prev=prevByNote.get(n);
    const slide=prev&&n.fx==='slide'&&prev.s===n.s&&u<.25;
    const f=trill?n.f+n.amount:slide?Math.round(prev.f+(n.f-prev.f)*u*4):n.f;
    return {n,f,bend,raised};
  }

  function show(notes,tick){
    last=notes;position=tick;
    if(!visible||!layer)return;
    const fingers=(Array.isArray(notes)?notes:notes?[notes]:[]).map(n=>finger(n,tick));
    const id=fingers.map(({n,f,raised})=>[n.t,n.s,f,raised].join('/')).join(',')||'rest';
    if(drawn===id)return;
    drawn=id;
    for(const chip of chipRefs)chip.classList.remove('current');
    const names=[];
    layer.innerHTML=fingers.map(item=>marker(item,names)).join('');
    readout.textContent=names.join('  /  ')||'Rest';
    if(!fingers.length)return;
    // Center a chord as a group instead of bouncing between its strings.
    const points=fingers.map(({f})=>x(f)*map.clientWidth/1168);
    const left=Math.min(...points),right=Math.max(...points);
    if(left<scroll.scrollLeft+25 || right>scroll.scrollLeft+scroll.clientWidth-25)
      scroll.scrollLeft=Math.max(0,(left+right-scroll.clientWidth)/2);
  }

  function marker({n,f,bend,raised},names){
    const fretPitch=openMidi[n.s]+f;
    const target=fretPitch+(raised?n.amount:0);
    const note=palette[pc(target)];
    if(note)chipRefs[note.index].classList.add('current');
    const name=m=>palette[pc(m)]?.name||flats[pc(m)];
    const pitchName=m=>name(m)+(Math.floor(m/12)-1);
    const currentName=bend?pitchName(midi(n))+' → '+pitchName(midi(n)+n.amount)+(n.fx==='release'?' ↘':''):pitchName(target);
    names.push(currentName+'  ·  '+strings[n.s]+' '+f+'  ·  '+(note?note.degree:'Outside scale'));
    const color=note?'#ff835c':'#ffd06a', cy=y(n.s), cx=x(f);
    const baseItem=palette[pc(fretPitch)];
    const word=labels.value==='degree'&&baseItem?baseItem.degree:name(fretPitch);
    let svg='<circle cx="'+cx+'" cy="'+cy+'" r="13.4" fill="'+color+'" stroke="#fff5dd" stroke-width="1.7"/>';
    svg+=text(cx,cy+4.8,word,word.length>2?11:14,'#152535',800);
    if(bend&&f+n.amount<=lastFret){
      const goal=x(f+n.amount), mark=palette[pc(midi(n)+n.amount)]?'#ff835c':'#ffd06a';
      svg+='<path d="M'+(cx+15)+' '+cy+' H'+(goal-15)+'" stroke="'+mark+'" stroke-width="3" stroke-dasharray="4 3"/>';
      svg+='<circle cx="'+goal+'" cy="'+cy+'" r="12" fill="#102735" stroke="'+mark+'" stroke-width="'+(raised?3.8:2)+'"/>';
      svg+=text(goal,cy+4.5,name(midi(n)+n.amount),13,mark,750);
    }
    return svg;
  }

  function display(on){
    visible=on;
    panel.hidden=!on;
    wave.hidden=on&&!popup;
    toggle.setAttribute('aria-pressed',on);
    if(on)rebuild();
  }
  function returnPanel(on){
    const old=popup;popup=null;
    slot.appendChild(panel);dock.hidden=true;pop.textContent='↗';
    if(old&&!old.closed)old.close();
    display(on);
  }
  function detach(){
    if(popup&&!popup.closed){popup.focus();return;}
    const win=window.open('','_blank','popup=yes,width=1240,height=330,resizable=yes,scrollbars=yes');
    if(!win){
      display(true);advice.textContent='Allow pop-ups for a separate window.';return;
    }
    popup=win;
    win.document.title='FretScope • Live fretboard';
    win.document.head.appendChild(get('favicon').cloneNode(true));
    win.document.head.appendChild(get('neckStyle').cloneNode(true));
    win.document.body.className='neckWindow';
    win.document.body.appendChild(panel);
    dock.hidden=false;pop.textContent='↗';
    display(true);
    // Never start a second audio track. The opener drives both views.
    win.addEventListener('pagehide',()=>{
      if(popup===win){popup=null;returnPanel(false);}
    });
    win.addEventListener('keydown',e=>{
      if(e.code==='Space'&&e.target===win.document.body){e.preventDefault();get('play').click();}
    });
    // If the player tab is in the background, its animation frames can
    // pause. A visible pop-out can keep sampling that same audio clock.
    function mirror(){
      if(popup!==win||win.closed)return;
      if(document.hidden)syncPlayer();
      win.requestAnimationFrame(mirror);
    }
    if(win.requestAnimationFrame)win.requestAnimationFrame(mirror);
    win.focus();
  }
  toggle.onclick=()=>popup?returnPanel(true):display(!visible);
  pop.onclick=detach;dock.onclick=()=>returnPanel(true);
  key.onchange=()=>{if(key.value==='auto')scale.value='minor';rebuild();};
  scale.onchange=()=>{if(key.value==='auto')key.value=String(guess.r);rebuild();};
  labels.onchange=rebuild;
  window.addEventListener('pagehide',()=>{if(popup&&!popup.closed)popup.close();});
  return {load,show};
})();
