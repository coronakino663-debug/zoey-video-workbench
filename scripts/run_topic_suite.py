#!/usr/bin/env python3
"""Run explicit local topic POC cases serially; never creates production projects."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cases-file',type=Path,required=True)
    p.add_argument('--model',required=True)
    p.add_argument('--stream',action='store_true')
    p.add_argument('--timeout-seconds',type=int,choices=range(1,601),default=300)
    p.add_argument('--think',choices=['false','true'],default='false')
    p.add_argument('--provider',choices=['ollama','lmstudio'],default='ollama')
    p.add_argument('--rounds',type=int,choices=range(1,4),default=1)
    p.add_argument('--exclusive-runtime',action='store_true',required=True)
    args=p.parse_args()
    cases=json.loads(args.cases_file.read_text())
    output=ROOT/'outputs'/'topic-poc'/('suite-'+uuid.uuid4().hex)
    output.mkdir(parents=True)
    results=[]
    for round_number in range(1,args.rounds+1):
        for number,case in enumerate(cases,1):
            target=output/f'{round_number:02}-{number:02}'
            command=[sys.executable,str(ROOT/'scripts/test_topic_poc.py'),'--mode','run',
                '--provider',args.provider,'--model',args.model,'--think',args.think,'--exclusive-runtime',
                '--case',case['case'],'--start-seconds',str(case['start']),
                '--end-seconds',str(case['end']),'--context-tokens','16384',
                '--max-output-tokens','8192','--max-input-chars','48000',
                '--timeout-seconds',str(args.timeout_seconds),'--output-dir',str(target)]
            if args.stream:command+=['--stream']
            if case.get('topic'):command+=['--topic',case['topic']]
            command+=['--transcripts',*[str(ROOT/path) for path in case['files']]]
            print(f"START round={round_number} case={case['id']}",flush=True)
            began=time.monotonic()
            try:
                done=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=720)
                (output/f'{round_number:02}-{number:02}-client.log').write_text(done.stdout+done.stderr)
                summary=json.loads((target/'summary.json').read_text())
                item=dict(round=round_number,case=case['id'],status=summary['status'],
                    error=summary.get('error'),report=str(target/'report.md'),
                    elapsed_seconds=round(time.monotonic()-began,3))
                run=next(iter(summary.get('runs',[])),{})
                item.update(request_seconds=run.get('request_seconds'),
                    rss_peak_bytes=run.get('memory',{}).get('sampled_runtime_rss_peak_bytes'),
                    release=run.get('release'))
            except Exception as exc:
                item=dict(round=round_number,case=case['id'],status='blocked',error=str(exc))
            results.append(item)
            (output/'suite.json').write_text(json.dumps(dict(model=args.model,provider=args.provider,
                results=results,quality='requires_human_review'),ensure_ascii=False,indent=2))
            print('END '+json.dumps(item,ensure_ascii=False),flush=True)
            if item['status']=='blocked' and not (item.get('release') or {}).get('verified_unloaded'):
                print('BLOCKED: stop rather than retry with uncertain resource ownership.',flush=True)
                break
        if results[-1]['status']=='blocked' and not (results[-1].get('release') or {}).get('verified_unloaded'):break
    rows=['# 本地主题模型串行测试','',f'模型：{args.model}；人工质量评审尚未完成。','',
          '| 轮次 | 案例 | 结果 | 请求秒数 | RSS采样峰值GiB |', '|---|---|---|---:|---:|']
    for r in results:
        peak=r.get('rss_peak_bytes')
        rows.append(f"| {r['round']} | {r['case']} | {r['status']} | {r.get('request_seconds')} | {round(peak/1024**3,3) if peak is not None else '不可观测'} |")
    rows+=['','结构与引用通过不代表语意或发布合规通过；失败证据见各子目录。','']
    (output/'report.md').write_text('\n'.join(rows))
    print('REPORT '+str(output/'report.md'),flush=True)
    return 2 if any(r['status']=='blocked' for r in results) else 1 if any(r['status']=='fail' for r in results) else 0


if __name__=='__main__':raise SystemExit(main())
