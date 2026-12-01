"""Human-facing draft names; internal paths and editable timelines stay stable."""
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path


def video_title(plan):
    value=plan.get('title') or plan.get('projectName') or '未命名视频'
    return re.sub(r'[\x00-\x1f\x7f]+',' ',str(value)).strip() or '未命名视频'


def read_json(path):
    try:
        value=json.loads(path.read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def file_stem(title):
    # Reserve room for a duplicate suffix, segment number and container extension on APFS.
    value = title.translate(str.maketrans({'/': '／', chr(92): '＼', ':': '：'})).strip(' .')
    return value.encode('utf-8')[:190].decode('utf-8', errors='ignore').rstrip(' .') or '未命名视频'


def folded(value):
    return unicodedata.normalize('NFC', value).casefold()


def library_index(root):
    rows = read_json(root/'root_meta_info.json').get('all_draft_store', [])
    if not isinstance(rows, list):
        return {}
    return {row['draft_fold_path']: row['draft_name'] for row in rows
            if isinstance(row, dict) and isinstance(row.get('draft_fold_path'), str)
            and isinstance(row.get('draft_name'), str) and row['draft_name']}


def library_markers(root):
    markers = {}
    if root.is_dir():
        for marker in root.glob('*/.workbench-version'):
            if marker.parent.name.startswith('.'):
                continue
            try:
                markers.setdefault(marker.read_text(), []).append(marker.parent)
            except (ValueError, OSError):
                continue
    return markers


def installed_target(root,key,legacy_name,markers=None):
    markers = library_markers(root) if markers is None else markers
    matches = markers.get(key, [])
    if len(matches)>1:raise ValueError('找到多个相同剪辑的剪映草稿，请先在剪映确认需要继续的工程')
    return matches[0] if matches else root/legacy_name


def native_name(target, index):
    name = index.get(str(target)) or read_json(target/'draft_meta_info.json').get('draft_name')
    return name if isinstance(name, str) and name else target.name


def display_name(root,target,plan):
    base = file_stem(video_title(plan))
    used = set()
    index = library_index(root)
    for folder in root.iterdir():
        if folder==target or folder.name.startswith('.'):continue
        used.add(folded(folder.name))
        if folder.is_dir():
            used.add(folded(native_name(folder, index)))
    used.update(folded(name) for path, name in index.items() if path!=str(target))
    current=native_name(target, index) if target.is_dir() else ''
    if folded(current) not in used and (current==base or re.fullmatch(re.escape(base)+r'（(?:[2-9]|[1-9][0-9]+)）',current)):
        return current
    candidate=base;n=2
    while folded(candidate) in used:
        candidate=f'{base}（{n}）';n+=1
    return candidate


def main_media(document):
    ids = dict.fromkeys(segment['material_id'] for track in document['tracks']
                        if track.get('name') == '实拍画面' and track.get('type') == 'video'
                        for segment in track['segments'])
    materials = {item['id']: item for item in document['materials']['videos']}
    main = {}
    for ident in ids:
        material = materials[ident]
        main.setdefault(Path(material['path']).resolve(), []).append(material)
    return main


def installed_filenames(target, generated):
    """Show files that still exist in this installation, also after a native folder rename."""
    manifest = read_json(target/'.workbench-media.json').get('main')
    if isinstance(manifest, list):
        names = [name for name in manifest if isinstance(name, str) and Path(name).name == name]
    else:
        names = []
        # Older imports had no manifest. Native editors may encrypt the timeline;
        # the original generated track still identifies the filenames copied at install.
        for directory in (target, generated):
            try:
                names = [path.name for path in main_media(read_json(directory/'draft_info.json'))]
            except (KeyError, TypeError, ValueError, OSError):
                continue
            if names:
                break
    return [name for name in dict.fromkeys(names) if (target/'assets'/name).is_file()]


def label_main_media(document, name, inputs=()):
    """Label only the video materials used on the generated main picture track."""
    main = main_media(document)
    if not main:
        raise ValueError('草稿缺少实拍画面轨道，请重新生成草稿')
    used = {folded(path.name) for path in inputs if path.resolve() not in main}
    result = {}
    for number, (path, items) in enumerate(main.items(), 1):
        stem = name + (f' · 片段 {number:02d}' if len(main)>1 else '')
        filename = stem + path.suffix
        suffix = 2
        while folded(filename) in used:
            filename = f'{stem}（{suffix}）{path.suffix}'
            suffix += 1
        used.add(folded(filename))
        result[path] = filename
        for material in items:
            material['material_name'] = filename
    return result


def update_json(path,change):
    # Re-read if the native app saved its index while we prepared a name update.
    for _ in range(3):
        try:
            previous = path.read_bytes()
            value = json.loads(previous)
        except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
            return False
        if not isinstance(value, dict):
            return False
        if not change(value):return True
        with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix='.draft-name-',delete=False) as f:
            json.dump(value,f,ensure_ascii=False);temporary=Path(f.name)
        try:
            if path.read_bytes()!=previous:continue
            os.replace(temporary,path);return True
        finally:temporary.unlink(missing_ok=True)
    raise ValueError('剪映正在更新草稿列表，请稍后重试打开')


def sync_name(root,target,key,name):
    marker=target/'.workbench-version'
    if not marker.is_file() or marker.read_text()!=key:
        raise ValueError('剪映中已有同名工程，请保留原工程并检查草稿库')
    installed_target(root, key, target.name)  # Reject duplicate version markers before changing native files.
    def metadata(value):
        if value.get('draft_name')==name:return False
        value['draft_name']=name;return True
    if not update_json(target/'draft_meta_info.json',metadata):
        return  # Native metadata and its index entry must stay together.
    index=root/'root_meta_info.json'
    if index.is_file():
        def rename_entry(value):
            changed=False
            for row in value.get('all_draft_store',[]):
                if row.get('draft_fold_path')==str(target) and row.get('draft_name')!=name:
                    row['draft_name']=name;changed=True
            return changed
        update_json(index,rename_entry)
