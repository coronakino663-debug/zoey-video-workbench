"""Original PNG sticker, frozen by hash; anonymous rectangle tracks only."""
import hashlib
from pathlib import Path
from PIL import Image
from .presenter_tracking import iou

ROOT=Path(__file__).with_name('native-resources')
RESOURCE='7069065396774587684'
SHA='e885de5a4a825382694c514239d545c6f89599f59ddbb84cbec7d87059706438'


def resource(style):
    if style=='mosaic':return None
    if style not in ('auto','sticker'):raise ValueError('旁人遮挡样式无效')
    path=ROOT/RESOURCE/'singleImage.png'
    if not path.is_file():
        if style=='auto':return None
        raise ValueError('帅哥贴纸资源缺失，请改用马赛克')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=SHA:raise ValueError('贴纸资源已变化，请重新核对')
    return dict(resourceId=RESOURCE,sha256=SHA,name='帅哥白圆贴纸',revision=2)


def tracks(samples,fps,w,h):
    """Attach consecutive guest boxes, never bridge a cut or a presenter uncertainty."""
    result=[];active=[]
    for item in samples:
        frame,cut,boxes=item[:3]
        observed=item[3] if len(item)>3 else []
        if cut:active=[]
        active=[t for t in active if t['lastFrame']==frame-1]
        used=set()
        for box in boxes:
            choices=[(iou(t['box'],box),t['index'],t) for t in active if t['index'] not in used]
            score,_,current=max(choices,default=(0,0,None),key=lambda row:row[:2])
            if score<.22:
                current=dict(index=len(result),firstFrame=frame,lastFrame=frame,box=box,points=[],observed=0)
                result.append(current);active.append(current)
            used.add(current['index']);current.update(lastFrame=frame,box=box)
            x,y,bw,bh=box;point=[frame,x+bw/2,y+bh/2,max(bw*w,bh*h)*2.15]
            current['points'].append(point)
            current['observed']+=int(any(iou(box,b)>.5 for b in observed))
    output=[]
    for track in result:
        # Brief detections keep their mosaic; avoid decorative sticker flashes.
        if track['observed']<max(3,round(fps*.25)) or track['observed']/len(track['points'])<.4:continue
        pts=track['points'];stride=max(1,round(fps*.15));chosen=pts[::stride]
        if chosen[-1][0]!=pts[-1][0]:chosen.append(pts[-1])
        output.append(dict(start=round(pts[0][0]*1000/fps),end=round((pts[-1][0]+1)*1000/fps),
            size=round(max(p[3] for p in pts)),points=[[round(f*1000/fps),round(x,5),round(y,5)] for f,x,y,_ in chosen]))
    return output


def prepare(folder,plan,w,h):
    ref=plan.get('guestSticker')
    if not ref:return []
    if ref!=resource('sticker'):raise ValueError('此版贴纸来源与冻结资源不一致')
    result=[]
    for part in plan.get('faceReview',[]):
        if part.get('part',0)<0:continue
        for track in tracks(part.get('guestSamples',[]),part['fps'],w,h):
            offset=part['targetStart'];track['start']+=offset;track['end']=min(plan['duration'],track['end']+offset)
            track['points']=[[t+offset,x,y] for t,x,y in track['points']]
            result.append(track)
    with Image.open(ROOT/RESOURCE/'singleImage.png') as opened:
        sticker=opened.convert('RGBA');sticker=sticker.crop(sticker.getbbox())
        for i,track in enumerate(result):
            size=max(24,min(round(w*.38),track['size']));track['size']=size
            # Full-canvas PNG gives native and preview the same transform origin.
            layer=Image.new('RGBA',(w,h));ratio=size/max(sticker.size)
            resized=sticker.resize((round(sticker.width*ratio),round(sticker.height*ratio)),Image.Resampling.LANCZOS)
            layer.alpha_composite(resized,((w-resized.width)//2,(h-resized.height)//2))
            track['file']=f'guest-sticker-{i}.png';layer.save(folder/track['file'])
    plan['guestStickerTracks']=result
    return result


def coordinate(points,axis,pixels):
    """FFmpeg piecewise-linear position from the same keyframes exported to Jianying."""
    expr=f'{(points[-1][axis]-.5)*pixels:.3f}'
    for left,right in reversed(list(zip(points,points[1:]))):
        a,b=left[0]/1000,right[0]/1000;x,y=(left[axis]-.5)*pixels,(right[axis]-.5)*pixels
        if b<=a:continue
        expr=f'if(lt(t,{b:.3f}),{x:.3f}+({y-x:.3f})*clip((t-{a:.3f})/{b-a:.3f},0,1),{expr})'
    return expr
