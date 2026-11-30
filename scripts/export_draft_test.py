"""Build an experimental independent-track draft from normalized smoke-test assets."""
import json
import math
import struct
import sys
import time
import uuid
import wave
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import pyJianYingDraft as draft
from pipeline.render import command


def export(cid):
    out=ROOT/'outputs'/cid
    plan=json.loads((out/'plan.json').read_text())
    log=out/'draft-export.log'
    voice=out/'voice.wav'
    command(['-i',str(out/'base.mp4'),'-vn','-c:a','pcm_s16le',str(voice)],log)
    with wave.open(str(voice),'rb') as stream:duration=stream.getnframes()/stream.getframerate()
    sound=out/'accent.wav'
    with wave.open(str(sound),'wb') as stream:
        stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000)
        stream.writeframes(b''.join(struct.pack('<h',int(1600*math.sin(2*math.pi*880*i/48000)*math.exp(-i/1300))) for i in range(5760)))
    target=out/'draft';target.mkdir(exist_ok=True)
    script=draft.ScriptFile(720,1280,30,False)
    video=script.append_track(draft.TrackSpec(draft.TrackType.video,'画面'))
    audio=script.append_track(draft.TrackSpec(draft.TrackType.audio,'原声'))
    sfx=script.append_track(draft.TrackSpec(draft.TrackType.audio,'音效测试'))
    cursor=0
    for part in sorted(out.glob('part-*.mp4')):
        material=draft.VideoMaterial(str(part));length=material.duration
        script.add_segment(draft.VideoSegment(material,draft.Timerange(cursor,length),volume=0),video)
        cursor+=length
    length=min(round(duration*1e6),cursor)
    script.add_segment(draft.AudioSegment(str(voice),draft.Timerange(0,length)),audio)
    script.add_segment(draft.AudioSegment(str(sound),draft.trange('0s','0.12s'),volume=.3),sfx)
    script.import_srt(str(out/'subtitles.srt'),'字幕',text_style=draft.TextStyle(size=8,align=1,auto_wrapping=True),clip_settings=draft.ClipSettings(transform_y=-.68))
    titles=script.append_track(draft.TrackSpec(draft.TrackType.text,'标题'))
    script.add_segment(draft.TextSegment(plan['title'],draft.Timerange(0,min(length,3000000)),style=draft.TextStyle(size=9,align=1,auto_wrapping=True),clip_settings=draft.ClipSettings(transform_y=.75)),titles)
    # Independent track effect is explicitly experimental and may require an app download.
    script.append_track(draft.TrackSpec(draft.TrackType.effect,'特效兼容性测试'))
    script.add_effect(draft.VideoSceneEffectType.变清晰,draft.Timerange(0,min(length,1000000)),track_name='特效兼容性测试')
    script.dump(str(target/'draft_info.json'))
    from pyJianYingDraft import assets
    meta=json.loads(Path(assets.get_asset_path('DRAFT_META_TEMPLATE')).read_text())
    now=int(time.time()*1e6)
    meta.update(draft_id=str(uuid.uuid4()).upper(),draft_name='工作台技术测试-'+cid,draft_fold_path=str(target),draft_root_path=str(out),tm_duration=cursor,tm_draft_create=now,tm_draft_modified=now,draft_cover=str(out/'cover.jpg'))
    (target/'draft_meta_info.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2))
    report={'status':'generated_not_app_verified','duration_us':cursor,'tracks':len(script.tracks),'draft_file':str(target/'draft_info.json'),'warning':'References local normalized parts; not portable until asset path relocation is verified. SFX/effect test differs from MP4 preview.'}
    (out/'draft-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(report,flush=True)


if __name__=='__main__':
    export(sys.argv[1] if len(sys.argv)>1 else 'review-001')
