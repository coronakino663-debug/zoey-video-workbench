#!/usr/bin/env python3
"""Deployment CLI; application modules remain untouched."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from common import ROOT, DEPLOY, read_json, sha256, atomic_json, run


def api(port, path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f'http://127.0.0.1:{port}{path}', timeout=3) as response:
        return json.load(response)


def occupied(port):
    with socket.socket() as sock:
        return sock.connect_ex(('127.0.0.1', port)) == 0


def configuration(root=ROOT):
    config = root / 'config.local.json'
    values = read_json(config) if config.exists() else {}
    permitted = {'WORKBENCH_WHISPER_MODEL', 'WORKBENCH_ASR_PROMPT'}
    if not isinstance(values, dict) or set(values) - permitted:
        raise ValueError('config.local.json 只接受 Whisper 模型和提示词配置；不可填密钥或命令。')
    if any(not isinstance(v, str) for v in values.values()):
        raise ValueError('配置值必须是字符串')
    if values.get('WORKBENCH_WHISPER_MODEL', 'whisper-large-v3-turbo') not in ('whisper-large-v3-turbo', 'whisper-small-mlx'):
        raise ValueError('未知 Whisper 模型')
    return values


def resource_checks(root=ROOT):
    spec = read_json(DEPLOY / 'resources.lock.json')
    rows = []
    manifest = root / 'review_engine/font-provenance.json'
    fonts = {x['resourceId']: x for x in read_json(manifest).get('items', [])} if manifest.is_file() else {}
    for item in spec['fonts']:
        path = Path(fonts.get(item['resourceId'], {}).get('path', '/missing-font'))
        rows.append((item['name'], path.is_file() and sha256(path) == item['sha256'], '03 字幕/花字'))
    path = Path(spec['risk_font']['path'])
    rows.append(('Arial Unicode MS', path.is_file() and sha256(path) == spec['risk_font']['sha256'], '03 风险条'))
    for item in spec['sounds']:
        path = root / 'review_engine/effect-sounds' / (item['sha256'] + '.wav')
        pointer = path.parent / (item['kind'] + '.txt')
        ok = path.is_file() and sha256(path) == item['sha256']
        ok = ok and pointer.is_file() and pointer.read_text().strip() == item['sha256']
        rows.append((item['name'], ok, '03 配套声音'))
    for item in spec['native']:
        folder = root / 'review_engine/native-resources' / item['resourceId']
        ok = all((folder / n).is_file() and sha256(folder / n) == v for n, v in item['files'].items())
        rows.append((item['name'], ok, '03/04 指定贴纸与原生标题'))
    return rows


def doctor(deep=False, emit_json=False):
    lock = read_json(DEPLOY / 'runtime.lock.json')
    rows = []
    def add(name, ok, detail='', severity='required'):
        rows.append(dict(name=name, ok=bool(ok), detail=detail, severity=severity))
    add('平台', platform.system() == 'Darwin' and platform.machine() == 'arm64', platform.platform())
    version = platform.mac_ver()[0]
    add('macOS', bool(version) and int(version.split('.')[0]) >= 14, version or '不是 macOS')
    add('Python', platform.python_version() == lock['python'], platform.python_version())
    free = shutil.disk_usage(ROOT).free / 1024**3
    add('磁盘余量', free >= 5, f'{free:.1f} GiB；首次完整下载前建议至少 20 GiB')
    if platform.system() == 'Darwin':
        probe = subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True)
        if probe.returncode == 0 and probe.stdout.strip().isdigit():
            memory = int(probe.stdout) / 1024**3
            add('统一内存', memory >= 24, f'{memory:.0f} GiB；低于 24 GiB 需要实机验证峰值占用', 'advisory')
        else:
            add('统一内存', False, '当前执行环境不允许读取，请在系统信息中核对', 'advisory')
    missing = []
    for pin in (DEPLOY / 'app.requirements.lock').read_text().splitlines():
        name, expected = pin.split('==')
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = '缺失'
        if actual != expected:
            missing.append(f'{name}: {actual}，要求 {expected}')
    add('Python 依赖锁', not missing, '; '.join(missing) or '全部匹配')
    for name in ('ffmpeg', 'ffprobe', 'git', 'xcrun'):
        add(name, shutil.which(name) is not None, shutil.which(name) or '未找到')
    try:
        import imageio_ffmpeg
        result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-filters'],
                                capture_output=True, text=True, timeout=15)
        names = {line.split()[1] for line in result.stdout.splitlines() if len(line.split()) >= 2}
        missing_filters = {'zscale', 'tonemap', 'sidedata'} - names
        add('HDR 自动适配', result.returncode == 0 and not missing_filters,
            '锁定的渲染器支持色调映射' if not missing_filters else '渲染器缺少：' + ', '.join(sorted(missing_filters)))
    except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        add('HDR 自动适配', False, '请核对 imageio-ffmpeg 安装：' + str(exc)[:200])
    for model in lock['whisper']:
        folder = ROOT / 'models/huggingface/hub' / ('models--' + model['repo'].replace('/', '--'))
        ref = folder / 'refs/main'
        ok = ref.is_file() and ref.read_text().strip() == model['revision']
        for name, info in model['files'].items():
            p = folder / 'snapshots' / model['revision'] / name
            ok = ok and p.is_file() and p.stat().st_size == info['bytes']
            if ok and deep:
                ok = sha256(p) == info['sha256']
        add(model['repo'], ok, '固定权重版本；--deep 复核完整 SHA256')
    yunet = ROOT / 'review_engine/face_detection_yunet_2023mar.onnx'
    add('YuNet', yunet.is_file() and sha256(yunet) == lock['yunet']['sha256'], '03 位置跟踪/旁人遮挡')
    base = Path.home() / '.local/share/rea-video'
    record = base / 'installation.json'
    rea_ok = record.is_file() and read_json(record).get('commit') == lock['rea_video']['commit']
    rea_ok = rea_ok and (base / 'venv/bin/rea-video').is_file()
    skill = Path.home() / '.codex/skills/rea-video/SKILL.md'
    rea_ok = rea_ok and skill.is_file()
    if rea_ok:
        rea_ok = sha256(skill) == sha256(base / 'source/skills/rea-video/SKILL.md')
    add('Rea-Video + skill', rea_ok, lock['rea_video']['commit'])
    if rea_ok:
        probe = subprocess.run([str(base / 'venv/bin/python'), '-B', '-c',
            'import importlib.metadata as m,json;print(json.dumps({d.metadata["Name"].lower().replace("_","-"):d.version for d in m.distributions()}))'],
            capture_output=True, text=True)
        actual = json.loads(probe.stdout) if probe.returncode == 0 else {}
        wanted = dict(line.split('==') for line in (DEPLOY / 'rea.requirements.lock').read_text().splitlines())
        absent = [name for name, v in wanted.items() if actual.get(name.lower().replace('_', '-')) != v]
        add('Rea 独立依赖锁', not absent, ', '.join(absent) or '全部匹配')
        ocr_root = base / 'venv/lib/python3.12/site-packages/rapidocr/models'
        ocr_ok = all((ocr_root / name).is_file() and sha256(ocr_root / name) == value
                     for name, value in lock['ocr_files'].items())
        add('OCR 包内模型', ocr_ok, '三个固定 OCR 模型，无需导入实拍后才下载')
    binary = ROOT / 'review_engine/landmarks'
    add('原生画面定位工具', binary.is_file() and os.access(binary, os.X_OK), '由 landmarks.swift 编译')
    spec = lock['ollama']
    models = ROOT / 'models/ollama-models'
    manifest = models / 'manifests/registry.ollama.ai/library/qwen3.5/9b'
    local_ok = manifest.is_file() and sha256(manifest) == spec['manifest_sha256']
    for blob in [spec['manifest']['config'], *spec['manifest']['layers']]:
        p = models / 'blobs' / blob['digest'].replace(':', '-')
        local_ok = local_ok and p.is_file() and p.stat().st_size == blob['size']
        if local_ok and deep:
            local_ok = sha256(p) == blob['digest'].split(':')[1]
    add('qwen3.5:9b 本地权重', local_ok, '固定模型清单与各层大小')
    app = ROOT / 'models/ollama-runtime/Ollama.app'
    info = app / 'Contents/Info.plist'
    actual_version = ''
    if info.is_file():
        with info.open('rb') as f:
            actual_version = plistlib.load(f).get('CFBundleShortVersionString', '')
    add('Ollama 运行时', actual_version == spec['version'], actual_version or '未安装')
    if occupied(11434):
        try:
            tags = api(11434, '/api/tags').get('models', [])
            ready = any(x.get('name') == spec['model'] and x.get('digest') == spec['manifest_sha256'] for x in tags)
            add('已有 Ollama 服务', ready, '不修改已有服务；模型摘要必须与本项目一致')
        except Exception:
            add('已有 Ollama 服务', False, '11434 被占用且不是可识别的 Ollama')
    for name, ok, purpose in resource_checks():
        add(name, ok, purpose + '；见 docs/RESOURCES.md')
    jianying = Path('/Applications/VideoFusion-macOS.app/Contents/Info.plist')
    jy_version = ''
    if jianying.is_file():
        with jianying.open('rb') as f:
            info = plistlib.load(f)
        if info.get('CFBundleIdentifier') == 'com.lemon.lvpro':
            jy_version = info.get('CFBundleShortVersionString', '')
    add('剪映专业版', bool(jy_version), jy_version or '04 需要 /Applications/VideoFusion-macOS.app')
    add('剪映实机版本', jy_version == '11.8.0', '本机参考 11.8.0；其他版本须实际导出验证', 'advisory')
    fallback = ROOT / 'review_engine/zoey-preferences.md'
    desktop = Path.home() / 'Desktop/用户剪辑偏好与AI执行手册_2026-11-24.md'
    add('Zoey 规则', fallback.is_file(), '仓库附带完整规则')
    if desktop.is_file() and fallback.is_file():
        add('桌面规则优先级', sha256(desktop) == sha256(fallback), '业务代码优先读取桌面同名文件，请核对差异', 'advisory')
    add('参考片/人物照片', False, '公开仓库不含私人参考视频、截图和人物照片；不影响已提炼规则', 'advisory')
    configuration()
    failed = [x for x in rows if not x['ok'] and x['severity'] == 'required']
    result = {'ready': not failed, 'checks': rows, 'validation': 'environment_only_not_human_video_approval'}
    if emit_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            mark = 'OK' if row['ok'] else '待核对' if row['severity'] == 'advisory' else '缺失'
            print(f"[{mark}] {row['name']}：{row['detail']}")
        print('环境检查通过；仍须实拍与剪映导出验收。' if not failed else f'尚有 {len(failed)} 个部署阻塞；不标记完整部署成功。')
    return 0 if not failed else 2


def process_matches(record, expected):
    if not record.is_file():
        return False
    value = read_json(record)
    if value.get('root') != str(ROOT) or type(value.get('pid')) is not int:
        return False
    process = subprocess.run(['ps', '-p', str(value['pid']), '-o', 'command='], capture_output=True, text=True)
    return process.returncode == 0 and expected in process.stdout


def start(no_open=False):
    lock = read_json(DEPLOY / 'runtime.lock.json')
    marker = ROOT / '.deploy/workbench.pid.json'
    running = occupied(8765)
    if running and not process_matches(marker, str(ROOT / 'server/app.py')):
        raise ValueError('8765 已被其他实例占用；不停止、不接管它。请先关闭对应实例。')
    logs = ROOT / '.deploy/logs'
    logs.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(configuration())
    env['PATH'] = '/opt/homebrew/bin:/usr/local/bin:' + env.get('PATH', '')
    if not occupied(11434):
        exe = ROOT / 'models/ollama-runtime/Ollama.app/Contents/Resources/ollama'
        if not exe.is_file():
            raise ValueError('Ollama 未安装，请先运行 setup.command')
        model_env = dict(env, OLLAMA_HOST='127.0.0.1:11434', OLLAMA_MODELS=str(ROOT / 'models/ollama-models'))
        with (logs / 'ollama.log').open('ab') as out:
            proc = subprocess.Popen([str(exe), 'serve'], env=model_env, stdout=out,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        atomic_json(ROOT / '.deploy/ollama.pid.json', {'pid': proc.pid, 'root': str(ROOT)})
        for _ in range(100):
            if proc.poll() is not None:
                raise ValueError('Ollama 启动失败，查看 .deploy/logs/ollama.log')
            if occupied(11434):
                break
            time.sleep(.2)
    tags = api(11434, '/api/tags').get('models', [])
    spec = lock['ollama']
    if not any(x.get('name') == spec['model'] and x.get('digest') == spec['manifest_sha256'] for x in tags):
        raise ValueError('11434 当前服务没有指定摘要的 qwen3.5:9b；保留现有服务，请核对模型。')
    if running:
        print('此工作台和指定模型已运行：http://127.0.0.1:8765')
        if not no_open:
            run(['open', 'http://127.0.0.1:8765'])
        return
    with (logs / 'workbench.log').open('ab') as out:
        proc = subprocess.Popen([str(ROOT / '.venv-asr/bin/python'), '-B', str(ROOT / 'server/app.py')],
            cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(100):
        if proc.poll() is not None:
            raise ValueError('网页启动失败，查看 .deploy/logs/workbench.log')
        try:
            api(8765, '/api/task-list')
            atomic_json(marker, {'pid': proc.pid, 'root': str(ROOT)})
            print('工作台已启动：http://127.0.0.1:8765；这不代表成片人工审核通过。')
            if not no_open:
                run(['open', 'http://127.0.0.1:8765'])
            return
        except OSError:
            time.sleep(.2)
    raise ValueError('网页未在预期时间响应，请检查本地日志')


def main():
    parser = argparse.ArgumentParser(description='Zoey 工作台部署工具')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('install')
    resource = sub.add_parser('resources')
    resource.add_argument('--from-dir', help='仅扫描明确指定的已授权本地资源目录，不上传')
    check = sub.add_parser('doctor')
    check.add_argument('--deep', action='store_true')
    check.add_argument('--json', action='store_true')
    launch = sub.add_parser('start')
    launch.add_argument('--no-open', action='store_true')
    args = parser.parse_args()
    try:
        if args.command == 'doctor':
            return doctor(args.deep, args.json)
        if args.command == 'start':
            start(args.no_open)
        else:
            from install import install, require_managed
            require_managed()
            if args.command == 'install':
                install()
            else:
                from resources import bind
                bind(extra=args.from_dir)
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print('部署未完成：' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
