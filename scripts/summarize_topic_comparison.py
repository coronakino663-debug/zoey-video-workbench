#!/usr/bin/env python3
"""Summarize explicit POC directories, keeping structural and content results apart."""
import argparse
import json
from pathlib import Path
import uuid

ROOT=Path(__file__).resolve().parents[1]
BASE=(ROOT/'outputs/topic-poc').resolve()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories',type=Path,nargs='+')
    args=parser.parse_args()
    rows=[]
    for directory in args.directories:
        directory=directory.resolve()
        if not directory.is_relative_to(BASE):parser.error('只读POC输出子目录')
        paths=[directory/'summary.json'] if (directory/'summary.json').exists() else sorted(directory.glob('*/summary.json'))
        for path in paths:
            data=json.loads(path.read_text())
            metrics=next(iter(data.get('runs',[])),data)
            restored_paths=sorted(path.parent.glob('restored*.json'))
            restored=json.loads(restored_paths[0].read_text()) if restored_paths else []
            prompt_path=path.parent/'messages.json'
            prompt=json.loads(prompt_path.read_text()) if prompt_path.exists() else []
            payload=json.loads(prompt[-1]['content']) if prompt else {}
            row=dict(model=data.get('model'),case=data.get('case',payload.get('case')),
                mode=data.get('mode'),status=data.get('status'),error=data.get('error'),
                request_seconds=metrics.get('request_seconds'),
                rss_peak_gib=round(metrics.get('memory',{}).get('sampled_runtime_rss_peak_bytes',0)/1024**3,3) or None,
                released=metrics.get('release'),reference_path=str(path.parent),
                topics=[dict(title=t['title'],text=t['text'],duration_seconds=t['duration_seconds']) for t in restored],
                content_quality='not_scored',warning='结构通过不代表语义合格；原始ASR须回听')
            # This flags obvious short fragments; it never assigns semantic success.
            if restored and all(len(t['text'].strip())<20 for t in restored):
                row['obvious_fragment_warning']=True
            rows.append(row)
    target=BASE/('comparison-'+uuid.uuid4().hex);target.mkdir()
    (target/'comparison.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    lines=['# 主题模型实测对比','', '原话来自未复核ASR。结构、引用及资源可测；内容质量仍需独立评审。','',
        '|模型|案例|模式|结构结果|耗时秒|RSS近似GiB|','|---|---|---|---|---:|---:|']
    for r in rows:
        lines.append('|'+ '|'.join(str(r.get(k,'')) for k in ['model','case','mode','status','request_seconds','rss_peak_gib'])+'|')
    for r in rows:
        lines+=['',f"## {r['model']} / {r['case']} / {r['mode']}",f"证据：{r['reference_path']}"]
        if r['error']:lines.append('失败：'+r['error'])
        for t in r['topics']:
            lines += [f"标题：{t['title']}；还原时长：{t['duration_seconds']}秒",'','> '+t['text'].replace('\n','\n> '),'']
    (target/'report.md').write_text('\n'.join(lines)+'\n')
    print(target/'report.md')


if __name__=='__main__':main()
