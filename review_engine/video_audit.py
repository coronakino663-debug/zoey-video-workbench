"""Audit the actual encoded preview; keep machine checks separate from editorial approval."""
import hashlib
import json
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from pymediainfo import MediaInfo
import imageio_ffmpeg
from pipeline.media_inputs import working_source
from pipeline.canvas_layout import Layout
from . import source_words,zoey_timeline


def speech_match(reference,rendered,rate=8000):
    """Find sample-accurate delay; coarse 5 ms steps miss high-frequency speech."""
    reference=np.asarray(reference,dtype=float);rendered=np.asarray(rendered,dtype=float)
    if not len(reference):return None
    reference=reference-reference.mean();n=len(reference);norm=np.linalg.norm(reference)
    if norm<.001 or len(rendered)<n:return None
    sums=np.r_[0,np.cumsum(rendered)];squares=np.r_[0,np.cumsum(rendered**2)]
    variance=np.maximum(0,squares[n:]-squares[:-n]-(sums[n:]-sums[:-n])**2/n)
    scores=np.correlate(rendered,reference,'valid')/(norm*np.sqrt(variance)+1e-12)
    shift=int(np.argmax(scores))
    return float(scores[shift]),shift/rate*1000


def voice_alignment(path,plan):
    """Sample original-speech correspondence; not a semantic or listening approval."""
    ffmpeg=imageio_ffmpeg.get_ffmpeg_exe();rows=[]
    def pcm(file,start,duration):
        result=subprocess.run([ffmpeg,'-v','error','-ss',str(start),'-i',str(file),'-t',str(duration),'-vn','-ac','1','-ar','8000','-f','f32le','-'],capture_output=True,check=True,timeout=30)
        return np.frombuffer(result.stdout,dtype='<f4').astype(float)
    ranges=plan['ranges'];chosen=sorted(set([0,len(ranges)//2,len(ranges)-1]))
    for index in chosen:
        r=ranges[index];length=(r['sourceEnd']-r['sourceStart'])/1000
        if length<1.5:continue
        for fraction in (.2,.55,.8):
            offset=min(length-1.1,max(.2,length*fraction));target=r['targetStart']/1000+offset
            if any(n.get('enabled') and n.get('voiceEffect') and n['start']/1000<target+.8 and n['end']/1000>target-.15 for n in plan.get('nodes',[])):continue
            reference=pcm(plan['source']['path'],r['sourceStart']/1000+offset,.8)
            rendered=pcm(path,max(0,target-.15),1.1)
            match=speech_match(reference,rendered)
            if match is None:continue
            score,delay=match;lag=delay-150
            rows.append(dict(atMs=round(target*1000),sourceMs=round(r['sourceStart']+offset*1000),correlation=round(score,4),offsetMs=round(lag),passed=score>=.55 and abs(lag)<=80))
    return rows


def band_shape(samples,rate=16000):
    samples=np.asarray(samples,dtype=float)
    if len(samples)<2048 or np.sqrt(np.mean(samples**2))<.0001:return None
    windows=samples[:len(samples)//1024*1024].reshape(-1,1024)*np.hanning(1024)
    power=np.abs(np.fft.rfft(windows))**2;freq=np.fft.rfftfreq(1024,1/rate)
    bands=np.array([power[:,(freq>=low)&(freq<high)].sum() for low,high in [(80,450),(650,1800),(3000,6500)]])
    if bands[1]<1e-10:return None
    return 10*np.log10(np.maximum(bands,1e-15)/bands[1])


def voice_effect_evidence(path,plan):
    """Measure filtered speech in the encoded file. This does not approve its timbre."""
    ffmpeg=imageio_ffmpeg.get_ffmpeg_exe();rows=[]
    def pcm(file,start,duration):
        result=subprocess.run([ffmpeg,'-v','error','-ss',str(start/1000),'-i',str(file),'-t',str(duration/1000),'-vn','-ac','1','-ar','16000','-f','f32le','-'],capture_output=True,check=True,timeout=30)
        return np.frombuffer(result.stdout,dtype='<f4')
    for node in plan.get('nodes',[]):
        if not node.get('enabled') or node.get('voiceEffect')!='megaphone':continue
        windows=[]
        for r in plan['ranges']:
            a=max(node['start']+150,r['targetStart']);b=min(node['end']-150,r['targetStart']+r['sourceEnd']-r['sourceStart'])
            parts=[(a,b)]
            for cue in plan.get('soundEvents',[]):
                parts=[piece for left,right in parts for piece in [(left,min(right,cue['start'])),(max(left,cue['end']),right)] if piece[1]>piece[0]]
            windows.extend((right-left,left,r) for left,right in parts if right-left>=600)
        row=dict(startMs=node['start'],endMs=node['end'],effect='megaphone',state='无法抽样，需回听')
        if windows:
            length,start,r=max(windows,key=lambda item:item[0]);length=min(length,2200)
            src=r['sourceStart']+start-r['targetStart']
            original=band_shape(pcm(plan['source']['path'],src,length));output=band_shape(pcm(path,start,length))
            if original is not None and output is not None:
                delta=output-original;changed=bool(delta[0]<=-4)
                row.update(sampleStartMs=start,sampleDurationMs=length,lowBandChangeDb=round(float(delta[0]),2),highBandChangeDb=round(float(delta[2]),2),filterDetected=changed,state='已测到声音滤波，音色需试听' if changed else '未测到预期滤波，需核听扩音器')
        rows.append(row)
    return rows


def inspect(folder,plan):
    path=folder/'preview.mp4';info=MediaInfo.parse(str(path));video=info.video_tracks[0];audio=info.audio_tracks[0]
    ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
    checks=[];warnings=[]
    def check(name,ok,detail):
        checks.append(dict(name=name,passed=bool(ok),detail=detail))
        if not ok:raise ValueError('成片自动检查未通过：'+name+'，'+detail)
    check('时长与确认稿一致',abs(float(video.duration)-plan['duration'])<=120,f"计划 {plan['duration']/1000:.2f} 秒，成片 {float(video.duration)/1000:.2f} 秒")
    check('源片区间完整映射',sum(r['sourceEnd']-r['sourceStart'] for r in plan['ranges'])==plan['duration'],'保留顺序与源片时间映射已核对')
    for node in plan.get('nodes',[]):
        if node.get('wordSpans'):
            resolved=source_words.resolve(plan,node)
            check('重点文字来自审定原话',resolved['labels']==node['labels'],' / '.join(node['labels']))
        zoey_timeline.beats(plan,node)
        hold=node.get('readingHold')
        if hold and hold['visibleMs']<hold['minimumMs']:
            warnings.append(f"重点词“{hold['lastWord']}”受片尾或下一效果限制，仅停留 {hold['visibleMs']} ms，建议复看。")
        layouts=node.get('textLayouts',[])
        for i,l in enumerate(layouts):
            for r in layouts[i+1:]:
                separated=abs(l['x']-r['x'])>=(l['width']+r['width'])/2+12 or abs(l['y']-r['y'])>=(l['size']+r['size'])/2+6
                check('并列文字留有间距',separated,'横向或纵向避让，未把长词挤在同一行')
    check('对白保持单行',all('\n' not in text for _,_,text in plan['captions']),'按语义分时显示')
    layout=Layout(plan)
    caption_y=layout.point(360,plan['subtitleY']*4,'caption')[1]
    risk_y=layout.point(360,1008,'bottom-risk')[1]
    check('对白位于风险提示上方',caption_y+32<risk_y-20,f'对白中心 {caption_y:.0f} / 风险条中心 {risk_y:.0f}')
    samples=subprocess.run([ffmpeg,'-v','error','-i',str(path),'-vn','-ac','1','-ar','16000','-f','f32le','-'],capture_output=True,check=True,timeout=60).stdout
    pcm=np.frombuffer(samples,dtype='<f4');peak=float(np.max(np.abs(pcm))) if len(pcm) else 0
    check('成片含可听原声',len(pcm)>0 and peak>.0001,f'音频采样 {len(pcm)}，峰值 {peak:.3f}')
    clipped=float(np.mean(np.abs(pcm)>=.999))
    if clipped>.0005:warnings.append('检测到较多峰值接近满幅，请试听是否失真。')
    alignment=voice_alignment(path,plan)
    if any(not row['passed'] for row in alignment):warnings.append('部分原声抽样与源片的对应或同步度不足，请定位回听；声音效果可能影响相关性。')
    voice_effects=voice_effect_evidence(path,plan)
    for row in voice_effects:
        if not row.get('filterDetected'):warnings.append(f"{row['startMs']/1000:.2f}–{row['endMs']/1000:.2f} 秒扩音器：{row['state']}。")
    old=MediaInfo.parse(working_source(plan)).video_tracks[0]
    colour={k:[getattr(old,k,None),getattr(video,k,None)] for k in ('color_primaries','transfer_characteristics','matrix_coefficients','color_range')}
    for field,(src,out) in colour.items():
        if src and src!=out:warnings.append(f'色彩标记需复核：{field} {src} → {out or "未标记"}')
    if plan.get('colorConversion'):
        check('自动适配后保留 SDR 色彩标记',all(out=='BT.709' for field,(_,out) in colour.items() if field!='color_range') and video.color_range=='Limited','Rec.709 / Limited')
        warnings.append('此版已自动适配 SDR，请核对肤色、屏幕文字与亮部细节；原片保留。')
    gaps=sum(len(part.get('uncertain',[])) for part in plan.get('faceReview',[]))
    if gaps:warnings.append(f'{gaps} 段人物位置不确定，需要核对旁人遮挡。')
    weak=sum(len(part.get('weakDetectionRanges',[])) for part in plan.get('faceReview',[]))
    if weak:warnings.append(f'{weak} 段低置信度检测未自动打码，可能是图表、手部或漏检人脸，需逐段复看；不能据此认定没有旁人。')
    skipped=plan.get('agent',{}).get('skippedNodes',[])
    if skipped:warnings.append(f'{len(skipped)} 个 AI 效果未通过原词或画面校验，已跳过并保留原画与完整对白；请确认该处表达。')
    if plan.get('reviewNote'):warnings.append(plan['reviewNote'])
    # Entry / visible motion / hold / restoration samples, taken from the encoded MP4.
    moments={80,max(0,plan['duration']-120)}
    for n in plan.get('nodes',[]):
        if not n['enabled']:continue
        onset=(n.get('beats') or [(n['start'],'')])[0][0]
        end=n.get('displayEnd',n['end'])
        moments.update([onset+100,onset+330,(onset+end)//2,end+100])
        if n.get('readingHold'):moments.update([n['readingHold']['start']+330,end-100])
    for sticker in plan.get('guestStickerTracks',[]):
        moments.update([sticker['start']+100,(sticker['start']+sticker['end'])//2,sticker['end']-100])
    moments=sorted(t for t in moments if 0<=t<plan['duration'])
    evidence=folder/'audit-frames';evidence.mkdir(exist_ok=True)
    sheets=[];thumbs=[]
    for i,t in enumerate(moments):
        frame=evidence/f'{t:08d}.jpg'
        # Decode to the requested output time: input seeking can return an earlier
        # reordered frame near a visual restoration boundary on this FFmpeg build.
        subprocess.run([ffmpeg,'-v','error','-y','-i',str(path),'-ss',str(t/1000),'-frames:v','1','-vf','scale=270:-2',str(frame)],capture_output=True,check=True,timeout=30)
        with Image.open(frame) as image:
            thumb=Image.new('RGB',(290,510),'#111820');thumb.paste(image,(10,24));ImageDraw.Draw(thumb).text((10,5),f'{t/1000:.2f}s',fill='white');thumbs.append(thumb)
        if len(thumbs)==8 or i==len(moments)-1:
            sheet=Image.new('RGB',(1160,510*((len(thumbs)+3)//4)),'#111820')
            for j,thumb in enumerate(thumbs):sheet.paste(thumb,((j%4)*290,(j//4)*510))
            target=evidence/f'contact-{len(sheets)+1}.jpg';sheet.save(target,quality=90);sheets.append(str(target.name));thumbs=[]
    audit=dict(version=3,state='技术检查通过，待审片',checks=checks,warnings=list(dict.fromkeys(warnings)),durationMs=round(float(video.duration)),audioPeak=round(peak,4),clippedFraction=clipped,voiceAlignment=alignment,voiceEffects=voice_effects,colour=colour,
               evidenceFrames=len(moments),contactSheets=sheets,previewSHA256=hashlib.sha256(path.read_bytes()).hexdigest(),limits='机器检查不等于内容、动画美感、音色或剪映外观已获人工认可。')
    (folder/'audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2));return audit
