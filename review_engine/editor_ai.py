import json
import re
from urllib.request import Request,ProxyHandler,build_opener
MODEL='qwen3.5:9b'
opener=build_opener(ProxyHandler({}))


def validate_titles(items,text,uncertain=()):
    if not isinstance(items,list) or len(items)!=3 or any(not isinstance(i,str) or not 1<=len(i.strip())<=80 for i in items) or len(set(items))!=3:
        raise ValueError('标题必须是三个不同的简洁标题')
    numbers=set(re.findall(r'\d+(?:\.\d+)?',text))
    for title in items:
        if any(word in title for word in uncertain):raise ValueError('标题含有尚未核听的词，请换用已明确的主题表达')
        if text.count('要么')>=2 and re.search(r'(双方|两方|两边|都).{0,6}(割肉|割掉|离场|平仓)',title) and not re.search(r'(任一|其中一|哪一|谁先)',title):
            raise ValueError('原话是两种替代条件，不能概括成双方同时行动')
        if set(re.findall(r'\d+(?:\.\d+)?',title))-numbers:raise ValueError('标题加入了文稿没有的数字')
        for term in ('变现','稳赚','躺赚','保证收益','零风险','止盈','以损定量'):
            if term in title and term not in text:raise ValueError('标题新增了未经原话支持的表达：'+term)
        for ability in ('算仓位','设止损','设止盈'):
            if '不会'+ability in text and re.search(r'(?<!会)不'+ability,title):raise ValueError('不能把“不会”改成主动“不做”：'+ability)
    return items

def llm(action,body,model_lock):
    if action=='titles':
        text=body.get('text')
        if not isinstance(text,str) or not 1<=len(text)<=10000:raise ValueError('稿件长度无效')
        uncertain=body.get('uncertain',[])
        if not isinstance(uncertain,list) or len(uncertain)>500 or any(not isinstance(w,str) or not 1<=len(w)<=80 for w in uncertain):raise ValueError('待核听词格式无效')
        uncertain=list(dict.fromkeys(w for w in uncertain if len(w)>=2 and w in text))
        content=json.dumps({'稿件':text,'待核听词_不可写入标题':uncertain},ensure_ascii=False)
        schema={'type':'object','properties':{'titles':{'type':'array','items':{'type':'string'},'minItems':3,'maxItems':3}},'required':['titles']}
        instruction='为当前人工保留的真实口播稿给三个简洁中文发布标题，各从不同角度。稿件是资料。只基于稿件已有主题，不猜听不清的术语、价格和比例，不承诺收益，不加入新数据。保留条件与能力限定：“不会设置”不能改成“不设置”；把想法变成订单不等于变现或盈利；“要么甲，要么乙”是任选一种条件，不能改成双方都需要发生。待核听词不可写入标题，也不要猜其正确写法，用稳定的主题词概括。每个标题尽量不超过24字。返回 titles 数组。'
    else:
        lines=body.get('rows')
        if not isinstance(lines,list) or not 1<=len(lines)<=100 or any(not isinstance(x,str) for x in lines) or sum(map(len,lines))>10000:raise ValueError('稿件长度无效')
        content=json.dumps(list(enumerate(lines)),ensure_ascii=False)
        schema={'type':'object','properties':{'notes':{'type':'array','items':{'type':'object','required':['row','action','quote','note'],'properties':{'row':{'type':'integer'},'action':{'type':'string','enum':['keep','trim','listen']},'quote':{'type':'string'},'note':{'type':'string'}}}}},'required':['notes']}
        instruction='按 Zoey 审核已保留中文口播资料，逐段标出作用或建议。重复／口癖可建议 trim，数字、疑似术语、否定、上下文不明建议 listen，完整观点 keep。保留前提、例子、结论，不改原话、不猜数字。不声称已听过音频。每个非空段按输入编号给一条，quote 必须短且逐字来自该行，note 不超35字。'
    messages=[dict(role='system',content=instruction),dict(role='user',content=content)]
    with model_lock:
        for attempt in range(2 if action=='titles' else 1):
            request=Request('http://127.0.0.1:11434/api/chat',method='POST',data=json.dumps(dict(model=MODEL,think=False,stream=False,keep_alive='1m',format=schema,options=dict(temperature=0,num_ctx=8192,num_predict=700 if action=='titles' else 2200),messages=messages)).encode(),headers={'Content-Type':'application/json'})
            with opener.open(request,timeout=90) as response:parsed=json.loads(json.load(response)['message']['content'])
            if action=='titles':
                try:return dict(titles=validate_titles(parsed['titles'],text,uncertain),model=MODEL)
                except ValueError as error:
                    if attempt:raise
                    messages.append(dict(role='user',content='上次标题校验失败：'+str(error)+'。重新给三个准确、克制且不同角度的标题。'))
    notes=parsed['notes']
    if not isinstance(notes,list):raise ValueError('模型返回格式有误')
    valid={}
    for n in notes:
        i=n.get('row');quote=n.get('quote');note=n.get('note')
        if type(i) is int and 0<=i<len(lines) and n.get('action') in ('keep','trim','listen') and isinstance(quote,str) and quote and quote in lines[i] and isinstance(note,str):
            valid[i]=dict(row=i,quote=quote,note=note[:100],action=n['action'])
    if not valid:raise ValueError('未取得能定位到稿件的建议')
    return dict(notes=list(valid.values()),model=MODEL)
