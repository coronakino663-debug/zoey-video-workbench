"""Observed phase progress, persisted by workers. Percent is NOT elapsed time.

Weights describe workflow stages, not a promise about remaining wall time.
ETA uses completed batches or comparable completed runs; never invented ticks.
"""
import copy
import math
import statistics
import time

PHASES = {
    'analysis': {'validate': (0, 3), 'audio': (3, 7), 'transcribe': (7, 60),
                 'screen': (60, 98), 'finalize': (98, 99)},
    'render': {'prepare': (0, 4), 'semantics': (4, 25), 'contrast': (25, 35),
               'evidence': (35, 45), 'design': (45, 65), 'repair': (65, 70),
               'faces': (70, 80), 'render': (80, 96), 'audit': (96, 99)},
}


def phase_for(kind, label):
    if kind == 'analysis':
        if '高光' in label or '初筛' in label: return 'screen'
        if '分段' in label: return 'screen'
        if '转写' in label or '识别' in label: return 'transcribe'
        if '音频' in label: return 'audio'
        return 'validate'
    for text, phase in [('修正', 'repair'), ('节奏', 'design'), ('反差', 'contrast'),
                        ('实拍画面', 'evidence'), ('成片', 'audit'), ('渲染', 'render'),
                        ('人脸', 'faces'), ('主讲', 'render')]:
        if text in label: return phase
    return 'prepare' if '准备确认' in label else 'semantics'


def advance(previous, kind, label, *, phase=None, completed=None, total=None,
            waiting=False, at=None, workload=None, profile=None, cached=False):
    at = time.time() if at is None else at
    p = copy.deepcopy(previous) if previous else dict(kind=kind, started=at, phase_started=at,
                                                      percent=0, wait_seconds=0)
    if p.get('waiting'):
        p['wait_seconds'] += max(0, at-p['updated'])
        p['phase_started'] += max(0, at-p['updated'])
    phase = (phase or p.get('phase')) if waiting else (phase or phase_for(kind, label))
    phase = phase or next(iter(PHASES[kind]))
    if phase != p.get('phase'):
        p.update(phase_started=at, completed=0, total=0)
    p.update(phase=phase, label=label, updated=at, waiting=waiting, status='running')
    if workload is not None: p['workload'] = workload
    if profile is not None: p['profile'] = profile
    if cached: p['cached'] = True
    if completed is not None and total and total > 0:
        p.update(completed=max(0, min(completed, total)), total=total)
    low, high = PHASES[kind].get(phase, (p['percent'], p['percent']))
    fraction = p.get('completed', 0)/p['total'] if p.get('total') else 0
    p['percent'] = min(99, max(p['percent'], math.floor(low+(high-low)*fraction)))
    return p


def finish(previous, success=True, at=None):
    if not previous: return None
    at = time.time() if at is None else at
    p = copy.deepcopy(previous)
    if p.get('waiting'): p['wait_seconds'] += max(0, at-p['updated'])
    p.update(updated=at, waiting=False, status='done' if success else 'failed')
    p['elapsed'] = max(0, at-p['started']-p.get('wait_seconds', 0))
    if success: p['percent'] = 100
    return p


def queued(label='等待处理资源'):
    return dict(percent=0, phase=label, waiting=True, eta_seconds=None, eta_scope='task',
                elapsed_seconds=0, estimate_state='queued', basis='stages')


def view(p, histories=(), at=None):
    if not p: return dict(percent=None, phase='正在处理', waiting=False, eta_seconds=None,
                          eta_scope='task', elapsed_seconds=None, estimate_state='learning', basis='stages')
    at = time.time() if at is None else at
    elapsed = max(0, at-p['started']-p.get('wait_seconds', 0)-
                  (max(0, at-p['updated']) if p.get('waiting') else 0))
    result = dict(percent=p['percent'], phase=p['label'], waiting=p.get('waiting', False),
                  eta_seconds=None, eta_scope='task', elapsed_seconds=round(elapsed),
                  estimate_state='waiting' if p.get('waiting') else 'learning', basis='stages')
    if p.get('waiting') or p.get('status') != 'running': return result
    # Same cache path / engine / mode, similar duration. Queue time is excluded.
    samples = [h['elapsed']*p.get('workload', 1)/h.get('workload', 1) for h in histories
               if h.get('status') == 'done' and h.get('kind') == p['kind']
               and h.get('profile') == p.get('profile') and bool(h.get('cached')) == bool(p.get('cached'))
               and h.get('elapsed', 0) > 1 and h.get('workload', 1) > 0
               and .5 <= p.get('workload', 1)/h.get('workload', 1) <= 2]
    remaining = statistics.median(samples[-12:])-elapsed if samples else None
    # A completed screening/ASR batch is a stronger rate signal than past jobs.
    completed, total = p.get('completed', 0), p.get('total', 0)
    measured = p['updated']-p['phase_started']
    if 0 < completed < total and measured > 0:
        current = measured/completed*(total-completed)-max(0, at-p['updated'])
        if p['kind'] == 'analysis' and p['phase'] == 'screen':
            remaining = current + 2  # small final validation/write allowance, still an estimate
        elif remaining is None:
            remaining = current
            result['eta_scope'] = 'stage'
    if remaining is not None:
        result['estimate_state'] = 'estimated' if remaining > 0 else 'overrun'
        if remaining > 0: result['eta_seconds'] = max(5, math.ceil(remaining/5)*5)
    return result


def analysis_view(prep, histories=(), at=None):
    if prep['state'] == 'queued': return queued('排队中 · 等待分析资源')
    if prep['state'] != 'recognizing': return None
    sources = prep['sources']
    active = next((s for s in sources if s.get('processing', {}).get('status') == 'running'), None)
    if not active:
        # Older running jobs have no instrumentation: show the real stage, never a made-up %.
        p = view(None);p['phase'] = prep.get('stage', p['phase']);return p
    history = [s['processing'] for h in histories for s in h['sources']
               if s.get('processing', {}).get('status') == 'done']
    result = view(active['processing'], history, at)
    result['percent'] = min(99, math.floor(sum(s.get('processing', {}).get('percent', 0) for s in sources)/len(sources)))
    index = sources.index(active)+1
    result['phase'] = f'素材 {index}/{len(sources)} · '+result['phase']
    # Unstarted sources are not counted as predictable work.
    if len(sources) > 1 and any(s.get('stage') == 'queued' for s in sources):
        result['eta_scope'] = 'source' if result['eta_scope'] == 'task' else result['eta_scope']
    return result


def rendering_view(rows, confirmed, records, at=None):
    current = [r for r in rows if confirmed.get(r['clip']) == r['ver']]
    active = [r for r in current if r['status'] in ('queued', 'running')]
    if not active: return None
    running = next((r for r in active if r['status'] == 'running'), None)
    if not running: return queued(f'排队中 · {len(active)} 个剪辑版本等待处理')
    histories = []
    for r in rows:
        if r['status'] != 'ready' or not r['elapsed']: continue
        if r['id'] in records:
            histories.append(records[r['id']]);continue
        # Existing successful cuts supply a real end-to-end timing sample.
        import json
        base, options = json.loads(r['base']), json.loads(r['options'])
        histories.append(dict(kind='render', status='done', elapsed=r['elapsed'],
                              workload=base.get('duration', 1), profile=render_profile(options)))
    result = view(records.get(running['id']), histories, at)
    result['phase'] = f"片段 {running['clip']} · "+running['phase']
    if len(active) > 1:
        result['phase'] += f' · 另有 {len(active)-1} 版排队'
        result['eta_scope'] = 'version'
    return result


def render_profile(options):
    return '|'.join(str(options.get(k, '')) for k in ('engine', 'mode'))
