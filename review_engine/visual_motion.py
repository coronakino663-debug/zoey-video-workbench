"""Visible entrances, holds and exits; vector stickers and live text, not flattened screenshots."""
import math
from pipeline.stage03_media import ass_text
from .visual_language import TEXT_TYPES

YELLOW='89F5FF'
EMPHASIS_REVISION='zoey-emphasis-no-outline-20261125-v1'
def clamp(n,a,b):return max(a,min(b,n))
def weight(text):return sum(.55 if c.isascii() else 1 for c in text)

def graphics(plan,n,event,tag,draw,line_path):
    k=n['type'];a,b=n['start'],n.get('displayEnd',n.get('textEnd',n['end']));hits=n.get('beats',[]);out=[]
    e=n.get('timing',{}).get('enterMs',320);fade=min(100,(b-a)//5)
    def emit(start,stop,body,style='Accent',layer=4):
        if stop>start:out.append(event(start,stop,style,body,layer))
    def anchor(x,y,size):return fr'\an5\pos({round(x)},{round(y)})\fs{size}\b1'
    def decorated(text,start,stop,x,y,size,colour=YELLOW,stroke='24302A',motion='',angle=0):
        # Ordinary emphasis follows the dialogue template. Sticker silhouettes
        # and expressive burst lettering have separate decorative styling.
        plain=plan.get('emphasisStyle')==EMPHASIS_REVISION and k!='burst'
        border,shadow=(0,2) if plain else (2,1.5)
        common=anchor(x,y,size)+fr'\1c&H{colour}&\3c&H{stroke}&\bord{border}\shad{shadow}\frz{angle}\fad(45,{fade})'+motion
        emit(start,stop,tag(common)+ass_text(text))
    def symbol(text,start,stop,x,y,size,colour,motion='',layer=1):
        # Depth outline and highlight make a sticker silhouette clear on real footage.
        common=anchor(x,y,size)+fr'\1c&H{colour}&\3c&HFFFFFF&\4c&H303030&\bord3\xshad3\yshad4\fad(45,{fade})'+motion
        emit(start,stop,tag(common)+ass_text(text),layer=layer)
    y=round(plan['subtitleY']*4)
    if k=='question':
        x=clamp(n['face'][0]+135,165,610);qy=clamp(n['face'][1]+160,390,y-30)
        symbol('？',a,b,x,qy,126,'4955F0',fr'\frz-11\fscx145\fscy145\t(0,{e},\fscx100\fscy100)',0)
    elif k in ('check','cross') and hits:
        start,text=hits[0];size=min(52,450/max(1,weight(text)));width=weight(text)*size
        x=max(385,155+width/2);sx=x-width/2-28
        if k=='cross':
            # The cross is behind exactly the selected phrase, never in an unrelated corner.
            sx=x
            symbol('×',start,b,sx,y,94,'5359EB',fr'\1a&H58&\fscx135\fscy135\t(0,230,\fscx100\fscy100)',1)
            decorated(text,start,b,x,y,size,motion=r'\fscx88\fscy88\t(0,190,\fscx108\fscy108)\t(190,310,\fscx100\fscy100)')
        else:
            symbol('✓',start,b,sx,y,63,'78D987',r'\fscx35\fscy35\t(0,180,\fscx110\fscy110)\t(180,290,\fscx100\fscy100)',2)
            decorated(text,min(b-1,start+65),b,x,y,size,motion=r'\blur3\fscx85\t(0,240,\blur0\fscx100)')
    elif k=='money' and hits:
        start,text=hits[0];size=min(58,510/max(1,weight(text)))
        motion=fr'\an5\move(390,{y-58},390,{y},0,{e})\fs{size}\b1\1c&H{YELLOW}&\shad2\frx65\blur3\t(0,{e},\frx0\blur0)\fad(35,{fade})'
        emit(start,b,tag(motion)+ass_text(text))
    elif k=='glow' and hits:
        start,text=hits[0];size=min(57,530/max(1,weight(text)));duration=b-start
        reveal=min(460,max(200,duration//3));base=anchor(390,y,size)
        # A distinct luminous layer persists long enough to be visible before settling.
        emit(start,min(b,start+reveal+150),tag(base+fr'\1c&HFFFFFF&\3c&H{YELLOW}&\bord11\blur13\fscx112\fscy112\t(0,{reveal},\bord2\blur1\fscx100\fscy100)\fad(35,150)')+ass_text(text),layer=5)
        emit(start,b,tag(base+fr'\1c&H{YELLOW}&\b1\blur5\t(0,{reveal},\blur0)\fad(35,{fade})')+ass_text(text),layer=4)
    elif k in ('parallel','typewriter'):
        if k=='parallel':
            for i,(start,text) in enumerate(hits):
                layout=n.get('textLayouts',[{}]*len(hits))[i]
                x=layout.get('x',190+i*390/max(1,len(hits)-1));py=layout.get('y',clamp(n['face'][1]-115,365,635))
                size=layout.get('size',min(50,(170 if len(hits)==3 else 240)/max(1,weight(text))))
                motion=fr'\an5\move({x+55},{py},{x},{py},0,{e})\fs{size}\b1\1c&H{YELLOW}&\blur6\t(0,{e},\blur0)\fad(45,{fade})'
                emit(start,b,tag(motion)+ass_text(text))
        elif hits:
            start,text=hits[0];size=min(52,510/max(1,weight(text)));left=390-weight(text)*size/2
            span=min(850,max(180,(b-start)*.5));x=left
            for j,ch in enumerate(text):
                cw=weight(ch)*size;t=start+round(j*span/max(1,len(text)))
                decorated(ch,t,b,x+cw/2,y,size,motion=r'\fad(0,70)');x+=cw
                stop=min(b,t+round(span/max(1,len(text))))
                emit(t,stop,tag(anchor(x+3,y,size)+fr'\1c&H{YELLOW}&\bord0\shad0')+'│',layer=3)
    elif k=='burst' and hits:
        start,text=hits[0];fx,fy=n['face'];rx=clamp(fx,270,480);ry=clamp(fy,460,700)
        for j in range(13):
            angle=2*math.pi*j/13
            x=rx+math.cos(angle)*128;yy=ry+math.sin(angle)*135
            ex=rx+math.cos(angle)*185;ey=ry+math.sin(angle)*190
            if min(x,ex)<125 or min(yy,ey)<350 or max(yy,ey)>920:continue
            emit(start,min(b,start+1100),draw(line_path(x,yy,ex,ey,2.5),'FFFFFF',40),style='Risk',layer=1)
        placements=[(-135,-100,-14),(130,-115,13),(-150,30,9),(145,45,-11),(0,-155,-4)]
        for i,(dx,dy,angle) in enumerate(placements):
            t=start+100+i*135
            px=clamp(rx+dx,175,620);py=clamp(ry+dy,370,920)
            decorated(text,t,b,px,py,36,'F2F7FF','6F60CB',r'\fscx15\fscy15\t(0,180,\fscx112\fscy112)\t(180,300,\fscx100\fscy100)',angle)
    elif k=='callout' and hits:
        start,text=hits[0];x=clamp(n['face'][0],230,490);py=clamp(n['face'][1]-120,355,590);size=min(62,500/max(1,weight(text)))
        border=0 if plan.get('emphasisStyle')==EMPHASIS_REVISION else 2
        # Move continuously through overshoot; separate events meet at identical positions.
        for t,stop,from_y,to_y,scale,target,blur in [(start,start+180,65,-18,125,106,4),(start+180,start+320,-18,0,106,100,1),(start+320,b,0,0,100,100,0)]:
            duration=min(b,stop)-t
            if duration<=0:continue
            motion=fr'\an5\move({x},{py+from_y},{x},{py+to_y},0,{duration})\fs{size}\b1\1c&H{YELLOW}&\3c&H24302A&\bord{border}\shad2\blur{blur}\fscx{scale}\fscy{scale}\t(0,{duration},\blur0\fscx{target}\fscy{target})'
            emit(t,min(b,stop),tag(motion)+ass_text(text))
    return ''.join(out)

def titles(plan,event,tag):
    from .text_design import lines
    style=plan.get('titleStyle','gold')
    rows=lines(plan['title'],'question');out=[]
    for i,text in enumerate(rows):
        y=232+84*i if len(rows)>1 else 249
        size=min(59,580/max(1,weight(text)))
        pos=fr'\an5\pos(360,{y})\fs{size}\b1'
        if style=='question-answer':
            fill,stroke,shadow=('FFFFFF','BA783A','765224') if i==0 else ('EFDBFF','9F568E','67305C')
        else:fill,stroke,shadow=YELLOW,'19241F','111B14'
        body=pos+fr'\1c&H{fill}&\3c&H{stroke}&\4c&H{shadow}&\bord3\xshad2\yshad4\fad(80,0)'
        if i:
            body+=r'\fscx88\fscy88\t(70,280,\fscx106\fscy106)\t(280,400,\fscx100\fscy100)'
        out.append(event(0,plan['duration'],'Title',tag(body)+ass_text(text),4))
        if style in ('gold','gold-native'):
            glow=pos+fr'\1c&HFFFFFF&\3c&H{YELLOW}&\bord9\blur13\t(0,420,\bord2\blur0.4)\fad(35,160)'
            out.append(event(0,min(560,plan['duration']),'Title',tag(glow)+ass_text(text),5))
        mark='？' if style=='question-answer' and i==0 else '×' if style=='question-answer' else '！'
        x=clamp(360+weight(text)*size/2+25,150,665)
        out.append(event(80,plan['duration'],'Title',tag(fr'\an5\pos({x},{y})\fs{size+5}\b1\1c&H5362EC&\3c&HFFFFFF&\bord2\frz-9\fscx145\fscy145\t(0,280,\fscx100\fscy100)')+mark,3))
    return ''.join(out)
