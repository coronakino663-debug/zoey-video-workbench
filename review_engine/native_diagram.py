"""Independent native diagram panels and progressive geometric layers."""
from PIL import Image,ImageDraw
from . import diagram_layout
from pipeline.canvas_layout import Layout

REVISION='zoey-native-diagram-20261126-v1'

def current(plan):return plan.get('nativeDiagram')==REVISION

def assets(folder,plan,node,index,w,h):
    if not current(plan):return []
    width,height=diagram_layout.dimensions(plan);cx,cy=node['cardX'],node['cardY']
    layout=Layout(plan)
    start,end=node['start'],node.get('displayEnd',node['end']);result=[]
    # Render geometry at the shared design resolution; transparent full canvases
    # retain the same origin as the source and are independently movable in Jianying.
    def save(name,at,paint):
        canvas=Image.new('RGBA',(720,1280));paint(ImageDraw.Draw(canvas))
        if layout.wide:
            expanded=Image.new('RGBA',(layout.w,1280))
            dx,dy=layout.shift(node=node)
            expanded.paste(canvas,(round(dx),round(dy)))
            canvas=expanded
        file=f'diagram-{index}-{name}.png'
        canvas.resize((w,h),Image.Resampling.LANCZOS).save(folder/file)
        result.append(dict(file=file,name=name,start=at,end=end))
    save('灰底',start,lambda d:d.rectangle((cx-width/2,cy-height/2,cx+width/2-1,cy+height/2-1),fill=(230,232,232,200)))
    rows=list(diagram_layout.labels(plan,node));y=cy-31
    for i,row in enumerate(rows):
        x,at=row['x'],row['at'];word=node['beats'][i][1]
        if i:
            px=rows[i-1]['x']
            save(f'连接线{i}',at,lambda d,px=px,x=x:d.line((px,y,x,y),fill=(91,104,102,255),width=3))
        save(f'节点{i+1}',at,lambda d,x=x:d.rectangle((x-9,y-9,x+8,y+8),fill=(96,116,92,255)))
        if any(s in word for s in ('前高','上影','下破','下跌','突破','上涨')):
            up=any(s in word for s in ('前高','上影','突破','上涨'))
            save(f'方向{i+1}',at,lambda d,x=x,up=up:d.line((x-22,y-12,x+16,y+(-34 if up else 12)),fill=(75,93,84,255),width=4))
    return result
