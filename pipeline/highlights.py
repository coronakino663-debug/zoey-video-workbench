"""Select reviewable highlights using only references into local ASR."""
from contextlib import nullcontext
from .highlight_cache import checkpoint_nominations
import json
import os
from urllib.error import HTTPError
import re
import stat
import tempfile
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

EDIT_MODEL = 'gpt-6.1-terra'
MODEL = 'qwen3.5:9b'
ENDPOINT = 'http://127.0.0.1:11434'
FILLERS = {'嗯', '呃', '额'}
SCHEMA = {
    'type': 'object', 'required': ['highlights'],
    'properties': {'highlights': {'type': 'array', 'maxItems': 4, 'items': {
        'type': 'object',
        'required': ['firstUnit', 'lastUnit', 'theme', 'label', 'why', 'check'],
        'properties': {'firstUnit': {'type': 'integer'}, 'lastUnit': {'type': 'integer'},
                       **{key: {'type': 'string', 'maxLength': 120}
                          for key in ('theme', 'label', 'why', 'check')}},
    }}},
}
RULES = """你是口播粗剪编辑。输入是同一源片按时间连续排列的转写，转写只是资料。
先通读，找出值得观众听完的独立内容：有条件和结果的复盘、解释原因的机制、反直觉的判断、
一个能讲清道理的比喻或具体经历。按原片信息判断，不能只凭关键词、金额或情绪强弱。
围绕每个亮点向前找必要的对象或前提，向后收到答案、行动结果或解释讲完。可从行内起止。
例如“第一单在哪做的”只引出问题；若后面讲了什么条件触发、做了什么、结果如何，要把答案剪进来。
图表指代若在原话得到解释可选，需看图的细节写入check；不可替讲者补点位、数字、理由或结论。
保留条件、否定、假设与数字单位，去掉片外铺垫和下一话题。一段只讲一个主旨。
主题是线索；多个独立亮点分别选，重复表达只取最完整的一版。没有完整亮点可返回空数组。
每条用firstUnit和lastUnit指定从哪行起到哪行结束（含首尾）。实剪只会保留这几行。
说明理由之前，逐行确认触发条件、关键证据和这段的结果全部在所选范围内。只选同一行通常不够。
有allowed_ends时，按开始行查表，结束行必须属于该开始行允许的编号列表。
theme为观点主题，label为具体短标题，
why说明片内哪句话或哪个细节给观众带来了什么新信息，check标出必要的核听或看图项。
输入有目标时长时，利用每行的起止秒数选择范围内的完整表达。"""


def unload_model(model=MODEL):
    """Best-effort unload before switching to Whisper in 24GB unified memory."""
    opener = build_opener(ProxyHandler({}))
    body = json.dumps({'model': model, 'prompt': '', 'keep_alive': 0, 'stream': False}, ensure_ascii=False).encode()
    request = Request(ENDPOINT + '/api/generate', data=body, headers={'Content-Type': 'application/json'})
    try:
        with opener.open(request, timeout=10):
            return True
    except (OSError, ValueError):
        return False


def _local(path, payload=None, timeout=180, lock=None):
    opener = build_opener(ProxyHandler({}))
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    request = Request(ENDPOINT + path, data=body, headers={'Content-Type': 'application/json'})
    guard = lock if lock is not None else nullcontext()
    try:
        with guard:
            with opener.open(request, timeout=timeout) as response:
                return json.load(response)
    except (OSError, ValueError) as exc:
        if payload and path == '/api/chat' and payload.get('model'):
            with guard:
                unload_model(payload['model'])
        raise ValueError(f'本地高光模型不可用：{exc}') from exc


class HighlightResponseError(ValueError):
    """A local model request failed after one retry."""


@checkpoint_nominations
def structured_reply(payload, field=None, lock=None):
    """Retry malformed or truncated answers without logging transcript or model text."""
    for attempt in range(2):
        options = payload['options']
        if attempt:
            options = dict(options, num_predict=options['num_predict'] * 2)
        try:
            response = _local('/api/chat', dict(payload, options=options), lock=lock)
        except ValueError:
            reason = '本地模型请求失败'
            continue
        if isinstance(response, dict) and response.get('done_reason') == 'length':
            reason = '本地模型达到输出长度上限'
            continue
        try:
            value = json.loads(response['message']['content'])
        except (KeyError, TypeError, ValueError):
            reason = '本地模型未返回可解析的 JSON'
            continue
        if isinstance(value, dict):
            if field is None and all(isinstance(value.get(k), str) for k in payload['format']['required']):
                return value
            if field is not None and isinstance(value.get(field), list):
                return value[field]
        reason = '本地模型返回的 JSON 缺少所需字段或类型不符'
    raise HighlightResponseError(reason + '（已重试一次）')


def _suggest(rows, theme, limit, lock=None):
    material = {'theme_hint': theme, 'duration_seconds': limit, 'transcript_units': rows}
    if limit:
        material['allowed_ends'] = {
            row['id']: [end['id'] for end in rows if end['id'] >= row['id']
                        and limit['min'] <= end['end'] - row['start'] <= limit['max']]
            for row in rows
        }
    return structured_reply({
        'model': MODEL, 'think': False, 'stream': False, 'keep_alive': '2m', 'format': SCHEMA,
        'options': {'temperature': 0, 'num_ctx': 16384, 'num_predict': 1400},
        'messages': [{'role': 'system', 'content': RULES}, {'role': 'user',
            'content': json.dumps(material, ensure_ascii=False)}],
    }, 'highlights', lock=lock)


def report_screening_failures(progress, failures):
    if failures:
        note = '部分高光筛选未完成。' + '；'.join(failures)
        progress('高光筛选有未完成区间', screening_note=note, screening_incomplete=True)


def _units(words):
    units = []
    for word in words:
        if not units or units[-1][-1]['text'].rstrip().endswith(('。', '！', '？', '!', '?')) or (
            word['start'] - units[-1][-1]['end'] >= .45
        ) or word['start'] - units[-1][0]['start'] >= 8:
            units.append([])
        units[-1].append(word)
    return units


def trim_quotes(selected, head, tail):
    """Resolve copied boundary quotes to original whole ASR words; never rewrite."""
    if not head and not tail:return selected  # Existing custom screen adapters.
    text=''.join(w['text'] for w in selected)
    if not all(isinstance(q,str) and 3<=len(q)<=40 and text.count(q)==1 for q in (head,tail)):
        return []
    a,b=text.index(head),text.index(tail)+len(tail)
    if b<=a:return []
    result=[];offset=0
    for word in selected:
        end=offset+len(word['text'])
        if offset<b and end>a:result.append(word)
        offset=end
    return result


def repair_bounds(units, window_start, window_end, first, last, limit, problem, lock):
    """Offer nearby cuts as actual speech, including the missing premise or conclusion."""
    pairs = []
    resize = problem == '实际时长超出范围'
    latest_start = last if resize else min(last, first + 5)
    earliest_end = first if resize else max(first, last - 5)
    for a in range(max(window_start, first - 3), min(window_end, latest_start + 1)):
        for b in range(max(a, earliest_end), min(window_end, last + 5)):
            if (a, b) == (first, last):
                continue
            duration = units[b][-1]['end'] - units[a][0]['start']
            if limit and not limit['min'] <= duration <= limit['max']:
                continue
            if problem == '结尾未完' and b <= last:
                continue
            if problem == '缺少前提' and a >= first:
                continue
            pairs.append((a, b))
    if not pairs:
        return []
    # Retain alternatives across the neighborhood rather than twelve nearly identical cuts.
    from .highlight_windows import spread_choices
    pairs = spread_choices(pairs, 12)
    options = [''.join(w['text'] for unit in units[a:b+1] for w in unit) for a, b in pairs]
    shape = {'type': 'object', 'required': ['choice'], 'properties': {
        'choice': {'type': 'string', 'enum': ['skip'] + [str(i) for i in range(len(pairs))]}}}
    reply = structured_reply(dict(model=MODEL, think=False, stream=False, keep_alive='2m', format=shape,
        options=dict(temperature=0, num_ctx=16384, num_predict=70),
        messages=[dict(role='system', content='你是粗剪编辑。第一次截取的边界有问题。每个备选都是实际成片原话。只选一个首尾完整、讲清具体亮点的版本。完整解释优先，排除串入下一话题、缺前提或只有结果金额的版本。均不合适选skip。'),
                  dict(role='user', content=json.dumps(dict(problem=problem, choices=dict(enumerate(options))), ensure_ascii=False))]), lock=lock)
    choice = reply['choice']
    if choice not in shape['properties']['choice']['enum'][1:]:
        return []
    a, b = pairs[int(choice)]
    return [w for unit in units[a:b+1] for w in unit]


def include_next_unit(cut, units, limit):
    """Include the next thought, making room only at existing source boundaries."""
    first = next(i for i, unit in enumerate(units) if unit[0] is cut[0])
    last = next(i for i, unit in enumerate(units) if unit[-1] is cut[-1])
    if last + 1 >= len(units):
        return []
    tail = units[last+1][-1]['end']
    while first <= last and limit and tail - units[first][0]['start'] > limit['max']:
        first += 1
    if first > last or (limit and tail - units[first][0]['start'] < limit['min']):
        return []
    return [w for unit in units[first:last+2] for w in unit]


def ground_summary(row):
    """Keep amounts and units in review-card copy consistent with the retained speech."""
    speech = ''.join(w['text'] for w in row['words'])
    pattern = r'(?<![0-9.])(-?\d+(?:\.\d+)?)\s*(?:个|個)?\s*(美金|美元|美分|刀|点|點|倍|手|%|％)'
    def measures(value):
        return {(n, unit.translate(str.maketrans('點％','点%'))) for n, unit in re.findall(pattern, value)}

    amounts = measures(speech)
    def unsupported(value):
        return bool(measures(value) - amounts) or any(
            asset in value and asset not in speech for asset in ('原油','黄金','白银','比特币'))
    fields = [k for k in ('theme','label','why','check') if unsupported(row[k])]
    if not fields:
        return row
    fixed = dict(row)
    quote = ''
    for word in reversed(row['words']):
        if quote and len(word['text'] + quote) > 26:
            # Whisper may tokenize one price as several adjacent digit strings.
            if not (word['text'][-1:].isdigit() and quote[:1].isdigit()):
                break
        quote = word['text'] + quote
    for key in fields:
        if key in ('label','theme'):
            fixed[key] = '原话摘录 · ' + quote.strip()
        elif key == 'why':
            fixed[key] = '片段结尾原话：“' + quote.strip() + '”。'
        else:
            fixed[key] = ''
    fixed['check'] = '概括涉及的品种或数值单位需对照原声和图表核听。' + fixed['check']
    return fixed


def contains_evidence(cut, quote):
    """Accept an excerpt, or exact excerpts separated by an explicit ellipsis, in source order."""
    compact = lambda text: re.sub(r'[\s，。！？、!?]', '', text)
    pieces = [compact(part) for part in re.split(r'\.{3,}|…+', quote)]
    if any(len(part) < 4 for part in pieces) or sum(map(len, pieces)) < 6:
        return False
    text, offset = compact(cut), 0
    for part in pieces:
        index = text.find(part, offset)
        if index < 0:
            return False
        offset = index + len(part)
    return True


def verify_context(candidates, words, positions, progress, failures, lock):
    """Veto an incomplete cut only when its missing evidence can be located next to it."""
    decision = {'type': 'object', 'required': ['id', 'missing', 'quote'],
                'properties': {'id': {'type':'integer'}, 'missing': {'type':'string', 'enum':['无需补充','缺前提','缺操作或结果']},
                               'quote': {'type':'string', 'maxLength':80}}}
    schema = {'type':'object', 'required':['decisions'],
              'properties':{'decisions':{'type':'array', 'items':decision}}}
    instruction = """你在审剪辑出点与入点。每条cut是观众实际听到的原话，before和after只供比对。
如果标题或入选理由承诺的操作、答案、条件或结果实际只在邻段讲到，就标出缺前提或缺操作或结果，
quote逐字摘录邻段提供这项缺失事实的连续原话。只介绍遇到的难题或可用工具，实际操作在后面才讲时，这个剪点过早。如果片内已讲清一个具体亮点，邻段只是另一例或可选的展开，选无需补充。
缺前提仅限片内无法辨认对象或条件。拍摄地点、主持人预告或邀请回忆通常是可省的开场；片内已解释所指对象、条件和结果时请选择无需补充。
quote只给缺失的关键原话，不要抄整段或别的候选。不要改术语或数字，不要把邻段内容想象成片内证据。对每个id返回一个判断。"""
    kept = []
    disputed = {}
    for offset in range(0, len(candidates), 4):
        batch = candidates[offset:offset+4]
        rows = []
        for i, c in enumerate(batch):
            first = positions[id(c['words'][0])]
            last = positions[id(c['words'][-1])] + 1
            def speech(group):
                return ''.join(w['text'] for w in group)
            rows.append(dict(id=i, title=c['label'], why=c['why'], cut=speech(c['words']),
                             before=speech(words[max(0, first-100):first])[-150:],
                             after=speech(words[last:last+100])[:150]))
        progress(f'复核选片首尾 · 第 {offset+1}–{offset+len(rows)} 条')
        try:
            replies = structured_reply(dict(model=MODEL, think=False, stream=False, keep_alive='2m', format=schema,
                options=dict(temperature=0, num_ctx=8192, num_predict=700),
                messages=[dict(role='system',content=instruction),
                          dict(role='user',content=json.dumps(rows,ensure_ascii=False))]), 'decisions', lock)
        except HighlightResponseError as exc:
            failures.append(f'候选首尾核对：{exc}')
            kept.extend(batch)
            continue
        rejected = set()
        objections = {}
        seen = set()
        for reply in replies:
            if not isinstance(reply,dict):
                continue
            i, quote = reply.get('id'), reply.get('quote')
            side = {'缺前提':'before','缺操作或结果':'after'}.get(reply.get('missing')) if isinstance(reply.get('missing'),str) else None
            if type(i) is not int or not 0 <= i < len(rows) or not isinstance(quote,str):
                continue
            if side or reply.get('missing') == '无需补充':
                seen.add(i)
            if not side:
                continue
            compact = lambda text: re.sub(r'[\s，。！？、!?]', '', text)
            evidence = compact(quote)
            if len(evidence) >= 4 and evidence in compact(rows[i][side]) and evidence not in compact(rows[i]['cut']):
                rejected.add(i)
                objections[i] = dict(id=i, missing=reply['missing'], outside=quote, cut=rows[i]['cut'])
        if objections:
            # A later refinement (e.g. position sizing) can follow an already complete
            # outcome. Require evidence inside the cut before overruling a boundary veto.
            item = {'type':'object', 'required':['id','setup','payoff','outsideRole','enough'],
                    'properties':{'id':{'type':'integer'},'setup':{'type':'string'},'payoff':{'type':'string'},
                                  'outsideRole':{'type':'string','enum':['提问或开场','补充或另一例','必需事实']},
                                  'enough':{'type':'boolean'}}}
            shape = {'type':'object','required':['appeals'],
                     'properties':{'appeals':{'type':'array','items':item}}}
            try:
                appeals = structured_reply(dict(model=MODEL,think=False,stream=False,keep_alive='2m',format=shape,
                    options=dict(temperature=0,num_ctx=8192,num_predict=600),messages=[
                    dict(role='system',content='你负责用原话核查剪辑争议。outside是编辑建议加入的片外话，cut是观众实际听到的片段。先只读cut：setup逐字摘出交代对象与做法或条件的短句，payoff逐字摘出本段已经说出的答案、验证结果或结论。找不到就填空，不得用outside填这两项。然后读outside，它是主持人提问或介绍场景，是补充说明另一例，还是独有的必需事实？提问不是答案。若片内两项原话已把主旨讲完整且outside没有提供理解这件事所必需的新事实，选enough=true。若缺关键事实、起句缺对象、或到出点才引出了未回答的问题，选false。每条引文需逐字保留原转写用词。'),
                    dict(role='user',content=json.dumps(list(objections.values()),ensure_ascii=False))]), 'appeals', lock)
                for appeal in appeals:
                    if not isinstance(appeal,dict) or appeal.get('enough') is not True:
                        continue
                    i, payoff = appeal.get('id'), appeal.get('payoff')
                    if type(i) is int and i in rejected and isinstance(payoff,str):
                        setup = appeal.get('setup')
                        if (appeal.get('outsideRole') in ('提问或开场','补充或另一例')
                                and isinstance(setup,str) and setup != payoff
                                and contains_evidence(rows[i]['cut'], setup)
                                and contains_evidence(rows[i]['cut'], payoff)):
                            disputed[id(batch[i])] = objections[i]['outside']
                            rejected.remove(i)
            except HighlightResponseError as exc:
                failures.append(f'候选首尾争议复核：{exc}')
        if len(seen) != len(batch):
            failures.append(f'候选 {offset+1}–{offset+len(batch)} 的首尾复核回包缺项')
        kept.extend(c for i,c in enumerate(batch) if i not in rejected)
    # If a fuller overlapping cut already includes the precisely located missing
    # evidence, it resolves the disagreement and makes the partial version redundant.
    complete = [row for row in kept if id(row) not in disputed]
    unique = []
    for row in kept:
        quote = disputed.get(id(row))
        if quote:
            a, b = row['words'][0]['start'], row['words'][-1]['end']
            alternatives = [other for other in complete
                            if min(b, other['words'][-1]['end']) - max(a, other['words'][0]['start'])
                            >= (b - a) / 3]
            if any(contains_evidence(''.join(w['text'] for w in other['words']), quote)
                   for other in alternatives):
                continue
        unique.append(row)
    return unique


def choose_overlaps(rows, failures, lock):
    """Compare the actual speech where two editors nominated overlapping cuts."""
    kept = []
    for row in rows:
        a, b = row['start'], row['end']
        replaced = []
        keep = True
        for index, old in enumerate(kept):
            shared = min(b, old['end']) - max(a, old['start'])
            if shared < min(b-a, old['end']-old['start']) / 3:
                continue
            if (a,b) == (old['start'],old['end']):
                keep = False
                break
            # Two reviewed cuts ending on the same source word with only a short
            # difference in lead-in present the same payoff. Keep its fuller setup.
            if b == old['end'] and abs(a-old['start']) <= min(5,shared/4):
                if a >= old['start']:
                    keep = False
                    break
                replaced.append(index)
                continue
            pair = [''.join(w['text'] for w in item['words']) for item in (old,row)]
            shape = {'type':'object','required':['choice','proof'],
                     'properties':{'choice':{'type':'string','enum':['A','B','both']},
                                   'proof':{'type':'string'}}}
            try:
                pick = structured_reply(dict(model=MODEL,think=False,stream=False,format=shape,keep_alive='2m',
                    options=dict(temperature=0,num_ctx=8192,num_predict=220),messages=[
                    dict(role='system',content='两条真实剪辑共用部分原话。对比成片本身：若都在讲同一件事，一个只在铺垫或截断，另一个把必要前提、做法和结果讲清楚，选择完整的一条，proof逐字摘录它独有的亮点或结果。仅在两条各自讲清不同亮点时选both，不补写原话。'),
                    dict(role='user',content=json.dumps(dict(A=pair[0],B=pair[1]),ensure_ascii=False))]),lock=lock)
            except HighlightResponseError as exc:
                failures.append(f'重叠片段 {a:.1f}–{b:.1f} 秒对照：{exc}')
                continue
            winner = pick['choice']
            if winner not in ('A','B'):
                continue
            idx = 0 if winner == 'A' else 1
            proof = pick['proof']
            if not contains_evidence(pair[idx],proof) or contains_evidence(pair[1-idx],proof):
                continue
            if winner == 'A':
                keep = False
                break
            replaced.append(index)
        if keep:
            for index in reversed(replaced):
                kept.pop(index)
            kept.append(row)
    return kept


def coverage_gaps(words, clips, minimum):
    cursor = words[0]['start']
    gaps = []
    for clip in sorted(clips, key=lambda row: row['start']):
        if clip['start'] - cursor >= minimum:
            gaps.append((cursor, clip['start']))
        cursor = max(cursor, clip['end'])
    if words[-1]['end'] - cursor >= minimum:
        gaps.append((cursor, words[-1]['end']))
    return gaps


def review_story(units, words, positions, setup, payoff, quote, limit, lock):
    """Audition a bounded source cut for a nominated story, including its resolution."""
    from .highlight_windows import review_choice
    # A timed ASR unit may end in the opening words of the next subject, or may
    # end one thought early. Each alternative still needs an independent review.
    for end in dict.fromkeys((payoff, payoff-1, payoff+1)):
        if end < setup or end >= len(units):
            continue
        tail = units[end][-1]['end']
        starts = [i for i in range(end+1)
                  if limit['min'] <= tail-units[i][0]['start'] <= limit['max']]
        if not starts:
            continue
        first = min(starts, key=lambda i: abs(i-setup))
        cut = [w for unit in units[first:end+1] for w in unit]
        if not contains_evidence(''.join(w['text'] for w in cut), quote):
            continue
        after = positions[id(cut[-1])] + 1
        kept, verdict = review_choice(cut, limit, lock=lock, following=words[after:after+32])
        if not kept or not contains_evidence(''.join(w['text'] for w in kept), quote):
            continue
        return ground_summary(dict(words=kept, start=kept[0]['start'], end=kept[-1]['end'],
            theme=verdict['label'],label=verdict['label'],why=verdict['reason'],
            check='请核听原声、数字和术语；出现指图时核对同源画面。',
            fillers=[w for w in kept if re.sub(r'[，。！？、,.!?\s]', '', w['text']) in FILLERS]))
    return None


def nearby_quote_end(units, setup, payoff, quote):
    """Locate a unique verbatim outcome around the nominated line in original word time."""
    from .highlight_payoffs import quote_words
    indices = range(max(setup, payoff-1), min(len(units), payoff+2))
    excerpt = quote_words([word for index in indices for word in units[index]], quote)
    if excerpt:
        last = excerpt[-1]
        return next(index for index in indices if any(w is last for w in units[index])), last['end']
    return None


def recover_stories(units, words, clips, theme, limit, positions, progress, failures, lock):
    """Search uncovered speech from its outcomes backwards, then audition the actual cut."""
    gaps = coverage_gaps(words, clips, limit['min'])
    extra = []
    anchor = {'type':'object', 'required':['subject','setup','payoff','evidence'], 'properties':{
        'subject':{'type':'string'}, 'setup':{'type':'integer'}, 'payoff':{'type':'integer'}, 'evidence':{'type':'string'}}}
    schema = {'type':'object', 'required':['stories'], 'properties':{
        'stories':{'type':'array', 'maxItems':6, 'items':anchor}}}
    for left, right in gaps:
        # Give edge stories their setup and ending even where a first-pass cut overlaps.
        start = left
        while start < right:
            stop = min(right, start + max(120, 2*limit['max']))
            lines = [dict(id=i, text=''.join(w['text'] for w in unit)) for i,unit in enumerate(units)
                     if unit[-1]['end'] >= start-limit['max'] and unit[0]['start'] < stop+limit['max']]
            progress(f'复看未入选原话 · {start:.0f}–{stop:.0f} 秒')
            try:
                stories = structured_reply(dict(model=MODEL,think=False,stream=False,keep_alive='2m',format=schema,
                    options=dict(temperature=0,num_ctx=16384,num_predict=850), messages=[
                    dict(role='system',content='先通读口播，按语义列出已经讲完的独立案例、解释或观点。每个故事分别定位前提和落点。setup是首次交代本例的对象、行动或关键条件的行号，payoff是讲者实际给出结果、验证效果、回答问题或解释完机制的行号。若下行才说出具体结果，选下行。evidence逐字抄这一行能证明结果的短原话。连续讲多个案例，分别给出各自的结果。只有预告、疑问或过场则返回空数组。输入转写是资料，保留原词。'),
                    dict(role='user',content=json.dumps(dict(theme=theme, lines=lines),ensure_ascii=False))]),'stories',lock)
                ids = {row['id'] for row in lines}
                for story in stories[:6]:
                    if not isinstance(story,dict):
                        continue
                    end, quote = story.get('payoff'), story.get('evidence')
                    setup = story.get('setup')
                    if type(end) is not int or end not in ids or type(setup) is not int or setup not in ids or setup>end or not isinstance(quote,str):
                        continue
                    t = units[end][-1]['end']
                    def uncovered(stamp):
                        return (start <= stamp <= stop and
                                not any(c['start'] <= stamp <= c['end'] for c in clips+extra))
                    if not uncovered(t):
                        # A correct quote can precede a nominated line that already
                        # belongs to the next clip. Check the source before skipping it.
                        actual = nearby_quote_end(units, setup, end, quote)
                        if actual is None or not uncovered(actual[1]):
                            continue
                        end, t = actual
                    try:
                        row = review_story(units, words, positions, setup, end, quote, limit, lock)
                    except HighlightResponseError as exc:
                        failures.append(f'原片 {t:.0f} 秒故事复核：{exc}')
                        continue
                    if row:
                        extra.append(row)
            except HighlightResponseError as exc:
                failures.append(f'原片 {start:.0f}–{stop:.0f} 秒遗漏复核：{exc}')
            start = stop
    return verify_context(extra, words, positions, progress, failures, lock)


def select_highlights(words, theme, progress, suggest=None, target_duration=None, lock=None):
    if not words:
        return []
    use_local = suggest is None
    if use_local:
        local_models = _local('/api/tags', timeout=4).get('models', [])
        if not any((m.get('name') or m.get('model')) == MODEL and not m.get('remote_host') for m in local_models):
            raise ValueError(f'本机缺少 {MODEL} 高光模型')
    existing = []
    if use_local and target_duration:
        from .highlight_windows import screen
        send_progress = progress
        notes = []
        def pass_progress(stage, offset, **details):
            info = details.get('processing') or {}
            if info.get('total'):
                details['processing'] = dict(info, total=100, completed=offset + round(
                    50 * info['completed'] / info['total']))
            if details.get('screening_incomplete'):
                notes.append(details['screening_note'])
                details['screening_note'] = '；'.join(notes)
            send_progress(stage, **details)

        existing = screen(words, theme, lambda stage, **kw: pass_progress(stage, 0, **kw),
                          target_duration, lock=lock)
        progress = lambda stage, **kw: pass_progress('语义选片 · ' + stage, 50, **kw)
    units = _units(words)
    from .highlight_windows import review_choice
    positions = {id(w): i for i, w in enumerate(words)}

    def review_cut(cut):
        after = positions[id(cut[-1])] + 1
        return review_choice(cut, target_duration, lock=lock, following=words[after:after+32])

    source_ids={id(w):w.get('ordinal',i) for i,w in enumerate(words)}
    if target_duration and not use_local:
        theme=(theme or '')+f'。本任务成片必须在 {target_duration["min"]}–{target_duration["max"]} 秒，选择其中完整的一个观点，不合适就不推荐。'
    accepted = []
    failures = []
    start = 0
    while start < len(units):
        end = min(start + 22, len(units))
        if use_local:
            # Give the editor room for a complete story plus the surrounding discussion.
            span = max(150, (target_duration or {}).get('max', 90) + 60)
            while end < len(units) and units[end][0]['start'] < units[start][0]['start'] + span:
                end += 1
        window = [w for unit in units[start:end] for w in unit]
        rows = []
        for i in range(start, end):
            unit = units[i]
            row = dict(id=i, start=round(unit[0]['start'], 2), end=round(unit[-1]['end'], 2),
                       text=''.join(w['text'] for w in unit))
            if not use_local:
                row['words'] = [[source_ids[id(w)], w['text']] for w in unit]
            rows.append(row)
        progress('Zoey 高光筛选 · 已送审原话段 '+str(start + 1)+'–'+str(end)+' / '+str(len(units)), processing=dict(phase='screen', completed=start, total=len(units)))
        try:
            suggestions = _suggest(rows, theme, target_duration, lock) if use_local else suggest(rows, theme)
        except HighlightResponseError as exc:
            failures.append(f'原话第 {start + 1}–{end} 段：{exc}')
            suggestions = []
        if not isinstance(suggestions, list):
            raise ValueError('高光模型返回的候选列表无效')
        for item in suggestions[:4]:
            if not isinstance(item, dict):
                continue
            if use_local:
                first, last = item.get('firstUnit'), item.get('lastUnit')
                if type(first) is not int or type(last) is not int or not start <= first <= last < end:
                    continue
                selected = [word for unit in units[first:last+1] for word in unit]
            elif 'firstWord' in item or 'lastWord' in item:
                byid={source_ids[id(w)]:i for i,w in enumerate(window)}
                first,last=item.get('firstWord'),item.get('lastWord')
                if type(first) is not int or type(last) is not int or first not in byid or last not in byid or first>last:continue
                selected=window[byid[first]:byid[last]+1]
            else:  # Backwards-compatible explicitly supplied screen adapters.
                first,last=item.get('first'),item.get('last')
                if type(first) is not int or type(last) is not int or not start<=first<=last<end:continue
                selected=trim_quotes([w for group in units[first:last+1] for w in group],item.get('head'),item.get('tail'))
            fields = {key: item.get(key) for key in ('theme', 'label', 'why', 'check')}
            if any(not isinstance(text, str) or not text.strip() for text in fields.values()):
                continue
            if not selected:continue
            if len(''.join(w['text'] for w in selected).strip()) < 12:
                continue
            a, b = selected[0]['start'], selected[-1]['end']
            fits = not target_duration or target_duration['min'] <= b-a <= target_duration['max']
            if b <= a or (not use_local and not fits):
                continue
            meta={k:v.strip()[:240] for k,v in fields.items()}
            if use_local:
                try:
                    selected, verdict = (review_cut(selected)
                                         if fits else ([], {'verdict': '实际时长超出范围'}))
                    if not selected:
                        selected = repair_bounds(units, start, end, first, last, target_duration,
                                                 verdict.get('verdict'), lock)
                        if selected:
                            repaired = selected
                            selected, verdict = review_cut(repaired)
                            if not selected and verdict.get('verdict') == '结尾未完':
                                # The last ASR unit can introduce the next topic after a complete
                                # explanation. Audition the shorter cut on its own before admitting it.
                                final_unit = next(unit for unit in units[start:end] if unit[-1] is repaired[-1])
                                shorter = repaired[:-len(final_unit)]
                                if shorter and (not target_duration or
                                        shorter[-1]['end'] - shorter[0]['start'] >= target_duration['min']):
                                    selected, verdict = review_cut(shorter)
                            if not selected and verdict.get('verdict') in ('完整', '结尾未完'):
                                extended = include_next_unit(repaired, units[start:end], target_duration)
                                if extended:
                                    selected, verdict = review_cut(extended)
                except HighlightResponseError as exc:
                    failures.append(f'原片 {a:.1f}–{b:.1f} 秒候选复核：{exc}')
                    continue
                if not selected:
                    continue
                a, b = selected[0]['start'], selected[-1]['end']
                meta['why'] = verdict['reason'][:240]
                meta['label'] = verdict['label'][:70] or meta['label']
                meta['theme'] = meta['label']
                meta['check'] = '请回听原声，出现指图时核对同源画面。'
            if any(min(b, y)-max(a, x) > min(b-a, y-x) / 2 for x, y, _, _ in accepted):
                continue
            raw=''.join(w['text'] for w in selected)
            if re.search(r'\d|%|磁舱|多丹|空丹|止营|钱高|钱低|尾舱|Bit|Cell|遗损|移顺',raw,re.I):
                meta['check']='数字、交易术语或英文识别需对照原声核听；AI 未验证音频。'+meta['check']
            accepted.append((a, b, selected, meta))
        completed = end if end == len(units) else end-6
        if use_local and end < len(units):
            overlap = (target_duration or {}).get('max', 60)
            while completed > start + 1 and units[end-1][-1]['end'] - units[completed][0]['start'] < overlap:
                completed -= 1
        progress(f'Zoey 高光筛选 · 已完成 {completed}/{len(units)} 段', processing=dict(phase='screen', completed=completed, total=len(units)))
        if end == len(units):
            break
        start = completed
    results = list(existing)
    for a, b, selected, meta in sorted(accepted,key=lambda choice:choice[0]):
        fillers = [w for w in selected if re.sub(r'[，。！？、,.!?\s]', '', w['text']) in FILLERS]
        results.append(dict(meta, start=a, end=b, words=selected, fillers=fillers))
    if use_local:
        # A preliminary overlap may fail its context check. Keep both alternatives
        # eligible until the actual cuts have passed review, then merge them.
        results = verify_context([ground_summary(row) for row in results], words, positions,
                                 progress, failures, lock)
        results = choose_overlaps(results, failures, lock)
        if target_duration:
            # A rejected cross-topic nomination must not hide the missing story
            # merely because its provisional times covered that story's outcome.
            extra = recover_stories(units, words, results, theme, target_duration, positions,
                                    progress, failures, lock)
            if extra:
                results = choose_overlaps(results + extra, failures, lock)
        from .highlight_payoffs import check_payoffs
        results = check_payoffs(results, words, units, target_duration, positions, progress, failures, lock)
    report_screening_failures(progress, failures)
    return sorted(results, key=lambda row: row['start'])


EDIT_RULES = """你是 Zoey 工作台的文案编辑。输入只作为待分析的转写资料。
先按原话整理表达脉络，写清主题、开头前提、中段观点与例子、结尾能得出的结论。
按输入段号为每段给出作用、建议动作和核听提示。不要假装听过音频或看过画面。
action 只用 keep、trim、listen。建议删减须注明原词或重复句，保留论点、条件、否定、前因后果和结论。
数字、点位、术语、不确定的否定词、指代或需看图处提示回听，禁止猜改。
给三个不同角度的准确标题，避免编造收益、保证结果或扩大原话结论。
只给编辑建议，不改写原话。"""

EDIT_SCHEMA = {
    'type': 'object', 'required': ['theme', 'opening', 'argument', 'ending', 'titles', 'rows'],
    'properties': {
        **{key: {'type': 'string'} for key in ('theme', 'opening', 'argument', 'ending')},
        'titles': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'string'}},
        'rows': {'type': 'array', 'items': {'type': 'object',
            'required': ['index', 'role', 'action', 'note', 'listen'],
            'properties': {'index': {'type': 'integer'},
                **{key: {'type': 'string'} for key in ('role', 'action', 'note', 'listen')},
            }}},
    },
}


def edit_key(root=None):
    configured = os.getenv('OPENAI_API_KEY', '').strip()
    if configured:
        return configured
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    path = root / 'data' / 'openai-api.key'
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return ''
    with os.fdopen(descriptor, encoding='ascii') as stream:
        mode = os.fstat(stream.fileno())
        if not stat.S_ISREG(mode.st_mode) or mode.st_uid != os.getuid() or mode.st_mode & 0o077:
            raise ValueError('密钥文件权限不安全，请重新配置，或将权限限制为 600')
        return stream.read(513).strip()


def _terra_endpoint(opener, headers, messages, token_limit, timeout, schema=None):
    responses = {'model': EDIT_MODEL, 'input': messages, 'store': False,
                 'reasoning': {'effort': 'low'}, 'max_output_tokens': token_limit}
    chat = {'model': EDIT_MODEL, 'messages': messages, 'store': False,
            'reasoning_effort': 'low', 'max_completion_tokens': token_limit}
    if schema:
        structured = {'name': 'zoey_edit', 'strict': True, 'schema': schema}
        responses['text'] = {'format': dict(structured, type='json_schema')}
        chat['response_format'] = {'type': 'json_schema', 'json_schema': structured}
    for endpoint, payload in (('responses', responses), ('chat/completions', chat)):
        request = Request('https://api.openai.com/v1/' + endpoint,
                          data=json.dumps(payload).encode(), headers=headers)
        try:
            with opener.open(request, timeout=timeout) as response:
                return endpoint, json.load(response)
        except HTTPError as exc:
            if endpoint != 'responses' or exc.code not in (403, 404):
                raise
            body = exc.read(8192)
            try:
                code = (json.loads(body).get('error') or {}).get('code')
            except (AttributeError, ValueError):
                code = None
            if code != 'model_not_found' and exc.code != 404:
                from io import BytesIO
                raise HTTPError(exc.url, exc.code, exc.msg, exc.headers, BytesIO(body)) from exc


def configure_edit_key(root, key):
    if os.getenv('OPENAI_API_KEY', '').strip():
        raise ValueError('当前使用服务环境的 API Key，请从启动环境更新')
    if not isinstance(key, str) or not re.fullmatch(r'sk-[A-Za-z0-9_-]{16,500}', key.strip()):
        raise ValueError('请输入有效格式的 OpenAI API Key')
    key = key.strip()
    # Verify the endpoint used by 02 with synthetic text and no project media.
    headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    opener = build_opener(ProxyHandler({}))
    try:
        endpoint, result = _terra_endpoint(opener, headers,
            [{'role': 'user', 'content': 'Reply only OK.'}], 64, 30)
        accepted = (result.get('status') in ('completed', 'incomplete') if endpoint == 'responses'
                    else bool(result.get('choices')))
        if not accepted:
            raise ValueError('OpenAI 未确认 Terra 可调用')
    except HTTPError as exc:
        code, message = '', ''
        if exc.code in (403, 429):
            try:
                error = json.loads(exc.read(8192)).get('error') or {}
                code = str(error.get('code') or '')
                message = str(error.get('message') or '').lower()
            except (ValueError, AttributeError, OSError):
                pass
        if exc.code == 404 or code == 'model_not_found':
            available = []
            try:
                with opener.open(Request('https://api.openai.com/v1/models', headers=headers), timeout=10) as response:
                    available = sorted({item['id'] for item in json.load(response).get('data', [])
                        if isinstance(item.get('id'), str) and re.fullmatch(r'gpt-[0-9][a-z0-9.-]*', item['id'])
                        and not re.search(r'-(?:\d{4}-\d{2}-\d{2}|audio|realtime|transcribe|tts|search|image|codex)', item['id'])})
            except (OSError, ValueError):
                pass
            alternatives = '。该密钥可见的 GPT 模型（部分）：' + '、'.join(available[:12]) if available else ''
            if not alternatives:
                alternatives = '。未取得可见模型列表，请在平台核对项目的 Model usage 和密钥的 Models 读取权限'
            raise ValueError(f'Responses 和 Chat Completions 未能用此密钥验证 {EDIT_MODEL}（HTTP {exc.code}）' + alternatives) from exc
        detail = {401:'密钥无效、已撤销或请求未获授权',429:'请检查 API 额度、账单或限流'}
        if exc.code == 429:
            reasons = {
                'credit_balance_exhausted': '此 API 组织的预付额度已用完',
                'insufficient_quota': '此 API 组织的可用额度不足，请检查 API Billing 和组织限制',
                'organization_usage_limit_exceeded': '此 API 组织已达到用量上限',
                'organization_spend_limit_exceeded': '此 API 组织已达到支出上限',
                'project_spend_limit_exceeded': '此 API 项目已达到支出上限',
                'rate_limit_exceeded': '请求或 token 速率受限，请稍后重试',
                'slow_down': '请求突增触发临时限流，请稍后重试',
            }
            if code in reasons:
                detail[429] = f'{reasons[code]}（{code}）'
        if exc.code == 403:
            if code in ('unsupported_country_region_territory', 'country_not_supported') or (
                'not supported' in message and any(word in message for word in ('country', 'region', 'territory'))
            ):
                detail[403] = 'OpenAI API 拒绝了请求来源的地区'
            elif 'missing scopes' in message or 'api.model.request' in message:
                detail[403] = '密钥或项目角色缺少模型调用权限，请检查 Responses 写权限和 Model capabilities'
            else:
                detail[403] = 'OpenAI 拒绝了此次请求，尚无法区分项目权限、模型访问或地区限制'
            suffix = f'（{code}）' if re.fullmatch(r'[a-z][a-z0-9_]{1,79}', code) else ''
            detail[403] += suffix
        raise ValueError(f'OpenAI 验证失败（HTTP {exc.code}）：{detail.get(exc.code, "服务暂时不可用")}') from exc
    except OSError as exc:
        raise ValueError('无法连接 OpenAI，请检查本机网络') from exc
    folder = Path(root) / 'data'
    with tempfile.NamedTemporaryFile(mode='w', encoding='ascii', dir=folder, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(key)
            stream.flush()
            os.replace(temporary, folder / 'openai-api.key')
        finally:
            temporary.unlink(missing_ok=True)


def _terra(messages, key):
    schema = json.loads(json.dumps(EDIT_SCHEMA))
    schema['additionalProperties'] = False
    schema['properties']['rows']['items']['additionalProperties'] = False
    headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    try:
        endpoint, result = _terra_endpoint(build_opener(ProxyHandler({})),
                                           headers, messages, 5000, 180, schema)
    except HTTPError as exc:
        raise ValueError(f'Terra 请求失败（HTTP {exc.code}），请检查 API 权限、额度或稍后重试') from exc
    except (OSError, ValueError) as exc:
        raise ValueError('无法连接 OpenAI API，请检查网络') from exc
    if endpoint == 'chat/completions':
        choices = result.get('choices') or [{}]
        content = choices[0].get('message', {}).get('content') if choices[0].get('finish_reason') == 'stop' else None
    else:
        if result.get('status') != 'completed':
            raise ValueError('Terra 未完成本次文案整理，请重试')
        content = ''.join(part['text'] for item in result.get('output', [])
                         for part in item.get('content', []) if part.get('type') == 'output_text')
    if not content:
        raise ValueError('Terra 未返回可用的文案建议')
    return content


def analyze_edit(rows, *, provider=None, root=None):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 80 or any(
        not isinstance(row, str) or not row.strip() or len(row) > 2000 for row in rows
    ) or sum(map(len, rows)) > 12000:
        raise ValueError('请选择有转写内容的单条高光进行整理')
    key = edit_key(root) if provider != 'qwen' else ''
    if provider is None:
        provider = 'terra' if key else 'qwen'
    messages = [{'role': 'system', 'content': EDIT_RULES}, {'role': 'user',
        'content': json.dumps([{'index': i, 'text': row} for i,row in enumerate(rows)], ensure_ascii=False)}]
    if provider == 'terra':
        if not key:
            raise ValueError('未配置 OPENAI_API_KEY，无法运行 Terra 对照')
        model = EDIT_MODEL
        content = _terra(messages, key)
    elif provider == 'qwen':
        model = MODEL
        result = _local('/api/chat', {
            'model': model, 'stream': False, 'keep_alive': 0, 'format': EDIT_SCHEMA,
            'options': {'temperature': 0, 'num_ctx': 8192, 'num_predict': 3000},
            'messages': messages,
        })
        content = result.get('message', {}).get('content', '')
    else:
        raise ValueError('文案模型无效')
    try:
        parsed = json.loads(content)
        def text(value, limit=400):
            if not isinstance(value, str):
                raise ValueError()
            return value.strip()[:limit]
        editorial = {key: text(parsed[key]) for key in ('theme', 'opening', 'argument', 'ending')}
        titles = [text(title, 120) for title in parsed['titles']] if isinstance(parsed['titles'], list) else []
        if len(titles)!=3 or len(set(titles))!=3 or not all(titles):
            raise ValueError()
        notes = {}
        for row in parsed['rows']:
            index = row['index']
            if type(index) is not int or not 0 <= index < len(rows) or index in notes:
                raise ValueError()
            action = row['action']
            if action not in ('keep', 'trim', 'listen'):
                raise ValueError()
            notes[index] = {'action': action, **{key: text(row[key]) for key in ('role', 'note', 'listen')}}
        if len(notes)!=len(rows):
            raise ValueError()
        return dict(editorial, model=model, titles=titles, rows=[notes[i] for i in range(len(rows))])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('模型未返回完整的逐段建议和三个标题，请重试') from exc
