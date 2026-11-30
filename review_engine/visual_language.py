"""Versioned, source-grounded Zoey visual language shared by agent, preview and editor."""
from pathlib import Path
import hashlib
import math

REVISION = 'zoey-visual-20261125-v2'
HANDBOOK = Path.home()/'Desktop/用户剪辑偏好与AI执行手册_2026-11-24.md'
NEW_TYPES = ('question','check','cross','money','glow','parallel','burst','typewriter')
NAMES = {
 'question':'疑问贴纸＋暗角＋敲声', 'check':'肯定勾选＋提示音', 'cross':'否定红叉＋错误音',
 'money':'金额滚入＋Pling', 'glow':'重点模糊发光＋闪光音', 'parallel':'并列展开＋唰',
 'burst':'情绪贴字＋放射线', 'typewriter':'分步打字强调',
}
ROLES = ('question','answer','principle','counterexample','contrast','amount','parallel','progression','emotion','recap','term','explanation',
         'ask','reply','punch','echo','counter','reaction')
TEXT_TYPES = {'pop','callout','money','glow','parallel','burst','typewriter','check','cross'}
SOUNDS = {'pop':'叮','focus':'综艺清脆敲声','pling':'Pling','whoosh':'唰','flash':'高音闪光转场','correct':'正确提示音','error':'错误音效'}
SOUND_FOR = {'pop':'pop','callout':'pop','focus':'focus','question':'focus','money':'pling','glow':'flash','parallel':'whoosh','check':'correct','cross':'error'}
MOTIONS = {'pop':'向上弹入并回弹','callout':'大字揭晓并回弹','question':'后层问号缩小','check':'勾先出现，原词随后入场','cross':'原词后层红叉','money':'原金额滚入','glow':'模糊光晕收为清晰重点字','parallel':'逐词向左模糊展开','burst':'放射线先入、贴字分次出现','typewriter':'逐字显现与光标','shrink':'居中缩小＋扩音器＋放缓颤抖','shake':'居中缩小＋扩音器＋放缓颤抖'}

def rules_document():
    try:
        use_handbook=HANDBOOK.is_file()
    except OSError:
        use_handbook=False
    path=HANDBOOK if use_handbook else Path(__file__).with_name('zoey-preferences.md')
    if not path.is_file():raise ValueError('Zoey 剪辑手册缺失')
    return path,path.read_text()

def rules_excerpt():
    _,text=rules_document()
    sections=text.split('\n## ')
    return '\n## '.join(s for s in sections if s.startswith(('1 ','3 ','4 ','5 ','8 ')))

def palette(plan):
    # BGR for ASS; ordinary emphasis always retains the confirmed pale yellow.
    return '89F5FF'

def enrich(node, plan, row):
    kind=node['type']
    role=row.get('role','explanation')
    if not isinstance(role,str) or not role.strip() or len(role)>48 or role in ('focus','callout','shrink','shake','pop','glow'):
        raise ValueError('role 请写语义作用，例如核心观点、揭晓答案、夸张反例，不要填特效名称')
    level=row.get('intensity','medium')
    if level not in ('soft','medium','strong'):raise ValueError('强调力度无效')
    group=row.get('scaleGroup','scene')
    if group!='scene':raise ValueError('缩放图层分组无效')
    node.update(role=role,intensity=level,scaleGroup=group,
        provenance='用户调整' if row.get('provenance')=='用户调整' else 'AI 补充，待审片',
        motion=MOTIONS.get(kind,''),resourceStatus='合成预览复现',restoreAt=node['end'])
    node['soundKind']=SOUND_FOR.get(kind,'')
    duration=node['end']-node['start']
    node['timing']={'enterMs':min(380,max(140,duration//4)), 'exitMs':min(120,duration//5), 'restoreMs':node['end']}
    if kind in ('shrink','shake'):
        node['scale']={'soft':.86,'medium':.8,'strong':.76}[level]
        node['shakeHz']=1.6
        node['shakeDegrees']={'soft':.20,'medium':.35,'strong':.50}[level]
        node['voiceEffect']='megaphone'
    if kind=='question':node['stickerLayer']='behind-dialogue'
    if kind=='cross':node['stickerLayer']='behind-selected-word'
    if kind in ('check','cross','money','glow','burst','typewriter') and len(node['labels'])!=1:
        raise ValueError('此设计需要一个来自对应原话的重点词或短语')
    if kind=='parallel' and len(node['labels'])<2:raise ValueError('并列展开需要 2–3 个按原话顺序出现的词')
    if kind=='money' and not any(c.isdigit() or c in '一二三四五六七八九十百千万亿两%' for c in node['labels'][0]):
        raise ValueError('金额滚入须引用原话中的数额，不生成新数字')
    if kind=='burst' and len(node['labels'][0])>6:raise ValueError('情绪贴字最多 6 字，避免遮挡人物')
    if kind in ('focus','question') and duration>6500:raise ValueError('聚焦或疑问组合过长，请限定到一句重点表达')
    if kind in ('check','cross','money','glow','burst') and duration>6500:raise ValueError('短时强调过长，请收窄到对应原词')
    return node

def sound_events(plan):
    """One cue per semantic group; suppress simultaneous duplicate knocks."""
    events=[]
    for n in plan.get('nodes',[]):
        if not n['enabled']:continue
        kind=n.get('soundKind') or SOUND_FOR.get(n['type'])
        if not kind:continue
        hits=n.get('beats',[])
        start=hits[0][0] if hits and n['type'] not in ('focus','question') else n['start']
        if any(abs(start-e['start'])<180 for e in events):continue
        end=min(n['end'],start+(650 if kind not in ('flash','whoosh') else 460))
        if end>start:events.append(dict(kind=kind,start=start,end=end,gain={'soft':.50,'medium':.72,'strong':.85}.get(n.get('intensity'),.72),node=n['type']))
    return events


def reading_holds(plan):
    """Extend the graphic only, never its quote, voice treatment or source interval."""
    if plan.get('visualLanguage')!=REVISION:return
    active=[n for n in plan.get('nodes',[]) if n['enabled']]
    blockers=TEXT_TYPES|{'link','diagram'}
    for n in active:
        if n['type'] not in ('link','pop','parallel') or not n.get('beats'):continue
        start,text=n['beats'][-1]
        minimum=min(1300,650+len(text)*75)
        limit=min([plan['duration'],n['end']+1300]+[other['start'] for other in active if other is not n and other['type'] in blockers and other['start']>=n['end']])
        n['displayEnd']=max(n['end'],min(start+minimum,limit))
        n['restoreAt']=n['displayEnd']
        n['timing']['restoreMs']=n['displayEnd']
        n['readingHold']=dict(lastWord=text,start=start,minimumMs=minimum,visibleMs=n['displayEnd']-start)
