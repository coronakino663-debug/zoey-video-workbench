"""Human-facing draft names; internal paths and editable timelines stay stable."""
import json
import os
import re
import tempfile
from pathlib import Path


def video_title(plan):
    value=plan.get('title') or plan.get('projectName') or '未命名视频'
    return re.sub(r'[\x00-\x1f\x7f]+',' ',str(value)).strip() or '未命名视频'


def read_json(path):
    try:
        value=json.loads(path.read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def installed_target(root,key,legacy_name):
    target=root/legacy_name
    if target.exists():return target
    matches=[folder for folder in root.iterdir() if folder.is_dir() and not folder.name.startswith('.')
             and (folder/'.workbench-version').is_file() and (folder/'.workbench-version').read_text()==key]
    if len(matches)>1:raise ValueError('找到多个相同剪辑的剪映草稿，请先在剪映确认需要继续的工程')
    return matches[0] if matches else target


def display_name(root,target,plan):
    base=video_title(plan);used=set()
    for folder in root.iterdir():
        if not folder.is_dir() or folder==target or folder.name.startswith('.'):continue
        name=read_json(folder/'draft_meta_info.json').get('draft_name')
        if isinstance(name,str):used.add(name)
    for row in read_json(root/'root_meta_info.json').get('all_draft_store',[]):
        if isinstance(row,dict) and row.get('draft_fold_path')!=str(target):
            name=row.get('draft_name')
            if isinstance(name,str):used.add(name)
    # Keep a previously assigned numeric suffix stable on later opens.
    current=read_json(target/'draft_meta_info.json').get('draft_name','')
    if current not in used and (current==base or re.fullmatch(re.escape(base)+r'（(?:[2-9]|[1-9][0-9]+)）',current)):
        return current
    candidate=base;n=2
    while candidate in used:
        candidate=f'{base}（{n}）';n+=1
    return candidate


def update_json(path,change):
    # Re-read if the native app saved its index while we prepared a name update.
    for _ in range(3):
        previous=path.read_bytes();value=json.loads(previous)
        if not change(value):return
        with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix='.draft-name-',delete=False) as f:
            json.dump(value,f,ensure_ascii=False);temporary=Path(f.name)
        try:
            if path.read_bytes()!=previous:continue
            os.replace(temporary,path);return
        finally:temporary.unlink(missing_ok=True)
    raise ValueError('剪映正在更新草稿列表，请稍后重试打开')


def sync_name(root,target,key,name):
    marker=target/'.workbench-version'
    if not marker.is_file() or marker.read_text()!=key:
        raise ValueError('剪映中已有同名工程，请保留原工程并检查草稿库')
    def metadata(value):
        if value.get('draft_name')==name:return False
        value['draft_name']=name;return True
    update_json(target/'draft_meta_info.json',metadata)
    index=root/'root_meta_info.json'
    if index.is_file():
        def rename_entry(value):
            changed=False
            for row in value.get('all_draft_store',[]):
                if row.get('draft_fold_path')==str(target) and row.get('draft_name')!=name:
                    row['draft_name']=name;changed=True
            return changed
        update_json(index,rename_entry)
