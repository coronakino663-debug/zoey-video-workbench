"""Match literal source quotes; application code owns word IDs and timestamps."""

DOMAIN_TYPO_TERMS = (
    '磁舱', '多丹', '空丹', '止营', '钱高', '钱低', '尾舱',
    '运线', '火车一半', '居前四宝', '遗损', '移顺', '先跌后掌',
    '旅舰', '零件点', '需求区论', '振五千', '振一萬', '拼吧', '相影线',
)


def words(plan):
    return [w for group in plan['speech'] for w in group]


def catalog(plan):
    tokens=words(plan)
    return [dict(index=i, text=text, words=[[j,w] for j,(x,y,w) in enumerate(tokens) if a<=x<b])
            for i,(a,b,text) in enumerate(plan['captions'])]


def resolve(plan, row):
    first,last=row.get('first'),row.get('last')
    if any(type(n) is not int for n in (first,last)) or not 0<=first<=last<len(plan['captions']):
        raise ValueError('first/last 必须引用给定字幕编号')
    spans=row.get('wordSpans')
    if not isinstance(spans,list) or len(spans)>3:
        raise ValueError('wordSpans 必须是最多三个 [起词编号,末词编号] 的数组，无重点词时填 []')
    tokens=words(plan);a=plan['captions'][first][0];b=plan['captions'][last][1]
    labels=[];previous=-1
    for pair in spans:
        if not isinstance(pair,list) or len(pair)!=2 or any(type(n) is not int for n in pair):
            raise ValueError('每个 wordSpans 项必须是 [起词编号,末词编号]，含两端')
        x,y=pair
        if not previous<x<=y<len(tokens) or tokens[x][0]<a or tokens[y][1]>b:
            raise ValueError('重点词编号必须按顺序位于所选字幕内，不能重复或越界')
        phrase=''.join(w for _,_,w in tokens[x:y+1])
        if not phrase or len(phrase)>13:raise ValueError('每个重点短语最多 13 字，请缩小词编号范围')
        labels.append(phrase);previous=y
    return dict(row,labels=labels)


def resolve_phrases(plan,row):
    """Match literal quotations to whole source words; the model never counts word IDs."""
    first,last=row.get('first'),row.get('last')
    if any(type(n) is not int for n in (first,last)) or not 0<=first<=last<len(plan['captions']):
        raise ValueError('first/last 必须引用给定字幕编号')
    phrases=row.get('phrases')
    if not isinstance(phrases,list) or len(phrases)>3 or any(not isinstance(s,str) or not s.strip() or len(s)>13 for s in phrases):
        raise ValueError('phrases 必须为最多三项、每项不超过13字的原话摘选')
    tokens=words(plan);a=plan['captions'][first][0];b=plan['captions'][last][1];spans=[];cursor=0
    for phrase in phrases:
        phrase=phrase.strip();matches=[]
        for i,(start,end,_) in enumerate(tokens):
            if i<cursor or not a<=start<b:continue
            text=''
            for j in range(i,len(tokens)):
                if tokens[j][1]>b:break
                text+=tokens[j][2]
                if text==phrase:matches.append([i,j]);break
                if not phrase.startswith(text):break
        if not matches:raise ValueError(f'摘选“{phrase}”不是所选字幕中的完整原词，请逐字摘取，不改数字、否定或术语')
        if len(matches)>1:raise ValueError(f'摘选“{phrase}”在范围内重复出现，请缩小 first/last 指向本次要强调的位置')
        spans.append(matches[0]);cursor=matches[0][1]+1
    fixed=dict(row,wordSpans=spans)
    # Text enters on its actual spoken words, without a broad hint range occupying later cues.
    if spans and row['type'] not in ('link','diagram'):
        begin=tokens[spans[0][0]][0];finish=tokens[spans[-1][1]][1]
        fixed['first']=next(i for i,(x,y,_) in enumerate(plan['captions']) if x<=begin<y)
        fixed['last']=next(i for i,(x,y,_) in enumerate(plan['captions']) if x<finish<=y)
    return resolve(plan,fixed)


def prepared(plan, rows):
    tokens=words(plan);result=[]
    for row in rows:
        a=plan['captions'][row['first']][0];b=plan['captions'][row['last']][1]
        spans=[];cursor=0
        for label in row['labels']:
            found=None
            for i,(x,y,_) in enumerate(tokens):
                if i<cursor or not a<=x<b:continue
                phrase=''
                for j in range(i,len(tokens)):
                    if tokens[j][1]>b:break
                    phrase+=tokens[j][2]
                    if phrase==label:found=[i,j];break
                    if not label.startswith(phrase):break
                if found:break
            if found:spans.append(found);cursor=found[1]+1
        if len(spans)==len(row['labels']):
            result.append({**{k:v for k,v in row.items() if k!='labels'},'wordSpans':spans})
    return result
