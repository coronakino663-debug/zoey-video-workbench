"""Freeze locally downloaded fonts per version; never silently substitute them."""
import hashlib
import json
import shutil
from pathlib import Path

MANIFEST = Path(__file__).with_name('font-provenance.json')
REVISION = 'zoey-fonts-20261125-v3'
NATIVE_BINDING_REVISION = 'zoey-native-font-roles-20261126-v1'
ROLES = {
    'caption': ('7410300778990015027', 'SJbangkaijianti'),
    'accent': ('7068531367386026526', 'MaoKenWangYanBoSong-B'),
}


def checked(path, item):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"指定字体缺失：{item['name']}，请在剪映重新下载")
    if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
        raise ValueError(f"指定字体文件已变化：{item['name']}，请重新核对资源")
    return path


def snapshot():
    items = {x['resourceId']: x for x in json.loads(MANIFEST.read_text())['items']}
    result = {'revision': REVISION, 'roles': {}}
    for role, (resource, family) in ROLES.items():
        item = items[resource]
        checked(item['path'], item)
        result['roles'][role] = {k: item[k] for k in ('name', 'path', 'resourceId', 'sha256')}
        result['roles'][role].update(family=family, file=resource+'.ttf')
    risk = Path('/Library/Fonts/Arial Unicode.ttf')
    if not risk.is_file():
        raise ValueError('风险提示字体 Arial Unicode MS 缺失，请安装后重试')
    result['roles']['risk'] = dict(name='Arial Unicode MS', family='Arial Unicode MS',
        path=str(risk), resourceId='local-arial-unicode', file='Arial-Unicode.ttf',
        sha256=hashlib.sha256(risk.read_bytes()).hexdigest())
    return result


def prepare(folder, plan):
    roles = plan.get('fonts', {}).get('roles', {})
    if not roles:
        return None  # Old versions retain their original rendering.
    root = Path(folder)/'fonts'
    root.mkdir(exist_ok=True)
    for item in roles.values():
        target = root/item['file']
        if not target.exists():
            shutil.copyfile(checked(item['path'], item), target)
        checked(target, item)
    return root


def bind_native(document, folder, plan, material_roles=None):
    """Replace the library's placeholder D: with the immutable local font file."""
    roles = plan.get('fonts', {}).get('roles', {})
    if not roles:
        return document
    root = prepare(folder, plan)
    by_id = {x['resourceId']: x for x in roles.values()}
    explicit = (material_roles or {}) if plan.get('nativeFontBindings') == NATIVE_BINDING_REVISION else {}
    for material in document.get('materials', {}).get('texts', []):
        content = json.loads(material['content'])
        if roles.get('risk') and (explicit.get(material.get('id')) == 'risk' or content.get('text') in plan.get('risk', [])):
            item = roles['risk']
            path = str((root/item['file']).resolve())
            for style in content.get('styles', []):
                style['font'] = dict(id='', path=path)
            material.update(font_path=path, font_resource_id='', font_name=item['name'],
                            font_source_platform=0, font_size=content['styles'][0]['size'])
        for style in content.get('styles', []):
            font = style.get('font', {})
            if font.get('id') in by_id:
                item = by_id[font['id']]
                font['path'] = str((root/item['file']).resolve())
                material.update(font_path=font['path'], font_resource_id=font['id'],
                                font_name=item['name'], font_size=style.get('size',10),
                                font_source_platform=1)
        material['content'] = json.dumps(content, ensure_ascii=False)
    return document


def relocate_resources(node, replacements):
    """Text materials contain nested JSON strings as well as ordinary paths."""
    if isinstance(node, dict):
        result = {k: relocate_resources(v, replacements) for k, v in node.items()}
        if isinstance(node.get('content'), str) and node['content'].lstrip().startswith('{'):
            try:
                result['content'] = json.dumps(relocate_resources(json.loads(node['content']), replacements), ensure_ascii=False)
            except (ValueError, TypeError):
                pass
        return result
    if isinstance(node, list):
        return [relocate_resources(v, replacements) for v in node]
    return replacements.get(node, node) if isinstance(node, str) else node
