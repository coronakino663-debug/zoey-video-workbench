"""Shared deployment utilities. No application imports or database writes."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / 'deploy'


def read_json(path):
    return json.loads(Path(path).read_text())


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
        temp = Path(f.name)
    os.chmod(temp, 0o600)
    temp.replace(path)


def run(args, **kwargs):
    # No shell=True; paths containing spaces/Chinese are normal.
    return subprocess.run([str(x) for x in args], check=True, **kwargs)


def fetch(url, target, expected, expected_bytes=None):
    target = Path(target)
    if target.is_file() and sha256(target) == expected:
        return target
    if target.exists():
        raise ValueError(f'文件已存在但校验不匹配，不覆盖：{target}')
    if not url.startswith('https://'):
        raise ValueError('下载地址必须使用 HTTPS')
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + '.partial')
    print('下载并校验：' + target.name, flush=True)
    try:
        with urllib.request.urlopen(url, timeout=90) as response, partial.open('wb') as out:
            shutil.copyfileobj(response, out, 1024 * 1024)
        if expected_bytes is not None and partial.stat().st_size != expected_bytes:
            raise ValueError('下载长度不匹配：' + target.name)
        if sha256(partial) != expected:
            raise ValueError('下载校验失败：' + target.name)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def extract_zip(archive, folder):
    """Reject zip traversal before extraction; preserve executable permission bits."""
    folder = Path(folder).resolve()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            target = (folder / item.filename).resolve()
            if not target.is_relative_to(folder):
                raise ValueError('压缩包包含越界路径')
            mode = item.external_attr >> 16
            if mode & 0o170000 == 0o120000:
                # The official app has framework symlinks. Validate each target.
                link = z.read(item).decode()
                resolved = (target.parent / link).resolve()
                if not resolved.is_relative_to(folder):
                    raise ValueError('压缩包包含越界链接')
        for item in z.infolist():
            target = folder / item.filename
            mode = item.external_attr >> 16
            target.parent.mkdir(parents=True, exist_ok=True)
            if mode & 0o170000 == 0o120000:
                target.symlink_to(z.read(item).decode())
            else:
                z.extract(item, folder)
                if not item.is_dir() and mode & 0o111:
                    target.chmod(0o755)


def copy_checked(source, target, expected):
    source, target = Path(source), Path(target)
    if sha256(source) != expected:
        raise ValueError('资源校验不匹配：' + str(source))
    if target.exists():
        if sha256(target) != expected:
            raise ValueError('已有资源不同，保留原文件：' + str(target))
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        shutil.copyfile(source, temp)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
