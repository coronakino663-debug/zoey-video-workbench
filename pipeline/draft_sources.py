"""Resolve a source for stage 04 while retaining the confirmed edit's original identity."""
import hashlib
import json
from pathlib import Path

from pipeline.workflow import fingerprint


class SourceRequired(ValueError):
    """The user needs to select the recorded source before this operation."""


def full_digest(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def plan_for_draft(row):
    plan = json.loads(row['plan'])
    binding = dict(row).get('draft_source')
    if binding:
        plan['source'] = json.loads(binding)
    return plan


def check(source):
    try:
        if fingerprint(source['path']) == source:
            return
    except (OSError, ValueError):
        pass
    raise SourceRequired(f'无法按本版记录读取原片「{source["name"]}」，请重新关联原片。')


def match(plan, path):
    if not isinstance(path, str) or not path.strip():
        raise ValueError('请选择一个原视频文件')
    try:
        candidate = fingerprint(path)
    except (ValueError, OSError) as exc:
        raise ValueError('无法读取所选视频，请重新选择原片') from exc
    original = plan['source']
    if any(candidate[k] != original[k] for k in ('size', 'edge_sha256')):
        raise ValueError('所选视频与本版原片的内容指纹不匹配，请选择同一份原片')
    if plan.get('sourceSha256') and full_digest(candidate['path']) != plan['sourceSha256']:
        raise ValueError('所选视频的完整内容与本版原片不匹配，请选择同一份原片')
    check(candidate)
    return candidate
