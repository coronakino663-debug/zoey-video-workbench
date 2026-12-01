import os
"""Local review prototype. Bind loopback only. No production approval bypass."""
import json
import mimetypes
import threading
import traceback
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.review import revision, validate_edit
from pipeline.workflow import Workflow, Worker
from pipeline.processing_progress import analysis_view

PORT = 8765
LOCK = threading.Lock()
ACTIVE = set()


def read_cards():
    path = ROOT/'data'/'cards.json'
    return json.loads(path.read_text()) if path.exists() else []


class Handler(BaseHTTPRequestHandler):
    def send_json(self, value, status=200):
        body=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') not in (f'127.0.0.1:{PORT}',f'localhost:{PORT}'):
            self.send_json({'error':'非法访问地址'},403);return
        if urlparse(self.path).path.startswith('/task/'):
            from review_engine.http import handle
            return handle(self)
        if self.path == '/api/zoey-selections':
            from pipeline.stage03 import picks_for
            wf = self.server.workflow
            selections = {p['id']: picks_for(wf.root, p) for p in wf.preparations()}
            self.send_json(selections)
            return
        if self.path == '/api/stage03':
            from pipeline.stage03 import versions
            self.send_json(versions(self.server.workflow))
            return
        if self.path == '/api/edit-model':
            from pipeline.highlights import EDIT_MODEL, MODEL, edit_key
            try:
                configured = bool(edit_key(self.server.workflow.root))
            except (OSError, ValueError):
                configured = False
            self.send_json({'model': EDIT_MODEL if configured else MODEL, 'configured': configured})
            return
        if self.path in ('/api/preparations','/api/task-list'):
            preps=self.server.workflow.preparations()
            rows=[dict(p, processing=analysis_view(p, preps),
                review_summary=self.server.review.summary(p['id']) if hasattr(self.server,'review') else {}) for p in preps]
            if self.path == '/api/task-list':
                fields=('id','name','theme','kind','state','created_at','updated_at','recognition_complete','processing','review_summary')
                rows=[dict({k:p.get(k) for k in fields},sources=[dict(id=s['id'],name=s['name']) for s in p['sources']]) for p in rows]
            self.send_json(rows);return
        if self.path == '/api/task-trash':
            fields=('id','name','theme','kind','state','created_at','updated_at','deleted_at','stopping')
            self.send_json([dict({k:p.get(k) for k in fields},sources=[dict(id=s['id'],name=s['name']) for s in p['sources']]) for p in self.server.workflow.trashed()]);return
        if self.path == '/api/projects':
            self.send_json(self.server.workflow.projects());return
        if self.path == '/api/sources':
            folder = ROOT / 'data' / 'test-input'
            self.send_json([{'path':str(p.resolve()), 'name':p.name} for p in sorted(folder.glob('*'))
                            if p.is_file() and p.suffix.lower() in ('.mov','.mp4','.m4v','.mkv')]);return
        if self.path=='/api/cards':
            cards=read_cards()
            for card in cards:
                card['revision']=revision(card)
                saved=ROOT/'data'/'reviews'/(card['id']+'.json')
                if saved.exists():card['saved']=json.loads(saved.read_text())
            self.send_json(cards);return
        if self.path=='/api/jobs':
            with LOCK: jobs=sorted(ACTIVE)
            self.send_json({'active':jobs});return
        route=unquote(urlparse(self.path).path)
        if route in ('/','/index.html'):path=ROOT/'web'/'workbench.html'
        elif route=='/classic':path=ROOT/'web'/'index.html'
        elif route.startswith('/api/preparations/') and '/media/' in route:
            parts=route.strip('/').split('/')
            if len(parts)!=5:
                self.send_error(404);return
            try:
                prep=self.server.workflow.get_preparation(parts[2])
                source=next((item for item in prep['sources'] if item['id']==parts[4]),None)
                if source is None:
                    self.send_error(404);return
                self.send_source(source)
            except (ValueError, OSError):
                self.send_error(404)
            return
        elif route in ('/app.js','/media-choice.js','/style.css'):path=ROOT/'web'/route[1:]
        elif route.startswith('/outputs/'):
            base=(ROOT/'outputs').resolve();path=(base/route[len('/outputs/'):]).resolve()
            if not path.is_relative_to(base):self.send_error(403);return
        else:self.send_error(404);return
        if not path.is_file():self.send_error(404);return
        if route.startswith('/outputs/stage03/') and path.suffix == '.mp4':
            stat=path.stat()
            self.send_source({'path':str(path),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns})
            return
        self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Content-Length',str(path.stat().st_size));self.end_headers()
        with path.open('rb') as stream:
            while chunk:=stream.read(1024*1024):self.wfile.write(chunk)

    def send_source(self, source):
        path = Path(source['path']).resolve(strict=True)
        if str(path) != source['path']:
            self.send_error(409);return
        with path.open('rb') as stream:
            stat = path.stat()
            length = stat.st_size
            if length != source['size'] or stat.st_mtime_ns != source['mtime_ns']:
                self.send_error(409);return
            start, end = 0, length - 1
            requested = self.headers.get('Range')
            if requested:
                import re
                match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
                if match:
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(end, int(last)) if last else end
                    elif last:
                        end = length - 1
                        start = max(0, length - int(last))
                    else:
                        start = length
                if not match or not 0 <= start <= end:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{length}')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
            remaining = end - start + 1
            self.send_response(206 if requested else 200)
            self.send_header('Content-Type', mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
            self.send_header('Accept-Ranges', 'bytes')
            if requested:
                self.send_header('Content-Range', f'bytes {start}-{end}/{length}')
            self.send_header('Content-Length', str(remaining))
            self.end_headers()
            stream.seek(start)
            try:
                while remaining and (chunk := stream.read(min(remaining, 1024 * 1024))):
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        if self.headers.get('Host') not in (f'127.0.0.1:{PORT}',f'localhost:{PORT}') or self.headers.get('Origin') not in (None,f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}'):
            self.send_json({'error':'只接受本地工作台请求'},403);return
        if urlparse(self.path).path.startswith('/task/'):
            from review_engine.http import handle
            return handle(self)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<1000000:raise ValueError('请求大小无效')
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):raise ValueError('请求必须是JSON对象')
            parts=self.path.strip('/').split('/')
            if self.path == '/api/edit-model':
                if self.headers.get('Origin') != 'http://' + self.headers.get('Host', '') or self.headers.get_content_type() != 'application/json':
                    self.send_json({'error':'请在本机工作台内保存密钥'},403);return
                from pipeline.highlights import EDIT_MODEL, configure_edit_key
                configure_edit_key(self.server.workflow.root, payload.get('key'))
                self.send_json({'model': EDIT_MODEL, 'configured': True})
                return
            if self.path == '/api/stage03':
                from pipeline.stage03 import enqueue
                vid = enqueue(self.server.workflow, payload)
                self.server.worker.wake.set()
                self.send_json({'id': vid},202)
                return
            if self.path == '/api/stage03/draft':
                from pipeline.stage03_draft import export_draft
                self.send_json(export_draft(self.server.workflow,payload.get('id')))
                return
            if self.path == '/api/edit-suggestions':
                from pipeline.highlights import analyze_edit
                self.send_json(analyze_edit(payload.get('rows'), root=self.server.workflow.root))
                return
            if self.path == '/api/choose-sources':
                script = '''set selectedFiles to choose file with prompt "选择要识别的视频素材" with multiple selections allowed
set pathsText to ""
repeat with selectedFile in selectedFiles
    set pathsText to pathsText & POSIX path of selectedFile & linefeed
end repeat
return pathsText'''
                if payload.get('single') is True:
                    script = 'POSIX path of (choose file with prompt "重新关联这一版的原片")'
                chosen = subprocess.run(['osascript','-e',script], capture_output=True, text=True, timeout=120)
                if chosen.returncode:
                    self.send_json({'paths':[], 'cancelled':'-128' in chosen.stderr, 'message':'已取消选择或文件选择器不可用，可直接填写本地路径。'});return
                paths = [chosen.stdout.removesuffix('\n')] if payload.get('single') is True else chosen.stdout.strip().splitlines()
                self.send_json({'paths':paths});return
            if self.path == '/api/inspect-sources':
                from pipeline.media_inputs import inspect_paths
                self.send_json({'sources':inspect_paths(payload.get('paths'))});return
            if self.path == '/api/preparations':
                prep = self.server.workflow.create_preparation(payload)
                self.server.worker.wake.set()
                self.send_json(prep, 202);return
            if len(parts)==4 and parts[:2]==['api','preparations'] and parts[3] in ('trash','restore'):
                if self.headers.get('Origin')!='http://'+self.headers.get('Host','') or self.headers.get_content_type()!='application/json':
                    self.send_json({'error':'请在本机工作台操作任务删除或恢复'},403);return
                if payload.get('confirmed') is not True:raise ValueError('请确认要操作的任务')
                manager=getattr(self.server,'review',self.server.workflow)
                if parts[3]=='trash':self.send_json(manager.trash(parts[2]));return
                prep=manager.restore(parts[2]);self.server.worker.wake.set()
                self.send_json({'id':prep['id'],'restored':True});return
            if len(parts) == 4 and parts[:2] == ['api','preparations'] and parts[3] == 'retry':
                prep = self.server.workflow.retry(parts[2]);self.server.worker.wake.set()
                self.send_json(prep,202);return
            if len(parts) == 6 and parts[:2] == ['api','preparations'] and parts[3] == 'candidates':
                if parts[5] == 'discard':
                    self.send_json(self.server.workflow.discard_candidate(parts[2],parts[4],payload));return
                if parts[5] == 'review':
                    self.send_json(self.server.workflow.save_review(parts[2],parts[4],payload));return
                if parts[5] == 'confirm':
                    project = self.server.workflow.confirm(parts[2],parts[4],payload)
                    self.server.worker.wake.set();self.send_json(project,201);return
            if len(parts)!=4 or parts[:2]!=['api','cards'] or parts[3] not in ('save','render-test'):
                self.send_error(404);return
            card=next((c for c in read_cards() if c['id']==parts[2]),None)
            if not card:raise ValueError('候选条目不存在')
            selection=validate_edit(card,payload)
            folder=ROOT/'data'/'reviews';folder.mkdir(parents=True,exist_ok=True)
            record=dict(payload,status='saved_not_production_approved',semantic_review='not_integrated')
            with LOCK:
                target=folder/(card['id']+'.json');temporary=target.with_suffix('.tmp')
                temporary.write_text(json.dumps(record,ensure_ascii=False,indent=2));temporary.replace(target)
            if parts[3]=='save':
                self.send_json({'message':'已保存。正式剪辑仍需完成语意、合规和遮挡检查。'});return
            with LOCK:
                if card['id'] in ACTIVE:raise ValueError('此条正在处理，请勿重复提交')
                ACTIVE.add(card['id'])
            def work():
                out=ROOT/'outputs'/card['id'];out.mkdir(parents=True,exist_ok=True)
                try:
                    from pipeline.render import render
                    result=render(card['id'],selection)
                    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
                except Exception:
                    (out/'error.txt').write_text(traceback.format_exc())
                finally:
                    with LOCK:ACTIVE.discard(card['id'])
            threading.Thread(target=work,daemon=True).start()
            self.send_json({'message':'技术测试已启动。刷新任务状态后查看输出；此按钮不代表正式审核通过。'},202)
        except (ValueError,KeyError,TypeError,FileNotFoundError,PermissionError) as exc:
            from pipeline.media_inputs import FramingRequired
            if isinstance(exc,FramingRequired):
                self.send_json({'error':str(exc),'code':'framing_required','sources':exc.sources},409)
            else:self.send_json({'error':str(exc)},400)
        except Exception:
            traceback.print_exc()
            self.send_json({'error':'本机处理失败，请查看服务日志；未标记成功'},500)


if __name__=='__main__':
    # Bind before starting a worker: a second server must not recover another worker's jobs.
    server = ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    from pipeline.media_inputs import inspect_source
    server.workflow = Workflow(ROOT,inspect_source=inspect_source)
    from review_engine.tasks import TaskEditor
    server.model_lock = threading.RLock()
    server.review = TaskEditor(server.workflow,server.model_lock)
    server.worker = Worker(server.workflow,resource_lock=server.model_lock)
    server.worker.start()
    print(f'Local workbench: http://127.0.0.1:{PORT}',flush=True)
    try:
        server.serve_forever()
    finally:
        server.worker.stop()
        server.review.close()
        server.server_close()
