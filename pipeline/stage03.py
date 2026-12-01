"""Reviewed live highlights -> versioned local edit decisions and preview jobs."""
import hashlib
import json
from pathlib import Path

from pipeline.highlights import _local
from pipeline.workflow import encode, fingerprint, now

MODEL = 'qwen3.5:9b'
TEMPLATE = 'zoey-03-v3'
RISKS = ['个人复盘分析，不构成投资建议', '理财有风险，投资需谨慎']


def picks_for(root, prep):
    path = root / 'data' / 'zoey-selections.json'
    result = json.loads(path.read_text()).get(prep['id'], []) if path.is_file() else []
    for card in prep['candidates']:
        if card.get('highlight') and card['state'] != 'discarded':
            words = card['words']
            result.append(dict(card['highlight'], id=card['id'], source_id=words[0]['source_id'],
                               text=''.join(w['text'] for w in words),
                               word_ids=[w['id'] for w in words], automatic=True))
    return result


def source_rows(words):
    rows = []
    for w in sorted(words, key=lambda w: w['start']):
        if (not rows or w['start'] - rows[-1][-1]['end'] > .45 or
                w['start'] - rows[-1][0]['start'] >= 8 or
                rows[-1][-1]['text'].rstrip().endswith(tuple('。！？!?'))):
            rows.append([])
        rows[-1].append(w)
    return rows


def ms(seconds):
    return round(seconds * 1000)


def wrap_tokens(tokens):
    """Choose balanced breaks; keep source words, units and financial terms intact."""
    terms=('仓位','止损','止盈','止营','多单','空单','挂单','价格','这个','那么','一个','单子','想法','下不进去','人机结合','实实在在','被套','套牢','行情','多丹','空丹')
    n=len(tokens)
    costs=[float('inf')]*n+[0]
    ends=[n]*n
    for i in reversed(range(n)):
        line=''
        for j in range(i+1,n+1):
            line+=tokens[j-1][2]
            length=len(line.strip())
            if length>13: break
            following=''.join(t[2] for t in tokens[j:j+5]).strip()
            penalty=(10-length)**2*.16 + (18 if length<4 and n>3 else 0)
            if j<n:
                if any(line.endswith(term[:k]) and following.startswith(term[k:])
                       for term in terms for k in range(1,len(term))):
                    penalty+=150
                if following.startswith(('但是','那么','所以','要么','我们','你说','除非','现在','一定','我不会')): penalty-=6
                if line.endswith(tuple('了。？！？，')): penalty-=5
                if line.endswith(('的','把','有','会','不','是','那么','这个')): penalty+=9
            cost=penalty+costs[j]
            if cost<costs[i]:
                costs[i],ends[i]=cost,j
    lines=[]
    i=0
    while i<n:
        j=ends[i]
        text=''.join(t[2] for t in tokens[i:j]).strip()
        if text and tokens[j-1][1]>tokens[i][0]:
            lines.append([tokens[i][0],tokens[j-1][1],text])
        i=j
    return lines


def split_pauses(tokens):
    groups=[]
    for token in tokens:
        if not groups or token[0]-groups[-1][-1][1]>300:
            groups.append([])
        groups[-1].append(token)
    return groups


def timed_text(start, end, text):
    # A manually corrected sentence has sentence timing only. Preserve every character.
    return [(round(start+(end-start)*i/len(text)),round(start+(end-start)*(i+1)/len(text)),ch)
            for i,ch in enumerate(text)]


def build_plan(root, prep, cid, draft):
    pick = next((p for p in picks_for(root, prep) if p['id'] == cid), None)
    if not pick or not isinstance(draft, dict) or not draft.get('confirmedAt'):
        raise ValueError('请在 02 确认这条高光的文案和标题')
    for field, limit in [('title',120),('projectName',100),('confirmedAt',48)]:
        if not isinstance(draft.get(field), str) or not 0 < len(draft[field].strip()) <= limit:
            raise ValueError('02 的确认信息不完整')
    source = next(s for s in prep['sources'] if s['id'] == pick['source_id'])
    by_id = {w['id']: w for c in prep['candidates'] for w in c['words'] if w['source_id'] == source['id']}
    if not all(i in by_id for i in pick['word_ids']):
        raise ValueError('高光的原词时间码不完整，请重新分析素材')
    original = source_rows(by_id[i] for i in pick['word_ids'])
    if not isinstance(draft.get('rows'),list) or len(draft['rows']) != len(original):
        raise ValueError('原片转写已变化，请回到 02 重新确认')
    omitted, groups, reviewed = [], [], []
    for row, words in zip(draft['rows'], original):
        removed = row['removed']
        if (type(row['keep']) is not bool or not isinstance(removed,list) or
            any(type(i) is not int or not 0 <= i < len(words) for i in removed) or
            not isinstance(row['text'],str) or len(row['text']) > 2000):
            raise ValueError('删词记录无效，请重新确认')
        start, end = ms(words[0]['start']), ms(words[-1]['end'])
        if not row['keep']:
            omitted.append((start,end))
            continue
        kept = [w for i,w in enumerate(words) if i not in removed]
        omitted.extend((ms(words[i]['start']),ms(words[i]['end'])) for i in removed)
        raw = ''.join(w['text'] for w in kept)
        line = raw if removed else row['text'].strip()
        if line:
            reviewed.append(line)
        if line.strip() == raw.strip():
            tokens = []
            for w in kept:
                a,b,t = ms(w['start']),ms(w['end']),w['text']
                tokens.extend([(a,b,t)] if len(t)<=13 else timed_text(a,b,t))
        else:
            tokens = timed_text(start,end,' '.join(line.splitlines()))
        groups.append(tokens)
    ranges, cursor = [], ms(pick['start'])
    last = ms(pick['end'])
    for a,b in sorted(omitted):
        if a>cursor:
            ranges.append([cursor,min(last,a)])
        cursor=max(cursor,b)
    if cursor<last:
        ranges.append([cursor,last])
    supplied = [[ms(a),ms(b)] for a,b in draft['cutRanges']]
    if not ranges or ranges != supplied or '\n'.join(reviewed) != draft['text']:
        raise ValueError('确认文案与原片删接区间不一致，请回到 02 核对')
    if not reviewed:
        raise ValueError('没有可剪的原话')
    timeline, captions, speech, target = [], [], [], 0
    for a,b in ranges:
        timeline.append({'sourceStart':a,'sourceEnd':b,'targetStart':target})
        for tokens in groups:
            mapped=[(target+max(a,x)-a,target+min(b,y)-a,t) for x,y,t in tokens if x<b and y>a]
            for group in split_pauses(mapped):
                speech.append(group)
                captions.extend(wrap_tokens(group))
        target += b-a
    return dict(template=TEMPLATE, projectName=draft['projectName'], title=draft['title'],
                source={k:source[k] for k in ('id','path','size','mtime_ns','edge_sha256','name')},
                duration=target, ranges=timeline, captions=captions, speech=speech, risk=RISKS, reviewNote=pick.get('check',''),
                units='milliseconds', confirmedAt=draft['confirmedAt'],
                **(dict(mediaPolicy='editing-input-v1',framing=source['media']['framing']) if source.get('media') else {}))


def suggest(plan):
    speech=plan['speech']
    if not speech:
        return None
    schema={'type':'object','required':['lines','effect','quote','reason'],'properties':{
        'lines':{'type':'array','items':{'type':'string'}},
        'effect':{'type':'string','enum':['none','pop','shrink']},
        'quote':{'type':'string'},'reason':{'type':'string'}}}
    blocks=[''.join(t[2] for t in group) for group in speech]
    messages=[{'role':'system','content':'你是 Zoey 的实拍剪辑师。按顺序返回每一个原话块（lines 数组，和输入等长），只插入竖线 | 分隔一次显示的单行字幕，每行尽量 4 到 13 字。按自然语义断句，不拆术语、数字和否定，不改错字，不删补任何字。返回 effect：pop 适合关键词向上弹入加叮，shrink 适合调侃或反差时缩小画面加扩音器，无需包装则 none。至多一处。quote 逐字复制一个语义完整且简短的已保留原话，最好是完整短语，不强调 ASR 疑点、数字或残句；不得改字。reason 简要用中文说明。'},
              {'role':'user','content':encode(dict(title=plan['title'],check=plan['reviewNote'],blocks=blocks))}]
    res=_local('/api/chat',dict(model=MODEL,stream=False,think=False,keep_alive=0,format=schema,
               options=dict(temperature=0,num_ctx=8192,num_predict=2500),messages=messages))
    try:
        item=json.loads(res['message']['content'])
        if item['effect'] not in ('none','pop','shrink'):
            raise ValueError()
        quote=item['quote'].strip()
        candidates=[]
        captions=[]
        lines=item.get('lines',[])
        for k,tokens in enumerate(speech):
            # Accept only exact source text. Boundaries must coincide with ASR word edges.
            original=blocks[k]
            normalized=lambda t: ''.join(t.split())
            pieces=lines[k].split('|') if isinstance(lines,list) and len(lines)==len(speech) and isinstance(lines[k],str) else []
            offsets=set()
            if pieces and normalized(''.join(pieces))==normalized(original):
                length=0
                for part in pieces[:-1]:
                    length+=len(normalized(part))
                    offsets.add(length)
            clean=normalized(original)
            for term in ('止损','止盈','止营','仓位','行情','被套','套牢','挂单','价格','人机结合','多丹','空丹'):
                start_at=0
                while (pos:=clean.find(term,start_at))>=0:
                    offsets.difference_update(range(pos+1,pos+len(term)))
                    start_at=pos+len(term)
            needle=normalized(quote)
            start=clean.find(needle) if item['effect']!='none' and 2<=len(needle)<=13 else -1
            boundaries=[0]
            for _,_,word in tokens:
                boundaries.append(boundaries[-1]+len(normalized(word)))
            anchor=None
            if start>=0 and start in boundaries and start+len(needle) in boundaries:
                anchor=(start,start+len(needle))
                offsets={n for n in offsets if not anchor[0]<n<anchor[1]}|set(anchor)
            last=0
            for j in range(1,len(tokens)+1):
                if j<len(tokens) and boundaries[j] not in offsets:
                    continue
                group=tokens[last:j]
                if anchor==(boundaries[last],boundaries[j]) and group[-1][1]-group[0][0]>=300:
                    candidates.append(len(captions))
                    captions.append([group[0][0],group[-1][1],''.join(t[2] for t in group).strip()])
                else:
                    captions.extend(wrap_tokens(group))
                last=j
        if not captions:
            raise ValueError()
        plan['captions']=captions
        if len(candidates)!=1:
            return None
        i=candidates[0]
        a,b,quote=captions[i]
        return dict(type=item['effect'],start=a,end=b,cue=i,quote=quote,reason=str(item['reason'])[:160])
    except (KeyError,TypeError,ValueError) as exc:
        raise ValueError('本地千问没有返回有效的字幕节点，可重试或生成基础版') from exc


def enqueue(workflow,payload):
    prep=workflow.get_preparation(payload['task'])
    cid,draft=payload['clip'],payload['draft']
    plan=build_plan(workflow.root,prep,cid,draft)
    for key in ('withAI','showTitle'):
        if type(payload.get(key)) is not bool:
            raise ValueError('请选择预览设置')
        plan[key]=payload[key]
    vid=hashlib.sha256(encode(plan).encode()).hexdigest()[:32]
    with workflow.db() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT OR IGNORE INTO live_cuts VALUES (?,?,?,?,?,?,?)',
                   (vid,prep['id'],cid,now(),encode(draft),encode(plan),''))
        db.execute("INSERT OR IGNORE INTO jobs(kind,target_id,state) VALUES ('stage03',?,'queued')",(vid,))
        db.execute("UPDATE jobs SET state='queued',error=NULL WHERE kind='stage03' AND target_id=? AND state='failed'",(vid,))
    return vid


def versions(workflow):
    with workflow.db() as db:
        rows=db.execute("""SELECT c.*,j.state,j.error FROM live_cuts c JOIN jobs j
            ON j.kind='stage03' AND j.target_id=c.id WHERE c.task NOT IN (SELECT id FROM task_trash) ORDER BY c.created DESC,c.id""")
        result=[]
        for r in rows:
            plan=json.loads(r['plan'])
            result.append(dict(id=r['id'],task=r['task'],clip=r['clip'],created=r['created'],draft=json.loads(r['draft']),
                state=r['state'],error=r['error'],progress=r['progress'],model=plan.get('model'),
                template=plan['template'],withAI=plan['withAI'],showTitle=plan['showTitle'],effect=plan.get('effect'),duration=plan['duration']))
        return result


def render_job(workflow,vid):
    from pipeline.stage03_media import render_preview
    with workflow.db() as db:
        plan=json.loads(db.execute('SELECT plan FROM live_cuts WHERE id=?',(vid,)).fetchone()[0])
    def progress(text):
        with workflow.db() as db:
            db.execute('UPDATE live_cuts SET progress=? WHERE id=?',(text,vid))
    source=plan['source']
    def check_source():
        if any(source[k]!=v for k,v in fingerprint(source['path']).items()):
            raise ValueError('原片已变化，请重新导入并核听')
    check_source()
    if 'effect' not in plan:
        progress('本地千问正在选择效果节点' if plan['withAI'] else '正在准备基础字幕')
        plan['effect']=suggest(plan) if plan['withAI'] else None
        plan['model']=MODEL if plan['withAI'] else None
        with workflow.db() as db:
            db.execute('UPDATE live_cuts SET plan=? WHERE id=?',(encode(plan),vid))
    progress('正在剪接原声、画面与字幕')
    folder=workflow.root/'outputs'/'stage03'/vid
    folder.mkdir(parents=True,exist_ok=True)
    render_preview(folder,plan)
    check_source()
    with workflow.db() as db:
        db.execute('UPDATE live_cuts SET plan=? WHERE id=?',(encode(plan),vid))
    (folder/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    progress('预览已生成，待人工复审')
