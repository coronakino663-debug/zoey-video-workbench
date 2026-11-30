"""Run real local inference on a reproducible speech-boundary case."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def evaluate(case, clips):
    matches = {row['name']: [] for row in case['expected']}
    extra = []
    for clip in clips:
        start, end = clip['words'][0]['ordinal'], clip['words'][-1]['ordinal']
        for row in case['expected']:
            a, b = row['required']
            lower, upper = row['allowed']
            if lower <= start <= a <= b <= end <= upper:
                matches[row['name']].append([start, end])
                break
        else:
            extra.append([start, end])
    return matches, extra


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workbench', type=Path, default=ROOT, help='工作台检出目录，可指向上一版')
    parser.add_argument('--case', type=Path, default=ROOT/'deploy/highlight-quality-case.json')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    engine = args.workbench.resolve()
    sys.path.insert(0, str(engine))
    from pipeline.highlights import MODEL, _local, select_highlights
    raw = args.case.read_bytes()
    case = json.loads(raw)
    words = [dict(id=f'line-{i}', ordinal=i, start=a, end=b, text=t)
             for i, (a, b, t) in enumerate(case['speech'])]
    partial = []
    def progress(stage, **details):
        if details.get('screening_incomplete'):
            partial.append(details['screening_note'])
    tags = _local('/api/tags', timeout=4)['models']
    digest = next((m['digest'] for m in tags if m.get('name') == MODEL and not m.get('remote_host')), None)
    required = json.loads((engine/'deploy/runtime.lock.json').read_text())['ollama']['manifest_sha256']
    if digest != required:
        raise ValueError('当前 Ollama 模型摘要与部署锁不符，请先运行 doctor.command')
    clips = select_highlights(words, case['theme'], progress, target_duration=case['targetDuration'])
    matches, extra = evaluate(case, clips)
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=engine, capture_output=True, text=True)
    files = ['pipeline/highlights.py', 'pipeline/highlight_windows.py',
             'pipeline/workflow.py', 'review_engine/zoey-preferences.md']
    for optional in ('pipeline/highlight_payoffs.py', 'pipeline/highlight_cache.py'):
        if (engine/optional).is_file():
            files.append(optional)
    report = dict(case=case['name'], case_sha256=hashlib.sha256(raw).hexdigest(),
                  model=MODEL, digest=digest, commit=commit.stdout.strip() or None,
                  hashes={f: hashlib.sha256((engine/f).read_bytes()).hexdigest() for f in files},
                  evaluator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  passed=bool(matches) and all(len(v)==1 for v in matches.values()) and not extra and not partial,
                  matches=matches, unexpected=extra, incomplete=partial,
                  candidates=[dict(start=c['start'], end=c['end'], title=c['label'], reason=c['why'],
                                   text=''.join(w['text'] for w in c['words'])) for c in clips])
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output+'\n')
    print(output)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
