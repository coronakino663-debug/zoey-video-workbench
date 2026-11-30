"""Reuse model analysis, never human review, for identical words and rules."""
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path


def cache_key(words,theme,limit):
    from .highlights import MODEL
    base=Path(__file__).parent
    rules=hashlib.sha256(b''.join((base/name).read_bytes() for name in ('highlights.py','highlight_windows.py','highlight_cache.py'))).hexdigest()
    value=dict(words=words,theme=theme,targetDuration=limit,model=MODEL,rules=rules)
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def valid(rows,words,limit):
    if not isinstance(rows,list):return False
    source={w['id']:w for w in words}
    positions={w['id']:i for i,w in enumerate(words)}
    if len(source)!=len(words):return False
    for row in rows:
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) for k in ('theme','label','why','check')):return False
        group=row.get('words')
        if not isinstance(group,list) or not group or any(not isinstance(w,dict) or source.get(w.get('id'))!=w for w in group):return False
        if row.get('start')!=group[0]['start'] or row.get('end')!=group[-1]['end']:return False
        # ASR ordinals can have gaps: empty/zero-duration tokens were filtered out.
        # Require adjacency in the actual editable transcript, not consecutive raw IDs.
        if any(positions[b['id']]!=positions[a['id']]+1 for a,b in zip(group,group[1:])):return False
        if limit and not limit['min']<=row['end']-row['start']<=limit['max']:return False
        if not isinstance(row.get('fillers'),list):return False
    return True


def write(directory,key,rows):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=directory,suffix='.tmp',delete=False) as f:
        json.dump(dict(key=key,created=time.time(),highlights=rows),f,ensure_ascii=False)
    os.replace(f.name,directory/(key+'.json'))


def select(words,theme,progress,limit,directory,compute=None,lock=None):
    from .highlights import select_highlights
    from .workflow import TaskDeleted
    key=cache_key(words,theme,limit);path=Path(directory)/(key+'.json')
    if path.is_file():
        try:
            saved=json.loads(path.read_text());rows=saved['highlights']
            if saved['key']==key and valid(rows,words,limit):
                progress('复用相同素材与规则的 AI 初筛 · 仍待人工审核')
                return rows
        except TaskDeleted:raise
        except (OSError,ValueError,KeyError,TypeError):pass
    if compute is not None:
        rows=compute(words,theme,progress,target_duration=limit)
    else:
        rows=select_highlights(words,theme,progress,target_duration=limit,lock=lock)
    if not valid(rows,words,limit):raise ValueError('AI 初筛的来源引用或时长校验失败，请重试')
    write(directory,key,rows)
    return rows
