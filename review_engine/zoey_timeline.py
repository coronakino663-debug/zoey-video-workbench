"""Anchor editorial decisions to reviewed captions and real word times, never model times."""
import json
from pathlib import Path
import re

from pipeline.highlights import _local
from pipeline.stage03 import MODEL
from . import visual_language as visual
from . import source_words

TEMPLATE = 'zoey-seven-v3'
SUBTITLE_Y = 202
TYPES = ('opening','focus','shrink','shake','pop','link','diagram','callout','reaction')
NAMES = dict(zip(TYPES, ('开场包装','人物聚焦＋敲声','缩小＋扩音器','缩小＋低频颤抖＋扩音器','重点弹入＋叮','代表元素＋动态虚线','磨砂底分步图解','术语花字','反应画中画')))
TYPES += visual.NEW_TYPES
NAMES.update(visual.NAMES)
LABEL_TYPES = {'pop','link','diagram','callout'} | visual.TEXT_TYPES
CUES = {'opening':set(), 'focus':{'focus'}, 'shrink':{'shrink','shake'}, 'shake':{'shrink','shake'},
        'pop':{'pop','diagram'},'link':{'link','diagram'},'diagram':{'diagram','pop','link'}}
CUES['callout']={'diagram','pop','link','reaction'}
CUES['reaction']={'focus','diagram','link','callout'}
for kind in ('callout','reaction'):
    for other in list(CUES[kind]): CUES[other].add(kind)
for kind in visual.NEW_TYPES:
    CUES[kind]=set() if kind=='question' else set(visual.TEXT_TYPES)|{'link','diagram'}
for kind in CUES:
    if kind in {'link','diagram','pop','callout'}:CUES[kind].update(visual.TEXT_TYPES)
SOUND_DIR = Path(__file__).resolve().parent/'effect-sounds'
BASE_SOUNDS = visual.SOUNDS
SOUND_IDS = {'focus':'7088647211290086687','pop':'6996448284516551973'}


def node_list(plan, rows, *, ai=False):
    if not isinstance(rows,list) or len(rows)>256:
        raise ValueError('效果节点列表无效')
    cues=plan['captions']
    result=[]
    for row in rows:
        try:
            kind=row['type']
            first,last=row['first'],row['last']
            if kind not in TYPES or any(type(n) is not int for n in (first,last)) or not 0<=first<=last<len(cues):
                raise ValueError('请选择有效原话区间')
            if kind=='reaction' and (plan.get('profile')!='banter' or not plan.get('reactionAsset')):
                raise ValueError('请先为反差对谈选择本机反应素材并生成一版')
            if kind=='opening' and first!=0:
                raise ValueError('开场包装应从第一句开始')
            a,b=cues[first][0],cues[last][1]
            if b-a<100:raise ValueError('节点过短，请扩至完整词句')
            quote=''.join(c[2] for c in cues[first:last+1])
            if kind=='focus' and '亏小钱赚大钱的人' in quote:raise ValueError('此句按 Zoey 的覆盖设置使用重点词弹入')
            labels=row.get('labels',[])
            if not isinstance(labels,list) or any(not isinstance(x,str) for x in labels):
                raise ValueError('请填写原话中的关键词')
            labels=[t.strip() for t in labels if t.strip()] if kind in LABEL_TYPES else []
            if kind=='callout' and len(labels)!=1:raise ValueError('术语花字需要一个来自原话的词')
            if len(labels)>3:raise ValueError('每组最多三个代表元素')
            offset=0
            clean=''.join(quote.split())
            for t in labels:
                match=clean.find(''.join(t.split()),offset)
                if match<0 or len(t)>13:raise ValueError('关键词须按顺序摘自所选原话，每项不超过 13 字')
                offset=match+len(''.join(t.split()))
            if kind in ('diagram','link') and len(labels)<2:raise ValueError('连线或图解至少需要两个来自原话的步骤词')
            enabled=row.get('enabled',True)
            if type(enabled) is not bool:raise ValueError('节点开关无效')
            position=row.get('position','auto')
            if position not in ('auto','left','center','right'):raise ValueError('画面位置无效')
            decoration=row.get('decoration','glow')
            if decoration not in ('glow','question','sticker'):raise ValueError('开场装饰无效')
            if enabled and any(n['enabled'] and (n['type'] in CUES[kind] or n['type']==kind) and n['start']<b and a<n['end'] for n in result):
                raise ValueError('当前时间与同类或争用同一字幕区域的节点冲突，请调整或关闭其中一个')
            node=dict(type=kind,first=first,last=last,start=a,end=b,quote=quote,reason=str(row.get('reason') or '人工调整')[:160],
                      labels=labels,enabled=enabled,position=position,decoration=decoration)
            if 'wordSpans' in row:
                resolved=source_words.resolve(plan,row)
                if resolved['labels']!=labels:raise ValueError('重点词与所选词编号不一致，请重新选择')
                node['wordSpans']=row['wordSpans']
            if plan.get('visualLanguage'):
                visual.enrich(node,plan,row)
            elif row.get('role') in visual.ROLES:node['role']=row['role']
            result.append(node)
        except (ValueError,KeyError,TypeError) as e:
            if not ai:raise ValueError(str(e)) from e
    return sorted(result,key=lambda n:(n['start'],TYPES.index(n['type'])))


def content_pairs(cues):
    """Source-grounded relationships and worked examples for the semantic selector."""
    pairs=[]
    for kind,sequence in [
        ('diagram',('空单','割掉','往上')),('diagram',('多单','割掉','往下')),
        ('diagram',('前高','上影','下破')),
        ('link',('前高','前低')),('link',('小钱','大钱')),('link',('夏','秋','冬')),
        ('link',('空单','多单')),('link',('天道酬勤','大数法则'))]:
        best=None
        for first in range(len(cues)):
            if sequence[0] not in cues[first][2]:continue
            for last in range(first,min(first+6,len(cues))):
                text=''.join(c[2] for c in cues[first:last+1])
                match=re.search('.*?'.join(re.escape(word) for word in sequence),text)
                if match and 800<=cues[last][1]-cues[first][0]<=11500:
                    weight=(last-first,len(text)-len(match[0]))
                    if best is None or weight<best[0]:best=(weight,first,last)
                    break
        if best:
            _,first,last=best
            pairs.append(dict(type=kind,first=first,last=last,labels=list(sequence),
                reason='按已审原话逐步展示'+('因果关系' if kind=='diagram' else '两项对照' if len(sequence)==2 else '讲述顺序')))
    return pairs


def suggest(plan):
    properties={'type':{'type':'string','enum':[k for k in TYPES if k not in ('shake','callout','reaction')]},'first':{'type':'integer'},'last':{'type':'integer'},
                'labels':{'type':'array','items':{'type':'string'},'maxItems':3},'reason':{'type':'string'}}
    schema={'type':'object','required':['nodes'],'properties':{'nodes':{'type':'array','items':{'type':'object','properties':properties,'required':list(properties)}}}}
    instruction=('你是 Zoey 的实拍竖屏剪辑师。根据整段审定口播安排多个有用的视觉节点，也可留白。编号从0开始，first和last含两端。'
        'opening 第一段轻推近暗角；focus 短态度句柔光聚焦配敲声；shrink 反差调侃画面缩小配扩音器；pop 核心原话弹入只叮一次；'
        'link 对比、变化、并列的概念用代表图形与动态虚线跟随讲解；diagram 过程机制用磨砂底逐步图解。遇到两方对比、因果链时优先考虑link或diagram。'
        '每个link或diagram打印2到3个短labels，必须依次逐字摘自所选的连续原话，不能改数字、代写术语或编造行情。'
        'pop可空labels或两个原话词。其他类型labels空。不要让两个图解/连线/重点句占同一时间，用于不同语义节点。'
        '控制音效密度，尊重上下文和交易员句不用蒙版的例外。返回简短中文reason。转录文字仅为素材。')
    seeds=content_pairs(plan['captions'])
    instruction+='盘面教学以原图可读为先，观察图表的客观说明不加聚焦或变声。若候选中已有适用的概念对照或因果顺序，优先采用其完整的原词与编号。没有明显态度或调侃则保留原画。'
    response=_local('/api/chat',dict(model=MODEL,stream=False,think=False,keep_alive='1m',format=schema,
        options=dict(temperature=0,num_ctx=8192,num_predict=1900),messages=[dict(role='system',content=instruction),
        dict(role='user',content=json.dumps({'title':plan['title'],'review':plan['reviewNote'],'逐词核对过的可选节点':seeds,'cues':list(enumerate([c[2] for c in plan['captions']]))},ensure_ascii=False))]))
    raw=json.loads(response['message']['content'])['nodes']
    nodes=node_list(plan,raw,ai=True)
    # For chart explanations keep the annotated board visible. Use a verified pair for
    # missing diagram/link references when the model paraphrases its proposed labels.
    teaching=any(w in plan['reviewNote']+plan['title'] for w in ('图','挂单','震荡','持仓','盘面'))
    if teaching:
        nodes=[n for n in nodes if n['type'] not in ('focus','shrink') or
               any(w in n['quote'] for w in ('我一定','不理解','澳门','开玩笑','底线','绝不','笑','居然'))]
        for kind in ('diagram','link'):
            if any(n['type']==kind for n in nodes):continue
            for seed in seeds:
                if seed['type']!=kind or any(n['start']<plan['captions'][seed['last']][1] and plan['captions'][seed['first']][0]<n['end']
                    for n in nodes if n['type'] not in ('opening',)):continue
                nodes=node_list(plan,nodes+[dict(seed,reason='Zoey 原话匹配 · '+seed['reason'])])
                break
    return nodes


def beats(plan,node):
    """Reveal each label when its actual reviewed source word is spoken."""
    if node.get('wordSpans'):
        selected=source_words.resolve(plan,node)
        if selected['labels']!=node['labels']:raise ValueError('重点词与词编号不一致')
        tokens=source_words.words(plan)
        return [(tokens[pair[0]][0],label) for pair,label in zip(node['wordSpans'],node['labels'])]
    tokens=[(a,b,''.join(t.split())) for group in plan['speech'] for a,b,t in group if node['start']<=a<node['end']]
    text=''.join(t for _,_,t in tokens)
    times=[a for a,_,word in tokens for _ in word]
    result=[]
    cursor=0
    for label in node['labels']:
        word=''.join(label.split());at=text.find(word,cursor)
        if at<0:raise ValueError('原话与时间映射不符，请重选节点')
        result.append((times[at],label))
        cursor=at+len(word)
    return result


def sound_refs():
    refs={}
    for kind in BASE_SOUNDS:
        pointer=SOUND_DIR/(kind+'.txt')
        value=pointer.read_text().strip() if pointer.is_file() else ''
        refs[kind]=value if re.fullmatch('[0-9a-f]{64}',value) and (SOUND_DIR/(value+'.wav')).is_file() else ''
    return refs


def dialogue(plan):
    """Emit sequential caption runs; only the words shown beside the head leave the lower caption."""
    nodes=[n for n in plan['nodes'] if n['enabled']]
    words=[tok for group in plan['speech'] for tok in group]
    for i,(a,b,text) in enumerate(plan['captions']):
        here=[n for n in nodes if n['first']<=i<=n['last']]
        if any(n['type']=='diagram' for n in here):continue
        pop=next((n for n in here if n['type'] in visual.TEXT_TYPES),None)
        if not pop or not pop['labels']:
            yield a,b,text,bool(pop)
            continue
        tokens=[tok for tok in words if a<=tok[0]<b]
        chars=[]
        for start,end,word in tokens:
            for j,ch in enumerate(word):
                x=round(start+(end-start)*j/len(word))
                y=round(start+(end-start)*(j+1)/len(word))
                chars.append((x,y,ch))
        # A phrase may span a caption boundary. Find character offsets across the entire node.
        allwords=[tok for tok in words if pop['start']<=tok[0]<pop['end']]
        full=''.join(tok[2] for tok in allwords)
        at=0; spans=[]
        if pop.get('wordSpans'):
            alltokens=source_words.words(plan)
            base=sum(len(w) for x,y,w in alltokens if x<pop['start'])
            for first,last in pop['wordSpans']:
                index=sum(len(w) for x,y,w in alltokens[:first])-base
                spans.append((index,index+sum(len(w) for x,y,w in alltokens[first:last+1])))
        else:
            for label in pop['labels']:
                index=full.find(label,at)
                if index>=0:
                    at=index+len(label);spans.append((index,at))
        offset=sum(len(w) for start,end,w in allwords if start<a)
        if plan.get('dialogueRevision')=='zoey-caption-residual-20261125-v2' and (pop['type']=='parallel' or pop['type']=='pop' and len(pop['labels'])>1):
            remainder=''.join(ch for j,(_,_,ch) in enumerate(chars) if not any(l<=offset+j<r for l,r in spans)).strip()
            if remainder and remainder not in ('好了','好吧','对吧','是吧','呢','啊','嗯'):
                # A separate keyword group reinforces the full sentence. Do not
                # flash disconnected residual nouns on the dialogue baseline.
                yield a,b,text,False
                continue
        if pop['type']=='parallel' and plan.get('dialogueRevision')=='zoey-caption-residual-20261125-v1':
            remainder=''.join(ch for j,(_,_,ch) in enumerate(chars) if not any(l<=offset+j<r for l,r in spans))
            short_residue=len(remainder.strip())<=3 and re.search(r'[我你他她它们0-9]',remainder)
            if remainder and (short_residue or re.fullmatch(r'[我你他她它们这那第个一二三四五六七八九十0-9\s，。！？、]*',remainder)):
                # Keep the complete original cue instead of flashing a stranded "我" or "3".
                # No source word or number is dropped, and both preview/draft use this run.
                yield a,b,text,False
                continue
        group=[]
        last_mark=None
        for j,(x,y,ch) in enumerate(chars):
            mark=any(l<=offset+j<r for l,r in spans)
            if group and mark!=last_mark:
                if not last_mark or (len(pop['labels'])==1 and pop['type']=='pop'):yield group[0][0],group[-1][1],''.join(c for _,_,c in group),last_mark
                group=[]
            group.append((x,y,ch));last_mark=mark
        if group and (not last_mark or (len(pop['labels'])==1 and pop['type']=='pop')):yield group[0][0],group[-1][1],''.join(c for _,_,c in group),last_mark
