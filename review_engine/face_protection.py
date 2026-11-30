"""Protect detected bystander faces; select lecture subject by geometry, not identity."""
import base64
import hashlib
import math
import subprocess
import sys
from pathlib import Path
import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe
from . import presenter_tracking, face_evidence

ROOT=Path(__file__).resolve().parent
if not __import__('importlib.util',fromlist=['find_spec']).find_spec('cv2'):
    sys.path.append(str(Path.home()/'.local/share/rea-video/venv/lib/python3.12/site-packages'))
import cv2

VERSION='subject-yunet-1'
AUTO_VERSION=presenter_tracking.REVISION
WEIGHTS=ROOT/'face_detection_yunet_2023mar.onnx'
def detector():
    if hashlib.sha256(WEIGHTS.read_bytes()).hexdigest()!='8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4':raise ValueError('人脸检测模型校验失败')
    return cv2.FaceDetectorYN.create(str(WEIGHTS),'',(320,320),0.51,0.3,150)

def boxes(im,model,confident=None):
    h,w=im.shape[:2];width=min(w,560);height=round(h*width/w)
    image=im if w==width and h==height else cv2.resize(im,(width,height),interpolation=cv2.INTER_AREA)
    model.setInputSize((width,height))
    found=model.detect(image)[1]
    if found is None:return []
    result=[]
    for x,y,bw,bh,*rest in found:
        if bw<6 or bh<6:continue
        box=[round(float(x)/width,5),round(float(y)/height,5),round(float(bw)/width,5),round(float(bh)/height,5)]
        result.append(box)
        if confident is not None and float(rest[-1])>=.85:confident.append(box)
    return result

def overlap(a,b):
    x,y,w,h=a;u,v,W,H=b
    common=max(0,min(x+w,u+W)-max(x,u))*max(0,min(y+h,v+H)-max(y,v))
    return common/max(.000001,w*h+W*H-common)

def check(selection,ranges,fps):
    if not isinstance(selection,dict):raise ValueError('请在原片上点选院长')
    anchors=selection.get('anchors',[]);extra=selection.get('covers',[])
    if not isinstance(anchors,list) or not 1<=len(anchors)<=150 or not isinstance(extra,list) or len(extra)>150:raise ValueError('请在原片上点选院长')
    def point(item,manual):
        idx=item['part'];n=item['frame'];box=item['box']
        if type(idx)!=int or not 0<=idx<len(ranges):raise ValueError('选人区间已变化')
        r=ranges[idx];count=math.ceil((r['sourceEnd']-r['sourceStart'])*fps/1000)
        if type(n)!=int or not 0<=n<count:raise ValueError('选人帧号无效')
        if not isinstance(box,list) or len(box)!=4 or any(type(v) not in (float,int) or not math.isfinite(v) for v in box):raise ValueError('人脸框无效')
        x,y,w,h=box
        if not (0<=x<1 and 0<=y<1 and .008<=w<=1 and .008<=h<=1 and x+w<=1.002 and y+h<=1.002):raise ValueError('人脸框超出画面')
        new=dict(part=idx,frame=n,box=[round(v,5) for v in box])
        if manual:
            end=item['end']
            if type(end)!=int or not n<=end<count:raise ValueError('补码结束帧无效')
            new['end']=end
        return new
    clean=[point(a,False) for a in anchors]
    if len({(a['part'],a['frame']) for a in clean})!=len(clean):raise ValueError('同一帧只能指定一个主角')
    return dict(anchors=sorted(clean,key=lambda a:(a['part'],a['frame'])),covers=[point(c,True) for c in extra])

def inspect(path,ranges,fps,part,frame):
    if type(part)!=int or not 0<=part<len(ranges):raise ValueError('原片区间无效')
    r=ranges[part];count=math.ceil((r['sourceEnd']-r['sourceStart'])*fps/1000)
    if type(frame)!=int or not 0<=frame<count:raise ValueError('该帧超出范围')
    t=(r['sourceStart']+frame*1000/fps)/1000
    cmd=[get_ffmpeg_exe(),'-v','error','-ss',str(t),'-i',str(path),'-frames:v','1','-vf','scale=520:-2','-c:v','mjpeg','-f','image2pipe','-']
    data=subprocess.check_output(cmd,timeout=30)
    im=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
    if im is None:raise ValueError('无法读取该帧')
    rects=boxes(im,detector())
    safe=[[max(0,x),max(0,y),min(w,1-max(0,x)),min(h,1-max(0,y))] for x,y,w,h in rects]
    return dict(image='data:image/jpeg;base64,'+base64.b64encode(data).decode(),faces=safe,frames=count,sourceMs=round(t*1000),parts=len(ranges),fps=fps)

def match(subject,faces):
    if subject is None:return None
    scores=sorted(((overlap(subject,b),i) for i,b in enumerate(faces)),reverse=True)
    if not scores or scores[0][0]<.32 or len(scores)>1 and scores[1][0]>.18 and scores[0][0]-scores[1][0]<.28:return None
    return scores[0][1]

def mosaic(plane,rect,luma_size):
    x,y,w,h=rect;H,W=plane.shape
    a=max(0,int((x-.32*w)*W));b=max(0,int((y-.39*h)*H))
    c=min(W,math.ceil((x+1.32*w)*W));d=min(H,math.ceil((y+1.37*h)*H))
    if c<=a or d<=b:return
    sub=plane[b:d,a:c]
    # Keep only a few blocks across a face including its outline.
    small=cv2.resize(sub,(max(1,round((c-a)/W*luma_size/14)),max(1,round((d-b)/W*luma_size/14))),interpolation=cv2.INTER_AREA)
    if w>=.99 and h>=.99:small=cv2.resize(sub,(8,max(4,round(8*H/W))),interpolation=cv2.INTER_AREA)
    elif small.shape[1]>5:small=cv2.resize(sub,(5,max(1,round(5*(d-b)/(c-a)))),interpolation=cv2.INTER_AREA)
    sub[:]=cv2.resize(small,(c-a,d-b),interpolation=cv2.INTER_NEAREST)

def scan_geometry(src,w,h,model,confident_frames=None):
    """Retain boxes and scene boundaries only; scale down in FFmpeg before Python decode."""
    dw=min(w,560);dh=h if dw==w else round(h*dw/w)//2*2
    size=dw*dh*3//2;frames=[];cuts=[];previous=None
    cmd=[get_ffmpeg_exe(),'-v','error','-nostdin','-i',str(src),'-map','0:v:0','-vsync','0']
    if dw!=w:cmd+=['-vf',f'scale={dw}:{dh}:flags=bilinear']
    cmd+=['-pix_fmt','yuv420p','-f','rawvideo','-']
    process=subprocess.Popen(cmd,stdout=subprocess.PIPE)
    try:
        while True:
            raw=process.stdout.read(size)
            if not raw:break
            if len(raw)!=size:raise ValueError('自动跟踪收到不完整帧')
            im=cv2.cvtColor(np.frombuffer(raw,np.uint8).reshape(dh*3//2,dw),cv2.COLOR_YUV2BGR_I420)
            mini=cv2.resize(im,(48,64)).astype('int16')
            if previous is not None and np.abs(mini-previous).mean()>29:cuts.append(len(frames))
            confident=[]
            previous=mini;frames.append(boxes(im,model,confident))
            if confident_frames is not None:confident_frames.append(confident)
        if process.wait() or not frames:raise ValueError('主讲位置分析未完成')
    finally:
        process.stdout.close()
        if process.poll() is None:process.kill();process.wait()
    return frames,cuts

def protect(src,dst,w,h,fps,part,start,plan,tags,overlay=False):
    model=detector();selection=plan['subject'];pins={a['frame']:a['box'] for a in selection.get('anchors',[]) if a['part']==part}
    manual=[a for a in selection.get('covers',[]) if a['part']==part]
    automatic=selection.get('mode')==presenter_tracking.MODE and not overlay
    detected=chosen=shot_reports=None;confident_frames=[]
    if automatic:
        detected,boundaries=scan_geometry(src,w,h,model,confident_frames)
        chosen,shot_reports=presenter_tracking.resolve(detected,boundaries,fps)
        verified = face_evidence.verified(detected,confident_frames,boundaries,fps) if plan.get('faceEvidence')==face_evidence.REVISION else None
        boundaries=set(boundaries)
    focus=[n for n in plan.get('nodes',[]) if n['enabled'] and n['type']=='focus']
    ff=get_ffmpeg_exe();size=w*h*3//2
    decode=subprocess.Popen([ff,'-v','error','-nostdin','-i',str(src),'-map','0:v:0','-vsync','0','-pix_fmt','yuv420p','-f','rawvideo','-'],stdout=subprocess.PIPE)
    encode=subprocess.Popen([ff,'-v','error','-nostdin','-y','-f','rawvideo','-pix_fmt','yuv420p','-s',f'{w}x{h}','-r',str(fps),'-i','-','-an','-c:v','libx264','-preset','veryfast','-qp','0',*tags,str(dst)],stdin=subprocess.PIPE)
    previous=None;hero=None;guests=[];runs=[];stats=dict(frames=0,guestFrames=0,uncertain=[],focusFrames=0,fps=fps,targetStart=start,presenterSamples=[]);nn=0
    if automatic:stats.update(mode=presenter_tracking.MODE,shots=shot_reports,trackFrames=sum(i is not None for i in chosen))
    if automatic and verified is not None:stats.update(evidenceRevision=face_evidence.REVISION,weakDetectionRanges=[],weakDetectionFrames=0)
    if plan.get('guestSticker') and not overlay:stats['guestSamples']=[]
    yy,xx=np.ogrid[:h,:w];full=(0,0,1,1);limited=not ('-color_range' in tags and tags[tags.index('-color_range')+1]=='pc')
    try:
        while True:
            raw=decode.stdout.read(size)
            if not raw:break
            if len(raw)!=size:raise ValueError('人脸检查收到不完整帧')
            buf=np.frombuffer(raw,dtype=np.uint8).copy()
            if automatic:
                if nn>=len(detected):raise ValueError('自动跟踪与渲染帧数不一致')
                faces=detected[nn];confident=confident_frames[nn];cut=nn in boundaries
            else:
                im=cv2.cvtColor(buf.reshape(h*3//2,w),cv2.COLOR_YUV2BGR_I420)
                confident=[];faces=boxes(im,model,confident);mini=cv2.resize(im,(48,64)).astype('int16')
                cut=previous is not None and np.abs(mini-previous).mean()>29
                previous=mini
            if cut:hero=None;guests=[]
            idx=chosen[nn] if automatic else None if overlay else match(pins.get(nn,hero),faces)
            hero=faces[idx] if idx is not None else None
            outsiders=[b for i,b in enumerate(faces) if i!=idx and (not automatic or verified is None or i in verified[nn])]
            if automatic and verified is not None and any(i!=idx and i not in verified[nn] for i in range(len(faces))):
                face_evidence.append_range(stats['weakDetectionRanges'],nn)
                stats['weakDetectionFrames']+=1
            # Bridge detector dropouts; a repeated observation refreshes its coverage.
            guests=[(b,until) for b,until in guests if until>=nn and not any(overlap(b,v)>.18 for v in outsiders) and not (hero is not None and overlap(b,hero)>.18)]
            guests.extend((b,nn+round(.6*fps)) for b in outsiders)
            covers=[b for b,_ in guests]
            covers+= [c['box'] for c in manual if c['frame']<=nn<=c['end']]
            if 'guestSamples' in stats:
                evidence=[b for b in confident if hero is not None and overlap(b,hero)<=.18]
                stats['guestSamples'].append([nn,bool(cut),covers if hero is not None else [],evidence])
            if (not overlay and hero is None) or (overlay and not faces):
                # No detection is not evidence that the whole frame is a face.
                # Mask detected/non-presenter tracks, preserve charts and empty scenes,
                # and expose the detector gap for review instead of pixelating all footage.
                if runs and runs[-1][1]==nn-1:runs[-1][1]=nn
                else:runs.append([nn,nn])
            Y=buf[:w*h].reshape(h,w);U=buf[w*h:w*h*5//4].reshape(h//2,w//2);V=buf[w*h*5//4:].reshape(h//2,w//2)
            for rect in covers:
                for plane in (Y,U,V):mosaic(plane,rect,w)
            if covers:stats['guestFrames']+=1
            t=start+nn*1000/fps
            if hero is not None and nn%max(1,round(fps/4))==0:
                stats['presenterSamples'].append([round(t),*hero])
            if hero is not None and not overlay and any(n['start']<=t<n['end'] for n in focus):
                from .reference_styles import spotlight
                x,y,bw,bh=hero
                radius=np.sqrt(((xx/w-x-bw/2)/max(.18,2.15*bw))**2+((yy/h-y-bh*.92)/max(.14,1.9*bh))**2)
                gain=(1-np.clip((radius-.64)/.70,0,1)*spotlight(plan)/255).astype('float32')
                floor=16 if limited else 0
                Y[:]=np.clip((Y.astype('float32')-floor)*gain+floor,0,255)
                chroma=gain[::2,::2]
                for plane in (U,V):plane[:]=np.clip((plane.astype('float32')-128)*chroma+128,0,255)
                stats['focusFrames']+=1
            encode.stdin.write(buf.tobytes());nn+=1
        encode.stdin.close()
        if decode.wait() or encode.wait() or not nn:raise ValueError('逐帧人脸保护未完成')
        if automatic and nn!=len(detected):raise ValueError('自动跟踪与渲染帧数不一致')
    finally:
        for proc in (decode,encode):
            if proc.poll() is None:proc.kill();proc.wait()
    stats.update(frames=nn,uncertain=runs,part=part)
    return stats
