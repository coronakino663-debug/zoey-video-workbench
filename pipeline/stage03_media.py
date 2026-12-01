"""Local preview compositor; all edit and overlay times use the reviewed timeline."""
import math
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

import imageio_ffmpeg
from pymediainfo import MediaInfo

from pipeline.render import stamp
from pipeline import color_conversion, media_inputs
from pipeline.canvas_layout import Layout

FONT='Heiti SC'
FONT_MARK='Songti SC'


def splice_fade_filter(index,count,duration_s):
    """Apply 5ms micro-fades at internal cut boundaries to avoid splice clicks."""
    if count<=1 or duration_s<.08:
        return ''
    fades=[]
    if index>0:
        fades.append('afade=t=in:st=0:d=0.005')
    if index<count-1:
        fades.append(f'afade=t=out:st={max(0.0,duration_s-0.005):.6f}:d=0.005')
    return ','.join(fades)


def run(args,folder):
    result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-hide_banner','-v','error','-xerror','-y',*map(str,args)],
                          cwd=folder,capture_output=True,text=True,timeout=1800)
    if result.returncode:
        raise ValueError('视频处理失败：'+result.stderr.strip()[-550:])


def media_shape(path, *, allow_hdr=False):
    info=MediaInfo.parse(str(path))
    if not info.video_tracks or not info.audio_tracks:
        raise ValueError('原片需要同时包含画面与原声')
    v=info.video_tracks[0]
    if not allow_hdr and color_conversion.needs_conversion(v):
        raise ValueError('此素材需要先完成 SDR 自动适配，请重新开始 AI 剪辑')
    w,h=int(v.width),int(v.height)
    if round(float(v.rotation or 0))%180==90:
        w,h=h,w
    return w,h,float(v.frame_rate or 30),v


def ass_text(text):
    return text.replace('\\','＼').replace('{','｛').replace('}','｝').replace('\n',' ')


def caption_x(text,pop):
    # In the 720px template the left risk strip ends at x=107. Reserve a gap
    # even during the overshoot of the emphasis animation.
    width=sum(.56 if ch.isascii() else 1 for ch in text)*(46 if pop else 40)
    return round(max(360,119+width/2))


def write_layers(folder,plan):
    layout=Layout(plan)
    fonts=plan.get('fonts',{}).get('roles',{})
    head="""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
"""
    def style(name,font,size,color,shadow):
        return f'Style: {name},{font},{size},{color},{color},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,0,{shadow},5,0,0,0,1\n'
    head=head.replace('PlayResX: 720',f'PlayResX: {layout.w}')
    head+=style('Caption',fonts.get('caption',{}).get('family',FONT),40,'&H19FFFFFF',2)+style('Accent',fonts.get('accent',{}).get('family',FONT_MARK),44,'&H1989F5FF',2)
    head+=style('Risk','Arial Unicode MS',28,'&H00000000',0)+style('Title',FONT,39,'&H00FFFFFF',2)
    head+='[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    def line(a,b,style,body):
        return f'Dialogue: 0,{stamp(a/1000,True)},{stamp(b/1000,True)},{style},,0,0,0,,{body}\n'
    lines=[]
    for i,(a,b,t) in enumerate(plan['captions']):
        mark=plan.get('effect')
        pop=mark and mark['type']=='pop' and i==mark['cue']
        tags=r'{\move(360,782,360,755,0,220)\b1\fscx92\fscy92\t(0,160,\fscx104\fscy104)\t(160,260,\fscx100\fscy100)}' if pop else r'{\pos(360,755)}'
        tags=tags.replace('360,',str(caption_x(t,pop))+',')
        lines.append(line(a,b,'Accent' if pop else 'Caption',layout.body(tags+ass_text(t),'caption')))
    duration=plan['duration']
    for text,x,y,w,h in [(plan['risk'][0],89,629,35,414),(plan['risk'][1],360,1008,372,40)]:
        riskline=layout.event(line,'left-risk' if x==89 else 'bottom-risk')
        startx,starty=x-w//2,y-h//2
        lines.append(riskline(0,duration,'Risk',r'{\an7\pos('+f'{startx},{starty}'+r')\p1\c&HFFFFFF&\alpha&H80&}'+f'm 0 0 l {w} 0 {w} {h} 0 {h}'))
        # Vertically position individual Chinese characters; body captions stay single-line.
        if x==89:
            for j,ch in enumerate(text):
                yy=round(y+(j-(len(text)-1)/2)*28)
                lines.append(riskline(0,duration,'Risk',r'{\pos('+f'{x},{yy}' + ')}'+ch))
        else:
            lines.append(riskline(0,duration,'Risk',r'{\pos(360,1008)}'+text))
    (folder/'layers.ass').write_text(head+''.join(lines))
    if plan['showTitle']:
        title=ass_text(plan['title'])
        pieces=[title[i:i+15] for i in range(0,len(title),15)]
        if len(pieces)>2:
            raise ValueError('入画标题超过两行，请缩短标题或关闭标题入画')
        (folder/'title.ass').write_text(head+layout.event(line,'title')(0,duration,'Title',r'{\pos(360,268)\b1}'+r'\N'.join(pieces)))


def write_ding(path):
    with wave.open(str(path),'wb') as f:
        rate=48000
        f.setparams((1,2,rate,0,'NONE','not compressed'))
        samples=(round(5000*min(1,i/220)*math.exp(-i/2900)*math.sin(2*math.pi*1320*i/rate)) for i in range(14400))
        f.writeframes(struct.pack('<14400h',*samples))


def render_preview(folder,plan):
    src=media_inputs.prepare(folder,plan)
    w,h,fps,meta=media_shape(src)
    # Frozen legacy cuts keep their portrait policy; new cuts carry an explicit canvas layout.
    if w>=h and not Layout(plan).wide:
        raise ValueError('当前 Zoey 排版适用竖屏。横屏原片需要先确定竖屏构图。')
    tags=[]
    for flag,attr in [('-color_primaries','color_primaries'),('-color_trc','transfer_characteristics'),('-colorspace','matrix_coefficients')]:
        value={'BT.709':'bt709','BT.601 NTSC':'smpte170m','BT.601 PAL':'bt470bg','BT.2020':'bt2020'}.get(getattr(meta,attr,None))
        if value: tags.extend([flag,('bt2020nc' if flag=='-colorspace' and value=='bt2020' else value)])
    rg={'Limited':'tv','Full':'pc'}.get(meta.color_range)
    if rg: tags.extend(['-color_range',rg])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        tmp=Path(tmp)
        write_layers(tmp,plan)
        # Use a seek per source interval. PCM avoids an AAC encoder delay at every cut.
        names=[]
        for i,r in enumerate(plan['ranges']):
            name=f'part{i}.mkv'
            run(['-ss',r['sourceStart']/1000,'-i',src,'-t',(r['sourceEnd']-r['sourceStart'])/1000,
                 '-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','ultrafast','-qp','0',
                 '-c:a','pcm_s16le',*tags,name],tmp)
            names.append(f"file '{name}'\nduration {(r['sourceEnd']-r['sourceStart'])/1000:.3f}\n")
        (tmp/'parts.txt').write_text(''.join(names))
        args=['-f','concat','-safe','1','-i','parts.txt']
        fx=plan.get('effect')
        graph=['[0:v]ass=layers.ass[base]']
        video='[base]'
        audio='0:a:0'
        if fx and fx['type']=='pop':
            write_ding(tmp/'ding.wav')
            args+=['-i','ding.wav']
            graph.extend([f"[1:a]adelay={fx['start']}:all=1[ding]",'[0:a][ding]amix=inputs=2:duration=first:normalize=0[audio]'])
            audio='[audio]'
        if fx and fx['type']=='shrink':
            a,b=fx['start']/1000,fx['end']/1000
            when=f"gte(t,{a})*lt(t,{b})"
            graph.extend(['[base]split[normal][effect]',f'[effect]scale=trunc(iw*0.8/2)*2:trunc(ih*0.8/2)*2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black[small]',
                          f"[normal][small]overlay=enable='{when}'[scaled]",
                          f"[0:a]highpass=f=550:enable='{when}',lowpass=f=2400:enable='{when}'[audio]"])
            video,audio='[scaled]','[audio]'
        if plan['showTitle']:
            graph.append(video+'ass=title.ass[titled]')
            video='[titled]'
        run(args+['-filter_complex',';'.join(graph),'-map',video,'-map',audio,'-t',plan['duration']/1000,
                  '-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',*tags,
                  '-c:a','aac','-b:a','160k','-movflags','+faststart','preview.mp4'],tmp)
        result=tmp/'preview.mp4'
        vw,vh,_,out=media_shape(result)
        if (vw,vh)!=(w,h) or abs(float(out.duration)-plan['duration'])>max(110,2000/fps):
            raise ValueError('预览的画幅或时长与剪辑计划不一致')
        run(['-i',result,'-map','0:v:0','-map','0:a:0','-f','null','-'],tmp)
        result.replace(folder/'preview.mp4')
