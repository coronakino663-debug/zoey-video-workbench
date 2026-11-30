"""Reference-derived type motion. ASS time values are milliseconds relative to each line."""
import re
from pipeline.stage03_media import ass_text
from .zoey_timeline import beats

def lines(title,profile):
    cleaned=title.strip()
    if '\n' in cleaned:return cleaned.splitlines()
    limit=12 if profile=='lesson' else 8
    if len(cleaned)<=limit:return [cleaned]
    pivots=[m.end() for m in re.finditer('[，、？！：,?!:]',cleaned) if 2<=m.end()<=15 and 1<=len(cleaned)-m.end()<=15]
    split=min(pivots,key=lambda n:abs(n-len(cleaned)/2)) if pivots else (len(cleaned)+1)//2
    return [cleaned[:split],cleaned[split:]]

def title_events(plan,event,tag):
    rows=lines(plan['title'],plan['profile']);kind=plan['profile'];out=[]
    for i,text in enumerate(rows):
        y=(232+84*i) if len(rows)>1 else 249
        size=min(58 if i or kind=='lesson' else 51,595//max(len(text),1))
        anchor=fr'\an5\pos(360,{y})\fs{size}\b1'
        if kind=='banter':
            normal=r'\1c&HE9F6FF&\3c&H293CB7&\4c&H202974&\bord3.2\xshad2\yshad3'
            if i:
                wave=''.join(tag(fr'\fscx35\fscy35\1a&HFF&\t({int(j*170/max(1,len(text)-1))},{int(j*170/max(1,len(text)-1))+115},\1a&H00&\fscx110\fscy110)\t({int(j*170/max(1,len(text)-1))+115},{int(j*170/max(1,len(text)-1))+210},\fscx100\fscy100)')+ass_text(ch) for j,ch in enumerate(text))
                out.append(event(0,plan['duration'],'Title',tag(anchor+normal+r'\i1')+wave,3));continue
        elif kind=='lesson':
            normal=r'\1c&H91F7FF&\3c&H141916&\bord4\shad2\blur0.3'
            glow=r'\1c&HFFFFFF&\3c&HAFFAFF&\bord7\blur9\fad(45,220)'
            out.append(event(0,min(420,plan['duration']),'Title',tag(anchor+glow)+ass_text(text),4))
            normal+=r'\fad(100,0)'
        else:
            normal=(r'\1c&HFFFFFF&\3c&H2B2924&\bord2.5\shad1.5' if i==0 else r'\i1\1c&HFFFFFF&\3c&H413626&\4c&HBA8D48&\bord2.4\xshad2\yshad3')
            normal+=r'\fad(150,0)\fscx88\t(0,260,\fscx100)'
        out.append(event(0,plan['duration'],'Title',tag(anchor+normal)+ass_text(text),3))
    return ''.join(out)

def inline_events(plan,idx,cue,event,tag):
    a,b,text=cue
    pop=next((n for n in plan['nodes'] if n['enabled'] and n['type']=='pop' and len(n['labels'])==1 and n['first']<=idx<=n['last']),None)
    if not pop:return None
    from pipeline.stage03_media import caption_x
    hits=pop.get('beats') or beats(plan,pop)
    pos=tag(fr"\pos({caption_x(text,True)},{round(plan['subtitleY']*4)})")
    if not hits or not a<=hits[0][0]<b or hits[0][1] not in text:return event(a,b,'Caption',pos+ass_text(text))
    at,term=hits[0];left,right=text.split(term,1)
    style=r'\1c&H89F5FF&\b1\fs45'
    if plan['profile']=='question':style+=r'\1c&H97D2FF&'
    body=pos+ass_text(left)+tag(style)+ass_text(term)+tag(r'\rCaption')+ass_text(right)
    output=event(a,at,'Caption',pos+ass_text(text)) if a<at else ''
    if plan['profile']=='banter' and pop.get('role')=='echo':
        pulse=pos+ass_text(left)+tag(style+r'\3c&H7C75EE&\4c&HB0D07E&\bord1.2\xshad3\yshad0')+ass_text(term)+tag(r'\rCaption')+ass_text(right)
        stop=min(b,at+140);output+=event(at,stop,'Caption',pulse);at=stop
    return output+(event(at,b,'Caption',body) if at<b else '')
