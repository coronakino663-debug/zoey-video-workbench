"""Same-origin task-scoped editor routes served by the main workbench."""
import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit,parse_qs,quote
from . import reference_styles as styles
from .editor_ai import llm
from pipeline.workflow import TaskDeleted
from pipeline.draft_sources import SourceRequired
from pipeline.media_inputs import FramingRequired


def out(h,status,data,ctype):
    h.send_response(status);h.send_header('Content-Type',ctype);h.send_header('Content-Length',str(len(data)))
    h.send_header('Cache-Control','no-store');h.end_headers();h.wfile.write(data)


def stream(h,path,ctype,download=False):
    if not path.is_file():return h.send_error(404)
    n=path.stat().st_size;a,b=0,n-1;requested=h.headers.get('Range')
    if requested:
        m=re.fullmatch(r'bytes=(\d*)-(\d*)',requested)
        if m and any(m.groups()):
            if m[1]:a=int(m[1]);b=min(b,int(m[2])) if m[2] else b
            else:a=max(0,n-int(m[2]))
        if not m or not any(m.groups()) or not 0<=a<=b<n:
            h.send_response(416);h.send_header('Content-Range',f'bytes */{n}');h.send_header('Content-Length','0');h.end_headers();return
    h.send_response(206 if requested else 200);h.send_header('Content-Type',ctype);h.send_header('Content-Length',str(b-a+1));h.send_header('Accept-Ranges','bytes')
    if requested:h.send_header('Content-Range',f'bytes {a}-{b}/{n}')
    if download:h.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+quote(path.name))
    h.end_headers()
    try:
        with path.open('rb') as f:
            f.seek(a);remaining=b-a+1
            while remaining:
                chunk=f.read(min(remaining,256*1024))
                if not chunk:break
                h.wfile.write(chunk);remaining-=len(chunk)
    except (BrokenPipeError,ConnectionResetError):pass


def progress_payload(prep):
    return {k:prep.get(k) for k in ('id','state','stage','error','recognition_complete')} | dict(
        hasTranscript=any(s.get('transcript_ready') for s in prep['sources']),
        sources=[{k:s.get(k) for k in ('name','stage','error')} for s in prep['sources']])


def waiting(prep):
    pid=prep['id']
    page=(Path(__file__).resolve().parents[1]/'web/editor/waiting.html').read_text()
    values={'__NAME__':html.escape(prep.get('name') or '实拍任务'),'__STAGE__':html.escape(prep['stage']),
            '__SOURCES__':''.join('<li>'+html.escape(s['name'])+' · '+html.escape(s['stage'])+'</li>' for s in prep['sources']),
            '__ERROR__':html.escape(prep.get('error') or ''),'__MEDIA__':'/api/preparations/'+pid+'/media/'+prep['sources'][0]['id'],
            '__TASK__':json.dumps(pid),'__INITIAL__':json.dumps(progress_payload(prep),ensure_ascii=False).replace('<','\\u003c')}
    for key,value in values.items():page=page.replace(key,value)
    return page.encode()


def handle(h):
    match=re.fullmatch(r'/task/(prep-[0-9a-f]{32})(/.*)?',urlsplit(h.path).path)
    if not match:return h.send_error(404)
    try:
        if h.command=='POST':
            with h.server.workflow.task_operation(match[1]):return _handle(h)
        return _handle(h)
    except TaskDeleted:
        if h.command=='GET' and (match[2] or '/')=='/':
            return out(h,410,'<!doctype html><meta charset="utf-8"><p>任务已移到回收站。</p><a href="/#trash">前往回收站恢复</a>'.encode(),'text/html; charset=utf-8')
        return h.send_json({'error':'任务已移到回收站，请先恢复'},410)


def _handle(h):
    path=urlsplit(h.path).path
    match=re.fullmatch(r'/task/(prep-[0-9a-f]{32})(/.*)?',path)
    if not match:return h.send_error(404)
    pid=match[1];route=match[2] or '/';manager=h.server.review
    try:
        prep=h.server.workflow.get_preparation(pid)
        if h.command=='GET' and route=='/progress':return h.send_json(progress_payload(prep))
        if h.command=='GET' and route=='/':
            try:page=manager.page(pid)
            except ValueError as error:
                display=dict(prep)
                if prep['state'] not in ('queued','recognizing'):
                    display.update(stage='素材需要处理',error=prep.get('error') or str(error))
                page=waiting(display)
            return out(h,200,page,'text/html; charset=utf-8')
        fixture,store,finish=manager.session(pid)
        if h.command=='GET':
            if route=='/state':return h.send_json(manager.state(pid))
            if route=='/cuts':
                etag=finish.etag()
                if h.headers.get('If-None-Match')==etag:
                    h.send_response(304);h.send_header('ETag',etag);h.end_headers();return
                payload=json.dumps(finish.listing(),ensure_ascii=False).encode()
                h.send_response(200);h.send_header('ETag',etag);h.send_header('Content-Type','application/json; charset=utf-8');h.send_header('Content-Length',str(len(payload)));h.send_header('Cache-Control','private, no-cache');h.end_headers();h.wfile.write(payload);return
            media=re.fullmatch(r'/media/([0-9a-f]{64})',route)
            if media:
                if media[1] not in fixture['sources']:return h.send_error(404)
                return h.send_source(fixture['sources'][media[1]]['fingerprint'])
            artifact=re.fullmatch(r'/artifact/([0-9a-f]{24})/(preview|poster|draft|[0-9a-f]{64})',route)
            if artifact:
                key,asset=artifact.groups();file=finish.file(key,asset)
                return stream(h,file,'application/zip' if asset=='draft' else 'image/jpeg' if asset=='poster' else 'video/mp4','download' in parse_qs(urlsplit(h.path).query))
            audit=re.fullmatch(r'/audit/([0-9a-f]{24})/(contact-[1-9][0-9]*\.jpg)',route)
            if audit:
                row=finish.ready(audit[1]);report=json.loads(row['plan']).get('audit') or {}
                if audit[2] not in report.get('contactSheets',[]):return h.send_error(404)
                return stream(h,finish.folder/audit[1]/'audit-frames'/audit[2],'image/jpeg')
            ref=re.fullmatch(r'/reference/(banter|lesson|question)',route)
            if ref:return stream(h,styles.REF_ROOT/styles.PROFILES[ref[1]]['file'],'video/mp4')
            if route=='/frame-report':return out(h,200,Path(__file__).with_name('frame-report.html').read_bytes(),'text/html; charset=utf-8')
            return h.send_error(404)
        if h.headers.get('Origin')!='http://'+h.headers.get('Host',''):return h.send_json({'error':'请在本机工作台提交'},403)
        size=int(h.headers.get('Content-Length','0'))
        if route=='/reaction-video':
            if h.headers.get_content_type()!='video/mp4':raise ValueError('请选择 MP4')
            return h.send_json(finish.import_reaction(h.rfile,size))
        sound=re.fullmatch(r'/effect-sound/(pop|focus|pling|whoosh|flash|correct|error)',route)
        if sound:return h.send_json(finish.bind_sound(sound[1],h.rfile,size))
        incoming=re.fullmatch(r'/return/([0-9a-f]{24})',route)
        if incoming:
            from urllib.parse import unquote
            if h.headers.get_content_type()!='video/mp4':raise ValueError('请选择 MP4')
            return h.send_json(finish.import_return(incoming[1],unquote(h.headers.get('X-Filename','')),h.rfile,size))
        if h.headers.get_content_type()!='application/json' or not 0<size<=4000000:raise ValueError('请求格式或大小无效')
        value=json.loads(h.rfile.read(size))
        if not isinstance(value,dict):raise ValueError('请求必须是对象')
        if route in ('/titles','/advice'):return h.send_json(llm(route[1:],value,manager.model_lock))
        if route=='/state':
            result=manager.save(pid,value)
            return h.send_json(result or {'error':'另一窗口已保存，请处理版本冲突'},200 if result else 409)
        if route=='/media-options':return h.send_json(finish.media_options(value))
        if route=='/cut':return h.send_json(finish.enqueue(value))
        if route=='/draft-source':return h.send_json(finish.draft_source(value['id']))
        if route=='/draft':return h.send_json(finish.draft(value['id'], value.get('path')))
        if route=='/return-path':
            source=Path(value['path']).expanduser().resolve(strict=True)
            if not source.is_file() or source.suffix.lower()!='.mp4':raise ValueError('请选择本机 MP4 文件路径')
            with source.open('rb') as incoming:return h.send_json(finish.import_return(value['id'],source.name,incoming,source.stat().st_size))
        if route=='/launch':return h.send_json(finish.install_open(value['id']))
        if route=='/feedback':return h.send_json(finish.feedback(value['id'],value['asset'],value['at'],value['text']))
        if route=='/reveal':return h.send_json(finish.reveal(value['id'],value['asset']))
        if route=='/deliver':return h.send_json(finish.deliver(value['id'],value['asset']))
        return h.send_error(404)
    except TaskDeleted:
        raise
    except SourceRequired as e:
        return h.send_json({'error': str(e), 'code': 'source_required'}, 409)
    except FramingRequired as e:
        return h.send_json({'error':str(e),'code':'framing_required','sources':e.sources},409)
    except (ValueError,KeyError,TypeError,FileNotFoundError) as e:
        if str(e)=='识别准备记录不存在' and h.command=='GET':
            return out(h,404,'<!doctype html><meta charset="utf-8"><p>任务已清理或不存在。</p><a href="/#list">返回任务列表</a>'.encode(),'text/html; charset=utf-8')
        return h.send_json({'error':str(e)},400)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return h.send_json({'error':'本机处理失败：'+str(e)[:240]},500)
