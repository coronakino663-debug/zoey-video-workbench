"""Check whether a source cut stopped just before its stated outcome."""
import json
import re

def compact(text):
    return re.sub(r'[\s，。！？、,.!?]', '', text)


def quote_words(words, quote):
    """Resolve one unambiguous quotation to original whole ASR words."""
    if not isinstance(quote, str):
        return []
    needle = compact(quote)
    parts = [compact(w['text']) for w in words]
    passage = ''.join(parts)
    at = passage.find(needle)
    if len(needle) < 5 or at < 0 or at != passage.rfind(needle):
        return []
    offset = 0
    selected = []
    for word, part in zip(words, parts):
        end = offset + len(part)
        if end > at and offset < at+len(needle):
            selected.append(word)
        offset = end
    return selected


def closing_quote(words):
    """Prefer a natural speaking boundary for a short, verbatim fallback label."""
    options = []
    suffix = ''
    for index in range(len(words)-1, -1, -1):
        word = words[index]
        suffix = word['text'] + suffix
        if len(suffix) > 52:
            break
        prior = words[index-1] if index else None
        if prior and prior['text'][-1:].isdigit() and word['text'][:1].isdigit():
            continue
        boundary = (not prior or word.get('start',0)-prior.get('end',0) >= .4
                    or prior['text'].rstrip().endswith(('。','！','？','.', '!', '?'))
                    or suffix.startswith(('所以','其实','也就是说','然后','结果','最后')))
        options.append((len(suffix) < 9, not boundary, abs(len(suffix)-28), suffix))
    return min(options)[-1] if options else words[-1]['text']


def trim_split_connector(row, following, limit):
    """A closing particle followed by half of the next conjunction is a bad edit point."""
    group = row['words']
    if len(group) < 2 or following is None or following['start'] - group[-1]['end'] > .35:
        return row
    last = group[-1]['text'].strip()
    pair = last + following['text'].strip()[:1]
    if len(last) != 1 or pair not in ('要么','要麼','但是','可是','如果','然后','然後','所以','因为','因為'):
        return row
    ending = ''.join(w['text'] for w in group[-10:-1]).rstrip()
    if not ending.endswith(('。','！','？','!','?','对吧','對吧','是吧','对不对','好吧')):
        return row
    end = group[-2]['end']
    if limit and end-row['start'] < limit['min']:
        return row
    return dict(row,words=group[:-1],end=end)


def quoted_card(row, proposed):
    """Ground new instrument codes and quantitative claims about opposing sides."""
    words = row['words']
    raw = ''.join(w['text'] for w in words)
    both_sides = (re.search(r'多[单單]|做多|买[单單]|買單', raw)
                  and re.search(r'空[单單]|做空|卖[单單]|賣單', raw))
    changed = []
    for key in ('label','theme','why'):
        value = row[key]
        codes = re.findall(r'(?<![A-Za-z])[A-Z]{3,}(?![A-Za-z])',value)
        if (any(code.lower() not in raw.lower() for code in codes) or (both_sides and re.search(r'\d',value))):
            if compact(value) not in compact(raw) and not value.startswith('原话摘录 · '):
                changed.append(key)
    if not changed:
        return row
    excerpt = quote_words(words, proposed)
    quote = ''.join(w['text'] for w in excerpt).strip()
    if not quote or len(quote) > 56:
        quote = closing_quote(words).strip()
    return dict(row, **{key: (f'片内原话：“{quote}”。' if key=='why' else '原话摘录 · '+quote)
                        for key in changed})


def check_payoffs(clips, words, units, limit, positions, progress, failures, lock):
    from .highlights import HighlightResponseError, structured_reply, MODEL, FILLERS, ground_summary
    from .highlight_windows import review_choice

    fields = {'ending': ['已讲完或下个话题','下一句才给出本例的实际结果'],
              'opening': ['保留必要前提','丢失必要前提']}
    schema = {'type':'object','required':['ending','opening','headline'],'properties':{
        **{key:{'type':'string','enum':values} for key,values in fields.items()}, 'headline':{'type':'string'}}}
    instruction = ('你在比较同一段口播的两个真实剪点。removed是用新剪点时会去掉的开场，'
        'body是保留的原话，next是原出点后紧接的第一小句。原版=removed+body，新版=body+next。'
        '判断next是否才第一次给出同一个动作的实际结果：讲到目标后才交代是否做到，或操作后才看到验证效果，都应补上。'
        '换算单位、转入其他情形、下一次演示、仅仅重复已经说出的结果都保留原版。'
        '判断去除removed后body是否仍然听得懂对象和必要条件。开场问候、日期预告通常可以省。'
        'headline从原版逐字摘一句能说明亮点的原话，不改写数字、单位和方向。')
    starts = {id(u[0]) for u in units}
    ends = {id(u[-1]) for u in units}
    result = []
    for index, row in enumerate(clips):
        first = positions[id(row['words'][0])]
        after = positions[id(row['words'][-1])] + 1
        row = trim_split_connector(row, words[after] if after < len(words) else None, limit)
        after = positions[id(row['words'][-1])] + 1
        tail = []
        for word in words[after:after+100]:
            previous = tail[-1]['end'] if tail else row['end']
            if word['end'] - row['end'] > 14 or word['start'] - previous > 4:
                break
            tail.append(word)
            if id(word) in ends and len(compact(''.join(w['text'] for w in tail))) >= 5:
                break
        following_text = ''.join(w['text'] for w in tail)
        # All cuts already passed semantic review. Reopen a cut only for a
        # nearby spoken outcome, not every continuation or new setup.
        if not re.search(r'结果|最终|最后|终于|回放|复测|验证|确认|恢复|解决|达到|降到|升至|'
                         r'省下|拿到|消失|成功|失败|完成了|做到了|没做到|仍然没|还是没|'
                         r'同步了|看清了|[赚挣亏抓省涨跌]了|换来了', following_text):
            result.append(quoted_card(row,None))
            continue
        start = first
        if tail and limit:
            while start < after and tail[-1]['end'] - words[start]['start'] > limit['max']:
                start += 1
            if start > first:
                while start < after and id(words[start]) not in starts:
                    start += 1
        material = {key: ''.join(w['text'] for w in group) for key, group in
                    [('removed', words[first:start]), ('body', words[start:after]), ('next', tail)]}
        progress(f'核对亮点落点和片内原话 · 第 {index+1}/{len(clips)} 条')
        try:
            reply = structured_reply(dict(model=MODEL, think=False, stream=False, keep_alive='2m', format=schema,
                options=dict(temperature=0,num_ctx=8192,num_predict=220), messages=[
                    dict(role='system',content=instruction),
                    dict(role='user',content=json.dumps(material,ensure_ascii=False))]), lock=lock)
        except HighlightResponseError as exc:
            failures.append(f'片段 {row["start"]:.1f} 秒落点复核：{exc}')
            reply = {}
        if (tail and start < after and reply.get('ending') == fields['ending'][1]
                and reply.get('opening') == fields['opening'][0]):
            stop = after + len(tail)
            cut = words[start:stop]
            try:
                kept, verdict = review_choice(cut,limit,lock=lock,following=words[stop:stop+32])
            except HighlightResponseError as exc:
                failures.append(f'亮点新出点复核：{exc}')
                kept = []
            if kept and kept[0] is cut[0] and kept[-1] is tail[-1]:
                row = ground_summary(dict(row,words=kept,start=kept[0]['start'],end=kept[-1]['end'],
                    label=verdict['label'],theme=verdict['label'],why=verdict['reason'],
                    fillers=[w for w in kept if compact(w['text']) in FILLERS]))
        result.append(quoted_card(row,reply.get('headline')))
    return result
