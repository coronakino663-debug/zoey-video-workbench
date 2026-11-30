"""Reproducible agent-guided selections for these fixtures, NOT automatic topic AI."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pipeline.review import clip_ranges

SPECS=[
    ('review-001','物价与成本：餐厅如何应对涨价？','IMG_3069',[1,2,3,*range(14,28)]),
    ('review-002','国债与利息是什么关系？','IMG_3071',list(range(32,39))+[40]),
]


def main():
    cards=[]
    for cid,title,stem,segment_ids in SPECS:
        data=json.loads((ROOT/'data'/'transcripts'/(stem+'.json')).read_text())
        words=[];ordinal=0
        for segment in data['segments']:
            for index,word in enumerate(segment.get('words',[])):
                if segment['id'] in segment_ids and word['end']>word['start']:
                    words.append({'id':f'{stem}-{segment["id"]}-{index}',
                                  'source':stem+'.MOV','start':word['start'],'end':word['end'],
                                  'text':word['word'],'ordinal':ordinal})
                ordinal+=1
        # SPECS specify intended ordering, not merely membership.
        words.sort(key=lambda w:(segment_ids.index(int(w['id'].split('-')[1])),w['start']))
        duration=sum(r['end']-r['start'] for r in clip_ranges(words))
        cards.append({'id':cid,'title':title,'words':words,'duration':duration,
                      'selection_method':'本轮由开发助手选段，尚未接入自动选题模型',
                      'status':'needs_review','transcript_quality':'raw_asr_with_known_errors',
                      'unverified':['automatic_correction','semantic_compliance','visual_compliance','face_identity']})
    (ROOT/'data'/'cards.json').write_text(json.dumps(cards,ensure_ascii=False,indent=2),encoding='utf-8')
    (ROOT/'data'/'paused-items.json').write_text(json.dumps([{
        'source':'IMG_3075.MOV','status':'needs_human',
        'reason':'具体品种、点位、短期走势及换合约时间判断贯穿上下文，未找到本轮可验证的独立安全段落；ASR存在明显术语错误。',
        'method':'开发助手本轮检查，非已实现自动审核引擎',
    }],ensure_ascii=False,indent=2),encoding='utf-8')
    print([(c['id'],c['title'],round(c['duration'],2),len(c['words'])) for c in cards])


if __name__=='__main__':main()
