"""Reuse model analysis, never human review, for identical words and rules."""
from contextvars import ContextVar
from functools import wraps
import shutil
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path


_batch_directory = ContextVar('highlight_batch_directory', default=None)


def cache_key(words,theme,limit,model_digest=None):
    from .highlights import MODEL
    base=Path(__file__).parent
    rules=hashlib.sha256(b''.join((base/name).read_bytes() for name in ('highlights.py','highlight_windows.py','highlight_payoffs.py','highlight_cache.py'))).hexdigest()
    value=dict(words=words,theme=theme,targetDuration=limit,model=MODEL,model_digest=model_digest,rules=rules)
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


def write_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, suffix='.tmp', delete=False) as f:
        try:
            json.dump(record,f,ensure_ascii=False)
            f.flush()
            os.replace(f.name,path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def write(directory,key,rows):
    write_record(Path(directory)/(key+'.json'), dict(key=key,created=time.time(),highlights=rows))


def valid_nominations(rows, item):
    if not isinstance(rows,list):
        return False
    for row in rows:
        if not isinstance(row,dict):
            return False
        for name in item['required']:
            spec = item['properties'][name]
            value = row.get(name)
            if spec['type']=='string' and (not isinstance(value,str) or not value.strip()):
                return False
            if spec['type']=='integer' and type(value) is not int:
                return False
            if 'enum' in spec and value not in spec['enum']:
                return False
    return True


def checkpoint_nominations(request):
    """Reuse successful nomination batches on retry. Review still runs on the actual words."""
    @wraps(request)
    def wrapped(payload, field=None, lock=None):
        directory = _batch_directory.get()
        if directory is None or field not in ('highlights','stories'):
            return request(payload,field,lock)
        key = hashlib.sha256(json.dumps([field,payload],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        path = directory/(key+'.json')
        item = payload['format']['properties'][field]['items']
        try:
            saved = json.loads(path.read_bytes())
            if saved['key']==key and valid_nominations(saved['rows'],item):
                return saved['rows']
        except (OSError,ValueError,TypeError,KeyError):
            pass
        rows = request(payload,field,lock)
        if valid_nominations(rows,item):
            try:
                write_record(path,dict(key=key,rows=rows))
            except OSError:
                pass
        return rows
    return wrapped


def select(words,theme,progress,limit,directory,compute=None,lock=None):
    from .highlights import select_highlights, MODEL, _local
    from .workflow import TaskDeleted
    digest = None
    if compute is None:
        models = _local('/api/tags', timeout=4).get('models', [])
        digest = next((m.get('digest') for m in models if (m.get('name') or m.get('model'))==MODEL and not m.get('remote_host')),None)
    use_cache = bool(digest) or compute is not None
    key=cache_key(words,theme,limit,digest)
    path=Path(directory)/(key+'.json')
    batches=Path(directory)/'batches'/key
    if use_cache and path.is_file():
        try:
            saved=json.loads(path.read_text());rows=saved['highlights']
            if saved['key']==key and valid(rows,words,limit):
                progress('复用相同素材与规则的 AI 初筛 · 仍待人工审核')
                return rows
        except TaskDeleted:raise
        except (OSError,ValueError,KeyError,TypeError):pass
    incomplete = False

    def track_progress(stage, **values):
        nonlocal incomplete
        incomplete |= values.get('screening_incomplete', False)
        progress(stage, **values)

    if compute is not None:
        rows=compute(words,theme,track_progress,target_duration=limit)
    else:
        token = _batch_directory.set(batches if use_cache else None)
        try:
            rows=select_highlights(words,theme,track_progress,target_duration=limit,lock=lock)
        finally:
            _batch_directory.reset(token)
    if not valid(rows,words,limit):raise ValueError('AI 初筛的来源引用或时长校验失败，请重试')
    if use_cache and not incomplete:
        write(directory,key,rows)
        if batches.is_dir():
            shutil.rmtree(batches,ignore_errors=True)
    return rows
