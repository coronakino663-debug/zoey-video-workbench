from pipeline.jianying_names import file_stem, label_main_media, video_title
"""Editable Jianying counterpart to the seven-design preview. No flattened visual tracks."""
import json
import math
from . import reference_styles as styles
from . import text_design
from . import visual_language as visual
from . import native_visual
from . import font_resources
from . import scene_motion
from . import typography
from . import diagram_layout
from . import native_diagram
from . import native_title
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import pyJianYingDraft as d
from pyJianYingDraft import assets
from pipeline.workflow import fingerprint
from pipeline.media_inputs import prepare
from pipeline.canvas_layout import Layout
from pipeline.stage03_media import run,media_shape,caption_x,splice_fade_filter
from .zoey_timeline import dialogue
from .zoey_media import active,opening_parts,sound_file

def build(folder,plan):
    source=plan['source']
    if fingerprint(source['path'])!=source:raise ValueError('原片已变化')
    picture=prepare(folder,plan)
    w,h,fps,_=media_shape(picture)
    canvas=Layout(plan)
    text_context=None
    if not math.isclose(fps,round(fps),abs_tol=.001):raise ValueError('当前草稿需要整数帧率')
    script=d.ScriptFile(w,h,round(fps),False)
    tracks={}
    material_roles={}
    def track(name,kind):
        if name not in tracks:tracks[name]=script.append_track(d.TrackSpec(kind,name))
        return tracks[name]
    def tr(a,b):return d.Timerange(a*1000,(b-a)*1000)
    def pos(x,y,s):
        return d.ClipSettings(transform_x=(x/360-1)*s,transform_y=(1-y/640)*s,scale_x=s,scale_y=s)
    nodes=active(plan)
    def scale_node(t):return next((n for n in nodes if n['type'] in ('shrink','shake') and n['start']<=t<n['end']),None)
    def shrink_at(t):
        n=scale_node(t);return n.get('scale',.8) if n else 1
    def shaking(segment,a,b,x=360,y=640):
        n=scale_node(a)
        if not n or not plan.get('visualLanguage'):return
        scale=shrink_at(a)
        for off in sorted({0,max(0,b-a-1),*range(100,b-a,100)}):
            if plan.get('sceneMotion'):
                point=scene_motion.pose(n,a+off,x*canvas.w/720,y,width=canvas.w)
                current=plan['sceneMotion']==scene_motion.REVISION
                offset=scene_motion.native_time(segment,off) if current else off*1000
                angle=-point['angle'] if plan['sceneMotion']=='zoey-scene-motion-20261125-v2' else point['angle']
                segment.add_keyframe(d.KeyframeProperty.rotation,offset,angle)
                segment.add_keyframe(d.KeyframeProperty.position_x,offset,point['x']/(canvas.w/2))
                segment.add_keyframe(d.KeyframeProperty.position_y,offset,-point['y']/640)
                continue
            phase=(a+off-n['start'])/1000*2*math.pi*n.get('shakeHz',1.6)
            angle=n.get('shakeDegrees',.35)*math.sin(phase)
            segment.add_keyframe(d.KeyframeProperty.rotation,off*1000,angle)
            segment.add_keyframe(d.KeyframeProperty.position_x,off*1000,(x/360-1)*scale+2/360*scale*math.sin(phase))
            segment.add_keyframe(d.KeyframeProperty.position_y,off*1000,(1-y/640)*scale+2/640*scale*math.cos(phase))
    def split(a,b,kinds):
        ends={a,b}
        for n in nodes:
            if n['type'] in kinds:ends.update(t for t in (n['start'],n['end']) if a<t<b)
        cuts=sorted(ends);return zip(cuts,cuts[1:])
    video=track('实拍画面',d.TrackType.video)
    voice=track('同期原声',d.TrackType.audio)
    mat=None if plan.get('subject') else d.VideoMaterial(picture)
    source_materials=[]
    for i,r in enumerate(plan['ranges']):
        start,src=r['targetStart'],r['sourceStart'];end=start+r['sourceEnd']-src
        if plan.get('subject'):
            safe=folder/f'protected-{i}.mp4';mat=d.VideoMaterial(str(safe))
            missing=(end-start)*1000-mat.duration
            if 0<missing<=round(1e6/fps)+1000:
                # Hold the final source frame for sub-frame rounding; never stretch speech.
                padded=folder/f'draft-protected-{i}.mp4'
                run(['-i',safe,'-vf',f'tpad=stop_mode=clone:stop_duration={1/fps:.8f}','-an','-c:v','libx264','-crf',18,padded],folder)
                mat=d.VideoMaterial(str(padded))
        source_materials.append(mat)
        sound=folder/f'voice-{start}.wav'
        fade=splice_fade_filter(i,len(plan['ranges']),(end-start)/1000)
        audio_args=['-af',fade] if fade else []
        run(['-ss',src/1000,'-i',source['path'],'-t',(end-start)/1000,'-vn',*audio_args,'-ar',48000,'-c:a','pcm_s16le',sound],folder)
        for a,b in split(start,end,{'opening','shrink','shake','focus','question'}):
            scale=shrink_at(a)
            seg=d.VideoSegment(mat,tr(a,b),source_timerange=tr(a-start,b-start) if plan.get('subject') else tr(src+a-start,src+b-start),volume=0,clip_settings=pos(360,640,scale))
            live=[n for n in nodes if n['start']<=a<n['end']]
            for n in live:
                if n['type']=='opening':
                    seg.add_effect(d.VideoSceneEffectType.暗角)
                    for off,k in [(0,1),((b-a)//2,1.045),(b-a-1,1)]:
                        seg.add_keyframe(d.KeyframeProperty.uniform_scale,off*1000,k*scale)
                if n['type']=='focus' and not plan.get('subject'):seg.add_effect(d.VideoSceneEffectType.聚光灯)
                if n['type']=='question':seg.add_effect(d.VideoSceneEffectType.暗角)
                if n['type']=='shake' and not plan.get('visualLanguage'):
                    for off in range(0,b-a,69):
                        seg.add_keyframe(d.KeyframeProperty.rotation,off*1000,.26*math.sin(off/1000*2*math.pi*3.6))
            shaking(seg,a,b)
            script.add_segment(seg,video)
            audio=d.AudioSegment(str(sound),tr(a,b),source_timerange=tr(a-start,b-start))
            if scale!=1:audio.add_effect(d.AudioSceneEffectType.扩音器)
            script.add_segment(audio,voice)
    if native_diagram.current(plan):
        for number,node in enumerate(nodes):
            if node['type']!='diagram':continue
            width,height=diagram_layout.dimensions(plan)
            for i,r in enumerate(plan['ranges']):
                left=max(node['start'],r['targetStart']);right=min(node['end'],r['targetStart']+r['sourceEnd']-r['sourceStart'])
                for a,b in split(left,right,{'shrink','shake'}) if right>left else []:
                    offset=a-r['targetStart']+(0 if plan.get('subject') else r['sourceStart'])
                    segment=d.VideoSegment(source_materials[i],tr(a,b),source_timerange=tr(offset,offset+b-a),volume=0,clip_settings=pos(360,640,shrink_at(a)))
                    segment.add_effect(d.VideoSceneEffectType.模糊,[15])
                    cx,cy=canvas.point(node['cardX'],node['cardY'],node=node)
                    segment.add_mask(d.MaskType.矩形,center_x=(cx-canvas.w/2)*w/canvas.w,center_y=(640-cy)*h/1280,size=height/1280,rect_width=width/canvas.w)
                    shaking(segment,a,b)
                    script.add_segment(segment,track(f'图解{number+1} · 磨砂区域',d.TrackType.video))
            for layer in native_diagram.assets(folder,plan,node,number,w,h):
                for a,b in split(layer['start'],layer['end'],{'shrink','shake'}):
                    segment=d.VideoSegment(d.VideoMaterial(str(folder/layer['file'])),tr(a,b),volume=0,clip_settings=pos(360,640,shrink_at(a)))
                    shaking(segment,a,b)
                    script.add_segment(segment,track(f'图解{number+1} · '+layer['name'],d.TrackType.video))
    for number,sticker in enumerate(plan.get('guestStickerTracks',[])):
        material=d.VideoMaterial(str(folder/sticker['file']),material_name='帅哥贴纸 · 独立透明图片')
        points=sticker['points']
        def center(t):
            for left,right in zip(points,points[1:]):
                if t<=right[0]:
                    q=max(0,min(1,(t-left[0])/max(1,right[0]-left[0])))
                    return [left[i]+(right[i]-left[i])*q for i in (1,2)]
            return points[-1][1:]
        for a,b in split(sticker['start'],sticker['end'],{'opening','shrink','shake'}):
            seg=d.VideoSegment(material,tr(a,b),volume=0)
            times=sorted({a,b-1,*[t for t,_,_ in points if a<t<b],*range(a,b,100)})
            opening=next((n for n in nodes if n['type']=='opening' and n['start']<=a<n['end']),None)
            for t in times:
                x,y=center(t);scale=shrink_at(t);angle=dx=dy=0
                if opening:
                    q=(t-opening['start'])/max(1,opening['end']-opening['start'])
                    scale*=1+.045*(1-abs(2*q-1))
                shaking_node=scale_node(t)
                if shaking_node and plan.get('visualLanguage'):
                    phase=(t-shaking_node['start'])/1000*2*math.pi*shaking_node.get('shakeHz',1.6)
                    angle=shaking_node.get('shakeDegrees',.35)*math.sin(phase)
                    dx=2/360*scale*math.sin(phase);dy=2/640*scale*math.cos(phase)
                off=(t-a)*1000
                if shaking_node and plan.get('sceneMotion'):
                    point=scene_motion.pose(shaking_node,t,x*canvas.w,y*1280,width=canvas.w)
                    px,py=point['x']/(canvas.w/2),-point['y']/640
                    angle=-point['angle'] if plan['sceneMotion']=='zoey-scene-motion-20261125-v2' else point['angle']
                else:px,py=(x*2-1)*scale+dx,(1-y*2)*scale+dy
                seg.add_keyframe(d.KeyframeProperty.position_x,off,px)
                seg.add_keyframe(d.KeyframeProperty.position_y,off,py)
                seg.add_keyframe(d.KeyframeProperty.uniform_scale,off,scale)
                seg.add_keyframe(d.KeyframeProperty.rotation,off,angle)
            script.add_segment(seg,track(f'旁人保护 · 帅哥贴纸 {number+1}',d.TrackType.video))
    def txt(name,text,a,b,x,y,size=10,color=(1,1,1),bold=False,bg=None,vertical=False,pop=False,group=True,alpha=.90,animation=None,rotation=0,shrink_intro=False,font_role='accent',shadow_enabled=True,effect=None):
        if b<=a:return
        role='caption' if name=='对白字幕' else 'left-risk' if name=='左侧风险提示' else 'bottom-risk' if name=='底部风险提示' else 'title' if name.startswith('已选标题') else 'scene'
        x,y=canvas.normalized(x,y,role,text_context)
        for l,r in split(a,b,{'shrink','shake'} if group else set()):
            scale=shrink_at(l) if group else 1
            font={'caption':d.FontType.三极榜楷简体,'accent':d.FontType.烟波宋}.get(font_role) if plan.get('fonts') else None
            calibrated=typography.calibrated(plan)
            shadow=d.TextShadow(alpha=.5,diffuse=0,distance=2,angle=-45) if calibrated else d.TextShadow()
            segment=d.TextSegment(text,tr(l,r),font=font,style=d.TextStyle(size=typography.native_size(plan,font_role,size),color=color,bold=bold,align=1,vertical=vertical,alpha=alpha),
                clip_settings=pos(x,y,scale),shadow=shadow if not bg and shadow_enabled else None,
                background=d.TextBackground(color=bg,alpha=.50 if calibrated and font_role=='risk' else .70) if bg else None)
            material_roles[segment.material_id]=font_role
            if effect:segment.add_effect(effect)
            if pop and l==a and r-l>1:
                segment.add_keyframe(d.KeyframeProperty.position_y,0,(1-(y+30)/640)*scale)
                segment.add_keyframe(d.KeyframeProperty.position_y,min(360,r-l-1)*1000,(1-y/640)*scale)
            if animation and l==a:segment.add_animation(animation,min(380,r-l)*1000)
            if rotation:segment.add_keyframe(d.KeyframeProperty.rotation,0,rotation)
            if shrink_intro and l==a:
                segment.add_keyframe(d.KeyframeProperty.uniform_scale,0,scale*1.45)
                segment.add_keyframe(d.KeyframeProperty.uniform_scale,min(380,r-l-1)*1000,scale)
            if group:shaking(segment,l,r,x,y)
            script.add_segment(segment,track(name,d.TrackType.text))
    yellow=(1,245/255,137/255)
    def rgb(code):
        return tuple(int(code[i:i+2],16)/255 for i in (4,2,0))
    for a,b,text,pop in dialogue(plan):
        txt('对白字幕',text,a,b,caption_x(text,bool(pop)),4*plan['subtitleY'],11 if pop else 10,rgb(styles.accent(plan,a)) if pop else (1,1,1),bool(pop),pop=bool(pop),font_role='accent' if pop else 'caption')
    for i,n in enumerate(nodes):
        text_context=n
        kind=n['type'];a=n['start'];b=n.get('displayEnd',n['end']);beats=n['beats']
        if kind in ('pop','focus') and not plan.get('visualLanguage'):
            sound=sound_file(kind,folder,plan['sounds'])
            included=folder/(kind+'.wav')
            if sound!=included:shutil.copyfile(sound,included)
            start=beats[0][0] if kind=='pop' and beats else a
            sound_mat=d.AudioMaterial(str(included))
            stop=min(b,start+650,start+sound_mat.duration//1000)
            if stop>start:script.add_segment(d.AudioSegment(sound_mat,tr(start,stop)),track(f'{i+1} · '+('敲声' if kind=='focus' else '叮声'),d.TrackType.audio))
        if kind=='reaction':
            mat_pip=d.VideoMaterial(str(folder/'protected-reaction.mp4' if plan.get('subject') else folder.parent/'reaction-media'/(plan['reactionAsset']+'.mp4')))
            end=min(b,a+2070,a+mat_pip.duration//1000)
            if end>a:
                scale=shrink_at(a)
                pip=d.VideoSegment(mat_pip,tr(a,end),source_timerange=tr(0,end-a),volume=0,
                    clip_settings=pos(360,1280*.41+720*.62*9/32,.62*scale*720/canvas.w))
                script.add_segment(pip,track('反应画中画',d.TrackType.video))
        if plan.get('visualLanguage') and kind in (*visual.NEW_TYPES,'callout'):
            native_visual.node(n,plan,txt)
        if kind=='callout' and beats and not plan.get('visualLanguage'):
            t,word=beats[0];x=max(205,min(505,n['face'][0]));y=max(350,min(528,n['face'][1]-128))
            txt(f'节点{i+1} · 术语花字',word,t,b,x,y,14,yellow,True,pop=True)
        if kind=='opening' and opening_parts(n,plan['showTitle']):
            x,y=n['face'];txt('开场装饰',opening_parts(n,plan['showTitle']),a,b,x if n['decoration']=='sticker' else min(630,x+85),y if n['decoration']=='sticker' else max(220,y-52),20,yellow,True)
        if kind in ('link','pop') and len(beats)>=2:
            for j,(t,word) in enumerate(beats):
                layout=n.get('textLayouts',[{}]*len(beats))[j]
                x,y=layout.get('x',n['points'][j][0]),layout.get('y',n['points'][j][1]);txt(f'节点{i+1} · 词{j+1}',word,t,b,x,y,layout.get('size',48)/4,yellow,True,pop=True)
                if kind=='link':
                    icon=next((sym for k,sym in [('夏','☀'),('秋','❧'),('冬','❄'),('雪','❄'),('月','☾')] if k in word),'')
                    if icon:txt(f'节点{i+1} · 元素{j}',icon,t,b,x,y-60,13,yellow)
                    if j:
                        px,py=n['points'][j-1];prev=beats[j-1][0]
                        for k in range(6):
                            q=(k+1)/7;at=prev+round((t-prev)*q)
                            txt(f'节点{i+1} · 连线{j}-{k}','·',at,b,round(px+(x-px)*q),round(py+(y-py)*q),9,yellow,True)
        if kind=='diagram':
            cx,cy=n['cardX'],n['cardY']
            if diagram_layout.current(plan):
                width,_=diagram_layout.dimensions(plan)
                for j,layout in enumerate(diagram_layout.labels(plan,n)):
                    t,x=layout['at'],layout['x']
                    for k,(line,y) in enumerate(zip(layout['lines'],layout['ys'])):
                        bound=plan.get('nativeFontBindings')==font_resources.NATIVE_BINDING_REVISION
                        txt(f'节点{i+1} · 图解{j+1}行{k+1}',line,t,b,x,y,layout['size']/4,rgb('272D27') if bound else (.16,.19,.18),True,bg=None if native_diagram.current(plan) else '#DDDFDD',font_role='risk',alpha=1 if bound else .9,shadow_enabled=not bound)
                    if j and not native_diagram.current(plan):txt(f'节点{i+1} · 关系{j}','›',t,b,x-round(width/len(beats)/2),cy-31,10,(.38,.47,.4),True)
                continue
            for j,(t,word) in enumerate(beats):
                x=cx-186+round(372*(j+.5)/len(beats))
                txt(f'节点{i+1} · 图解{j+1}',word,t,b,x,cy,8,(.16,.19,.18),True,bg='#DDDFDD')
                if j:txt(f'节点{i+1} · 关系{j}','›',t,b,x-round(186/len(beats)),cy,10,(.38,.47,.4),True)
    text_context=None
    if plan.get('visualLanguage'):
        for i,cue in enumerate(visual.sound_events(plan)):
            sound=sound_file(cue['kind'],folder,plan['sounds']);included=folder/(cue['kind']+'.wav')
            if sound!=included:shutil.copyfile(sound,included)
            material=d.AudioMaterial(str(included));stop=min(cue['end'],cue['start']+material.duration//1000)
            if stop>cue['start']:script.add_segment(d.AudioSegment(material,tr(cue['start'],stop),volume=cue['gain']),track(f'提示音 {i+1} · '+visual.SOUNDS[cue['kind']],d.TrackType.audio))
    risk_role='risk' if typography.calibrated(plan) else None
    txt('左侧风险提示',plan['risk'][0],0,plan['duration'],89,629,7,(0,0,0),bg='#FFFFFF',vertical=True,alpha=1,group=not plan.get('visualLanguage'),font_role=risk_role)
    txt('底部风险提示',plan['risk'][1],0,plan['duration'],360,1008,7,(0,0,0),bg='#FFFFFF',alpha=1,group=not plan.get('visualLanguage'),font_role=risk_role)
    if plan['showTitle'] and plan.get('visualLanguage'):
        from pyJianYingDraft.text_segment import TextIntro
        from .visual_motion import weight
        rows=text_design.lines(plan['title'],'question')
        for i,line in enumerate(rows):
            fill='89F5FF' if plan.get('titleStyle')!='question-answer' else 'FFFFFF' if i==0 else 'EFDBFF'
            effect=plan.get('nativeTitle',{}).get('resourceId')
            txt(f'已选标题 · 第{i+1}行',line,0,plan['duration'],360,232+84*i if len(rows)>1 else 249,min(59,580/max(1,weight(line)))/4,rgb(fill),True,group=False,animation=TextIntro.模糊发光 if plan.get('titleStyle') in ('gold','gold-native') else TextIntro.向上弹入,font_role=None,effect=effect,shadow_enabled=not effect)
    elif plan['showTitle'] and plan.get('textDesign'):
        kind=plan['profile']
        rows=text_design.lines(plan['title'],kind)
        fill,stroke=styles.TITLE_INK[kind]
        for i,line in enumerate(rows):
            y=232+84*i if len(rows)>1 else 249
            seg=d.TextSegment(line,tr(0,plan['duration']),style=d.TextStyle(size=min(58 if i or kind=='lesson' else 51,595//len(line))/4,
                color=rgb(fill),bold=True,italic=bool(i and kind in ('question','banter')),align=1),
                border=d.TextBorder(color=rgb(stroke),width=22),shadow=d.TextShadow(),clip_settings=pos(*canvas.normalized(360,y,'title'),1))
            if kind!='banter' or i:
                end=min(plan['duration']-1,330 if kind=='lesson' else 260)
                if end>0:
                    seg.add_keyframe(d.KeyframeProperty.alpha,0,0)
                    seg.add_keyframe(d.KeyframeProperty.alpha,end*1000,1)
                    if i:
                        seg.add_keyframe(d.KeyframeProperty.uniform_scale,0,.9)
                        seg.add_keyframe(d.KeyframeProperty.uniform_scale,end*1000,1)
            script.add_segment(seg,track(f'已选标题 · 第{i+1}行',d.TrackType.text))
    elif plan['showTitle']:
        txt('已选标题','\n'.join(plan['title'][i:i+15] for i in range(0,len(plan['title']),15)),0,plan['duration'],360,268,10,color=rgb(styles.TITLE_INK[plan['profile']][0]) if plan.get('profile') else (1,1,1),bold=True,group=False,font_role=None)
    target=folder/'draft';target.mkdir(exist_ok=True)
    (target/'效果核对.json').write_text(json.dumps(dict(warnings=native_visual.warnings(plan),nodes=[dict(type=n['type'],quote=n['quote'],start=n['start'],end=n['end']) for n in nodes]),ensure_ascii=False,indent=2))
    script.dump(str(target/'draft_info.json'))
    draft_file=target/'draft_info.json'
    document=font_resources.bind_native(json.loads(draft_file.read_text()),folder,plan,material_roles)
    label_main_media(document, file_stem(video_title(plan)))
    draft_file.write_text(json.dumps(native_title.bind(document,folder,plan),ensure_ascii=False))
    meta=json.loads(Path(assets.get_asset_path('DRAFT_META_TEMPLATE')).read_text())
    ts=int(time.time()*1e6)
    meta.update(draft_id=str(uuid.uuid4()).upper(),draft_name=video_title(plan),draft_fold_path=str(target),draft_root_path=str(folder),tm_duration=plan['duration']*1000,tm_draft_create=ts,tm_draft_modified=ts)
    (target/'draft_meta_info.json').write_text(json.dumps(meta,ensure_ascii=False))
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        package=Path(tmp)/'draft.zip'
        with ZipFile(package,'w',ZIP_DEFLATED) as z:
            for f in target.iterdir():z.write(f,'工作台草稿-'+folder.name[:8]+'/'+f.name)
        package.replace(folder/'draft.zip')
