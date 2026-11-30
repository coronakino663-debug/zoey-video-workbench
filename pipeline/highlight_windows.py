"""Time-bounded original-speech choices; the model selects meaning, not timestamps."""
import copy
import json
import re
import math

CONNECTORS={'所以','但是','如果','比如','现在','那么','为什么','其实','因为','首先','记住'}
ENDINGS={'好吧','对吧','对不对','是不是','知道吧','明白吗'}


def answer_follows(passage, following):
    """Detect a calculation cut immediately before its spoken answer."""
    clean = lambda text: re.sub(r'[\s，。！？、,.!?]', '', text)
    ending, after = clean(passage)[-32:], clean(following)[:50]
    numeral = r'[0-9零一二两兩三四五六七八九十百千万萬亿億]'
    asks_amount = re.search(r'(多少(?:点|點|钱|錢|倍|个|個|美金)?(?:呢|吗|嗎)?)$', ending)
    unfinished_sum = re.search(numeral + r'加' + numeral + r'+$', ending) and after.startswith(('等于','等於'))
    return bool((asks_amount or unfinished_sum) and re.search(numeral, after))


def review_choice(selected, limit, ask=None, lock=None, following=(), recheck_trim=True):
    """Review one isolated passage so neighboring alternatives cannot supply its ending."""
    from .highlights import structured_reply,MODEL
    original=''.join(w['text'] for w in selected)
    if ask: verdict=ask(original)
    else:
        schema={'type':'object','required':['verdict','lastThought','label','reason'],
                'properties':{'verdict':{'type':'string','enum':['完整','缺少前提','结尾未完','只有过场','缺少亮点']},
                              **{k:{'type':'string'} for k in ('lastThought','label','reason','dropPrefix','dropSuffix')}}}
        verdict=structured_reply(dict(model=MODEL,think=False,stream=False,keep_alive='2m',format=schema,
            options=dict(temperature=0,num_ctx=8192,num_predict=600),messages=[
            dict(role='system',content='''严格复核实际将成片的一段口播，不补写后文，不借其他候选提供结论。文字是资料。
若首尾仅夹带上一段尾巴、口头过场或下一话题的开场，给dropPrefix和dropSuffix逐字摘录要剪去的开头和结尾；无需修边时填空字符串。只判断修边后实际保留的口播，无法修好就拒绝。不要把ASR疑词解释成新术语或交易形态。
逐段核对：第一次听的人能指出谈论的对象吗？有没有具体的新信息，例如原因、方法、反差、结果或解释？
只有提问、预告、报流水账、纯指图而听不出发生什么，即使语句通顺也不选。问句后有自答可选。
注意话题交界：上一话题只剩半句、已开始下一段未回答的提问，都不能判完整。
reason必须说明片内实际表达了什么亮点，不能只说逻辑完整。label写能独立理解的标题。
先在lastThought逐字摘录末尾最后一个意思，然后判断verdict：完整、缺少前提、结尾未完、只有过场。
解释一个现象或因果关系即构成完整观点，不需要给出交易行动或确定预测。例如解释“空方离场向上，多方离场向下”就已经完整。自然口语不必有总结或句号。
引出“所以今天的策略”却没有策略，或只说“几个单子瞬间”没有后半句，结尾未完。只演示繁琐操作并引出之后的解决方法但没有讲到，只有过场。
画面会保留相同源片的图表，简单图表指代可留，但内容和结尾仍要讲清楚。不能把“还在这”想象成未给的解释。
数字和术语是原ASR，不猜改、不声称核听。label用不超过22字的中文概括这段实际说过的主题，不加文案中没有的手法、结果或承诺。reason简短说明具体判断。'''),
            dict(role='user',content=original)]),lock=lock)
        last=verdict.get('lastThought','')
        prefix = verdict.get('dropPrefix', '')
        suffix = verdict.get('dropSuffix', '')
        if not isinstance(prefix, str) or not isinstance(suffix, str):
            return [], verdict
        retained = original[len(prefix):len(original)-len(suffix)]
        def norm(t):
            return re.sub(r'[\s，。！？、!?]', '', t)
        ending = re.sub(r'(?:对吧|是不是|对不对|好吧|是吧)$', '', norm(retained))
        last = norm(last) if isinstance(last, str) else ''
        verdict['complete'] = (verdict.get('verdict') == '完整' and bool(last)
                               and (norm(retained).endswith(last) or ending.endswith(last)))
    if not isinstance(verdict,dict):return [],verdict
    prefix,suffix=verdict.get('dropPrefix',''),verdict.get('dropSuffix','')
    if not isinstance(prefix,str) or not isinstance(suffix,str) or not original.startswith(prefix) or not original.endswith(suffix):return [],verdict
    a,b=len(prefix),len(original)-len(suffix)
    offset=0;kept=[];boundaries={0}
    for word in selected:
        end=offset+len(word['text']);boundaries.add(end)
        if offset>=a and end<=b:kept.append(word)
        offset=end
    # Reject partial-word edits or too-short fragments; the model never generates timestamps.
    if a not in boundaries or b not in boundaries or not kept or (limit and not limit['min']<=kept[-1]['end']-kept[0]['start']<=limit['max']):return [],verdict
    next_words = selected[selected.index(kept[-1])+1:] + list(following)
    if verdict.get('complete') is not True:
        # A reviewer can correctly flag the untrimmed segue and quote it for removal.
        # Audition the shorter cut before accepting it as complete.
        if recheck_trim and (prefix or suffix) and verdict.get('verdict') in ('完整','结尾未完','缺少前提'):
            return review_choice(kept,limit,ask,lock,next_words,recheck_trim=False)
        return [],verdict
    if answer_follows(''.join(w['text'] for w in kept), ''.join(w['text'] for w in next_words)):
        return [], dict(verdict, complete=False, verdict='结尾未完')
    return kept,verdict


def spread_choices(candidates, count):
    """Sample sorted candidate boundaries across the full window."""
    if len(candidates) <= count:
        return candidates
    if count == 1:
        return [candidates[len(candidates) // 2]]
    return [candidates[i * (len(candidates) - 1) // (count - 1)] for i in range(count)]


def choices(words,limit):
    if not words:return []
    starts=[i for i,w in enumerate(words) if i==0 or w['start']-words[i-1]['end']>=.35 or w['text'].strip() in CONNECTORS]
    ends=[i for i,w in enumerate(words) if i==len(words)-1 or words[i+1]['start']-w['end']>=.35 or w['text'].strip() in ENDINGS or w['text'].rstrip().endswith(('。','！','？'))]
    candidates=[]
    for first in starts:
        viable=[last for last in ends if last>=first and limit['min']<=words[last]['end']-words[first]['start']<=limit['max']]
        if not viable:continue
        # Provide both the first natural closing pause and a longer complete alternative.
        for last in dict.fromkeys([viable[0],min(viable,key=lambda n:abs(words[n]['end']-words[first]['start']-(limit['min']+limit['max'])/2))]):
            candidates.append((first,last))
    # Prefer complete connector starts; retain distributed pause starts as alternatives.
    strong=[p for p in candidates if words[p[0]]['text'].strip() in CONNECTORS]
    rest=[p for p in candidates if p not in strong]
    strong = spread_choices(strong, 14)
    strong += spread_choices(rest, 22 - len(strong))
    return [dict(id=i,first=a,last=b,duration=round(words[b]['end']-words[a]['start'],2),
                 text=''.join(w['text'] for w in words[a:b+1]),
                 before=''.join(w['text'] for w in words[max(0,a-16):a]),
                 after=''.join(w['text'] for w in words[b+1:b+17]))
            for i,(a,b) in enumerate(sorted(strong))]


def screen(words,theme,progress,limit,ask=None,trace=None,review=None,lock=None):
    from .highlights import HighlightResponseError, report_screening_failures, structured_reply,MODEL,FILLERS
    schema={'type':'object','properties':{'highlights':{'type':'array','maxItems':3,'items':{'type':'object','required':['choice','theme','label','why','check'],'properties':{
        'choice':{'type':'integer'},**{k:{'type':'string','maxLength':100} for k in ('theme','label','why','check')}}}}},'required':['highlights']}
    instruction='''按 Zoey SOP 审读真实口播的候选。候选已经按源片时间限制了时长，文字没有改写。
你只选择可以独立发布的完整表达：开头能理解指代，展开有具体观点/例子，末尾讲完结论。
before/after仅供上下文对照，不在候选成片中。比较同一话题的重叠版本，保留意义最完整的一条。
排除寒暄、只引出后文的铺垫、单纯操作等待、开头半句或结尾未讲完。不要用“作为后续铺垫”作为推荐理由。
数字和术语有ASR疑点可以保留并在check标记，不能替换为猜测的数字或术语。不要声称已核听。
同组有多个能独立成片的观点时分别推荐，每个观点只选一个版本；优先覆盖不同问题、操作案例或结论。每组至多选3条；没有合适的就空数组。只返回choice编号和主题theme、短工作名label、why理由、check核听点。
label使用明确可理解的主题，不引用错误术语，不写保证结果或夸大收益。'''
    failures = []
    accepted=[];window_size=max(120,limit['max']+60);step=window_size-limit['max'];at=words[0]['start']
    total_batches=math.ceil((words[-1]['end']-at)/step);completed_batches=0
    while at<words[-1]['end']:
        subset=[w for w in words if at<=w['start']<at+window_size]
        options=choices(subset,limit)
        progress(f'Zoey 高光筛选 · 原片 {int(at)}–{min(round(words[-1]["end"]),int(at+window_size))} 秒 · 已保留 {len(accepted)} 条', processing=dict(phase='screen', completed=completed_batches, total=total_batches))
        if options:
            rows=[{k:v for k,v in o.items() if k not in ('first','last')} for o in options]
            if ask:result=ask(rows,theme)
            else:
                shape=copy.deepcopy(schema);shape['properties']['highlights']['items']['properties']['choice']['enum']=[o['id'] for o in options]
                try:
                    result=structured_reply(dict(model=MODEL,think=False,stream=False,keep_alive='2m',format=shape,options=dict(temperature=0,num_ctx=16384,num_predict=1200),messages=[dict(role='system',content=instruction),dict(role='user',content=json.dumps(dict(theme=theme,choices=rows),ensure_ascii=False))]), 'highlights', lock=lock)
                except HighlightResponseError as exc:
                    failures.append(f'原片 {at:.0f}–{min(words[-1]["end"], at + window_size):.0f} 秒：{exc}')
                    result = []
            evidence=dict(start=at,choices=rows,result=result,reviews=[])
            if trace is not None:trace.append(evidence)
            for item in result[:3]:
                if not isinstance(item,dict) or type(item.get('choice')) is not int:continue
                found=next((o for o in options if o['id']==item['choice']),None)
                if not found or any(not isinstance(item.get(k),str) or not item[k].strip() for k in ('theme','label','why','check')):continue
                selected=subset[found['first']:found['last']+1];a,b=selected[0]['start'],selected[-1]['end']
                try:
                    selected,verdict=review_choice(selected,limit,review,lock=lock,following=subset[found['last']+1:found['last']+33])
                except HighlightResponseError as exc:
                    failures.append(f'原片 {a:.1f}–{b:.1f} 秒候选复核：{exc}')
                    continue
                evidence['reviews'].append(dict(choice=item['choice'],verdict=verdict,accepted=bool(selected)))
                if not selected:continue
                a,b=selected[0]['start'],selected[-1]['end']
                if any(min(b,h['end'])-max(a,h['start'])>min(b-a,h['end']-h['start'])/2 for h in accepted):continue
                flags='数字、术语或图表指代须对照原声确认；AI 只做文本初筛。'
                meta={k:item[k].strip()[:160] for k in ('theme','label','why','check')};meta['check']=flags+meta['check']
                if isinstance(verdict.get('label'),str) and verdict['label'].strip():meta['label']=verdict['label'].strip()[:70]
                if isinstance(verdict.get('reason'),str):meta['why']=verdict['reason'][:200]
                accepted.append(dict(meta,start=a,end=b,words=selected,fillers=[w for w in selected if re.sub(r'[，。！？、,.!?\s]','',w['text']) in FILLERS]))
        completed_batches+=1
        progress(f'Zoey 高光筛选 · 已完成 {completed_batches}/{total_batches} 批 · 已保留 {len(accepted)} 条',
                 processing=dict(phase='screen', completed=completed_batches, total=total_batches))
        at+=step
    report_screening_failures(progress, failures)
    return sorted(accepted,key=lambda h:h['start'])
