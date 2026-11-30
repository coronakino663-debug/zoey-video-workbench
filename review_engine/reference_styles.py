"""Turn reference rhythm into time-bounded proposals on the current reviewed words."""
import json
import re
from pathlib import Path
from pipeline.highlights import _local
from pipeline.stage03 import MODEL

ROOT = Path(__file__).resolve().parent
PROFILES = json.loads((ROOT/'reference-profiles.json').read_text())
REF_ROOT = ROOT.parent/'data/reference-videos'
REVISION = 'rea-9572a00-r2'
ROLES = {
    'banter': {'punch':'包袱或反常识落点', 'reaction':'包袱后的自然反应', 'echo':'后段呼应前面的关键词'},
    'lesson': {'term':'明确点名的重要术语','principle':'简短、完整的原则或态度底线','counter':'反例、极端假设或带反差的比较'},
    'question': {'ask':'开头的真实问题','reply':'与提问对应的短回答','contrast':'后段的反问或态度转折'},
}
def propose(plan, validate):
    key=plan['profile']
    spec=PROFILES[key]
    cues=plan['captions']
    roles=ROLES[key]
    schema={'type':'object','properties':{'beats':{'type':'array','maxItems':4,'items':{
        'type':'object','properties':{'role':{'type':'string','enum':list(roles)},'first':{'type':'integer'},
        'last':{'type':'integer'},'word':{'type':'string'},'why':{'type':'string'}},'required':['role','first','last','word','why']}}},'required':['beats']}
    prompt=('你给已审实拍原声做剪辑分镜。参考本次模板的节奏，挑出最合适的原话。'
            'first/last 是字幕编号，含首尾。每种角色至多一次，可以留空。word 必须是其中逐字出现的一个有信息的完整词或短语；保留数字、否定、条件。'
            '不要拼接两处远隔的句子。原话没有包袱就不要假装有。不能把普通陈述当调侃。图表教学时保留解释图表的手势和全景。'
            'ask 和 reply 只选开始 6 秒的真问答。原则必须是讲者明确说的观点。时间点、称谓、术语不能来自参考片。')
    context={'节奏':spec['recipe'],'角色':roles,'已审标题':plan['title'],'剪辑备注':plan['reviewNote'],
             '新原话':[[i,round(a/1000,2),t] for i,(a,b,t) in enumerate(cues)]}
    response=_local('/api/chat',dict(model=MODEL,stream=False,think=False,keep_alive='1m',format=schema,
        options=dict(temperature=0,num_ctx=8192,num_predict=1200),messages=[dict(role='system',content=prompt),dict(role='user',content=json.dumps(context,ensure_ascii=False))]))
    raw=json.loads(response['message']['content'])['beats']
    if not isinstance(raw,list):raise ValueError('本机模型未返回分镜列表')
    # Stop the opening on a spoken boundary near the reference's first reveal.
    target={'banter':3200,'lesson':1150,'question':3950}[key]
    near=[i for i,cue in enumerate(cues) if cue[0]<target and cue[1]<=target+1250]
    opening_end=min(near,key=lambda i:abs(cues[i][1]-target)) if near else 0
    opening_type={'banter':'shrink','lesson':'opening','question':'focus'}[key]
    why={'banter':'缩幅引出对谈，句末恢复全景','lesson':'短开场交代场景，留位置给术语','question':'先把注意力放在提问者，随后打开画面'}[key]
    rows=[dict(type=opening_type,first=0,last=opening_end,reason=why,labels=[])]
    seen=set()
    mapping={'term':'callout','principle':'focus','counter':'shrink','punch':'pop','echo':'pop',
             'ask':'pop','reply':'pop','contrast':'shrink','reaction':'reaction'}
    chart=bool(re.search('保留图表|保留原画面|看挂单图|指向持仓图',plan['reviewNote']))
    def append(row):
        try:validate(plan,rows+[row])
        except ValueError:return False
        rows.append(row)
        return True

    for item in raw:
        if not isinstance(item,dict):continue
        role,first,last=item.get('role'),item.get('first'),item.get('last')
        if role not in roles or role in seen or type(first)!=int or type(last)!=int or not 0<=first<=last<len(cues):continue
        a,b=cues[first][0],cues[last][1]
        word=item.get('word','')
        if not isinstance(word,str) or not word.strip() or len(word)>13:continue
        quote=''.join(c[2] for c in cues[first:last+1])
        if word not in quote:continue
        if b-a>5200:
            # Snap a broad model citation to the cue actually containing the quoted phrase.
            matches=[j for j in range(first,last+1) if word in cues[j][2]]
            if len(matches)!=1:continue
            first=last=matches[0];a,b,quote=cues[first]
        if role in ('ask','reply') and (a>6200 or (role=='ask' and not re.search(r'吗|呢|什么|为什|是不是|对不对|怎么|哪|能不能|？|\?',quote))):continue
        if role=='reply' and not any(n.get('role')=='ask' for n in rows):continue
        if role=='reaction' and (not plan.get('reactionAsset') or 'punch' not in seen):continue
        if chart and (role in ('counter','contrast','reaction') or role=='principle' and re.search('图|上面|下方|这个地方',quote)):continue
        if role=='echo' and (a<plan['duration']*.48 or word not in ''.join(c[2] for c in cues[:first])):continue
        if role=='reaction':
            punch=next(n for n in rows if n.get('role')=='punch')
            first=punch['last']+1
            if first>=len(cues):continue
            last=first
        kind=mapping[role]
        labels=[word] if role in ('term','echo','punch') else []
        row=dict(type=kind,first=first,last=last,role=role,labels=labels,reason=str(item.get('why') or roles[role])[:160])
        if append(row):seen.add(role)

    from .zoey_timeline import content_pairs
    pairs=content_pairs(cues)
    if key=='lesson':
        if 'term' not in seen:
            # Pick a concept heard in the first third and repeated in the explanation.
            text=''.join(c[2] for c in cues)
            words={w for group in plan['speech'] for _,_,w in group if len(w)>=2 and text.count(w)>1}
            concepts={w for p in pairs for w in p['labels'] if len(w)>=2}
            words.update(concepts)
            stop={'上面','下面','要么','那么','所以','他们','那个','下方','上方','现在','这里','这个','行情','不要','是不是','哪里','地方','我们','你们','因为','也有','怎么','就是','对吧','一点','多少','如果'}
            for j,(a,b,line) in enumerate(cues):
                if a>plan['duration']*.42:break
                choices=sorted((w for w in words-stop if w in line and (w in concepts or len(w)>=3)),key=lambda w:(w not in concepts,-len(w),line.index(w)))
                if choices and append(dict(type='callout',first=j,last=j,labels=choices[:1],role='term',reason='讲者首次引出后面反复解释的概念，花字对齐这个原词')):break
        # A worked example should keep the chart and gestures visible. Shorten each
        # diagram to the actual causal chain, not the earlier mention of the same noun.
        for pair in pairs:
            if pair['type']!='diagram':continue
            a,b=cues[pair['first']][0],cues[pair['last']][1]
            if b-a<=6300:append(dict(pair,reason='按原话出现顺序揭示条件、动作与结果，保留讲者的手势和原图'))
    if key=='question':
        if 'ask' not in seen:
            for j,(a,b,line) in enumerate(cues):
                if a>5500:break
                if re.search('吗|为什么|是不是|怎么|什么|能不能|？',line):
                    if append(dict(type='pop',first=j,last=j,role='ask',labels=[],reason='原声抛出问题时整行冷色弹入，随后回到正常对白')):break
        if chart and 'contrast' not in seen:
            for pair in pairs:
                if pair['type']!='diagram' or cues[pair['first']][0]<plan['duration']*.5:continue
                j=pair['last'];last_word=pair['labels'][-1]
                if last_word in cues[j][2]:
                    append(dict(type='pop',first=j,last=j,labels=[last_word],role='reply',reason='在原声说出这一条件的结果时点亮方向词，保持图表可读'))
    if key=='banter' and 'echo' not in seen:
        # An echo can be grounded in repeated source language even on a serious clip.
        text=''.join(c[2] for c in cues)
        words={w for p in pairs for w in p['labels'] if len(w)>=2 and text.count(w)>1}
        for j in reversed(range(len(cues))):
            if cues[j][0]<plan['duration']*.58:break
            eligible=[w for w in words if w in cues[j][2] and w in ''.join(c[2] for c in cues[:j])]
            if eligible:
                word=sorted(eligible,key=lambda w:(-len(w),cues[j][2].index(w)))[0]
                if append(dict(type='pop',first=j,last=j,labels=[word],role='echo',reason='后段再次说到这个原词，用一次花字回扣前文')):break
    return validate(plan,rows)

# FFmpeg uses BGR hex. These colours belong to display titles and quoted accents.
TITLE_INK={'banter':('FAF7FF','3B48A8'),'lesson':('8DF1FF','223C46'),'question':('FFFFFF','403824')}
def accent(plan,t):
    if plan.get('visualLanguage'):return '89F5FF'
    for n in plan.get('nodes',[]):
        if n['enabled'] and n['type']=='pop' and n['start']<=t<n['end']:
            if plan.get('profile')=='question':
                return {'ask':'FFDFC4','reply':'93B8FF'}.get(n.get('role'),'89F5FF')
    return '89F5FF'

def spotlight(plan):
    if not plan.get('profile'):return 150
    # A full dark surround would erase chart evidence on board-based material.
    if re.search('保留图表|保留原画面|看挂单图|指向持仓图',plan.get('reviewNote','')):return 118
    return 250 if plan['profile'] in ('lesson','question') else 150
