"""Install pinned tools/models around the existing application, without patching it."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
from common import ROOT, DEPLOY, read_json, sha256, fetch, extract_zip, copy_checked, atomic_json, run


def require_managed(root=ROOT):
    marker = root / '.deploy/managed.json'
    if not marker.is_file() or read_json(marker).get('installer') != 'zoey-video-workbench':
        raise ValueError('安装/接入资源仅允许安装器管理的新克隆目录；原工作台请使用只读 doctor。')


def safe_link(source, target):
    source, target = Path(source).resolve(), Path(target)
    if target.is_symlink() and target.resolve() == source:
        return
    if target.exists() or target.is_symlink():
        raise ValueError('保留已有文件或链接，不覆盖：' + str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(source)


def install_rea(lock):
    base = Path.home() / '.local/share/rea-video'
    source, env = base / 'source', base / 'venv'
    expected = lock['rea_video']['commit']
    if source.exists():
        head = run(['git', '-C', source, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        dirty = run(['git', '-C', source, 'status', '--porcelain'], capture_output=True, text=True).stdout
        if head != expected or dirty:
            raise ValueError('已有 Rea-Video 版本不同或有修改，保留原安装；请按部署文档处理。')
    else:
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as td:
            checkout = Path(td) / 'source'
            run(['git', 'clone', '--filter=blob:none', '--no-checkout', lock['rea_video']['repository'], checkout])
            run(['git', '-C', checkout, 'checkout', '--detach', expected])
            checkout.rename(source)
    marker = base / 'installation.json'
    if env.exists() and marker.exists() and read_json(marker).get('commit') != expected:
        raise ValueError('已有 Rea 环境版本不匹配，安装器不会替换。')
    if env.exists() and not marker.exists() and not (base / '.workbench-installing').exists():
        raise ValueError('已有未标记 Rea 环境，安装器不会修改。')
    # A same-commit pre-existing installation is reused, never pip-synced in place.
    reuse = env.exists() and marker.exists()
    if not reuse:
        (base / '.workbench-installing').touch()
        if not (env / 'bin/python').exists():
            run(['uv', 'venv', '--python', lock['python'], env])
        run(['uv', 'pip', 'sync', '--python', env / 'bin/python', DEPLOY / 'rea.requirements.lock'])
        run(['uv', 'pip', 'install', '--python', env / 'bin/python', '--no-deps', '--no-build-isolation', source])
        for name in ('ffmpeg', 'ffprobe'):
            binary = shutil.which(name)
            if not binary:
                raise ValueError(name + ' 缺失，请安装 FFmpeg')
            safe_link(binary, env / 'bin' / name)
    skill_source = source / 'skills/rea-video'
    skill_target = Path.home() / '.codex/skills/rea-video'
    if skill_target.exists():
        for file in skill_source.rglob('*'):
            if file.is_file():
                target = skill_target / file.relative_to(skill_source)
                if not target.is_file() or sha256(target) != sha256(file):
                    raise ValueError('已有 Rea skill 不同，保留原内容，请核对后选择安装位置。')
    else:
        skill_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(skill_source, skill_target)
    if not reuse:
        atomic_json(marker, dict(repository=lock['rea_video']['repository'], commit=expected,
                    runtime=str(env), skill=str(skill_target), installed_by='zoey-video-workbench'))
        (base / '.workbench-installing').unlink(missing_ok=True)
    run([env / 'bin/rea-video', '--help'], stdout=subprocess.DEVNULL)
    ocr_root = env / 'lib/python3.12/site-packages/rapidocr/models'
    for name, expected_hash in lock['ocr_files'].items():
        path = ocr_root / name
        if not path.is_file() or sha256(path) != expected_hash:
            raise ValueError('OCR 包内模型缺失或不同：' + name)


def install_models(lock):
    from huggingface_hub import hf_hub_download
    cache = ROOT / 'models/huggingface/hub'
    for model in lock['whisper']:
        folder = cache / ('models--' + model['repo'].replace('/', '--'))
        for name, spec in model['files'].items():
            path = Path(hf_hub_download(repo_id=model['repo'], filename=name,
                revision=model['revision'], cache_dir=str(cache)))
            if path.stat().st_size != spec['bytes'] or sha256(path) != spec['sha256']:
                raise ValueError('Whisper 权重校验失败：' + name)
        ref = folder / 'refs/main'
        if ref.exists() and ref.read_text().strip() != model['revision']:
            raise ValueError('已有 Whisper main 指向不同权重，保留原设置')
        ref.parent.mkdir(parents=True, exist_ok=True)
        ref.write_text(model['revision'])
    yunet = lock['yunet']
    fetch(yunet['url'], ROOT / 'review_engine/face_detection_yunet_2023mar.onnx', yunet['sha256'])
    spec = lock['ollama']
    runtime = ROOT / 'models/ollama-runtime'
    archive = fetch(spec['archive_url'], runtime / 'Ollama-darwin.zip', spec['sha256'])
    app = runtime / 'Ollama.app'
    if not app.exists():
        with tempfile.TemporaryDirectory(dir=runtime) as td:
            extract_zip(archive, Path(td))
            (Path(td) / 'Ollama.app').rename(app)
    model_root = ROOT / 'models/ollama-models'
    for blob in [spec['manifest']['config'], *spec['manifest']['layers']]:
        digest = blob['digest']
        fetch('https://registry.ollama.ai/v2/library/qwen3.5/blobs/' + digest,
              model_root / 'blobs' / digest.replace(':', '-'), digest.split(':')[1], blob['size'])
    target = model_root / 'manifests/registry.ollama.ai/library/qwen3.5/9b'
    # Canonical manifest bytes are kept separately to preserve the registry digest.
    original = (DEPLOY / 'qwen3.5-9b.manifest.json').read_bytes()
    if __import__('hashlib').sha256(original).hexdigest() != spec['manifest_sha256']:
        raise ValueError('仓库模型清单校验失败')
    if target.exists() and sha256(target) != spec['manifest_sha256']:
        raise ValueError('已有 qwen3.5:9b 不同，不覆盖')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(original)


def install():
    require_managed()
    lock = read_json(DEPLOY / 'runtime.lock.json')
    if shutil.disk_usage(ROOT).free < 5 * 1024**3:
        raise ValueError('剩余磁盘不足 5 GiB，请先释放空间；不清理用户文件。')
    print('安装固定版 Rea-Video', flush=True)
    install_rea(lock)
    print('安装并校验模型（首次需下载数 GB）', flush=True)
    install_models(lock)
    binary = ROOT / 'review_engine/landmarks'
    if not binary.exists():
        run(['xcrun', 'swiftc', '-O', ROOT / 'review_engine/landmarks.swift', '-o', binary])
    config = ROOT / 'config.local.json'
    if not config.exists():
        atomic_json(config, {'WORKBENCH_WHISPER_MODEL': 'whisper-large-v3-turbo'})
    atomic_json(ROOT / '.deploy/installed.json', {'schema': 1,
        'runtime_lock': sha256(DEPLOY / 'runtime.lock.json'),
        'app_lock': sha256(DEPLOY / 'app.requirements.lock'),
        'rea_lock': sha256(DEPLOY / 'rea.requirements.lock')})
