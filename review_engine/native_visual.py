"""Native editable text counterparts; expose resource and rendering differences explicitly."""
import math
import pyJianYingDraft as d
from pyJianYingDraft.text_segment import TextIntro
from . import visual_language as visual
from .visual_motion import weight,clamp
from . import typography


def warnings(plan):
    if not plan.get('visualLanguage'):return []
    notes=['对白／重点词已绑定指定字体文件及剪映资源 ID；实际版式仍需在剪映核对。' if plan.get('fonts') else '指定字体尚未匹配，草稿字体与预览需在剪映核对。','文字动画使用库中同名原生预设，资源可用性和实际外观待剪映验证。']
    active=[n for n in plan.get('nodes',[]) if n['enabled']]
    if typography.calibrated(plan):
        notes.append('对白与重点词字号已做实机换算，风险白底为 50%；剪映风险字体面板仍显示系统，字距和底板尺寸尚未与网页完全一致。')
    if any(n.get('voiceEffect')=='megaphone' for n in active):
        notes.append('缩小段的网页声音为滤波预览，剪映草稿使用原生扩音器；入场与恢复共用时点，实际音色需试听。')
    if any(n['type'] in ('question','check','cross','burst') for n in active):
        notes.append('问号、勾叉、情绪贴字以独立可编辑文字形状复现；未匹配原生贴纸资源，不等同剪映贴纸。')
    if plan.get('subject'):
        notes.append('旁人遮挡及人物羽化聚焦已写入安全底片，无法作为原生蒙版单独编辑。')
    if plan.get('guestStickerTracks'):
        notes.append('帅哥贴纸使用剪映下载的透明图片，位置关键帧独立成轨；底层仍保留马赛克。图片轨道不是原生贴纸模板，剪映实际位置与跟随需复核。')
    from . import native_diagram
    if any(n['type']=='diagram' for n in active):
        notes.append('图解文字、灰底、连接线分轨；磨砂使用独立视频的模糊与矩形蒙版，几何图形是透明图片，实际外观需剪映核验。' if native_diagram.current(plan) else '图解为可编辑文字及底板近似，灰底不是原生磨砂特效。')
    if any(n['type']=='link' for n in active):
        notes.append('动态虚线使用独立文字形状近似，需核对原生实际外观。')
    if plan.get('showTitle'):notes.append('标题文字、配色分轨保留；预览光晕与装饰为近似复现，需核对。')
    if plan.get('showTitle') and plan.get('nativeTitle'):
        notes.append('已选金色花字为剪映库原生候选，资源已冻结并随草稿保存；网页为近似预览，最终外观以剪映回传为准，未确认与参考片同款。')
    if any(not plan.get('sounds',{}).get(e['kind']) for e in visual.sound_events(plan)):
        notes.append('未绑定原音效的节点使用合成试听音，并以独立音轨导出。')
    return notes


def node(n,plan,txt):
    kind=n['type'];a,b=n['start'],n.get('displayEnd',n.get('textEnd',n['end']));hits=n.get('beats',[]);y=round(plan['subtitleY']*4)
    yellow=(1,245/255,137/255)
    name='画面语言 · '+visual.NAMES.get(kind,'概念揭晓')
    if kind=='question':
        txt(name+'（文字形状）','？',a,b,clamp(n['face'][0]+135,165,610),clamp(n['face'][1]+160,390,y-30),31,(.94,.33,.29),True,shrink_intro=True)
    elif kind in ('check','cross') and hits:
        start,text=hits[0];size=min(52,450/max(1,weight(text)));width=weight(text)*size;x=max(385,155+width/2)
        txt(name+'（文字形状）','×' if kind=='cross' else '✓',start,b,x if kind=='cross' else x-width/2-28,y,23 if kind=='cross' else 16,(.92,.35,.33) if kind=='cross' else (.53,.85,.47),True,alpha=.65 if kind=='cross' else 1,pop=True)
        txt(name,text,start,b,x,y,size/4,yellow,True,pop=True)
    elif kind in ('money','glow','typewriter') and hits:
        start,text=hits[0];size=min(57,510/max(1,weight(text)))/4
        animation={'money':TextIntro.滚入,'glow':TextIntro.模糊发光,'typewriter':TextIntro.打字光标}[kind]
        txt(name,text,start,b,390,y,size,yellow,True,animation=animation)
    elif kind=='parallel':
        for i,(start,text) in enumerate(hits):
            layout=n.get('textLayouts',[{}]*len(hits))[i]
            x=layout.get('x',190+i*390/max(1,len(hits)-1));py=layout.get('y',clamp(n['face'][1]-115,365,635));size=layout.get('size',min(50,(170 if len(hits)==3 else 240)/max(1,weight(text))))
            txt(name+f' · {i+1}',text,start,b,x,py,size/4,yellow,True,animation=TextIntro.向左模糊)
    elif kind=='callout' and hits:
        start,text=hits[0]
        txt(name,text,start,b,clamp(n['face'][0],230,490),clamp(n['face'][1]-120,355,590),min(62,500/max(1,weight(text)))/4,yellow,True,pop=True)
    elif kind=='burst' and hits:
        start,text=hits[0];rx=clamp(n['face'][0],270,480);ry=clamp(n['face'][1],460,700)
        for j in range(13):
            angle=2*math.pi*j/13;x=rx+math.cos(angle)*157;yy=ry+math.sin(angle)*162
            if x<125 or yy<350 or yy>920:continue
            txt(name+f' · 放射线{j+1}','│',start,min(b,start+1100),x,yy,17,(1,1,1),True,rotation=90-angle*180/math.pi)
        for i,(dx,dy,angle) in enumerate([(-135,-100,-14),(130,-115,13),(-150,30,9),(145,45,-11),(0,-155,-4)]):
            txt(name+f' · 贴字{i+1}',text,start+100+i*135,b,clamp(rx+dx,175,620),clamp(ry+dy,370,920),9,(1,.97,.95),True,pop=True,rotation=angle)
