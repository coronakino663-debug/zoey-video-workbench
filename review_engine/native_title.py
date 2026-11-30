"""Opt-in, frozen official Jianying title resource; preview is an approximation."""
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).with_name('native-resources')
RESOURCE = '7160595759375666446'


def checked(root, files):
    for name, digest in files.items():
        path = root / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('原生金色花字资源缺失或变化，请重新核对素材')


def snapshot():
    item = next(x for x in json.loads((ROOT/'catalog.json').read_text())['items'] if x['resourceId'] == RESOURCE)
    checked(ROOT/RESOURCE, item['files'])
    return dict(resourceId=RESOURCE, name=item['name'], files=item['files'],
                referenceMatch='剪映库候选；未确认与参考片同款', preview='approximation')


def prepare(folder, plan):
    item = plan.get('nativeTitle') if plan.get('showTitle') else None
    if not item:
        return None
    if item.get('resourceId') != RESOURCE:
        raise ValueError('未知原生标题资源')
    target = Path(folder)/'native-title'/RESOURCE
    if not target.exists():
        checked(ROOT/RESOURCE, item['files'])
        target.parent.mkdir(exist_ok=True)
        shutil.copytree(ROOT/RESOURCE, target)
    checked(target, item['files'])
    return target


def bind(document, folder, plan):
    target = prepare(folder, plan)
    if target is None:
        return document
    for material in document.get('materials', {}).get('texts', []):
        body = json.loads(material['content'])
        for style in body.get('styles', []):
            effect = style.get('effectStyle', {})
            if effect.get('id') == RESOURCE:
                effect['path'] = str(target.resolve())
        material['content'] = json.dumps(body, ensure_ascii=False)
    for items in document.get('materials', {}).values():
        for material in items:
            if material.get('type') == 'text_effect' and material.get('effect_id') == RESOURCE:
                material['path'] = str(target.resolve())
    return document
