"""Per-highlight media jobs and local Jianying round trips for the review prototype."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path

BASE = Path(__file__).resolve().parent
from pipeline import stage03, stage03_draft, stage03_media
from pipeline.workflow import fingerprint, TaskDeleted
from pipeline import processing_progress as processing
from pipeline import draft_sources, jianying_names, color_conversion, media_inputs
from pymediainfo import MediaInfo

LEGACY_GROUPS = set('人机结合 套牢 要么 多丹 空丹 被套 对吧 是不是 下不进去 下不进 指着 磁舱 止营 好吧 上方 下方 突破 震荡 仓位 尾舱 钱高 钱低 挂单 止损 止盈 对不对'.split())
GROUPS = LEGACY_GROUPS | set('运线 火车一半 居前四宝 先跌后掌 旅舰 零件点 需求区论 拼吧 遗损'.split())
UNIT_REVISIONS = {'v1': LEGACY_GROUPS, 'v2': GROUPS}
from . import zoey_timeline as timeline
from . import zoey_media
from . import face_protection as protection
from . import zoey_draft
from . import typography
from . import native_visual
from . import video_audit
from . import reference_styles as styles
from . import rea_agent
from . import visual_language as visual
from . import font_resources
from . import native_title
from . import scene_motion
RULES = timeline.TEMPLATE
JY_ROOT = Path.home() / 'Movies/JianyingPro/User Data/Projects/com.lveditor.draft'
APP = Path('/Applications/VideoFusion-macOS.app')
NATIVE_INSTALL_LOCK = threading.Lock()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()[:24]


def source_units(card, fixture, draft=None):
    # Unversioned saved manuscripts predate the grouping change. Never reinterpret
    # their deletion/correction IDs using the newest dictionary.
    revision = 'v2' if draft is None else draft.get('unitRevision', 'v1')
    if not isinstance(revision,str) or revision not in UNIT_REVISIONS:
        raise ValueError('未知文字分组版本，请刷新工作台')
    groups = UNIT_REVISIONS[revision]
    words = [w for w in fixture['words'] if card['first'] <= w[0] <= card['last']]
    i = 0
    while i < len(words):
        idx, start, end, text = words[i][:4]
        last, value = i, text.strip()
        joined = value
        for j in range(i+1, min(i+5, len(words))):
            if words[j][1] - words[j-1][2] >= 230:
                break
            joined += words[j][3].strip()
            if joined in groups:
                last, value = j, joined
        yield idx, start, words[last][2], value
        i = last + 1


def frozen_plan(state, cid, vid, fixture):
    from .semantic_director import caption_tokens
    card = next((c for c in fixture['clips'] + state.get('custom', []) if c['id'] == cid), None)
    ed = state.get('edits', {}).get(cid) or {}
    version = next((v for v in ed.get('versions', []) if v['id'] == vid and v.get('confirmed')), None)
    if not card or not version or ed.get('handoff') != vid or state['decisions'].get(cid) != 'keep':
        raise ValueError('请在 02 确认并保留当前高光后再生成')
    d = version['d']
    units = [w for w in source_units(card, fixture, d) if d['first'] <= w[0] <= d['last']]
    if not units or not d['title'].strip() or not d['name'].strip():
        raise ValueError('确认版本缺少文案或标题')
    origin = fixture['sources'][card['sourceId']]['fingerprint']
    source = fingerprint(origin['path'])
    if any(origin[k] != source[k] for k in origin):
        raise ValueError('原片已变化，请重新关联和核听')
    start = units[0][1]
    ranges, tokens, text = [], [], []
    reviewed_numbers=[];reviewed_terms=[]
    for idx, a, b, raw in units:
        if d['keep'].get(str(idx)):
            if a > start:
                ranges.append([start, a])
            start = max(start, b)
            continue
        if re.search(r'磁舱|多丹|空丹|止营|钱高|钱低|尾舱|\d|%', raw) and not d['heard'].get(str(idx)):
            raise ValueError('确认版本仍有待核听的数字或术语')
        value = d['fix'].get(str(idx), raw)
        if d['heard'].get(str(idx)) or str(idx) in d['fix']:
            reviewed_terms.append(dict(index=idx,original=raw,text=value,heard=bool(d['heard'].get(str(idx))),sourceStart=a,sourceEnd=b))
        if re.search(r'\d|%',raw):
            reviewed_numbers.append(dict(index=idx,original=raw,text=value,heard=bool(d['heard'].get(str(idx))),sourceStart=a,sourceEnd=b))
        text.append(value)
        tokens.extend([(a,b,value)] if len(value) <= 13 else stage03.timed_text(a,b,value))
    if start < units[-1][2]:
        ranges.append([start, units[-1][2]])
    if not ranges or ''.join(text) != d['titleBasis'] or not ''.join(text).strip():
        raise ValueError('确认文稿或标题依据已变化，请回到 02 复核')
    target, timeline, speech = 0, [], []
    for a,b in ranges:
        timeline.append(dict(sourceStart=a, sourceEnd=b, targetStart=target))
        mapped = [(target+max(x,a)-a,target+min(y,b)-a,t) for x,y,t in tokens if x < b and y > a]
        speech.extend(stage03.split_pauses(mapped))
        target += b-a
    limit=fixture.get('targetDuration')
    if limit and not limit['min']*1000<=target<=limit['max']*1000:
        raise ValueError(f'当前文案 {target/1000:.2f} 秒，不符合本任务 {limit["min"]}–{limit["max"]} 秒要求，请回 02 调整完整表达')
    return dict(taskId=fixture['taskId'], template=RULES, projectName=d['name'], title=d['title'], copy=d.get('copy',''),
                source=source, duration=target, ranges=timeline, speech=speech,
                captions=[line for group in speech for line in stage03.wrap_tokens(caption_tokens(group))],
                risk=stage03.RISKS, reviewNote=card.get('note',''), confirmedAt=version['at'],targetDuration=limit,
                transcriptReview=dict(schema=1,version=vid,numbers=reviewed_numbers,terms=reviewed_terms))


class Finishing:
    def __init__(self, store, model_lock, fixture, pool=None, task_operation=None, check_task=None, lifecycle_lock=None):
        store = store.resolve()
        self.store = store
        self.lifecycle_lock = lifecycle_lock or threading.RLock()
        self.task_operation = task_operation or nullcontext
        self.check_task = check_task or (lambda: None)
        self.fixture = fixture
        self.folder = store.parent / (store.stem+'-media')
        self.folder.mkdir(exist_ok=True)
        self.library = store.parent/'deliveries'
        self.pool = pool or ThreadPoolExecutor(max_workers=1)
        self.lock = threading.Lock()
        self.model_lock = model_lock
        self.native_lock = NATIVE_INSTALL_LOCK
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cuts(id TEXT PRIMARY KEY, clip TEXT, ver INTEGER, created REAL, options TEXT, base TEXT, plan TEXT, phase TEXT, status TEXT, elapsed REAL DEFAULT 0, model_seconds REAL DEFAULT 0, draft TEXT DEFAULT '', draft_error TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS returns(id TEXT, cut TEXT, name TEXT, duration INTEGER, size INTEGER, created REAL, PRIMARY KEY(id,cut));
                CREATE TABLE IF NOT EXISTS deliveries(cut TEXT, asset TEXT, path TEXT, created REAL, PRIMARY KEY(cut,asset));
                CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, cut TEXT, asset TEXT, at INTEGER, text TEXT);
                CREATE TABLE IF NOT EXISTS suggestions(id TEXT PRIMARY KEY, data TEXT);
                CREATE TABLE IF NOT EXISTS source_framing(source_key TEXT PRIMARY KEY, choice TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cut_progress(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS source_digests(fingerprint TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
            """)
            cols={r['name'] for r in db.execute('PRAGMA table_info(returns)')}
            cut_columns = {r['name'] for r in db.execute('PRAGMA table_info(cuts)')}
            if 'draft_source' not in cut_columns:
                db.execute('ALTER TABLE cuts ADD COLUMN draft_source TEXT')
            if 'handoff_number' not in cut_columns:
                db.execute('ALTER TABLE cuts ADD COLUMN handoff_number INTEGER')
            for col,kind in [('width','INTEGER'),('height','INTEGER'),('fps','REAL')]:
                if col not in cols:db.execute(f'ALTER TABLE returns ADD COLUMN {col} {kind}')
            for row in list(db.execute('SELECT cut,id FROM returns WHERE fps IS NULL')):
                existing=self.folder/row['cut']/'returns'/(row['id']+'.mp4')
                if existing.is_file():
                    tracks=MediaInfo.parse(str(existing)).video_tracks
                    if tracks:
                        v=tracks[0]
                        db.execute('UPDATE returns SET width=?,height=?,fps=? WHERE cut=? AND id=?',(v.width,v.height,v.frame_rate,row['cut'],row['id']))
            db.execute('CREATE TABLE IF NOT EXISTS finish_rev(id INTEGER PRIMARY KEY,rev INTEGER)')
            db.execute('INSERT OR IGNORE INTO finish_rev VALUES(1,1)')
            for table in ('cuts','returns','deliveries','notes'):
                for operation in ('INSERT','UPDATE','DELETE'):
                    db.execute(f'CREATE TRIGGER IF NOT EXISTS rev_{table}_{operation} AFTER {operation} ON {table} BEGIN UPDATE finish_rev SET rev=rev+1 WHERE id=1; END')
            db.execute("UPDATE cuts SET status='queued' WHERE status='running'")
            db.execute("UPDATE cuts SET draft='failed',draft_error='草稿生成中断，可重试' WHERE draft='running'")
            pending = [r[0] for r in db.execute("SELECT id FROM cuts WHERE status='queued' ORDER BY created")]
        for key in pending:
            self.pool.submit(self.render, key)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.store, timeout=12)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def face_frame(self,payload):
        with self.db() as db:
            state=json.loads(db.execute('SELECT body FROM review WHERE id=1').fetchone()[0])
        plan=frozen_plan(state,payload['clip'],payload['version'],self.fixture)
        _,_,fps,_=stage03_media.media_shape(plan['source']['path'],allow_hdr=True)
        result=protection.inspect(plan['source']['path'],plan['ranges'],fps,payload['part'],payload['frame'])
        result['scope']=digest([plan['source'],plan['ranges'],plan['confirmedAt']])
        return result

    def _media_report(self, plan, db):
        report=media_inputs.inspect_source(plan['source'])
        choice=db.execute('SELECT choice FROM source_framing WHERE source_key=?',(report['key'],)).fetchone()
        if choice:report['framing']=choice[0]
        else:
            original=next((s.get('media') for s in self.fixture.get('sources',{}).values()
                           if s.get('fingerprint')==plan['source']),None)
            if original and original.get('key')==report['key']:report['framing']=original.get('framing')
        return report

    def media_options(self,payload):
        with self.lock,self.db() as db:
            state=json.loads(db.execute('SELECT body FROM review WHERE id=1').fetchone()[0]) or {}
            plan=frozen_plan(state,payload['clip'],payload['version'],self.fixture)
            report=self._media_report(plan,db)
            if 'choices' in payload:
                selected=media_inputs.select(report,payload['choices'])
                if report['orientation']=='landscape':
                    db.execute('INSERT OR REPLACE INTO source_framing VALUES(?,?)',(report['key'],selected['framing']))
                report=selected
        return dict(sources=[report])

    def enqueue(self, payload):
        self.check_task()
        cid, ver = payload['clip'], payload['version']
        mode, title = payload['mode'], payload['showTitle']
        if mode not in ('ai','base','ai-muted','manual') or type(title) is not bool:
            raise ValueError('请选择有效的剪辑设置')
        with self.lock, self.db() as db:
            state = json.loads(db.execute('SELECT body FROM review WHERE id=1').fetchone()[0]) or {}
            plan = frozen_plan(state,cid,ver,self.fixture)
            report=self._media_report(plan,db)
            if report['orientation']=='landscape' and report.get('framing') not in media_inputs.CHOICES:
                raise media_inputs.FramingRequired([report])
            plan.update(mediaPolicy=media_inputs.REVISION,framing=report.get('framing') or ('portrait-fit' if report['orientation']=='square' else 'source'))
            if title and len(plan['title'])>30:
                raise ValueError('入画标题最多两行，共 30 字。可关闭入画或回 02 调整标题。')
            options = dict(mode=mode,showTitle=title,framing=plan['framing'])
            if mode in ('ai','ai-muted'):
                plan['agentIdentity']=rea_agent.identity()
                options['engine']=rea_agent.ENGINE
            plan['visualLanguage']=visual.REVISION
            plan['titleStyle']=payload.get('titleStyle','gold')
            if plan['titleStyle'] not in ('gold','question-answer','gold-native'):raise ValueError('标题样式无效')
            if title and plan['titleStyle']=='gold-native':plan['nativeTitle']=native_title.snapshot()
            options['titleStyle']=plan['titleStyle']
            plan['subtitleY']=timeline.SUBTITLE_Y
            plan['sounds']=timeline.sound_refs()
            plan['fonts']=font_resources.snapshot()
            plan['nativeFontBindings']=font_resources.NATIVE_BINDING_REVISION
            plan['sceneMotion']=scene_motion.REVISION
            plan['nativeTypography']=typography.REVISION
            plan['dialogueRevision']='zoey-caption-residual-20261125-v2'
            from . import diagram_layout
            plan['diagramRevision']=diagram_layout.REVISION
            from . import visual_motion
            plan['emphasisStyle']=visual_motion.EMPHASIS_REVISION
            from . import native_diagram
            plan['nativeDiagram']=native_diagram.REVISION
            from . import face_evidence
            plan['faceEvidence']=face_evidence.REVISION
            if mode=='manual':
                parent=db.execute("SELECT clip,ver,plan FROM cuts WHERE id=? AND status='ready'",(payload.get('parent',''),)).fetchone()
                if not parent or parent['clip']!=cid or parent['ver']!=ver:raise ValueError('请在当前确认稿创建的剪辑版本上编辑')
                previous=json.loads(parent['plan'])
                if previous['confirmedAt']!=plan['confirmedAt'] or previous['ranges']!=plan['ranges'] or previous['source']!=plan['source']:
                    raise ValueError('确认稿已变化，请先生成新版')
                if previous.get('framing','source')!=plan['framing']:
                    raise ValueError('成片方式已变化，请先生成新剪辑版本，再调整效果')
                if previous.get('profile'):
                    plan.update(profile=previous['profile'],profileRevision=previous['profileRevision'],reactionAsset=previous.get('reactionAsset',''))
                    options['profile']=plan['profile']
                plan['titleStyle']=payload.get('titleStyle',previous.get('titleStyle','gold'))
                plan['captions']=previous['captions']
                if previous.get('agent'):
                    plan['agent']=dict(previous['agent'],manualRevision=True)
                plan['nodes']=timeline.node_list(plan,payload.get('nodes'))
                options['parent']=payload['parent']
            elif payload.get('profile'):
                profile=payload['profile']
                if profile not in styles.PROFILES or mode not in ('ai','ai-muted'):raise ValueError('请选择支持的精剪模板')
                reaction=payload.get('reactionAsset','') if profile=='banter' else ''
                if reaction and (not isinstance(reaction,str) or not re.fullmatch('[0-9a-f]{64}',reaction) or not (self.folder/'reaction-media'/(reaction+'.mp4')).is_file()):
                    raise ValueError('反应视频未就绪，请重新选择本地 MP4')
                plan.update(profile=profile,profileRevision=styles.REVISION,reactionAsset=reaction)
                options['profile']=profile
            selection=payload.get('subject')
            scope=digest([plan['source'],plan['ranges'],plan['confirmedAt']])
            if selection is None or isinstance(selection,dict) and selection.get('mode')=='auto-presenter':
                plan['subject']=dict(mode='auto-presenter',scope=scope,revision=protection.AUTO_VERSION)
            else:
                # Legacy clients may still submit explicit anchors; never reuse them implicitly.
                if report.get('targetFps') or plan['framing']=='portrait-fit':
                    raise ValueError('素材画幅或帧率需要适配，请刷新页面并使用自动主讲跟踪')
                if not isinstance(selection,dict) or selection.get('scope')!=scope:
                    raise ValueError('人物保护设置已过期，请刷新页面后重试')
                _,_,fps,_=stage03_media.media_shape(plan['source']['path'],allow_hdr=True)
                plan['subject']=dict(protection.check(selection,plan['ranges'],fps),scope=scope,revision=protection.VERSION)
            if plan.get('profile'):plan['textDesign']='reference-frame-v1'
            from . import guest_sticker
            style=payload.get('guestStyle','auto')
            plan['guestSticker']=guest_sticker.resource(style)
            options['guestStyle']='sticker' if plan['guestSticker'] else 'mosaic'
            key = digest([cid,ver,plan,options])
            old = db.execute('SELECT status,handoff_number FROM cuts WHERE id=?',(key,)).fetchone()
            while old and old['handoff_number'] is not None:
                # A fresh edit must keep the completed Jianying handoff intact.
                key = digest([key,'new-edit'])
                old = db.execute('SELECT status,handoff_number FROM cuts WHERE id=?',(key,)).fetchone()
            folder = self.folder/key
            if old and old[0] not in ('failed','cancelled') and (old[0]!='ready' or (folder/'preview.mp4').is_file()):
                return dict(id=key,reused=True)
            db.execute("""INSERT INTO cuts(id,clip,ver,created,options,base,phase,status) VALUES(?,?,?,?,?,?,'等待剪辑','queued')
                       ON CONFLICT(id) DO UPDATE SET status='queued',phase='等待重试'""",
                       (key,cid,ver,time.time(),encode(options),encode(plan)))
            db.commit()
            self.pool.submit(self.render,key)
        return dict(id=key,reused=False)

    def _progress(self, key, message):
        self.check_task()
        with self.db() as db:
            row=db.execute('SELECT body FROM cut_progress WHERE id=?',(key,)).fetchone()
            previous=json.loads(row[0]) if row else None
            value=processing.advance(previous, 'render', message, waiting='等待' in message)
            db.execute('INSERT OR REPLACE INTO cut_progress VALUES(?,?)',(key,encode(value)))
            db.execute('UPDATE cuts SET phase=? WHERE id=?',(message,key))

    def _finish_progress(self, db, key, success):
        row=db.execute('SELECT body FROM cut_progress WHERE id=?',(key,)).fetchone()
        if row:db.execute('UPDATE cut_progress SET body=? WHERE id=?',(encode(processing.finish(json.loads(row[0]),success)),key))

    def render(self,key):
        try:
            with self.task_operation():
                self._render(key)
        except TaskDeleted:
            self._cancel_deleted(key)

    def _cancel_deleted(self,key,draft=False):
        # A delayed callback must not cancel a new attempt after the user has restored it.
        with self.lifecycle_lock:
            try:self.check_task()
            except TaskDeleted:
                with self.db() as db:
                    if draft:db.execute("UPDATE cuts SET draft='failed',draft_error='任务已删除，草稿生成已停止' WHERE id=? AND draft='running'",(key,))
                    else:
                        db.execute("UPDATE cuts SET status='cancelled',phase='任务已删除，剪辑已停止' WHERE id=? AND status IN ('queued','running')",(key,))
                        self._finish_progress(db,key,False)

    def _render(self,key):
        start=time.monotonic()
        try:
            with self.db() as db:
                row=db.execute('SELECT * FROM cuts WHERE id=?',(key,)).fetchone()
                if not row or row['status']!='queued':return
                db.execute("UPDATE cuts SET status='running',phase='准备确认稿' WHERE id=?",(key,))
                initial=processing.advance(None,'render','准备确认稿',workload=json.loads(row['base'])['duration'],profile=processing.render_profile(json.loads(row['options'])))
                db.execute('INSERT OR REPLACE INTO cut_progress VALUES(?,?)',(key,encode(initial)))
            plan,opts=json.loads(row['base']),json.loads(row['options'])
            if fingerprint(plan['source']['path'])!=plan['source']:
                raise ValueError('原片指纹已变化')
            plan['showTitle']=opts['showTitle']
            plan['effect']=None
            model_time=0
            modern=plan['template'].startswith('zoey-seven-')
            folder=self.folder/key
            folder.mkdir(exist_ok=True)
            media_inputs.prepare(folder,plan,lambda message:self._progress(key,message))
            if modern:
                plan.setdefault('nodes',[])
                if opts.get('engine')==rea_agent.ENGINE:
                    suggestion_id=digest([plan['agentIdentity'],plan.get('source',{}).get('edge_sha256',''),plan['ranges'],
                                          plan['captions'],plan['speech'],plan['reviewNote'],
                                          plan.get('transcriptReview',{}),plan.get('profile',''),plan.get('profileRevision','')]
                                         +([plan['colorConversion']['revision']] if plan.get('colorConversion') else [])
                                         +([plan['mediaPolicy'],plan['framing']] if plan.get('mediaPolicy') else []))
                    with self.db() as db:
                        hit=db.execute('SELECT data FROM suggestions WHERE id=?',(suggestion_id,)).fetchone()
                    if hit:
                        self._progress(key,'复用 AI 精剪语义方案')
                        result=json.loads(hit[0])
                        plan['agent']=dict(result['agent'],cached=True)
                        model_time=0
                    else:
                        def progress(message):
                            self._progress(key,message)
                        result=rea_agent.propose(plan,folder/'rea',progress,self.model_lock)
                        plan['agent']=result['agent']
                        model_time=result['modelSeconds']
                        with self.db() as db:
                            db.execute('INSERT OR REPLACE INTO suggestions VALUES(?,?)',
                                       (suggestion_id,encode(dict(nodes=result['nodes'],agent=result['agent'],modelSeconds=result['modelSeconds']))))
                    plan['nodes']=[dict(n,enabled=opts['mode']=='ai') for n in result['nodes']]
                    plan['model']=rea_agent.MODEL
                elif opts['mode'] in ('ai','ai-muted'):
                    cache_fields=[plan['template'],stage03.MODEL,plan['captions'],plan['reviewNote'],plan['title']]
                    if plan.get('profile'):cache_fields.extend([plan['profile'],plan['profileRevision'],bool(plan['reactionAsset'])])
                    suggestion_id=digest(cache_fields)
                    with self.db() as db:
                        hit=db.execute('SELECT data FROM suggestions WHERE id=?',(suggestion_id,)).fetchone()
                    self._progress(key,'复用多节点精剪方案' if hit else '千问按原话编排精剪节点')
                    if hit:nodes=json.loads(hit[0])
                    else:
                        t=time.monotonic()
                        with self.model_lock:nodes=styles.propose(plan,timeline.node_list) if plan.get('profile') else timeline.suggest(plan)
                        model_time=time.monotonic()-t
                        with self.db() as db:db.execute('INSERT OR REPLACE INTO suggestions VALUES(?,?)',(suggestion_id,encode(nodes)))
                    plan['nodes']=[dict(n,enabled=opts['mode']=='ai') for n in nodes]
                    plan['model']=stage03.MODEL
                self._progress(key,'定位人脸与指向手势')
                zoey_media.locate(plan,self.folder/'landmarks')
            elif opts['mode']!='base':
                with self.model_lock:plan['effect']=stage03.suggest(plan)
                plan['model']=stage03.MODEL
            self._progress(key,'自动跟踪主讲位置、遮挡旁人并渲染')
            with self.db() as db:
                db.execute('UPDATE cuts SET model_seconds=? WHERE id=?',(model_time,key))
            folder=self.folder/key
            folder.mkdir(exist_ok=True)
            (zoey_media.render if modern else stage03_media.render_preview)(folder,plan)
            self.check_task()
            if plan.get('visualLanguage'):
                self._progress(key,'检查成片、原话映射与画面恢复点')
                plan['audit']=video_audit.inspect(folder,plan)
            source = plan['source']
            identity = encode(source)
            with self.db() as db:
                cached = db.execute('SELECT sha256 FROM source_digests WHERE fingerprint=?', (identity,)).fetchone()
            plan['sourceSha256'] = cached[0] if cached else draft_sources.full_digest(source['path'])
            if fingerprint(source['path']) != source:
                raise ValueError('渲染期间原片发生变化')
            if not cached:
                with self.db() as db:
                    db.execute('INSERT OR IGNORE INTO source_digests VALUES (?,?)', (identity, plan['sourceSha256']))
            self.check_task()
            (folder/'plan.json').write_text(encode(plan))
            with self.db() as db:
                gaps=sum(len(p.get('uncertain',[])) for p in plan.get('faceReview',[]))
                weak=sum(len(p.get('weakDetectionRanges',[])) for p in plan.get('faceReview',[]))
                phase=f'待审片 · {gaps+weak} 段人物检测需复核' if gaps+weak else '待审片'
                db.execute("UPDATE cuts SET plan=?,status='ready',phase=?,elapsed=? WHERE id=?",(encode(plan),phase,time.monotonic()-start,key))
                self._finish_progress(db,key,True)
        except TaskDeleted:
            raise
        except Exception as exc:
            with self.db() as db:
                db.execute("UPDATE cuts SET status='failed',phase=?,elapsed=? WHERE id=?",(str(exc)[:500],time.monotonic()-start,key))
                self._finish_progress(db,key,False)

    def etag(self):
        with self.db() as db:
            revision = db.execute('SELECT rev FROM finish_rev WHERE id=1').fetchone()[0]
        stamps = []
        for path in (JY_ROOT, JY_ROOT/'root_meta_info.json'):
            try:
                stamps.append(path.stat().st_mtime_ns)
            except OSError:
                stamps.append(0)
        return f'"cuts-{revision}-{stamps[0]}-{stamps[1]}"'

    def bind_sound(self,kind,stream,size):
        if kind not in timeline.BASE_SOUNDS or not 0<size<=16*1024*1024:raise ValueError('请选择 16 MB 以内的本地音效')
        root=timeline.SOUND_DIR
        root.mkdir(exist_ok=True)
        with self.native_lock,tempfile.TemporaryDirectory(dir=root) as temp:
            folder=Path(temp);source=folder/'original';data=stream.read(size)
            if len(data)!=size:raise ValueError('音效导入中断')
            source.write_bytes(data)
            out=folder/'sound.wav'
            stage03_media.run(['-i',source,'-vn','-map','0:a:0','-t',3,'-ar',48000,'-ac',1,'-c:a','pcm_s16le',out],folder)
            if out.stat().st_size<1000:raise ValueError('音效过短')
            sha=hashlib.sha256(out.read_bytes()).hexdigest()
            out.replace(root/(sha+'.wav'))
            pointer=folder/'ref';pointer.write_text(sha);pointer.replace(root/(kind+'.txt'))
        return dict(bound=True)

    def import_reaction(self,stream,size):
        if not 0<size<=96*1024*1024:raise ValueError('反应素材须为 96 MB 以内的 MP4')
        dest=self.folder/'reaction-media'
        dest.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as temp:
            folder=Path(temp)
            src=folder/'input.mp4'
            with src.open('wb') as out:
                remaining=size
                while remaining:
                    part=stream.read(min(262144,remaining))
                    if not part:raise ValueError('反应素材导入中断')
                    out.write(part);remaining-=len(part)
            encoded=folder/'reaction.mp4'
            stage03_media.run(['-i',src,'-map','0:v:0','-t',4,'-an','-vf','scale=512:288:force_original_aspect_ratio=decrease,pad=512:288:(ow-iw)/2:(oh-ih)/2,setsar=1','-c:v','libx264','-pix_fmt','yuv420p',encoded],folder)
            video=MediaInfo.parse(str(encoded)).video_tracks
            if not video or float(video[0].duration or 0)<250:raise ValueError('反应素材至少需要 0.25 秒')
            digest=hashlib.sha256(encoded.read_bytes()).hexdigest()
            os.replace(encoded,dest/(digest+'.mp4'))
        return dict(asset=digest)

    def reveal(self,key,asset):
        with self.db() as db:
            row=db.execute('SELECT path FROM deliveries WHERE cut=? AND asset=?',(key,asset)).fetchone()
        if not row or not Path(row[0]).is_file():raise ValueError('本地交付文件不存在')
        subprocess.run(['/usr/bin/open','-R',row[0]],check=True,timeout=15)
        return dict(ok=True)

    def listing(self):
        markers = jianying_names.library_markers(JY_ROOT)
        index = jianying_names.library_index(JY_ROOT)
        with self.db() as db:
            rows=[]
            handoffs=[]
            for r in db.execute('SELECT * FROM cuts ORDER BY created DESC'):
                p=json.loads(r['plan'] or r['base'])
                entry=dict(id=r['id'],clip=r['clip'],version=r['ver'],created=r['created'],options=json.loads(r['options']),status=r['status'],phase=r['phase'],elapsed=r['elapsed'],modelSeconds=r['model_seconds'],draft=r['draft'],draftError=r['draft_error'],name=p['projectName'],title=p['title'],duration=p['duration'],effect=p.get('effect'),proposal=p.get('proposal'),model=p.get('model'),captions=p['captions'],ranges=p['ranges'],nodes=p.get('nodes',[]),template=p.get('template'),subtitleY=p.get('subtitleY',188.8),sounds=p.get('sounds',{}),visualLanguage=p.get('visualLanguage'),titleStyle=p.get('titleStyle'),soundEvents=p.get('soundEvents',[]),profile=p.get('profile',''),subject=p.get('subject'),faceReview=[{k:v for k,v in item.items() if k!='guestSamples'} for item in p.get('faceReview',[])],reactionAsset=p.get('reactionAsset',''),agent=p.get('agent'))
                installed = markers.get(r['id'], [])
                if len(installed) == 1:
                    entry['draftName'] = jianying_names.native_name(installed[0], index)
                    entry['draftMedia'] = jianying_names.installed_filenames(installed[0], self.folder/r['id']/'draft')
                entry['videoTitle'] = jianying_names.video_title(p)
                entry['guestSticker']=p.get('guestSticker')
                entry['guestStickerCount']=len(p.get('guestStickerTracks',[]))
                entry['fontNames']={role:item['name'] for role,item in p.get('fonts',{}).get('roles',{}).items()}
                entry['draftWarnings']=native_visual.warnings(p)
                entry['audit']=p.get('audit')
                entry['colorAdaptation']=p.get('colorConversion',{}).get('label')
                entry['mediaAdaptation']=' · '.join(filter(None,[
                    {'landscape':'保持横屏','portrait-fit':'竖屏 · 完整画面留边'}.get(p.get('framing')),
                    f"固定 {p['mediaPreparation']['settings']['fps']} 帧/秒" if p.get('mediaPreparation',{}).get('settings',{}).get('fps') else None]))
                if r['handoff_number'] is not None:
                    entry['handoffNumber']=r['handoff_number']
                    handoffs.append(entry)
                else:
                    rows.append(entry)
            return dict(cuts=rows,handoffs=handoffs,returns=[dict(r) for r in db.execute('SELECT * FROM returns ORDER BY created DESC')],deliveries=[dict(r) for r in db.execute('SELECT * FROM deliveries ORDER BY created DESC')],notes=[dict(r) for r in db.execute('SELECT * FROM notes ORDER BY id DESC')])

    def ready(self,key):
        with self.db() as db:
            r=db.execute("SELECT * FROM cuts WHERE id=? AND status='ready'",(key,)).fetchone()
        if not r:raise ValueError('请先完成并选中一个剪辑版本')
        return r

    def draft_source(self, key):
        row = self.ready(key)
        plan = draft_sources.plan_for_draft(row)
        if row['draft'] == 'ready' and plan.get('subject') and not Path(plan['source']['path']).exists():
            # The prepared protected picture and voice are already self-contained.
            return dict(required=False)
        try:
            draft_sources.check(plan['source'])
        except draft_sources.SourceRequired as exc:
            return dict(required=True, message=str(exc))
        return dict(required=False)

    def draft(self, key, path=None):
        with self.lock, self.db() as db:
            row = self.ready(key)
            cached = row['draft']=='ready' and (self.folder/key/'draft.zip').is_file()
            if path is None:
                if cached or row['draft']=='running':
                    return dict(reused=True)
                draft_sources.check(draft_sources.plan_for_draft(row)['source'])
            else:
                candidate = draft_sources.match(json.loads(row['plan']), path)
                same_source = candidate == draft_sources.plan_for_draft(row)['source']
                if row['draft']=='running' and not same_source:
                    raise ValueError('本版正在生成草稿，请稍后再更换原片位置')
                if same_source and (cached or row['draft']=='running'):
                    return dict(reused=True)
                db.execute('UPDATE cuts SET draft_source=? WHERE id=?', (encode(candidate), key))
            db.execute("UPDATE cuts SET draft='running',draft_error='' WHERE id=?",(key,))
            db.commit()
            self.pool.submit(self.make_draft,key)
        return dict(reused=False)

    def make_draft(self,key):
        try:
            with self.task_operation():
                if self.ready(key)['draft']!='running':return
                self._make_draft(key)
        except TaskDeleted:
            self._cancel_deleted(key,draft=True)

    def _make_draft(self,key):
        try:
            plan = draft_sources.plan_for_draft(self.ready(key))
            draft_sources.check(plan['source'])
            (zoey_draft if plan['template'].startswith('zoey-seven-') else stage03_draft).build(self.folder/key,plan)
            self.check_task()
            with self.db() as db:db.execute("UPDATE cuts SET draft='ready' WHERE id=?",(key,))
        except TaskDeleted:
            raise
        except Exception as exc:
            with self.db() as db:db.execute("UPDATE cuts SET draft='failed',draft_error=? WHERE id=?",(str(exc)[:500],key))

    def install_open(self,key):
        r=self.ready(key)
        if not APP.is_dir() or not JY_ROOT.is_dir():
            raise ValueError('请先生成草稿并检查本机剪映和草稿库')
        legacy_name=f"工作台-高光{r['clip']}-V{r['ver']}-{key[:8]}"
        marker='.workbench-version'
        with self.native_lock:
            target=jianying_names.installed_target(JY_ROOT,key,legacy_name)
            if target.exists():
                if not (target/marker).is_file() or (target/marker).read_text()!=key:
                    raise ValueError('剪映中已有同名工程，请保留原工程并检查草稿库')
                # Native editors can move, rename or encrypt an installed draft.
                name = jianying_names.native_name(target, jianying_names.library_index(JY_ROOT))
            else:
                if r['draft'] != 'ready':
                    raise ValueError('请先生成本版草稿')
                plan = draft_sources.plan_for_draft(r)
                name = jianying_names.display_name(JY_ROOT, target, plan)
                target = JY_ROOT/name
                with tempfile.TemporaryDirectory(dir=JY_ROOT,prefix='.workbench-') as temp:
                    staged=Path(temp)/target.name
                    shutil.copytree(self.folder/key/'draft',staged)
                    media_dir=staged/'assets'
                    media_dir.mkdir()
                    original = Path(plan['source']['path'])
                    if original.exists() or not plan.get('subject'):
                        draft_sources.check(plan['source'])
                    if plan.get('subject'):
                        inputs=[*sorted((self.folder/key).glob('protected-*.mp4')),*sorted((self.folder/key).glob('draft-protected-*.mp4')),*sorted((self.folder/key).glob('*.wav'))]
                    else:
                        # The draft already chose its rendition. Resolve its shared
                        # cache after migration, without changing the frozen plan.
                        if plan.get('colorConversion') or plan.get('mediaPolicy'):
                            media_inputs.prepare(self.folder/key,plan)
                        inputs=[Path(media_inputs.working_source(plan)),*sorted((self.folder/key).glob('*.wav'))]
                    if not plan.get('subject') and plan.get('reactionAsset') and any(n['enabled'] and n['type']=='reaction' for n in plan.get('nodes',[])):
                        inputs.append(self.folder/'reaction-media'/(plan['reactionAsset']+'.mp4'))
                    inputs.extend(sorted((self.folder/key/'fonts').glob('*.ttf')))
                    inputs.extend(self.folder/key/t['file'] for t in plan.get('guestStickerTracks',[]))
                    inputs.extend(sorted((self.folder/key).glob('diagram-*.png')))
                    content = staged/'draft_info.json'
                    document = json.loads(content.read_text())
                    meta_file = staged/'draft_meta_info.json'
                    meta = json.loads(meta_file.read_text())
                    saved_plan=json.loads(r['plan'])
                    if not plan.get('subject') and (saved_plan.get('colorConversion') or saved_plan.get('mediaPreparation')):
                        document=font_resources.relocate_resources(document,{
                            media_inputs.working_source(saved_plan):media_inputs.working_source(plan)})
                    # A migrated workbench copy can still reference its former cut directory.
                    recorded = Path(meta.get('draft_fold_path', '')).parent
                    folder = self.folder/key
                    if recorded.is_absolute() and recorded.name == key and recorded != folder:
                        moved = {str(recorded/f.relative_to(folder)): str(f) for f in inputs if f.is_relative_to(folder)}
                        if plan.get('reactionAsset') and not plan.get('subject'):
                            reaction = Path('reaction-media')/(plan['reactionAsset']+'.mp4')
                            moved[str(recorded.parent/reaction)] = str(self.folder/reaction)
                        if plan.get('nativeTitle'):
                            title = Path('native-title')/native_title.RESOURCE
                            moved[str(recorded/title)] = str(folder/title)
                        document = font_resources.relocate_resources(document, moved)
                    media_names = jianying_names.label_main_media(document, name, inputs)
                    available = {source.resolve() for source in inputs if source.is_file()}
                    referenced = {Path(item['path']).resolve() for kind in ('videos','audios')
                                  for item in document['materials'].get(kind,[]) if item.get('path')}
                    if not (media_names.keys() | referenced) <= available:
                        raise ValueError('草稿引用的画面或音频缺失，请检查本版素材后重试')
                    replacements={}
                    title_resource=native_title.prepare(self.folder/key,plan)
                    if title_resource:
                        local_title=media_dir/'native-title'/title_resource.name
                        local_title.parent.mkdir(exist_ok=True)
                        shutil.copytree(title_resource,local_title)
                        replacements[str(title_resource.resolve())]=str(target/'assets/native-title'/title_resource.name)
                    for source in inputs:
                        filename = media_names.get(source.resolve(), source.name)
                        local = media_dir/filename
                        # APFS can give the app an independent local file without duplicating blocks.
                        clone=subprocess.run(['/bin/cp','-c',str(source),str(local)],capture_output=True)
                        if clone.returncode:shutil.copy2(source,local)
                        replacements[str(source)]=str(target/'assets'/filename)
                        replacements[str(source.resolve())]=str(target/'assets'/filename)
                    content.write_text(encode(font_resources.relocate_resources(document,replacements)))
                    meta.update(draft_name=name,draft_fold_path=str(target),draft_root_path=str(JY_ROOT))
                    meta_file.write_text(encode(meta))
                    (staged/'.workbench-media.json').write_text(encode(dict(main=list(media_names.values()))))
                    (staged/marker).write_text(key)
                    os.rename(staged,target)
            subprocess.run(['/usr/bin/open','-a',str(APP)],check=True,timeout=15)
        return dict(name=name, media=jianying_names.installed_filenames(target, self.folder/key/'draft'))

    def import_return(self,key,filename,stream,size):
        self.ready(key)
        if not 0<size<=4*1024**3 or Path(filename).suffix.lower()!='.mp4':
            raise ValueError('请选择剪映导出的 MP4（上限 4 GB）')
        folder=self.folder/key/'returns'
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            file=Path(tmp)/'export.mp4'
            sha=hashlib.sha256()
            with file.open('wb') as sink:
                remaining=size
                while remaining:
                    block=stream.read(min(1024*1024,remaining))
                    if not block:raise ValueError('回传中断，请重新选择文件')
                    sink.write(block);sha.update(block);remaining-=len(block)
            asset=sha.hexdigest()
            info=MediaInfo.parse(str(file))
            if not info.general_tracks or info.general_tracks[0].format!='MPEG-4' or not info.video_tracks or not info.audio_tracks:
                raise ValueError('文件需要包含可读取的 MP4 视频和音轨')
            msecs=round(float(info.video_tracks[0].duration or 0))
            if msecs<=0:raise ValueError('成片时长无效')
            target=folder/(asset+'.mp4')
            with self.db() as db:
                exists=db.execute('SELECT 1 FROM returns WHERE cut=? AND id=?',(key,asset)).fetchone()
            if not exists or not target.is_file():
                stage03_media.run(['-i',file,'-map','0:v:0','-map','0:a:0','-f','null','-'],folder)
                file.replace(target)
            with self.db() as db:
                v=info.video_tracks[0]
                db.execute('INSERT OR IGNORE INTO returns(id,cut,name,duration,size,created,width,height,fps) VALUES(?,?,?,?,?,?,?,?,?)',(asset,key,Path(filename).name[:180],msecs,size,time.time(),v.width,v.height,v.frame_rate))
        return dict(asset=asset)

    def file(self,key,asset):
        r=self.ready(key)
        if asset=='preview':path=self.folder/key/'preview.mp4'
        elif asset=='poster':
            folder=self.folder/key
            path=folder/'poster.jpg'
            if not path.is_file():
                with self.native_lock:
                    if not path.is_file():
                        with tempfile.TemporaryDirectory(dir=folder) as tmp:
                            cover=Path(tmp)/'poster.jpg'
                            stage03_media.run(['-i',folder/'preview.mp4','-frames:v',1,'-q:v',3,cover],folder)
                            cover.replace(path)
        elif asset=='draft' and r['draft']=='ready':path=self.folder/key/'draft.zip'
        elif re.fullmatch('[0-9a-f]{64}',asset):
            with self.db() as db:exists=db.execute('SELECT 1 FROM returns WHERE id=? AND cut=?',(asset,key)).fetchone()
            if not exists:raise ValueError('此回传版本不存在')
            path=self.folder/key/'returns'/(asset+'.mp4')
        else:raise ValueError('文件不存在')
        if not path.is_file():raise ValueError('本地文件已移动，请检查版本')
        return path

    def feedback(self,key,asset,at,note):
        if asset in ('draft','poster'):raise ValueError('请选择可播放的成片')
        r=self.ready(key);self.file(key,asset)
        with self.db() as db:
            if asset=='preview':limit=json.loads(r['plan'])['duration']
            else:limit=db.execute('SELECT duration FROM returns WHERE id=? AND cut=?',(asset,key)).fetchone()[0]
            if type(at) is not int or not 0<=at<=limit+100 or not isinstance(note,str) or not 1<=len(note.strip())<=500:
                raise ValueError('请填写反馈，并在本版视频范围内选时间点')
            db.execute('INSERT INTO notes(cut,asset,at,text) VALUES(?,?,?,?)',(key,asset,min(at,limit),note.strip()))
        return dict(saved=True)

    def deliver(self,key,asset):
        r=self.ready(key)
        if asset in ('draft','poster'):raise ValueError('请选择成片')
        src=self.file(key,asset)
        p=json.loads(r['plan'])
        limit=p.get('targetDuration')
        if limit:
            duration=float(MediaInfo.parse(str(src)).video_tracks[0].duration or 0)/1000
            if not limit['min']<=duration<=limit['max']+.12:
                raise ValueError(f'此成片 {duration:.2f} 秒，不符合本任务 {limit["min"]}–{limit["max"]} 秒要求，请在剪映调整后重新回传')
        folder=self.library/f"高光{r['clip']}-V{r['ver']}-{key[:8]}"
        folder.mkdir(parents=True,exist_ok=True)
        stem=re.sub(r'[^\w\u3400-\u9fff-]+','-',p['projectName']).strip('-')[:52] or '审定成片'
        target=folder/(stem+('-审片版' if asset=='preview' else '-人工版-'+asset[:12])+'.mp4')
        with self.native_lock,self.db() as db:
            old=db.execute('SELECT path FROM deliveries WHERE cut=? AND asset=?',(key,asset)).fetchone()
            if old and Path(old[0]).is_file():return dict(path=old[0],reused=True)
            if target.exists() and not os.path.samefile(target,src):
                raise ValueError('交付目录已有同名文件，请先核对')
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    tmpfile=Path(tmp)/'video.mp4'
                    shutil.copy2(src,tmpfile)
                    os.link(tmpfile,target)
            db.execute('INSERT OR REPLACE INTO deliveries VALUES(?,?,?,?)',(key,asset,str(target),time.time()))
        return dict(path=str(target))
