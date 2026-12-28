"""Three views of the same editable note list. No external notation software needed."""
import io
import math
import struct
from xml.etree import ElementTree as ET
import numpy as np
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from engine import pitch, contour, TUNING, with_previous


def length(p):
    return math.ceil((p['end']-p['start'])*p['bpm']/15 - 1e-6)


def label(n):
    f=str(n['f'])
    target=str(n['f']+n['amount'])
    return dict(pick=f, hammer='h'+f, pull='p'+f, slide='/'+f,
                bend=f+'b'+target,release=f+'b'+target+'r',trill=f+'tr'+target,
                vibrato=f+'~')[n['fx']]


def pdf(p):
    """Two bars per system with one column per sixteenth. Dots show sustain."""
    out=io.BytesIO()
    c=Canvas(out,pagesize=(612,792))
    c.setTitle(p['name'])
    rows=math.ceil(length(p)/32)
    def text(x,y,word,size=9,color='#183144',bold=False):
        c.setFillColor(HexColor(color))
        c.setFont('Helvetica-Bold' if bold else 'Helvetica',size)
        c.drawString(x,792-y,str(word))
    for page in range(math.ceil(rows/8)):
        text(28,33,p['name'][:50],16,bold=True)
        text(28,51,f"Standard tuning    /    {p['bpm']:.1f} BPM    /    4/4    /    One column per sixteenth",9)
        text(499,51,f'FretScope    {page+1}/{math.ceil(rows/8)}',9,'#007362',True)
        for r in range(page*8,min(rows,page*8+8)):
            y=90+85*(r%8)
            x0=42
            w=17
            for q in range(8):
                tick=r*32+q*4
                if tick>=length(p):
                    break
                x=x0+4*w*q
                if q%2==0:
                    c.setFillColor(HexColor('#edf5f4'))
                    c.rect(x,792-y-55,w*4,61,stroke=0,fill=1)
                if q%4==0:
                    t=p['start']+tick*15/p['bpm']
                    text(x,y-11,f'{tick//16+1}   {int(t//60)}:{t%60:05.2f}',8,'#007362',True)
                else:
                    text(x+5,y-11,q%4+1,8)
            cells=min(32,length(p)-r*32)
            c.setLineWidth(.45)
            for j in range(cells+1):
                if j%4==0 or j==cells:
                    c.setStrokeColor(HexColor('#204056' if j%16==0 else '#c8dbdf'))
                    c.line(x0+w*j,792-y,x0+w*j,792-y-50)
            for j,s in enumerate('eBGDAE'):
                text(27,y+3+j*10,s,8,bold=True)
                c.setStrokeColor(HexColor('#8da0ae'))
                c.line(x0,792-y-j*10,x0+w*cells,792-y-j*10)
            for n in p['notes']:
                # Let long bend labels extend into the held part of the note.
                used=1
                for tick in range(max(n['t'],32*r),min(n['t']+n['d'],32*r+32)):
                    x=x0+w*(tick%32)+w/2
                    yy=792-y-n['s']*10
                    if tick!=n['t']:
                        if tick<n['t']+used:
                            continue
                        c.setFillColor(HexColor('#078d80'))
                        c.circle(x,yy,1.2,stroke=0,fill=1)
                        continue
                    word=label(n)
                    used=min(n['d'],32-(tick%32),math.ceil(c.stringWidth(word,'Helvetica-Bold',10)/16))
                    size=min(10,(used*w-1.2)/c.stringWidth(word,'Helvetica-Bold',1))
                    c.setFillColor(HexColor('#ffffff'))
                    c.rect(x-8,yy-4.7,used*w-1,9.4,stroke=0,fill=1)
                    c.setFont('Helvetica-Bold',size)
                    c.setFillColor(HexColor('#152938' if n['fx']=='pick' else '#006f63'))
                    c.drawCentredString(x+(used-1)*w/2,yy-size*.34,word)
        text(28,765,'Dots = sustain    /    h hammer-on    p pull-off    / slide    b bend    r release    ~ vibrato    tr trill',9)
        c.showPage()
    c.save()
    return out.getvalue()


def vlq(number):
    """MIDI stores a time delta in big-endian groups of seven bits."""
    data=[number&127]
    while number>127:
        number >>= 7
        data.insert(0,128|(number&127))
    return bytes(data)


def midi(p):
    # 480 ticks per quarter, so each of our cells occupies 120 MIDI ticks.
    events = []
    def put(t, *values):
        events.append((t, bytes(values)))
    put(0,255,81,3,*round(60000000/p['bpm']).to_bytes(3,'big'))
    # Pitch wheels affect an entire MIDI channel. Give each string its
    # own wheel so a bend leaves the other notes of a chord in tune.
    multiple = p.get('part','lead') != 'lead'
    for channel in range(6 if multiple else 1):
        put(0,192+channel,29)
        for cc,v in [(101,0),(100,0),(6,12),(38,0),(101,127),(100,127)]:
            put(0,176+channel,cc,v)
    for n, prev in with_previous(p):
        channel = n['s'] if multiple else 0
        t=n['t']*120
        dur=n['d']*120
        k=pitch(n)
        put(t,144+channel,k,80 if n['fx'] in ('pull','hammer') else 102)
        if n['fx'] not in ('pick','hammer','pull'):
            offsets=np.arange(0,dur,10)
            delta=contour(n,offsets/dur,prev)
            if n['fx']=='vibrato':
                delta=.23*np.sin(offsets/480*60/p['bpm']*5.8*2*np.pi)
            for off,bend in zip(offsets,delta):
                value=max(0,min(16383,round(8192+8192*bend/12)))
                put(t+int(off),224+channel,value&127,value>>7)
        put(t+dur,128+channel,k,0)
        put(t+dur,224+channel,0,64)
    put(length(p)*120,255,47,0)
    # Stable ordering puts note-off and wheel reset before a re-pick.
    data=bytearray()
    cursor=0
    for tick, message in sorted(events, key=lambda event: event[0]):
        data.extend(vlq(tick-cursor)+message)
        cursor=tick
    return b'MThd'+struct.pack('>IHHH',6,0,1,480)+b'MTrk'+struct.pack('>I',len(data))+data


def musicxml(p):
    """Write a single TAB staff. MusicXML string numbers start at 1 on high e."""
    root=ET.Element('score-partwise',version='4.0')
    def child(parent,key,value=None,**attrs):
        e=ET.SubElement(parent,key,attrs)
        if value is not None:
            e.text=str(value)
        return e
    def write_pitch(el,m,pre=''):
        name='C Db D Eb E F Gb G Ab A Bb B'.split()[m%12]
        child(el,pre+'step',name[0])
        if len(name)>1:
            child(el,pre+'alter',-1)
        child(el,pre+'octave',m//12-1)
    child(root,'movement-title',p['name'])
    parts=child(root,'part-list')
    child(child(parts,'score-part',id='P1'),'part-name','Electric Guitar')
    part=child(root,'part',id='P1')
    lookup={}
    for n in p['notes']:
        for t in range(n['t'],n['t']+n['d']):
            lookup.setdefault(t, []).append(n)
    for start in range(0,length(p),16):
        bar=child(part,'measure',number=str(start//16+1))
        if not start:
            attr=child(bar,'attributes')
            child(attr,'divisions',4)
            meter=child(attr,'time')
            child(meter,'beats',4)
            child(meter,'beat-type',4)
            clef=child(attr,'clef')
            child(clef,'sign','TAB')
            child(clef,'line',5)
            details=child(attr,'staff-details')
            child(details,'staff-lines',6)
            for j,m in enumerate(reversed(TUNING)):
                write_pitch(child(details,'staff-tuning',line=str(j+1)),m,'tuning-')
            child(bar,'sound',tempo=str(round(p['bpm'],3)))
        t=start
        while t<start+16:
            active=lookup.get(t)
            # Split at any change in the sounding group. MusicXML chord
            # members share a start and duration, ties preserve longer notes.
            span=1
            while t+span<start+16 and lookup.get(t+span)==active:
                span+=1
            dur=max(v for v in (1,2,4,8,16) if v<=span)
            for index,n in enumerate(active or [None]):
                el=child(bar,'note')
                if index:
                    child(el,'chord')
                if n:
                    write_pitch(child(el,'pitch'),pitch(n))
                else:
                    child(el,'rest')
                child(el,'duration',dur)
                ties=[]
                if n and n['t']<t:
                    ties.append('stop')
                if n and t+dur<n['t']+n['d']:
                    ties.append('start')
                for tie in ties:
                    child(el,'tie',type=tie)
                child(el,'type',{1:'16th',2:'eighth',4:'quarter',8:'half',16:'whole'}[dur])
                if n:
                    marks=child(el,'notations')
                    for tie in ties:
                        child(marks,'tied',type=tie)
                    tech=child(marks,'technical')
                    child(tech,'string',n['s']+1)
                    child(tech,'fret',n['f'])
                    if n['t']==t and n['fx'] in ('bend','release'):
                        child(child(tech,'bend'),'bend-alter',n['amount'])
                    if n['t']==t and n['fx']!='pick':
                        child(tech,'other-technical',n['fx'])
            t+=dur
    ET.indent(root)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


FORMATS={'musicxml':(musicxml,'application/vnd.recordare.musicxml+xml'),
         'mid':(midi,'audio/midi'),'pdf':(pdf,'application/pdf')}
