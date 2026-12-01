from pipeline.jianying_names import file_stem, label_main_media, video_title
"""On-demand local editable draft. Originals and rendering versions are immutable."""
import json
import math
import threading
import tempfile
import time
import uuid
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import pyJianYingDraft as d
from pyJianYingDraft import assets
from pipeline.stage03_media import run, write_ding, media_shape, caption_x
from pipeline.workflow import fingerprint
from pipeline.media_inputs import prepare
from pipeline.canvas_layout import Layout

LOCK=threading.Lock()


def export_draft(workflow,vid):
    with workflow.db() as db:
        row=db.execute("""SELECT plan FROM live_cuts JOIN jobs ON target_id=live_cuts.id
             WHERE live_cuts.id=? AND kind='stage03' AND jobs.state='done'""",(vid,)).fetchone()
    if not row:
        raise ValueError('请等本版本预览完成后再生成草稿')
    plan=json.loads(row[0])
    folder=workflow.root/'outputs'/'stage03'/vid
    with LOCK:
        if not (folder/'draft.zip').exists():
            build(folder,plan)
    return {'url':f'/outputs/stage03/{vid}/draft.zip','path':str(folder/'draft'),'status':'generated_not_app_verified'}


def build(folder,plan):
    source=plan['source']
    if any(source[k]!=v for k,v in fingerprint(source['path']).items()):
        raise ValueError('原片已变化，请重新导入')
    picture=prepare(folder,plan)
    w,h,fps,_=media_shape(picture)
    layout=Layout(plan)
    # This library writes integer FPS only. Do not silently retime NTSC material.
    if not math.isclose(fps,round(fps),abs_tol=.001):
        raise ValueError('此帧率的剪映草稿尚待验证，网页 MP4 可继续使用')
    script=d.ScriptFile(w,h,round(fps),False)
    video=script.append_track(d.TrackSpec(d.TrackType.video,'实拍画面'))
    voice=script.append_track(d.TrackSpec(d.TrackType.audio,'同期原声'))
    subs=script.append_track(d.TrackSpec(d.TrackType.text,'对白字幕'))
    vert=script.append_track(d.TrackSpec(d.TrackType.text,'左侧风险提示'))
    bottom=script.append_track(d.TrackSpec(d.TrackType.text,'底部风险提示'))
    mat=d.VideoMaterial(picture)
    def tr(a,b):
        return d.Timerange(a*1000,(b-a)*1000)
    fx=plan['effect']
    shrink=fx and fx['type']=='shrink'
    def split(a,b):
        pts=[a]+([k for k in (fx['start'],fx['end']) if a<k<b] if shrink else [])+[b]
        for x,y in zip(pts,pts[1:]):
            if y>x:
                yield x,y,.8 if shrink and fx['start']<=x<fx['end'] else 1
    def position(x,y,s):
        return d.ClipSettings(transform_x=(x/90-1)*s,transform_y=(1-y/160)*s,scale_x=s,scale_y=s)
    def text_position(x,y,s,role):
        x,y=layout.normalized(x*4,y*4,role)
        return position(x/4,y/4,s)
    for n,r in enumerate(plan['ranges']):
        a,b,t=r['sourceStart'],r['sourceEnd'],r['targetStart']
        for x,y,scale in split(t,t+b-a):
            script.add_segment(d.VideoSegment(mat,tr(x,y),source_timerange=tr(a+x-t,a+y-t),volume=0,
                               clip_settings=position(90,160,scale)),video)
            sound=folder/f'voice-{n}-{x}.wav'
            args=['-ss',(a+x-t)/1000,'-i',source['path'],'-t',(y-x)/1000,'-vn']
            if scale!=1:
                args+=['-af','highpass=f=550,lowpass=f=2400']
            run(args+['-ar',48000,'-c:a','pcm_s16le',sound],folder)
            script.add_segment(d.AudioSegment(str(sound),tr(x,y)),voice)
    for i,(a,b,text) in enumerate(plan['captions']):
        pop=fx and fx['type']=='pop' and i==fx['cue']
        for x,y,scale in split(a,b):
            style=d.TextStyle(size=11 if pop else 10,align=1,bold=bool(pop),alpha=.90,
                              color=(1,245/255,137/255) if pop else (1,1,1))
            seg=d.TextSegment(text,tr(x,y),style=style,clip_settings=text_position(caption_x(text,pop)/4,188.8,scale,'caption'),shadow=d.TextShadow())
            if pop:
                seg.add_keyframe(d.KeyframeProperty.position_y,0,1-layout.point(360,782,'caption')[1]/640)
                seg.add_keyframe(d.KeyframeProperty.position_y,min(220,y-x-1)*1000,1-layout.point(360,755.2,'caption')[1]/640)
            script.add_segment(seg,subs)
    if fx and fx['type']=='pop':
        ding=folder/'ding.wav'
        write_ding(ding)
        sfx=script.append_track(d.TrackSpec(d.TrackType.audio,'弹入提示音'))
        script.add_segment(d.AudioSegment(str(ding),tr(fx['start'],min(plan['duration'],fx['start']+300))),sfx)
    for track,text,x,y in [(vert,plan['risk'][0],22.2,157.25),(bottom,plan['risk'][1],90,252)]:
        for a,b,s in split(0,plan['duration']):
            script.add_segment(d.TextSegment(text,tr(a,b),style=d.TextStyle(size=7,align=1,vertical=track==vert,color=(0,0,0)),
                               clip_settings=text_position(x,y,s,'left-risk' if track==vert else 'bottom-risk'),background=d.TextBackground(color='#FFFFFF',alpha=.5)),track)
    if plan['showTitle']:
        title=script.append_track(d.TrackSpec(d.TrackType.text,'已选标题'))
        text=plan['title']
        script.add_segment(d.TextSegment('\n'.join(text[i:i+15] for i in range(0,len(text),15)),tr(0,plan['duration']),
                           style=d.TextStyle(size=10,bold=True,align=1),clip_settings=text_position(90,67,1,'title')),title)
    target=folder/'draft'
    target.mkdir(exist_ok=True)
    data=target/'draft_info.json'
    script.dump(str(data))
    document = json.loads(data.read_text())
    label_main_media(document, file_stem(video_title(plan)))
    data.write_text(json.dumps(document, ensure_ascii=False))
    meta=json.loads(Path(assets.get_asset_path('DRAFT_META_TEMPLATE')).read_text())
    ts=int(time.time()*1e6)
    meta.update(draft_id=str(uuid.uuid4()).upper(),draft_name=video_title(plan),draft_fold_path=str(target),
                draft_root_path=str(folder),tm_duration=plan['duration']*1000,tm_draft_create=ts,tm_draft_modified=ts)
    (target/'draft_meta_info.json').write_text(json.dumps(meta,ensure_ascii=False))
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        package=Path(temp)/'draft.zip'
        with ZipFile(package,'w',ZIP_DEFLATED) as z:
            for file in target.iterdir():
                z.write(file,'工作台草稿-'+folder.name[:8]+'/'+file.name)
        package.replace(folder/'draft.zip')
