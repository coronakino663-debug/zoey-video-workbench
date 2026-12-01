"""Task-scoped editor data and media jobs. No fixed sample task or global source."""
import base64
import copy
import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pymediainfo import MediaInfo
from pipeline.workflow import fingerprint, extract_candidates
from .finishing import Finishing, source_units, UNIT_REVISIONS
from pipeline.processing_progress import rendering_view

BASE = Path(__file__).resolve().parent


def words_for(workflow, prep, source):
    words = workflow.transcript_words(source, prep['id'])
    if words:
        return words
    cache = workflow.root/'data/recognition-cache'/source['id']/'transcript.json'
    if source.get('transcript_ready') and cache.is_file():
        saved = json.loads(cache.read_text())
        if all(source.get(k) == v for k,v in saved.get('fingerprint',{}).items()) and saved.get('fingerprint'):
            return [w for c in extract_candidates(saved['transcript'], source) for w in c['words']]
    return sorted({w['id']:w for c in prep['candidates'] for w in c['words'] if w['source_id']==source['id']}.values(), key=lambda w:w['ordinal'])


def make_fixture(workflow, prep):
    result = dict(taskId=prep['id'], taskName=prep.get('name') or prep['sources'][0]['name'],
                  words=[], clips=[], sources={}, wave=[],targetDuration=prep.get('targetDuration'))
    spans = {}
    for index, source in enumerate(prep['sources']):
        words = words_for(workflow, prep, source)
        if not words:
            continue
        original = fingerprint(source['path'])
        if any(source.get(k) != v for k,v in original.items()):
            raise ValueError('原片已变化，请重新导入')
        tracks=MediaInfo.parse(source['path']).video_tracks
        if not tracks:
            raise ValueError('原片视频头无法读取')
        meta=tracks[0]
        info=dict(id=source['id'], name=source['name'], fingerprint=original,
                  duration=round(float(meta.duration or words[-1]['end']*1000)),
                  width=meta.width, height=meta.height, fps=float(meta.frame_rate or 25),
                  color=meta.color_primaries or '待核对', depth=meta.bit_depth or '待核对',
                  codec=meta.format, bytes=source['size'], wave=[], media=source.get('media'), screeningNote=source.get('screening_note') if source.get('screening_incomplete') else None)
        result['sources'][source['id']]=info
        offset=index*1000000
        result['words'].extend([[offset+w['ordinal'],round(w['start']*1000),round(w['end']*1000),w['text'],source['id']] for w in words])
        spans[source['id']] = (offset, words[0]['ordinal'], words[-1]['ordinal'])
    if not result['words']:
        raise ValueError('转写尚未就绪')
    for card in prep['candidates']:
        if not card.get('words') or card.get('state')=='discarded':continue
        source_id=card['words'][0]['source_id']
        if source_id not in spans:continue
        offset,_,_=spans[source_id]
        highlight=card.get('highlight',{})
        result['clips'].append(dict(id=str(len(result['clips'])+1).zfill(2), sourceId=source_id,
            originId=card['id'], label=(highlight.get('label') or card['title'])[:70],
            theme=highlight.get('theme') or prep.get('theme','待整理'),
            why=highlight.get('why') or card.get('selection_method','原话候选，待人工筛选'),
            note='；'.join(filter(None, (highlight.get('check') or '；'.join(card.get('warnings',[])), result['sources'][source_id]['screeningNote']))),
            first=offset+card['words'][0]['ordinal'], last=offset+card['words'][-1]['ordinal'],
            method='AI 初筛' if highlight else '原话分段 · 待初筛'))
    # A source whose topic model failed still exposes its full transcript for manual selection.
    for sid,(offset,first,last) in spans.items():
        if not any(c['sourceId']==sid for c in result['clips']):
            result['clips'].append(dict(id=str(len(result['clips'])+1).zfill(2),sourceId=sid,
                label=result['sources'][sid]['name']+' · 全文待选',theme=prep.get('theme','待整理'),
                why='未生成可用的 AI 高光。可从完整转写中补选，保留后进入文案编辑。',
                note=prep.get('error') or '请核听原始转写，数字、术语和否定词需人工确认。',
                first=offset+first,last=offset+last,method='原片全文 · 待人工初筛'))
    result.update({k:v for k,v in next(iter(result['sources'].values())).items() if k not in ('id','fingerprint')})
    return result


def blank_state(fixture):
    return dict(step=1,focus=fixture['clips'][0]['id'],decisions={},custom=[],edits={},mode='card',next=len(fixture['clips'])+1)


def validate_state(value, previous, fixture):
    if not isinstance(value,dict) or not {'step','focus','decisions','edits','custom','next'}<=value.keys():
        raise ValueError('审稿状态格式无效')
    if type(value['step']) is not int or value['step'] not in (1,2,3,4):raise ValueError('审核阶段无效')
    if not isinstance(value['custom'],list) or len(value['custom'])>500:raise ValueError('补选候选数量无效')
    words={w[0]:w for w in fixture['words']}
    cards={c['id']:c for c in fixture['clips']}
    for card in value['custom']:
        if not isinstance(card,dict) or not re.fullmatch(r'[0-9]{2,6}',str(card.get('id',''))) or card['id'] in cards:
            raise ValueError('候选编号无效或重复')
        a,b=card.get('first'),card.get('last');sid=card.get('sourceId')
        if type(a) is not int or type(b) is not int or a>b or a not in words or b not in words or words[a][4]!=sid or words[b][4]!=sid:
            raise ValueError('补选区间必须来自同一条原片')
        cards[card['id']]=card
    if value['focus'] not in cards:raise ValueError('当前候选不存在')
    if type(value['next']) is not int or not 1<=value['next']<=999999:raise ValueError('候选序号无效')
    if not isinstance(value['decisions'],dict) or any(k not in cards or v not in ('keep','drop','pending') for k,v in value['decisions'].items()):raise ValueError('筛选决定无效')
    if not isinstance(value['edits'],dict):raise ValueError('编辑记录无效')
    for cid,ed in value['edits'].items():
        if cid not in cards or not isinstance(ed,dict):raise ValueError('稿件不属于当前任务')
        versions=ed.get('versions')
        if not isinstance(versions,list) or len(versions)>500:raise ValueError('版本记录无效')
        ids=[v.get('id') for v in versions]
        if any(type(i) is not int or i<1 for i in ids) or len(set(ids))!=len(ids):raise ValueError('版本编号无效')
        for draft in [ed.get('d'),*[v.get('d') for v in versions]]:
            if not isinstance(draft,dict):raise ValueError('稿件格式无效')
            units={w[0]:w for w in source_units(cards[cid],fixture,draft)}
            if not isinstance(draft,dict) or draft.get('first') not in units or draft.get('last') not in units or draft['first']>draft['last']:raise ValueError('稿件词区间无效')
            for field,limit in [('name',80),('title',120),('copy',1500),('titleBasis',200000)]:
                if not isinstance(draft.get(field),str) or len(draft[field])>limit:raise ValueError('稿件字段无效：'+field)
            for field in ('keep','heard','fix'):
                mapping=draft.get(field)
                if not isinstance(mapping,dict):raise ValueError('逐词编辑记录无效')
                for k,v in mapping.items():
                    if not re.fullmatch(r'\d+',str(k)) or int(k) not in units:raise ValueError('编辑词不属于当前候选')
                    if field=='fix':
                        if not isinstance(v,str) or not 1<=len(v)<=12:raise ValueError('校字只能修改当前原词字幕')
                    elif type(v) is not bool:raise ValueError('删词或核听记录无效')
        for old in (previous or {}).get('edits',{}).get(cid,{}).get('versions',[]):
            new=next((v for v in versions if v['id']==old['id']),None)
            if not new or any(new.get(k)!=old.get(k) for k in ('d','id','at','parent','kind')) or old.get('confirmed') and not new.get('confirmed'):
                raise ValueError('历史版本不可覆盖，请保存为新版本')
        if ed.get('handoff') is not None and not any(v['id']==ed['handoff'] and v.get('confirmed') is True for v in versions):raise ValueError('交接版本尚未确认')
    # Saved review history cannot disappear because another browser submitted a partial body.
    if any(cid not in value['edits'] for cid in (previous or {}).get('edits',{})):raise ValueError('已有稿件不能从保存记录中移除')
    return value


class TaskEditor:
    def __init__(self, workflow, model_lock):
        self.workflow=workflow;self.model_lock=model_lock;self.lock=threading.RLock()
        self.root=workflow.root/'data/task-workspaces';self.root.mkdir(parents=True,exist_ok=True)
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='review-render')
        self.sessions={}
        self.template=self._template()
        for folder in self.root.iterdir():
            if (folder/'fixture.json').is_file():
                try:self.session(folder.name)
                except (ValueError,FileNotFoundError):pass

    def _template(self):
        ui=self.workflow.root/'web/editor'
        scripts=(ui.parent/'media-choice.js').read_text()+'\n'+(ui/'app.js').read_text().replace('__FINISH_UI__','\n'.join((ui/n).read_text() for n in ('finish-ui.js','node-editor.js','reference-ui.js','subject-ui.js')))
        embedded={'__REFERENCE_PROFILES__':json.loads((BASE/'reference-profiles.json').read_text()),
                  '__WORD_GROUPS__':{k:sorted(v) for k,v in UNIT_REVISIONS.items()},
                  '__REF_EVENTS__':json.loads((BASE/'reference-events.json').read_text()),
                  '__PROFILE_FRAMES__':{p.stem:'data:image/jpeg;base64,'+base64.b64encode(p.read_bytes()).decode() for p in (BASE/'reference-stills').glob('*.jpg')},
                  '__SUBJECT_REFERENCES__':['data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode() for p in sorted((BASE/'subject-references').glob('*.png'))]}
        for key,value in embedded.items():scripts=scripts.replace(key,json.dumps(value,ensure_ascii=False).replace('<','\\u003c'))
        return (ui/'layout.html').read_text().replace('__JS__',scripts)

    def session(self,pid):
        prep=self.workflow.get_preparation(pid) # Reject stale/deleted task links before touching disk.
        with self.lock:
            if prep['state'] in ('queued','recognizing'):raise ValueError('素材仍在分析中')
            if pid in self.sessions:
                fixture,store,finish=self.sessions[pid]
                self._sync_candidates(fixture,store,prep)
                return fixture,store,finish
            folder=self.root/pid;folder.mkdir(exist_ok=True)
            path=folder/'fixture.json'
            fixture=json.loads(path.read_text()) if path.exists() else make_fixture(self.workflow,prep)
            if not path.exists():path.write_text(json.dumps(fixture,ensure_ascii=False))
            store=folder/'review.sqlite3'
            with sqlite3.connect(store) as db:
                db.execute('CREATE TABLE IF NOT EXISTS review(id INTEGER PRIMARY KEY,rev INTEGER NOT NULL,body TEXT NOT NULL,updated REAL NOT NULL DEFAULT 0)')
                db.execute('INSERT OR IGNORE INTO review(id,rev,body) VALUES (1,0,?)',(json.dumps(blank_state(fixture),ensure_ascii=False),))
            self._sync_candidates(fixture,store,prep)
            finish=Finishing(store,self.model_lock,fixture,self.pool,task_operation=lambda:self.workflow.task_operation(pid),check_task=lambda:self.workflow.get_preparation(pid),lifecycle_lock=self.workflow.lifecycle_lock)
            self.sessions[pid]=(fixture,store,finish)
            return self.sessions[pid]

    def _sync_candidates(self,fixture,store,prep):
        """A screening retry may finish after the fallback editor was opened."""
        known={c.get('originId') for c in fixture['clips']}
        added=[c for c in prep['candidates'] if c['id'] not in known and c.get('state')!='discarded']
        missing_sources=any(s.get('transcript_ready') and s['id'] not in fixture['sources'] for s in prep['sources'])
        notes_changed = any(s['id'] in fixture['sources'] and
            fixture['sources'][s['id']].get('screeningNote') != (s.get('screening_note') if s.get('screening_incomplete') else None)
            for s in prep['sources'])
        if not (added or missing_sources or notes_changed):return
        fresh=make_fixture(self.workflow,prep)
        # A failed retry may have no transcript yet; avoid bumping revisions on polls.
        if not (added or notes_changed or fresh['sources'].keys()-fixture['sources'].keys()):return
        with sqlite3.connect(store,timeout=12) as db:
            db.execute('BEGIN IMMEDIATE')
            state=json.loads(db.execute('SELECT body FROM review WHERE id=1').fetchone()[0])
            untouched=not any(state.get(k) for k in ('edits','decisions','custom'))
            if untouched:
                fixture.clear();fixture.update(fresh)
                state=blank_state(fixture)
            else:
                # Keep all edited/frozen clip IDs and append recovered AI candidates/words.
                for sid, info in fresh['sources'].items():
                    fixture['sources'].setdefault(sid, info)['screeningNote']=info.get('screeningNote')
                new_notes = {card['originId']:card['note'] for card in fresh['clips'] if card.get('originId')}
                for card in fixture['clips']:
                    if card.get('originId') in new_notes:
                        card['note'] = new_notes[card['originId']]
                known_words={w[0] for w in fixture['words']}
                fixture['words'].extend(w for w in fresh['words'] if w[0] not in known_words)
                fixture['words'].sort(key=lambda w:w[0])
                next_id=max([int(c['id']) for c in fixture['clips']+state['custom']]+[0])+1
                fallbacks={(c['sourceId'],c['first'],c['last']) for c in fixture['clips'] if not c.get('originId')}
                for card in fresh['clips']:
                    if (card.get('originId') and card['originId'] not in known or
                        not card.get('originId') and (card['sourceId'],card['first'],card['last']) not in fallbacks):
                        fixture['clips'].append(dict(card,id=str(next_id).zfill(2)));next_id+=1
                state['next']=max(state['next'],next_id)
            db.execute('UPDATE review SET rev=rev+1,body=?,updated=? WHERE id=1',(json.dumps(state,ensure_ascii=False),time.time()))
        path=store.parent/'fixture.json';temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(fixture,ensure_ascii=False));temp.replace(path)

    def page(self,pid):
        fixture,_,_=self.session(pid)
        prep=self.workflow.get_preparation(pid)
        page_fixture=dict(fixture,analysisFailed=prep['state']=='failed',hasFailedSources=any(s.get('stage')=='failed' or s.get('screening_incomplete') for s in prep['sources']))
        return self._template().replace('__FIXTURE__',json.dumps(page_fixture,ensure_ascii=False).replace('<','\\u003c')).encode()

    def state(self,pid):
        _,store,_=self.session(pid)
        with sqlite3.connect(store) as db:rev,body=db.execute('SELECT rev,body FROM review WHERE id=1').fetchone()
        return dict(rev=rev,state=json.loads(body))

    def save(self,pid,payload):
        fixture,store,_=self.session(pid)
        if type(payload.get('rev')) is not int:raise ValueError('保存版本无效')
        with sqlite3.connect(store,timeout=12) as db:
            db.execute('BEGIN IMMEDIATE')
            rev,body=db.execute('SELECT rev,body FROM review WHERE id=1').fetchone()
            if payload['rev']!=rev:return None
            state=validate_state(payload.get('state'),json.loads(body),fixture)
            db.execute('UPDATE review SET rev=rev+1,body=?,updated=? WHERE id=1',(json.dumps(state,ensure_ascii=False),time.time()))
        return dict(rev=rev+1)

    def summary(self,pid):
        path=self.root/pid/'review.sqlite3'
        if not path.is_file():return {}
        with sqlite3.connect(path) as db:
            state=json.loads(db.execute('SELECT body FROM review WHERE id=1').fetchone()[0])
            db.row_factory=sqlite3.Row
            cuts=[dict(r) for r in db.execute('SELECT id,clip,ver,status,phase,elapsed,base,options FROM cuts WHERE handoff_number IS NULL ORDER BY created')]
            has_progress=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cut_progress'").fetchone()
            records={r['id']:json.loads(r['body']) for r in db.execute('SELECT id,body FROM cut_progress')} if has_progress else {}
            delivered=[tuple(r) for r in db.execute('SELECT c.clip,c.ver FROM deliveries d JOIN cuts c ON c.id=d.cut')]
            updated=db.execute('SELECT updated FROM review WHERE id=1').fetchone()[0]
        kept=[cid for cid,v in state['decisions'].items() if v=='keep']
        confirmed={cid:e.get('handoff') for cid,e in state['edits'].items() if cid in kept and e.get('handoff')}
        current=[r['status'] for r in cuts if confirmed.get(r['clip'])==r['ver']]
        status='rendering' if any(s in ('running','queued') for s in current) else 'done' if kept and len(kept)==len(confirmed) and all((cid,ver) in delivered for cid,ver in confirmed.items()) else 'review' if 'ready' in current else 'failed' if 'failed' in current else 'fine' if confirmed else 'selection' if kept else 'copy'
        return dict(status=status,step=state['step'],focus=state['focus'],kept=len(kept),confirmed=len(confirmed),deliveries=len(delivered),updatedAt=updated,processing=rendering_view(cuts,confirmed,records) if status=='rendering' else None)

    def _cancel_pending(self,pid,include_running=False):
        path=self.root/pid/'review.sqlite3'
        if not path.is_file():return
        with sqlite3.connect(path,timeout=12) as db:
            states=('queued','running') if include_running else ('queued',)
            db.execute("UPDATE cuts SET status='cancelled',phase='任务已删除，剪辑已停止' WHERE status IN ("+','.join('?' for _ in states)+')',states)
            db.execute("UPDATE cuts SET draft='failed',draft_error='任务已删除，草稿生成已停止' WHERE draft='running'")

    def trash(self,pid):
        with self.workflow.lifecycle_lock:
            result=self.workflow.trash(pid)
            self._cancel_pending(pid)
            return result

    def restore(self,pid):
        with self.workflow.lifecycle_lock:
            with self.workflow.db() as db:
                self.workflow._preparation(db,pid,include_deleted=True)
                if not db.execute('SELECT 1 FROM task_trash WHERE id=?',(pid,)).fetchone():return self.workflow.get_preparation(pid)
                if self.workflow._stopping(db,pid):raise ValueError('后台正在停止当前步骤，请稍后恢复')
            self._cancel_pending(pid,include_running=True)
            return self.workflow.restore(pid)

    def close(self):
        self.pool.shutdown(wait=True)
