"""Review contracts shared by API and renderer. Originals are immutable."""
import hashlib
import json


def revision(card):
    original = {'title': card['title'], 'words': card['words']}
    return hashlib.sha256(json.dumps(original, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def validate_edit(card, payload):
    if payload.get('revision') != revision(card):
        raise ValueError('审核内容版本已变化，请刷新后重试')
    title = payload.get('title', '').strip()
    if not title or len(title) > 60:
        raise ValueError('标题需要1～60个字符')
    keep = payload.get('keep_ids')
    if not isinstance(keep, list) or not keep:
        raise ValueError('至少保留一段原话')
    lookup = {w['id']: w for w in card['words']}
    ordered = [w['id'] for w in card['words'] if w['id'] in keep]
    if len(set(keep)) != len(keep) or keep != ordered:
        raise ValueError('文案只可删除，不能增加、重复或调换原话')
    selected = [lookup[i] for i in keep]
    return {'title': title, 'words': selected, 'revision': revision(card)}


def clip_ranges(words):
    """Merge touching kept words, never bridge a deleted word's time interval."""
    ranges = []
    for word in words:
        if word['end'] <= word['start']:
            raise ValueError('词语时间范围无效')
        if (ranges and ranges[-1]['source'] == word['source']
                and word['start'] >= ranges[-1]['start']
                and word.get('ordinal') == ranges[-1]['words'][-1].get('ordinal', -2) + 1
                and word['start'] <= ranges[-1]['end'] + 0.3):
            ranges[-1]['end'] = max(ranges[-1]['end'], word['end'])
            ranges[-1]['words'].append(word)
        else:
            ranges.append({'source': word['source'], 'start': word['start'],
                           'end': word['end'], 'words': [word]})
    return ranges
