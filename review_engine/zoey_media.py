"""Compositing the reviewed SOP. Layout uses one 720 × 1280 design coordinate system."""
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path
import numpy as np
from . import reference_styles as styles
from . import face_protection
from . import text_design
from . import visual_language as visual
from . import visual_motion
from . import guest_sticker
from . import diagram_layout
from PIL import Image

from pipeline import stage03_media as base
from pipeline.canvas_layout import Layout
from pipeline.render import stamp
from .zoey_timeline import beats, dialogue, SOUND_DIR

def active(plan):
    return [n for n in plan['nodes'] if n['enabled']]

def clamp(n,low,high):return max(low,min(n,high))

def fit_text_groups(plan):
    """Size or stack independent emphasis phrases without colliding with each other."""
    if not plan.get('visualLanguage'):return
    samples=[s for part in plan.get('faceReview',[]) if part.get('part',0)>=0 for s in part.get('presenterSamples',[])]
    for n in active(plan):
        found=[s for s in samples if n['start']<=s[0]<n['end']]
        if found and n.get('position','auto')=='auto':
            sample=min(found,key=lambda s:abs(s[0]-(n['start']+n['end'])/2));_,x,y,w,h=sample
            n['face']=[round((x+w/2)*720),round((y+h/2)*1280)];n['tracking']='按主讲位置轨迹排布'
        if n['type'] not in ('pop','parallel') or len(n['labels'])<2:continue
        count=len(n['labels']);sizes=[min(53,500/max(1,visual_motion.weight(t))) for t in n['labels']]
        widths=[visual_motion.weight(t)*size for t,size in zip(n['labels'],sizes)]
        stacked=sum(widths)+32*(count-1)>530
        top=365 if plan.get('showTitle') else 200
        if stacked:
            needed=count*64;bottom=n['face'][1]-90
            if bottom-top>=needed:
                first_y=max(top+32,bottom-needed+32)
            else:first_y=min(850-needed,n['face'][1]+120)
            n['textLayouts']=[dict(x=390,y=round(first_y+i*64),size=size,width=width) for i,(size,width) in enumerate(zip(sizes,widths))]
        else:
            total=sum(widths)+32*(count-1);left=390-total/2
            y=clamp(n['face'][1]-115,top+32,690);layouts=[]
            for width,size in zip(widths,sizes):
                layouts.append(dict(x=round(left+width/2),y=round(y),size=size,width=width));left+=width+32
            n['textLayouts']=layouts

def locate(plan,cache):
    from pipeline.media_inputs import working_source
    samples={}
    def source_at(t):
        for r in plan['ranges']:
            delta=t-r['targetStart']
            if 0<=delta<r['sourceEnd']-r['sourceStart']:return r['sourceStart']+delta
        return plan['ranges'][-1]['sourceEnd']-1
    for n in active(plan):
        n['beats']=beats(plan,n)
        if len(n['labels'])==1 and n['type'] in ('money','glow','check','cross','typewriter'):
            tokens=[w for group in plan['speech'] for w in group]
            at=n['beats'][0][0];remaining=len(n['labels'][0]);end=at
            for x,y,word in tokens:
                if x<at:continue
                remaining-=len(word);end=y
                if remaining<=0:break
            n['textEnd']=min(n['end'],end)
        times=sorted({n['start'],(n['start']+n['end'])//2,*[a for a,_ in n['beats']]})
        for t in times:samples[t]=source_at(t)
    values={}
    if samples:
        cache.mkdir(exist_ok=True,parents=True)
        dbfile=cache/(plan.get('mediaPreparation',{}).get('source',plan.get('colorConversion',{}).get('source',plan['source']))['edge_sha256']+'.json')
        if dbfile.is_file():values=json.loads(dbfile.read_text())
        missing=[str(a) for a in sorted(set(samples.values())) if str(a) not in values]
        binary=Path(__file__).with_name('landmarks')
        if missing and binary.is_file():
            try:response=subprocess.run([str(binary),working_source(plan),*missing],capture_output=True,timeout=90)
            except (OSError,subprocess.TimeoutExpired):response=None
            if response and response.returncode==0:
                values.update(json.loads(response.stdout));dbfile.write_text(json.dumps(values))
    for n in active(plan):
        mid=(n['start']+n['end'])//2
        marks=values.get(str(samples[mid]),{})
        face=marks.get('face') or values.get(str(samples[n['start']]),{}).get('face')
        fx,fy=(face or [.5,.33])[:2]
        n['face']=[round(720*fx),round(1280*fy)]
        indexes=n['beats'] or [(n['start'],'')]
        measured=[values.get(str(samples[t]),{}).get('hand') for t,_ in indexes]
        n['tracking']='手势采样' if any(measured) else ('已定位人脸' if face else '参考位置待核对')
        manual={'left':.36,'right':.70,'center':.53}.get(n['position'])
        if manual is not None:
            n['face'][0]=int(manual*720);n['tracking']='人工指定位置'
        # Keep cards above the bottom warning and clear of the speaker's pointing hand.
        hand=next((v for v in measured if v),None)
        side=manual if manual is not None else (.64 if (hand or [fx])[0]<.50 else .47)
        n['cardX']=int(clamp(side*720,331,424))
        n['cardY']=int(clamp((fy+.39)*1280,830,866))
        n['points']=[]
        for i,(t,label) in enumerate(indexes):
            pos=i/max(1,len(indexes)-1)
            x=178+pos*400 if len(indexes)>1 else 360
            y=clamp((fy-.12)*1280,292,585)
            if n['type']=='link' and measured[i] and manual is None:
                hx,hy=measured[i]
                x=.65*x+.35*hx*720;y=clamp(hy*1280+85,445,690)
            if n['type']=='link' and any(w in label for w in ('月','盈亏圆缺')):y=clamp((fy+.21)*1280,500,735)
            if manual is not None:x+= (manual-.53)*320
            x=clamp(x,185,570)
            if n['points']:x=max(x,n['points'][-1][0]+100)
            n['points'].append([round(min(x,619)),round(y)])
    return plan

def _event(a,b,style,body,layer=2):
    return f'Dialogue: {layer},{stamp(a/1000,True)},{stamp(b/1000,True)},{style},,0,0,0,,{body}\n'

event=_event

def tag(s):return '{'+s+'}'

def draw(path,color,opacity=0):
    return tag(r'\an7\pos(0,0)\p1\bord0\shad0\1c&H'+color+r'&\1a&H'+f'{opacity:02X}'+'&')+path

def box(x,y,w,h):
    return 'm %d %d l %d %d %d %d %d %d'% (x,y,x+w,y,x+w,y+h,x,y+h)

def line_path(x,y,xx,yy,width):
    dx,dy=xx-x,yy-y
    length=max(1,math.hypot(dx,dy));nx=-dy/length*width/2;ny=dx/length*width/2
    return 'm %d %d l %d %d %d %d %d %d'%(x+nx,y+ny,xx+nx,yy+ny,xx-nx,yy-ny,x-nx,y-ny)

def text_at(x,y,txt,size,color='FFFFFF',bold=False):
    return tag(r'\an5\pos('+f'{x},{y}'+r')\fs'+str(size)+r'\b'+str(int(bold))+r'\1c&H'+color+'&')+base.ass_text(txt)

def opening_parts(n,title):
    return ('？' if n['decoration']=='question' else '✦' if n['decoration']=='sticker' else '')

def graphical(plan,n):
    event=Layout(plan).event(_event,node=n)
    kind=n['type'];a,b=n['start'],n.get('displayEnd',n['end']);out=[]
    if plan.get('visualLanguage') and (kind in visual.NEW_TYPES or kind=='callout'):
        return visual_motion.graphics(plan,n,event,tag,draw,line_path)
    if kind=='opening':
        text=opening_parts(n,plan['showTitle'])
        if text:
            x,y=n['face']
            if n['decoration']=='question':x=clamp(x+85,170,630);y=clamp(y-52,220,650)
            out.append(event(a,b,'Accent',text_at(x,y,text,92,'A6EEFF',True)))
    if kind=='pop' and len(n['beats'])>=2:
        for i,(t,word) in enumerate(n['beats']):
            layout=n.get('textLayouts',[{}]*len(n['beats']))[i]
            x,y=layout.get('x',n['points'][i][0]),layout.get('y',n['points'][i][1]);size=layout.get('size',53)
            out.append(event(t,b,'Accent',tag(r'\an5\move('+f'{x},{y+25},{x},{y},0,300'+r')\fs'+str(size)+r'\b1\fad(65,75)')+base.ass_text(word)))
    if kind=='callout' and n['beats']:
        t,word=n['beats'][0]
        x=int(clamp(n['face'][0],205,505));y=int(clamp(n['face'][1]-128,350,528))
        body=tag(r'\an5\move('+f'{x},{y+20},{x},{y},0,165'+r')\fs55\b1\bord2\3c&H223839&\1c&H89F5FF&\fad(65,85)')+base.ass_text(word)
        if plan.get('textDesign'):
            motion=tag(r'\an5\move('+f'{x},{y+70},{x},{y},0,145'+r')\fs55\b1\bord1.4\shad2\3c&H223839&\1c&H89F5FF&\fscy150\blur3\t(0,185,\blur0.3\fscy100)')
            body=motion+base.ass_text(word)
        out.append(event(t,b,'Accent',body))
    if kind=='link':
        for i,(t,word) in enumerate(n['beats']):
            x,y=n['points'][i]
            if i:
                px,py=n['points'][i-1];prev=n['beats'][i-1][0]
                for j in range(10):
                    u=(j+.05)/10;v=(j+.62)/10
                    path=line_path(px+(x-px)*u,py+(y-py)*u,px+(x-px)*v,py+(y-py)*v,4)
                    out.append(event(min(b-10,prev+int((t-prev)*u)),b,'Risk',draw(path,'9DEEFA'),1))
            symbol=next((sym for w,sym in [('夏','☀'),('太阳','☀'),('秋','❧'),('叶','❧'),('冬','❄'),('雪','❄'),('月','☾')] if w in word),'')
            width=max(96,len(word)*35+28)
            out.append(event(t,b,'Risk',draw(box(x-width/2,y-29,width,58),'404744',45)))
            out.append(event(t,b,'Accent',text_at(x,y,word,34,'89F5FF',True)))
            if symbol:out.append(event(t,b,'Accent',text_at(x,y-62,symbol,54,'89F5FF',True)))
    if kind=='diagram':
        cx,cy=n['cardX'],n['cardY'];stages=n['beats'];width,height=diagram_layout.dimensions(plan);left=cx-width//2
        out.append(event(a,b,'Risk',draw(box(left,cy-height/2,width,height),'E8E8E6',55),1))
        # Illustrate only relations in the quote. No invented quotes, axes or prices.
        count=len(stages)
        for i,layout in enumerate(diagram_layout.labels(plan,n)):
            t,word=stages[i];x=layout['x']
            icon_y=cy-31 if diagram_layout.current(plan) else cy-14
            if i:
                prev=left+round(width*(i-.5)/count)
                out.append(event(t,b,'Risk',draw(line_path(prev,icon_y,x,icon_y,3),'66685B')))
            out.append(event(t,b,'Risk',draw(box(x-9,icon_y-9,18,18),'5C7460')))
            if any(stem in word for stem in ('前高','上影','下破','下跌','突破','上涨')):
                up=any(w in word for w in ('前高','上影','突破','上涨'))
                out.append(event(t,b,'Risk',draw(line_path(x-22,icon_y-12,x+16,icon_y+(-34 if up else 12),4),'545D4B')))
            for line,y in zip(layout['lines'],layout['ys']):
                out.append(event(t,b,'Risk',text_at(x,y,line,layout['size'],'272D27',True)))
    return ''.join(out)

def layers(tmp,plan):
    layout=Layout(plan)
    caption_event=layout.event(event,'caption')
    title_event=layout.event(event,'title')
    base.write_layers(tmp,dict(plan,captions=[]))
    path=tmp/'layers.ass';nodes=active(plan);out=[]
    if plan.get('visualLanguage'):
        # Both risk bars remain in the outer canvas for the new visual-language version.
        original=path.read_text();header=original.partition('Dialogue:')[0]
        risk=[line for line in original.splitlines(True) if line.startswith('Dialogue:') and ',Risk,' in line]
        (tmp/'risk.ass').write_text(header+''.join(risk))
        path.write_text(header)
    inlines={}
    if plan.get('textDesign') and not plan.get('visualLanguage'):
        for i,cue in enumerate(plan['captions']):
            item=text_design.inline_events(plan,i,cue,caption_event,tag)
            if item is not None:inlines[(cue[0],cue[1])]=item
        out.extend(inlines.values())
    for a,b,raw,pop in dialogue(plan):
        if any(l<=a<r for l,r in inlines):continue
        x=base.caption_x(raw,bool(pop));y=round(plan['subtitleY']*4)
        attr=(r'\move('+f'{x},{y+30},{x},{y},0,360'+r')\b1\fscx94\fscy94\t(0,210,\fscx102\fscy102)'
              if pop else r'\pos('+f'{x},{y})')
        if pop and plan.get('textDesign') and plan.get('profile')=='question':
            role=next((n.get('role') for n in nodes if n['type']=='pop' and n['start']<=a<n['end']),None)
            if role=='ask':attr+=r'\frz-8\3c&H865F35&\bord1.5\shad2'
            if role=='reply' and a<6500:attr+=r'\bord3\3c&H4659DE&\blur4\t(60,250,\blur0.3\bord1.3)'
        out.append(caption_event(a,b,'Accent' if pop else 'Caption',tag(attr+(r'\1c&H'+styles.accent(plan,a)+'&' if pop and plan.get('profile') else ''))+base.ass_text(raw)))
    for n in nodes:out.append(graphical(plan,n))
    with path.open('a') as stream:stream.write(''.join(out))
    if plan['showTitle'] and plan.get('visualLanguage'):
        path=tmp/'title.ass'
        path.write_text(path.read_text().partition('Dialogue:')[0]+visual_motion.titles(plan,title_event,tag))
    elif plan['showTitle'] and plan.get('textDesign'):
        path=tmp/'title.ass'
        path.write_text(path.read_text().partition('Dialogue:')[0]+text_design.title_events(plan,title_event,tag))
    elif plan['showTitle'] and plan.get('profile'):
        title_file=tmp/'title.ass'
        fill,stroke=styles.TITLE_INK[plan['profile']]
        title_file.write_text(title_file.read_text().replace(r'\pos(360,268)\b1',r'\pos(360,268)\b1\bord2.4\shad2\fad(120,0)\1c&H'+fill+r'&\3c&H'+stroke+'&'))
    # Title stays outside the scaled group. Add subtle pale glow only at the opening.
    if plan['showTitle'] and not plan.get('visualLanguage') and not plan.get('profile') and any(n['type']=='opening' for n in nodes):
        opening=next(n for n in nodes if n['type']=='opening')
        title=base.ass_text(plan['title'])
        with (tmp/'title.ass').open('a') as f:
            f.write(title_event(opening['start'],opening['end'],'Title',tag(r'\pos(360,268)\b1\bord3\blur5\3c&HABDDF8&\fad(140,180)')+r'\N'.join(title[i:i+15] for i in range(0,len(title),15)),1))

def sound_file(kind,folder,refs):
    ref=refs.get(kind)
    path=folder/(kind+'.wav')
    if ref:
        src=SOUND_DIR/(ref+'.wav')
        if not src.is_file():raise ValueError('此版绑定的音效文件缺失，请重新绑定')
        return src
    if path.is_file():return path
    if kind=='pop':base.write_ding(path);return path
    if kind!='focus':
        from .visual_sound import synthesize
        synthesize(kind,path);return path
    sr=48000;t=np.arange(round(sr*.24))/sr
    rng=np.random.default_rng(37)
    sig=.26*np.exp(-t*38)*(np.sin(2*np.pi*850*t)+.45*np.sin(2*np.pi*2000*t))+.18*rng.normal(size=len(t))*np.exp(-t*120)
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,sr,0,'NONE','not compressed'));f.writeframes((sig.clip(-1,1)*30000).astype('<i2').tobytes())
    return path

def mask_image(tmp,n,w,h,strength):
    x,y=n['face'];yy,xx=np.ogrid[:h,:w]
    radius=np.sqrt(((xx/w-x/720)/.35)**2+((yy/h-y/1280-.095)/.36)**2)
    alpha=(np.clip((radius-.62)/.78,0,1)*strength).astype('uint8')
    im=Image.new('RGBA',(w,h));im.putalpha(Image.fromarray(alpha));path=tmp/f"focus-{n['first']}.png";im.save(path);return path

def render(folder,plan):
    from pipeline.media_inputs import prepare
    from . import font_resources
    font_dir=font_resources.prepare(folder,plan)
    src=prepare(folder,plan);w,h,fps,meta=base.media_shape(src)
    layout=Layout(plan)
    if w>=h and not layout.wide:raise ValueError('请先选择横屏素材的成片方式')
    tags=[]
    for flag,attr in [('-color_primaries','color_primaries'),('-color_trc','transfer_characteristics'),('-colorspace','matrix_coefficients')]:
        v={'BT.709':'bt709','BT.601 NTSC':'smpte170m','BT.601 PAL':'bt470bg','BT.2020':'bt2020'}.get(getattr(meta,attr,None))
        if v:tags.extend([flag,'bt2020nc' if v=='bt2020' and flag=='-colorspace' else v])
    if meta.color_range in ('Full','Limited'):tags+=['-color_range','pc' if meta.color_range=='Full' else 'tv']
    if all(getattr(meta,k,None)=='BT.709' for k in ('color_primaries','transfer_characteristics','matrix_coefficients')):
        # Preserve both container and H.264 VUI metadata; this does not change pixels.
        tags+=['-bsf:v','h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1']
    plan['encodingColorTags']=list(tags)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp=Path(temp)
        if font_dir:(tmp/'fonts').symlink_to(font_dir.resolve(),target_is_directory=True)
        font_filter=':fontsdir=fonts' if font_dir else ''
        parts=[]
        for i,r in enumerate(plan['ranges']):
            length=(r['sourceEnd']-r['sourceStart'])/1000;name=f'part{i}.mkv'
            fade=base.splice_fade_filter(i,len(plan['ranges']),length)
            audio_args=['-af',fade] if fade else []
            base.run(['-ss',r['sourceStart']/1000,'-i',src,'-t',length,'-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','ultrafast','-qp','0',*audio_args,'-c:a','pcm_s16le',*tags,name],tmp)
            if plan.get('subject'):
                safe=folder/f'protected-{i}.mp4'
                stats=face_protection.protect(tmp/name,safe,w,h,fps,i,r['targetStart'],plan,tags)
                plan.setdefault('faceReview',[]).append(stats)
                private=f'joined{i}.mkv'
                base.run(['-i',safe,'-i',name,'-map','0:v:0','-map','1:a:0','-c','copy',private],tmp)
                name=private
            parts.append(f"file '{name}'\nduration {length:.3f}\n")
        fit_text_groups(plan)
        visual.reading_holds(plan)
        layers(tmp,plan)
        (tmp/'parts.txt').write_text(''.join(parts))
        args=['-f','concat','-safe','1','-i','parts.txt']
        graph=[];v='[0:v]';snd='[0:a]';index=1;counter=0
        def unique():
            nonlocal counter
            counter+=1;return f'[v{counter}]'
        def chain(inp,filters):
            out=unique();graph.append(inp+filters+out);return out
        def duplicate(inp):
            x,y=unique(),unique();graph.append(inp+'split=2'+x+y);return x,y
        def gate(n):
            return f"gte(t,{n['start']/1000})*lt(t,{n['end']/1000})"
        for track in guest_sticker.prepare(folder,plan,w,h):
            args+=['-i',folder/track['file']]
            x=guest_sticker.coordinate(track['points'],1,w);y=guest_sticker.coordinate(track['points'],2,h)
            v=chain(v+f'[{index}:v]',f"overlay=x='{x}':y='{y}':enable='{gate(track)}'")
            index+=1
        nodes=active(plan)
        for n in nodes:
            if n['type']=='opening':
                duration=n['end']/1000
                # Fixed frame rate, one output per input frame; ease back to original size at exit.
                v=chain(v,f"zoompan=z='1+0.045*max(0,sin(PI*min(1,on/{max(1,duration*fps)})))':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps},setsar=1,vignette=angle=PI/7:enable='{gate(n)}'")
            if n['type']=='question':
                v=chain(v,f"vignette=angle=PI/6:enable='{gate(n)}'")
            if n['type']=='focus' and not plan.get('subject'):
                args+=['-i',mask_image(tmp,n,w,h,styles.spotlight(plan))]
                v=chain(v+f'[{index}:v]',f"overlay=enable='{gate(n)}'");index+=1
            if n['type']=='reaction':
                asset=folder.parent/'reaction-media'/(plan['reactionAsset']+'.mp4')
                if plan.get('subject'):
                    private=folder/'protected-reaction.mp4'
                    rw,rh,rfps=512,288,None
                    from pymediainfo import MediaInfo
                    vmeta=MediaInfo.parse(str(asset)).video_tracks[0]
                    rw,rh,rfps=int(vmeta.width),int(vmeta.height),float(vmeta.frame_rate)
                    if not any(s['part']==-1 for s in plan.get('faceReview',[])):
                        plan['faceReview'].append(face_protection.protect(asset,private,rw,rh,rfps,-1,0,plan,[],True))
                    asset=private
                args+=['-i',asset]
                pip=chain(f'[{index}:v]',f"trim=duration=2.07,setpts=PTS-STARTPTS+{n['start']/1000}/TB,scale={round(w*.62*720/layout.w/2)*2}:-2")
                v=chain(v+pip,f"overlay=x=(W-w)/2:y=H*.41:eof_action=pass:repeatlast=0:enable='{gate(n)}'")
                index+=1
            if n['type']=='diagram':
                main,area=duplicate(v)
                card_width,card_height=diagram_layout.dimensions(plan)
                px,py,_,_=layout.panel(n,card_width,card_height)
                cw=int(card_width*w/layout.w)//2*2;ch=int(card_height*h/1280)//2*2
                x=round(px*w/layout.w);y=round(py*h/1280)
                glass=chain(area,f'crop={cw}:{ch}:{x}:{y},gblur=sigma=7')
                v=chain(main+glass,f"overlay={x}:{y}:enable='{gate(n)}'")
        v=chain(v,'ass=layers.ass'+font_filter)
        sfx=[]
        for n in nodes:
            if n['type'] in ('shrink','shake'):
                normal,scaled=duplicate(v)
                if plan.get('sceneMotion'):
                    from .scene_motion import preview_filter
                    scaled=chain(scaled,preview_filter(n,w,h,layout.w))
                elif n['type']=='shake' or plan.get('visualLanguage'):
                    phase=f"(t-{n['start']/1000})*2*PI*{n.get('shakeHz',3.6)}"
                    scaled=chain(scaled,f"scale=trunc(iw*1.035/2)*2:trunc(ih*1.035/2)*2,rotate='{n.get('shakeDegrees',.2865)*math.pi/180}*sin({phase})',crop={w}:{h}:'(iw-ow)/2+2*sin({phase})':'(ih-oh)/2+2*cos({phase})'")
                if not plan.get('sceneMotion'):scaled=chain(scaled,f'scale=trunc(iw*{n.get('scale',.8)}/2)*2:trunc(ih*{n.get('scale',.8)}/2)*2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black')
                v=chain(normal+scaled,f"overlay=enable='{gate(n)}'")
                snd=chain(snd,f"highpass=f=550:enable='{gate(n)}',lowpass=f=2400:enable='{gate(n)}'")
            if not plan.get('visualLanguage') and n['type'] in ('pop','focus'):
                start=n['beats'][0][0] if n['type']=='pop' and n['beats'] else n['start']
                limit=min((n['end']-start)/1000,.65)
                args+=['-i',sound_file(n['type'],tmp,plan['sounds'])]
                sfx.append(chain(f'[{index}:a]',f'atrim=duration={limit},afade=t=out:st={max(0,limit-.06)}:d=.06,adelay={start}:all=1'.replace('d=.06','d=0.06')))
                index+=1
        if plan.get('visualLanguage'):
            plan['soundEvents']=visual.sound_events(plan)
            for cue in plan['soundEvents']:
                args+=['-i',sound_file(cue['kind'],tmp,plan['sounds'])]
                length=(cue['end']-cue['start'])/1000
                sfx.append(chain(f'[{index}:a]',f"atrim=duration={length},volume={cue['gain']},afade=t=out:st={max(0,length-.06)}:d=0.06,adelay={cue['start']}:all=1"));index+=1
            v=chain(v,'ass=risk.ass'+font_filter)
        if sfx:snd=chain(snd+''.join(sfx),f'amix=inputs={1+len(sfx)}:duration=first:normalize=0')
        if plan['showTitle']:v=chain(v,'ass=title.ass'+font_filter)
        base.run(args+['-filter_complex_threads',2,'-filter_complex',';'.join(graph),'-map',v,'-map',snd if snd!='[0:a]' else '0:a:0','-t',plan['duration']/1000,'-c:v','libx264','-preset','veryfast','-crf',18,'-pix_fmt','yuv420p',*tags,'-c:a','aac','-b:a','160k','-movflags','+faststart','preview.mp4'],tmp)
        result=tmp/'preview.mp4';rw,rh,_,out=base.media_shape(result)
        if (w,h)!=(rw,rh) or abs(float(out.duration)-plan['duration'])>max(110,2000/fps):raise ValueError('渲染时长或画幅不一致')
        base.run(['-i',result,'-map','0:v','-map','0:a','-f','null','-'],tmp)
        result.replace(folder/'preview.mp4')
