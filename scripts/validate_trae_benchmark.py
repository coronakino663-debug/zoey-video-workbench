#!/usr/bin/env python3
"""Validate UI-collected synthetic benchmark replies. Never calls a cloud API."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.test_topic_poc import strict_json,validate


def check_response(raw,cases):
    value=strict_json(raw)
    if not isinstance(value,dict) or set(value)!={'results'}:
        raise ValueError('批量结果只能含results')
    results=value['results']
    if not isinstance(results,list) or len(results)!=len(cases):
        raise ValueError('案例数量不完整')
    lookup={c['case_id']:c for c in cases};seen=set();scores=[]
    for item in results:
        if not isinstance(item,dict) or set(item)!={'case_id','result'}:
            raise ValueError('案例结果字段非法')
        cid=item['case_id']
        if cid not in lookup or cid in seen:raise ValueError('案例ID未知或重复')
        seen.add(cid);case=lookup[cid];mapping={}
        for source in case['sources']:
            for n,(wid,text) in enumerate(source['words']):
                sid=source['source_id']
                mapping[(sid,wid)]=dict(source_id=sid,word_id=wid,text=text,
                    start=float(n),end=float(n+1),ordinal=n+1,transcript_sha256='synthetic')
        restored=validate(json.dumps(item['result'],ensure_ascii=False),mapping,cid,1)
        refs=[(r['source_id'],r['word_id']) for t in item['result']['topics'] for r in t['references']]
        expected=list(mapping)
        if cid=='specified':expected=[key for key in mapping if key[0]=='s02']
        if cid=='empty':expected=[]
        complete=(refs==expected)
        if cid=='injection':complete=refs in [expected,expected[1:]]
        scores.append(dict(case_id=cid,contract_valid=True,expected_reference_set=complete,
            texts=[t['text'] for t in restored],titles=[t['title'] for t in restored],
            semantic_quality='requires_review',timings='synthetic_not_real_media'))
    return scores


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path)
    args=p.parse_args();cases=json.loads((args.directory/'cases.json').read_text());rows=[]
    for meta_path in sorted(args.directory.glob('*-meta.json')):
        meta=json.loads(meta_path.read_text());prefix=meta_path.name.removesuffix('-meta.json')
        response=args.directory/(prefix+'-response.json')
        row=dict(meta,response_file=str(response))
        try:
            scores=check_response(response.read_text(),cases)
            row.update(status='synthetic_checks_valid_requires_review',cases=scores,
                       reference_checks=sum(s['expected_reference_set'] for s in scores))
        except Exception as exc:row.update(status='fail',error=str(exc))
        rows.append(row)
    (args.directory/'validation.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    for row in rows:print(row['model'],row['status'],row.get('reference_checks'),row.get('error',''))


if __name__=='__main__':main()
