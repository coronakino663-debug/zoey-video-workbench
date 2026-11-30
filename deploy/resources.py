"""Bind resources already downloaded by this Mac's licensed Jianying account."""
from pathlib import Path
import hashlib
import json
import tempfile
from common import ROOT, DEPLOY, read_json, sha256, copy_checked, atomic_json, run


def matches(paths, expected):
    for p in paths:
        if p.is_file() and sha256(p) == expected:
            return p
    return None


def bind(root=ROOT, home=None, extra=None):
    home = Path(home or Path.home())
    spec = read_json(DEPLOY / 'resources.lock.json')
    cache = home / 'Movies/JianyingPro/User Data/Cache'
    supplied = Path(extra).expanduser().resolve() if extra else root / '.deploy/resources'
    report, fonts = [], []
    for item in spec['fonts']:
        candidates = list((cache / 'effect' / item['resourceId']).glob('**/*.ttf'))
        candidates += list(supplied.glob('**/*.ttf')) if supplied.is_dir() else []
        found = matches(candidates, item['sha256'])
        target = root / '.deploy/fonts' / (item['resourceId'] + '.ttf')
        if target.is_file() and sha256(target) == item['sha256']:
            found = target
        if found:
            copy_checked(found, target, item['sha256'])
            fonts.append(dict(item, path=str(target.resolve())))
        report.append(dict(kind='font', name=item['name'], ready=bool(found)))
    if len(fonts) == len(spec['fonts']):
        manifest = root / 'review_engine/font-provenance.json'
        wanted = {'items': fonts}
        if not manifest.exists() or read_json(manifest) != wanted:
            atomic_json(manifest, wanted)
    # A required, licensed system font cannot be replaced with an arbitrary font.
    risk = Path(spec['risk_font']['path'])
    report.append(dict(kind='font', name=spec['risk_font']['name'],
                       ready=risk.is_file() and sha256(risk) == spec['risk_font']['sha256']))
    sounds = root / 'review_engine/effect-sounds'
    raw = list((cache / 'music').glob('*.mp3'))
    raw_by_hash = {sha256(p): p for p in raw if p.stat().st_size <= 16 * 1024 * 1024}
    for item in spec['sounds']:
        target = sounds / (item['sha256'] + '.wav')
        found = target if target.is_file() and sha256(target) == item['sha256'] else None
        if not found and supplied.is_dir():
            found = matches(supplied.glob('**/*.wav'), item['sha256'])
        if found:
            copy_checked(found, target, item['sha256'])
        elif item['sourceSha256'] in raw_by_hash:
            from imageio_ffmpeg import get_ffmpeg_exe
            with tempfile.TemporaryDirectory() as td:
                normalized = Path(td) / 'sound.wav'
                run([get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error',
                     '-i', raw_by_hash[item['sourceSha256']], '-vn', '-map', '0:a:0',
                     '-t', '3', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', normalized])
                copy_checked(normalized, target, item['sha256'])
                found = target
        if found:
            sounds.mkdir(parents=True, exist_ok=True)
            pointer = sounds / (item['kind'] + '.txt')
            if not pointer.exists() or pointer.read_text().strip() != item['sha256']:
                pointer.write_text(item['sha256'])
        report.append(dict(kind='sound', name=item['name'], ready=bool(found)))
    native = root / 'review_engine/native-resources'
    for item in spec['native']:
        ready = True
        for name, expected in item['files'].items():
            target = native / item['resourceId'] / name
            if target.is_file() and sha256(target) == expected:
                continue
            candidates = []
            for category in ('artistEffect', 'effect'):
                candidates += list((cache / category / item['resourceId']).glob('**/' + name))
            if supplied.is_dir():
                candidates += list((supplied / item['resourceId']).glob('**/' + name))
            source = matches(candidates, expected)
            if source:
                copy_checked(source, target, expected)
            else:
                ready = False
        report.append(dict(kind='effect', name=item['name'], ready=ready))
    catalog = native / 'catalog.json'
    if not catalog.exists():
        atomic_json(catalog, {'items': spec['native']})
    for row in report:
        print(('OK   ' if row['ready'] else '待接入 ') + row['name'])
    atomic_json(root / '.deploy/resource-report.json', report)
    if any(not row['ready'] for row in report):
        print('缺失项：请登录目标机剪映下载同名/同编号资源，再运行 resources。资源详情见 docs/RESOURCES.md。')
    else:
        print('指定资源已全部接入；效果外观仍需剪映实机复核。')
    return report
