"""Create a clean release tree without importing the private project's Git history."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
from common import ROOT
from check_public import check


def export(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if destination.exists():
        raise ValueError('输出目录必须不存在，防止覆盖已有项目')
    if destination.is_relative_to(source):
        raise ValueError('公开副本必须位于原项目目录之外')
    paths = set()
    for pattern in ('pipeline/*.py', 'review_engine/*.py', 'server/*.py', 'scripts/*.py',
                    'web/*.html', 'web/*.js', 'web/*.css', 'web/editor/*.html',
                    'web/editor/*.js', 'web/editor/*.css', 'tests/*.py', 'tests/*.js',
                    'deploy/**/*.py', 'deploy/**/*.md', 'deploy/**/*.html',
                    'deploy/*.sh', 'deploy/*.txt', 'deploy/*.json', 'deploy/*.env',
                    'deploy/*.lock', 'docs/*.md', 'docs/brand/workbench-overview.svg',
                    '.github/workflows/*.yml'):
        paths.update(p for p in source.glob(pattern) if p.is_file())
    for name in ('setup.command', 'start.command', 'doctor.command', 'requirements-media.txt',
                 'requirements-test-lock.txt', 'review_engine/zoey-preferences.md',
                 'review_engine/reference-profiles.json', 'review_engine/reference-events.json',
                 'review_engine/landmarks.swift', 'deploy/public/LICENSE', 'deploy/public/.gitignore'):
        paths.add(source / name)
    destination.mkdir(parents=True)
    manifest = []
    for path in sorted(paths):
        if path.is_symlink():
            raise ValueError('不公开通过链接引用的文件：' + str(path.relative_to(source)))
        rel = path.relative_to(source)
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        if str(rel) == 'review_engine/reference_styles.py':
            text = target.read_text()
            # Only this deployment path is allowed to differ from the private application.
            text, n = re.subn(r"^REF_ROOT = Path.home\(\)/.*$", "REF_ROOT = ROOT.parent/'data/reference-videos'", text, flags=re.M)
            if n == 0 and "REF_ROOT = ROOT.parent/'data/reference-videos'" not in text:
                raise ValueError('参考素材路径结构已变化，请人工检查公开导出')
            target.write_text(text)
        manifest.append({'path': str(rel), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    for name in ('README.md', 'AGENTS.md', 'LICENSE', '.gitignore'):
        shutil.copy2(source / 'deploy/public' / name, destination / name)
    shutil.copy2(source / 'deploy/public/frame-report.html', destination / 'review_engine/frame-report.html')
    for name in ('setup.command', 'start.command', 'doctor.command', 'deploy/setup.sh'):
        (destination / name).chmod(0o755)
    problems = check(destination)
    if problems:
        raise ValueError('发布副本检查失败：\n' + '\n'.join(problems))
    return {'files': len(list(destination.rglob('*'))), 'source_files': manifest,
            'allowed_application_change': 'reference_styles.py REF_ROOT only',
            'private_history_included': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='导出公开源码，不上传')
    parser.add_argument('destination', type=Path)
    parser.add_argument('--source', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(export(args.source, args.destination), ensure_ascii=False, indent=2))
