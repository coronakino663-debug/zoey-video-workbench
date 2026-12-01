"""Persistent preparation -> edited review -> explicit project creation.

No import/save operation creates projects or starts production rendering.
"""
import hashlib
import json
import math
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pipeline.highlights import select_highlights, unload_model
from pipeline import processing_progress as processing
from pipeline.review import clip_ranges, revision, validate_edit


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def fingerprint(path):
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in {'.mov', '.mp4', '.m4v', '.mkv'}:
        raise ValueError('请选择本地MOV、MP4、M4V或MKV视频文件')
    stat = path.stat()
    # Fingerprint metadata and both file edges without rereading gigabytes on every review.
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        digest.update(stream.read(1024 * 1024))
        stream.seek(max(0, stat.st_size - 1024 * 1024))
        digest.update(stream.read(1024 * 1024))
    return {'path': str(path), 'name': path.name, 'size': stat.st_size,
            'mtime_ns': stat.st_mtime_ns, 'edge_sha256': digest.hexdigest()}


class TaskDeleted(ValueError):
    """Cooperative cancellation: task is hidden, original media remains untouched."""


class Workflow:
    def __init__(self, root, inspect_source=None):
        self.root = Path(root)
        self.inspect_source = inspect_source
        self.lifecycle_lock = threading.RLock()
        self.active_operations = {}
        self.db_path = self.root / 'data' / 'workbench.sqlite3'
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS task_trash (id TEXT PRIMARY KEY, deleted_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS source_transcripts (id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS task_source_transcripts (
                    task TEXT NOT NULL, source TEXT NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY(task, source));
                CREATE TABLE IF NOT EXISTS preparations (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    state TEXT NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, preparation_id TEXT NOT NULL, candidate_id TEXT NOT NULL,
                    created_at TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL,
                    UNIQUE(preparation_id, candidate_id));
                CREATE TABLE IF NOT EXISTS live_cuts (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, clip TEXT NOT NULL, created TEXT NOT NULL,
                    draft TEXT NOT NULL, plan TEXT NOT NULL, progress TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                    target_id TEXT NOT NULL, state TEXT NOT NULL, error TEXT,
                    UNIQUE(kind, target_id));
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _preparation(self, db, pid, include_deleted=False):
        row = db.execute('SELECT body FROM preparations WHERE id=?', (pid,)).fetchone()
        if row is None:
            raise ValueError('识别准备记录不存在')
        if not include_deleted and db.execute('SELECT 1 FROM task_trash WHERE id=?',(pid,)).fetchone():
            raise TaskDeleted('任务已移到回收站，可从任务列表的回收站恢复')
        return json.loads(row['body'])

    def _save(self, db, prep):
        prep['updated_at'] = now()
        db.execute('UPDATE preparations SET state=?,updated_at=?,body=? WHERE id=?',
                   (prep['state'], prep['updated_at'], encode(prep), prep['id']))

    def get_preparation(self, pid):
        with self.db() as db:
            return self._preparation(db, pid)

    def preparations(self):
        with self.db() as db:
            return [json.loads(r['body']) for r in db.execute(
                'SELECT body FROM preparations WHERE id NOT IN (SELECT id FROM task_trash) ORDER BY created_at DESC,id DESC')]

    def projects(self):
        with self.db() as db:
            return [json.loads(r['body']) for r in db.execute(
                'SELECT body FROM projects WHERE preparation_id NOT IN (SELECT id FROM task_trash) ORDER BY created_at DESC,id DESC')]

    @contextmanager
    def task_operation(self, pid):
        # Only hold the lifecycle lock at the boundaries, never during model/GPU work.
        with self.lifecycle_lock:
            self.get_preparation(pid)
            self.active_operations[pid] = self.active_operations.get(pid, 0)+1
        try:
            yield
        finally:
            with self.lifecycle_lock:
                remaining=self.active_operations[pid]-1
                if remaining:self.active_operations[pid]=remaining
                else:self.active_operations.pop(pid,None)

    def _job_task(self, db, job):
        if job['kind']=='recognize':return job['target_id']
        table,column=('live_cuts','task') if job['kind']=='stage03' else ('projects','preparation_id')
        row=db.execute(f'SELECT {column} FROM {table} WHERE id=?',(job['target_id'],)).fetchone()
        return row[0] if row else None

    def job_task(self, job):
        with self.db() as db:return self._job_task(db,job)

    def _task_jobs(self, db, pid):
        return db.execute("""SELECT * FROM jobs WHERE target_id=? OR
            target_id IN (SELECT id FROM projects WHERE preparation_id=?) OR
            target_id IN (SELECT id FROM live_cuts WHERE task=?)""",(pid,pid,pid)).fetchall()

    def _stopping(self, db, pid):
        return bool(self.active_operations.get(pid) or any(j['state']=='running' for j in self._task_jobs(db,pid)))

    def trashed(self):
        with self.lifecycle_lock,self.db() as db:
            rows=db.execute('SELECT p.body,t.deleted_at FROM task_trash t JOIN preparations p ON p.id=t.id ORDER BY t.deleted_at DESC').fetchall()
            return [dict(json.loads(r['body']),deleted_at=r['deleted_at'],stopping=self._stopping(db,json.loads(r['body'])['id'])) for r in rows]

    def trash(self, pid):
        with self.lifecycle_lock,self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self._preparation(db,pid,include_deleted=True)
            db.execute('INSERT OR IGNORE INTO task_trash VALUES(?,?)',(pid,now()))
            for job in self._task_jobs(db,pid):
                if job['state']=='queued':db.execute("UPDATE jobs SET state='cancelled',error=NULL WHERE id=?",(job['id'],))
            return dict(id=pid,deleted=True,stopping=self._stopping(db,pid))

    def restore(self, pid):
        with self.lifecycle_lock,self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep=self._preparation(db,pid,include_deleted=True)
            if not db.execute('SELECT 1 FROM task_trash WHERE id=?',(pid,)).fetchone():return prep
            if self._stopping(db,pid):raise ValueError('后台正在停止当前步骤，请稍后恢复')
            db.execute('DELETE FROM task_trash WHERE id=?',(pid,))
            # Recognition can safely reuse its cache. Rendering requires an explicit retry.
            if not prep['recognition_complete'] and prep['state'] in ('queued','recognizing'):
                prep.update(state='queued',stage='已恢复，等待分析',completed_sources=0,error=None)
                for source in prep['sources']:
                    source.pop('processing',None);source.update(stage='queued',error=None)
                self._save(db,prep)
                db.execute("UPDATE jobs SET state='queued',error=NULL WHERE kind='recognize' AND target_id=?",(pid,))
            return prep

    def create_preparation(self, payload):
        paths = payload.get('paths')
        if not isinstance(paths, list) or not 1 <= len(paths) <= 20 or not all(isinstance(p, str) for p in paths):
            raise ValueError('一次请选择1～20个本地视频路径')
        kind = payload.get('kind', 'live')
        if kind not in ('live', 'course'):
            raise ValueError('任务类型无效')
        metadata = {}
        target=payload.get('targetDuration')
        if target is not None:
            if not isinstance(target,dict) or any(type(target.get(k)) is not int for k in ('min','max')) or not 10<=target['min']<=target['max']<=180:
                raise ValueError('成片时长需在10–180秒内，最短不能大于最长')
            metadata['targetDuration']={k:target[k] for k in ('min','max')}
        for field, limit in (('name', 60), ('theme', 100), ('delivery', 30)):
            value = payload.get(field)
            if value is not None:
                if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
                    raise ValueError(f'{field} 无效')
                metadata[field] = value.strip()
        sources = [fingerprint(p) for p in paths]
        if len({s['path'] for s in sources}) != len(sources):
            raise ValueError('同批素材不可重复导入')
        reports=[]
        if self.inspect_source:
            from pipeline.media_inputs import select,FramingRequired
            reports=[self.inspect_source(source) for source in sources]
            choices=payload.get('mediaChoices',{})
            if not isinstance(choices,dict):raise ValueError('成片方式格式无效')
            pending=[r for r in reports if r['orientation']=='landscape' and choices.get(r['key']) not in ('landscape','portrait-fit')]
            if pending:raise FramingRequired(pending)
            reports=[select(r,choices) for r in reports]
        pid = 'prep-' + uuid.uuid4().hex
        stamp = now()
        for index,source in enumerate(sources):
            source.update(id=hashlib.sha256(encode(source).encode()).hexdigest(), stage='queued', error=None)
            if reports:source['media']=reports[index]
        prep = dict(id=pid, created_at=stamp, updated_at=stamp, state='queued', kind=kind,
                    stage='等待识别资源', completed_sources=0, sources=sources,
                    candidates=[], error=None, recognition_complete=False, **metadata)
        with self.db() as db:
            db.execute('INSERT INTO preparations VALUES (?,?,?,?,?)',
                       (pid, stamp, stamp, prep['state'], encode(prep)))
            db.execute('INSERT INTO jobs(kind,target_id,state) VALUES (?,?,?)', ('recognize', pid, 'queued'))
        return prep

    def save_transcript(self, source, words, pid=None):
        body=encode(dict(fingerprint={k:source[k] for k in fingerprint(source['path'])}, words=words))
        with self.db() as db:
            # Keep the legacy snapshot for existing tasks that have not opened their
            # editor yet. A new task/model gets a separate immutable word mapping.
            db.execute('INSERT OR IGNORE INTO source_transcripts VALUES (?,?)',(source['id'],body))
            if pid is not None:
                row=db.execute('SELECT body FROM task_source_transcripts WHERE task=? AND source=?',(pid,source['id'])).fetchone()
                if row and row[0]!=body:raise ValueError('本任务已有转写不能覆盖，请新建任务使用新模型')
                db.execute('INSERT OR IGNORE INTO task_source_transcripts VALUES (?,?,?)',(pid,source['id'],body))

    def transcript_words(self, source, pid=None):
        with self.db() as db:
            row = db.execute('SELECT body FROM task_source_transcripts WHERE task=? AND source=?',(pid,source['id'])).fetchone() if pid else None
            if row is None and (pid is None or source.get('transcript_ready')):
                row = db.execute('SELECT body FROM source_transcripts WHERE id=?', (source['id'],)).fetchone()
        if row:
            saved = json.loads(row[0])
            if all(source.get(k) == v for k,v in saved['fingerprint'].items()):
                return saved['words']
        return []

    def update_progress(self, pid, source_id, stage, source_cards=None, **values):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            prep['state'] = 'recognizing'
            prep['stage'] = stage
            for source in prep['sources']:
                if source['id'] == source_id:
                    meta = values.pop('processing', {})
                    previous = source.get('processing')
                    if stage in ('done', 'failed'):
                        source['processing'] = processing.finish(previous, stage == 'done')
                    else:
                        source['processing'] = processing.advance(previous, 'analysis', stage,
                            cached=values.get('cache_reused', False), **meta)
                    source.update(stage=stage, **values)
                    if source_cards is not None:
                        source['screening_saved'] = True
                    if stage!='failed' and 'error' not in values:source['error']=None
            if source_cards:
                known = {c['id'] for c in prep['candidates']}
                for card in source_cards:
                    if card['id'] not in known:
                        prep['candidates'].append(card)
                        known.add(card['id'])
            prep['completed_sources'] = sum(s['stage'] in ('done', 'failed') for s in prep['sources'])
            self._save(db, prep)

    def finish_recognition(self, pid, errors):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            candidates = prep['candidates']
            has_transcript = any(source.get('transcript_ready') for source in prep['sources'])
            prep['recognition_complete'] = bool(candidates) or has_transcript
            prep['state'] = 'recognized' if prep['recognition_complete'] else 'failed'
            prep['stage'] = '识别完成，等待修改确认' if candidates else '转写完成，待人工补选高光' if has_transcript else '未生成可审核文案'
            prep['error'] = '\n'.join(errors) or None
            self._save(db, prep)
            return bool(candidates)

    def _candidate(self, prep, cid):
        card = next((c for c in prep['candidates'] if c['id'] == cid), None)
        if not card or card['state'] == 'discarded':
            raise ValueError('候选不存在')
        return card

    def discard_candidate(self, pid, cid, payload):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            card = self._candidate(prep, cid)
            if card.get('project_id') or not prep['recognition_complete']:
                raise ValueError('当前候选不能删除')
            if payload.get('edit_version') != card.get('edit_version', 0):
                raise ValueError('候选已更新，请刷新后再删除')
            card['state'] = 'discarded'
            self._save(db, prep)
            return {'message': '已删除此条候选'}

    def save_review(self, pid, cid, payload):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            if not prep['recognition_complete']:
                raise ValueError('请等待识别完成后再修改')
            card = self._candidate(prep, cid)
            if card.get('project_id'):
                raise ValueError('此候选已创建项目，不能修改已冻结版本')
            # Compare-and-swap stops stale tabs overwriting a newer saved review.
            if payload.get('edit_version', 0) != card.get('edit_version', 0):
                raise ValueError('修改记录已更新，请刷新准备记录')
            if not isinstance(payload.get('title'), str) or not isinstance(payload.get('keep_ids'), list) or not all(isinstance(i, str) for i in payload['keep_ids']):
                raise ValueError('标题和原话选择格式无效')
            selected = validate_edit(card, payload)
            token = uuid.uuid4().hex
            card['review'] = dict(selection=selected, token=token, saved_at=now())
            card['edit_version'] = card.get('edit_version', 0) + 1
            card['state'] = 'edited'
            self._save(db, prep)
            return {'review_token': token, 'edit_version': card['edit_version'],
                    'message': '修改已保存，尚未创建项目。请核对后单独点击确认创建。'}

    def confirm(self, pid, cid, payload):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            card = self._candidate(prep, cid)
            review = card.get('review')
            if not prep['recognition_complete'] or not review or card['state'] not in ('edited', 'created'):
                raise ValueError('必须先完成识别，再保存修改，最后确认创建')
            if payload.get('review_token') != review['token']:
                raise ValueError('修改版本已变化，请重新保存修改并确认')
            if payload.get('acknowledged') is not True:
                raise ValueError('请先确认已核对原话与标题，并知悉尚未通过完整合规和遮挡检查')
            existing = db.execute('SELECT body FROM projects WHERE preparation_id=? AND candidate_id=?',
                                  (pid, cid)).fetchone()
            if existing:
                return json.loads(existing['body'])
            if payload.get('title') != review['selection']['title'] or payload.get('keep_ids') != [w['id'] for w in review['selection']['words']]:
                raise ValueError('页面内容与已保存修改不一致，请先保存修改')
            for source in prep['sources']:
                current = fingerprint(source['path'])
                if any(current[k] != source[k] for k in current):
                    raise ValueError('原素材已变化，请重新导入识别')
            selected = review['selection']
            # Candidate siblings cannot reuse already committed source-word intervals.
            for row in db.execute('SELECT body FROM projects WHERE preparation_id=?', (pid,)):
                used = json.loads(row['body'])['plan']['words']
                if any(a['source_id'] == b['source_id'] and a['start'] < b['end'] and b['start'] < a['end']
                       for a in selected['words'] for b in used):
                    raise ValueError('此候选与已创建项目重复使用原话，请删减后重新保存')
            project_id = 'project-' + uuid.uuid4().hex
            project = dict(id=project_id, preparation_id=pid, candidate_id=cid, created_at=now(),
                           status='creating', stage='已创建，等待剪辑前检查', error=None,
                           title=selected['title'], text=''.join(w['text'] for w in selected['words']),
                           plan=dict(selected, version=1, human_confirmed_at=now(), kind=prep['kind'],
                                     sources=prep['sources']), blockers=[], outputs=[])
            db.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)',
                       (project_id, pid, cid, project['created_at'], project['status'], encode(project)))
            db.execute('INSERT INTO jobs(kind,target_id,state) VALUES (?,?,?)', ('production', project_id, 'queued'))
            card.update(project_id=project_id, state='created')
            self._save(db, prep)
            return project

    def retry(self, pid):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            prep = self._preparation(db, pid)
            partial = prep['state'] == 'recognized' and any(s.get('stage') == 'failed' or s.get('screening_incomplete') for s in prep['sources'])
            if prep['state'] != 'failed' and not partial:
                raise ValueError('只有识别失败或包含失败素材的准备记录可以重试；已有候选请继续修改与确认')
            prep.update(state='queued', stage='等待补充识别失败素材' if partial else '等待识别重试',
                        error=None, recognition_complete=False)
            for source in prep['sources']:
                if partial and source.get('stage') == 'done' and not source.get('screening_incomplete') and source.get('transcript_ready'):
                    continue
                source.pop('processing', None)
                source.update(stage='queued', error=None)
            prep['completed_sources'] = sum(s.get('stage') == 'done' for s in prep['sources'])
            self._save(db, prep)
            db.execute("UPDATE jobs SET state='queued',error=NULL WHERE kind='recognize' AND target_id=?", (pid,))
            return prep

    def recover(self):
        # Startup is single-owner: recover only jobs interrupted before committing results.
        with self.db() as db:
            for job in db.execute("SELECT * FROM jobs WHERE state IN ('queued','running')").fetchall():
                if db.execute('SELECT 1 FROM task_trash WHERE id=?',(self._job_task(db,job),)).fetchone():
                    db.execute("UPDATE jobs SET state='cancelled',error=NULL WHERE id=?",(job['id'],))
            for row in db.execute("SELECT target_id FROM jobs WHERE kind='recognize' AND state='running'").fetchall():
                prep = self._preparation(db, row[0])
                if not prep['recognition_complete']:
                    prep.update(state='queued', stage='等待恢复分析', completed_sources=0)
                    for source in prep['sources']:
                        if source.get('stage')=='done' and source.get('screening_saved'):
                            prep['completed_sources'] += 1
                            continue
                        source.pop('processing', None)
                        source['stage'] = 'queued'
                    self._save(db, prep)
            db.execute("UPDATE jobs SET state='queued' WHERE state='running'")

    def claim_job(self):
        with self.lifecycle_lock,self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET state='running',error=NULL WHERE id=?", (row['id'],))
                return dict(row)

    def finish_job(self, job, error=None):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM task_trash WHERE id=?',(self._job_task(db,job),)).fetchone():
                db.execute("UPDATE jobs SET state='cancelled',error=NULL WHERE id=?",(job['id'],))
                return
            db.execute('UPDATE jobs SET state=?,error=? WHERE id=?',
                       ('failed' if error else 'done', error, job['id']))
            if error and job['kind'] == 'recognize':
                prep = self._preparation(db, job['target_id'])
                prep.update(state='failed', stage='识别失败，可重试', error=error)
                self._save(db, prep)
            elif error and job['kind'] != 'stage03':
                row = db.execute('SELECT body FROM projects WHERE id=?', (job['target_id'],)).fetchone()
                project = json.loads(row['body'])
                project.update(status='failed', stage='剪辑前检查失败', error=error)
                db.execute('UPDATE projects SET status=?,body=? WHERE id=?',
                           ('failed', encode(project), project['id']))

    def production_checks(self, project_id):
        # Never silently call the technical renderer as if it were production.
        with self.db() as db:
            row = db.execute('SELECT body FROM projects WHERE id=?', (project_id,)).fetchone()
            project = json.loads(row['body'])
            for source in project['plan']['sources']:
                current = fingerprint(source['path'])
                if any(current[k] != source[k] for k in current):
                    raise ValueError('素材在确认后发生变化，已停止剪辑')
            blockers = ['可靠转写纠错及否定词复核尚未接入', '主题、标题与删减后语意合规检查尚未接入',
                        '院长身份识别、现场其他人物与赞助标识遮挡尚未接入',
                        '预览与剪映独立轨道效果一致性尚未验收']
            project.update(status='needs_review', stage='剪辑前检查未通过，正式渲染未启动', blockers=blockers)
            db.execute('UPDATE projects SET status=?,body=? WHERE id=?',
                       (project['status'], encode(project), project_id))


def transcript_words(transcript, source):
    words = []
    ordinal = -1
    for segment in transcript.get('segments', []):
        for word in segment.get('words', []):
            ordinal += 1
            start, end = word.get('start'), word.get('end')
            if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
                raise ValueError('转写缺少词级时间，不能生成可剪辑候选')
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                continue
            if words and start < words[-1]['start']:
                raise ValueError('转写时间顺序异常，请复核')
            text = word.get('word', '')
            if text.strip():
                words.append(dict(id=f"{source['id']}-{ordinal}", source=source['path'], source_id=source['id'],
                                  start=float(start), end=float(end), text=text, ordinal=ordinal))
    return words


def extract_candidates(transcript, source):
    """Extract timed original speech windows, not a language-model topic analysis.

    Draft titles quote the first sentence; raw ASR is never labelled corrected.
    """
    words = transcript_words(transcript, source)
    return candidates_from_words(words, source)


def candidates_from_words(words, source):
    """Preserve original word ordinals when retrying a frozen transcription."""
    groups, group = [], []
    for word in words:
        group.append(word)
        span = word['end'] - group[0]['start']
        if span >= 40 and (word['text'].rstrip().endswith(('。', '？', '！', '?', '!', '.', '，')) or span >= 58):
            groups.append(group); group = []
    if group:
        groups.append(group)
    cards = []
    for index, group in enumerate(groups):
        lead = ''.join(w['text'] for w in group).strip()
        title = lead[:24].strip() or source['name'][:24]
        card = dict(id=f"{source['id'][:16]}-{index}", title=title, words=group,
                    state='recognized', edit_version=0,
                    duration=round(sum(r['end'] - r['start'] for r in clip_ranges(group)), 3),
                    selection_method='本地按原话时间分段；标题摘取原文，非语意主题模型',
                    warnings=['原始ASR未可靠纠错，请回听核对', '未完成语意合规与人物标识遮挡检查'])
        card['revision'] = revision(card)
        cards.append(card)
    return cards


class Worker:
    def __init__(self, workflow, recognize=None, screen=None, resource_lock=None):
        self.workflow = workflow
        self.resource_lock = resource_lock or threading.RLock()
        self.screen = select_highlights if recognize is None and screen is None else screen
        if recognize is None:
            from pipeline.recognition import recognize_source
            recognize = recognize_source
        self.recognize = recognize
        self.wake = threading.Event()
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.workflow.recover()
        self.thread = threading.Thread(target=self.run, daemon=True, name='workbench-queue')
        self.thread.start()

    def stop(self):
        self.stop_event.set(); self.wake.set()
        if self.thread:
            self.thread.join(timeout=2)

    def run_once(self):
        job = self.workflow.claim_job()
        if not job:
            return False
        try:
            with self.workflow.task_operation(self.workflow.job_task(job)):
                self._run_claimed(job)
        except TaskDeleted:
            self.workflow.finish_job(job)
        return True

    def _run_claimed(self, job):
        try:
            if job['kind'] == 'recognize':
                prep = self.workflow.get_preparation(job['target_id'])
                if prep['recognition_complete']:
                    # A crash after saving candidates must not regenerate over a saved human edit.
                    self.workflow.finish_job(job)
                    return True
                errors = []
                for source in prep['sources']:
                    if source.get('stage') == 'done' and source.get('transcript_ready'):
                        continue
                    try:
                        source_cards = []
                        screening_failure = None

                        def progress(stage, **values):
                            nonlocal screening_failure
                            if values.get('screening_incomplete'):
                                screening_failure = values['screening_note']
                            self.workflow.update_progress(prep['id'], source['id'], stage, **values)
                        words = self.workflow.transcript_words(source,prep['id']) if source.get('transcript_ready') else []
                        if words:
                            progress('读取本任务已保存转写',cache_reused=True)
                        else:
                            progress('等待本地识别资源', processing=dict(waiting=True))
                            with self.resource_lock:
                                if self.screen is select_highlights:
                                    unload_model()
                                transcript = self.recognize(self.workflow.root, source, progress)
                            self.workflow.get_preparation(prep['id'])
                            words = transcript_words(transcript, source)
                        if not words:raise ValueError('未识别到带词级时间的原话，不生成虚构文案')
                        if not self.screen:extracted = candidates_from_words(words, source)
                        self.workflow.save_transcript(source, words, prep['id'])
                        progress('转写完成，准备高光筛选', transcript_ready=True, processing=dict(phase='screen', workload=max(1, words[-1]['end']-words[0]['start'])))
                        if self.screen:
                            progress('Zoey 高光筛选', processing=dict(phase='screen'), screening_note=None, screening_incomplete=False)
                            if self.screen is select_highlights:
                                from .highlight_cache import select
                                selections = select(words,prep.get('theme'),progress,prep.get('targetDuration'),self.workflow.root/'data/highlight-cache',lock=self.resource_lock)
                            else:
                                with self.resource_lock:
                                    selections = self.screen(words, prep.get('theme'), progress)
                            if screening_failure and not selections:
                                raise ValueError(screening_failure)
                            if not selections:
                                progress('转写完成，待人工补选高光', screening_note='按 Zoey 规则未推荐完整高光，全文可供人工补选')
                            for selection in selections:
                                group = selection['words']
                                card = dict(id=f"{source['id'][:16]}-zoey-{group[0]['ordinal']}-{group[-1]['ordinal']}",
                                            title=selection['label'], words=group, state='recognized',
                                            edit_version=0, duration=round(selection['end']-selection['start'],3),
                                            selection_method='Zoey SOP · 本地 AI 初筛', warnings=[selection['check']],
                                            highlight={key:selection[key] for key in ('theme','label','why','check','start','end','fillers')})
                                card['revision'] = revision(card)
                                source_cards.append(card)
                        else:
                            source_cards.extend(extracted)
                        progress('done', source_cards=source_cards)
                    except TaskDeleted:
                        raise
                    except Exception as exc:
                        message = f"{source['name']}：{exc}"
                        errors.append(message)
                        self.workflow.update_progress(prep['id'], source['id'], 'failed', error=str(exc))
                have_cards = self.workflow.finish_recognition(prep['id'], errors)
                self.workflow.finish_job(job, '\n'.join(errors) if not have_cards else None)
            elif job['kind'] == 'stage03':
                from pipeline.stage03 import render_job
                render_job(self.workflow, job['target_id'])
                self.workflow.finish_job(job)
            else:
                self.workflow.production_checks(job['target_id'])
                self.workflow.finish_job(job)
        except Exception as exc:
            self.workflow.finish_job(job, str(exc))
        return True

    def run(self):
        while not self.stop_event.is_set():
            if not self.run_once():
                self.wake.wait(1)
                self.wake.clear()
