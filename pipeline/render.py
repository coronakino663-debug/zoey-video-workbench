"""Technical rendering only: no claim of completed compliance or masking."""
import json
import subprocess
import textwrap
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from pipeline.review import clip_ranges

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def command(args, log):
    result = subprocess.run([FFMPEG, '-nostdin', '-hide_banner', '-y', *args], capture_output=True, text=True, timeout=900)
    with log.open('a', encoding='utf-8') as stream:
        stream.write('\nCOMMAND ' + json.dumps(args, ensure_ascii=False) + '\n' + result.stderr)
    if result.returncode:
        raise RuntimeError(result.stderr[-1500:])


def stamp(seconds, ass=False):
    factor = 100 if ass else 1000
    value = max(0, round(seconds * factor))
    whole, fraction = divmod(value, factor)
    hour, rem = divmod(whole, 3600)
    minute, second = divmod(rem, 60)
    return f'{hour}:{minute:02}:{second:02}.{fraction:02}' if ass else f'{hour:02}:{minute:02}:{second:02},{fraction:03}'


def render(card_id, selection):
    out = ROOT / 'outputs' / card_id
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'render.log'
    plan = dict(selection, mode='technical_test', not_verified=['semantic_compliance','person_identity','face_masking','sponsor_masking','smart_framing','sfx','independent_effect_tracks'])
    (out / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
    ranges = clip_ranges(selection['words'])
    parts, subtitles, cursor = [], [], 0.0
    for index, chunk in enumerate(ranges):
        duration = chunk['end'] - chunk['start']
        target = out / f'part-{index:03}.mp4'
        # Auto-rotation is applied by FFmpeg before this filter; retain full frame.
        filters = 'zscale=w=-2:h=1280:t=linear:npl=100,format=gbrpf32le,tonemap=tonemap=hable:desat=0,zscale=p=bt709:t=bt709:m=bt709:r=tv,format=yuv420p,scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=30,setsar=1'
        command(['-ss', str(chunk['start']), '-i', str(ROOT/'data'/'test-input'/chunk['source']), '-t',str(duration), '-map','0:v:0','-map','0:a:0', '-vf',filters,'-af','afftdn=nf=-25','-c:v','libx264','-preset','veryfast','-crf','22','-c:a','aac','-ar','48000','-ac','2','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-map_metadata','-1',str(target)],log)
        parts.append(target)
        # Group short captions; timing remains mapped to source.
        group=[]
        for word in chunk['words']:
            group.append(word)
            if len(''.join(w['text'] for w in group))>=16 or word['text'].endswith(('。','？','！','，')):
                subtitles.append((cursor+group[0]['start']-chunk['start'],cursor+group[-1]['end']-chunk['start'],''.join(w['text'] for w in group)))
                group=[]
        if group:subtitles.append((cursor+group[0]['start']-chunk['start'],cursor+group[-1]['end']-chunk['start'],''.join(w['text'] for w in group)))
        cursor += duration
    # Safe local names in manifest, avoiding shell and path escaping issues.
    (out/'concat.txt').write_text(''.join(f"file '{p.name}'\n" for p in parts), encoding='utf-8')
    command(['-f','concat','-safe','0','-i',str(out/'concat.txt'),'-c','copy',str(out/'base.mp4')],log)
    srt='\n\n'.join(f'{i+1}\n{stamp(a)} --> {stamp(b)}\n{text}' for i,(a,b,text) in enumerate(subtitles))+'\n'
    (out/'subtitles.srt').write_text(srt,encoding='utf-8')
    head='[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Heiti SC,36,&H00FFFFFF,&H00FFFFFF,&H00202020,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,180,1\nStyle: Mark,Heiti SC,22,&H0066DDFF,&H0066DDFF,&H00202020,&H80000000,0,0,0,0,100,100,0,0,1,1,0,8,30,30,40,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    lines=[]
    for a,b,text in subtitles:
        safe=text.replace('\\','').replace('{','').replace('}','').replace('\n',' ')
        lines.append(f'Dialogue: 0,{stamp(a,True)},{stamp(b,True)},Default,,0,0,0,,{safe}\n')
    lines.append(f'Dialogue: 1,0:00:00.00,{stamp(cursor,True)},Mark,,0,0,0,,技术测试 · 未完成合规与遮挡验收\n')
    ass=out/'subtitles.ass';ass.write_text(head+''.join(lines),encoding='utf-8')
    # Use relative ass path via working directory to avoid quoting project paths.
    result=subprocess.run([FFMPEG,'-nostdin','-hide_banner','-y','-i','base.mp4','-vf','ass=subtitles.ass','-c:v','libx264','-preset','veryfast','-crf','22','-c:a','copy','-movflags','+faststart','preview.mp4'],cwd=out,capture_output=True,text=True,timeout=900)
    with log.open('a',encoding='utf-8') as stream:stream.write(result.stderr)
    if result.returncode:raise RuntimeError(result.stderr[-1500:])
    command(['-ss',str(min(2,cursor/2)),'-i',str(out/'base.mp4'),'-frames:v','1',str(out/'cover-frame.jpg')],log)
    image=Image.open(out/'cover-frame.jpg').convert('RGB');draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('/System/Library/Fonts/STHeiti Light.ttc',48)
    small=ImageFont.truetype('/System/Library/Fonts/STHeiti Light.ttc',24)
    draw.rectangle((0,0,720,260),fill='#14212d')
    draw.multiline_text((40,45),'\n'.join(textwrap.wrap(selection['title'],12)),font=font,fill='white',spacing=16)
    draw.text((40,220),'技术测试封面 · 待人工验收',font=small,fill='#7ce0bc')
    image.save(out/'cover.jpg',quality=95)
    return {'duration':round(cursor,3),'segments':len(ranges),'output':str(out),'status':'technical_test_only'}
