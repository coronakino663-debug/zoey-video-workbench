"""One layout transform for ASS previews and editable native text/geometry.

The logical canvas keeps 1280 units of height. A landscape canvas is wider;
text and drawings retain their proportions rather than being stretched.
"""
import re

REVISION = 'adaptive-canvas-v1'


def configure(plan, width, height):
    plan.pop('canvasLayout',None)
    if plan.get('framing') == 'landscape' and width > height:
        plan['canvasLayout'] = dict(revision=REVISION,width=round(1280*width/height),height=1280,
                                    outputWidth=width,outputHeight=height)


class Layout:
    def __init__(self, plan):
        item=plan.get('canvasLayout',{})
        self.w=item.get('width',720) if item.get('revision')==REVISION else 720
        self.h=1280
        self.wide=self.w>self.h
        self.subtitle=round(plan.get('subtitleY',188.8)*4)

    def shift(self, role='scene', node=None):
        if not self.wide:return 0,0
        if role=='caption':return self.w/2-360,1088-self.subtitle
        if role=='title':return self.w/2-360,160-274
        if role=='left-risk':return 48-89,640-629
        if role=='bottom-risk':return self.w/2-360,1216-1008
        if node:
            if node['type'] in ('check','cross','money','glow','typewriter'):
                return self.shift('caption')
            anchor=node.get('cardX',360) if node['type']=='diagram' else node.get('face',[360,640])[0]
            return anchor*(self.w/720-1),0
        return self.w/2-360,0

    def point(self,x,y,role='scene',node=None):
        dx,dy=self.shift(role,node)
        return x+dx,y+dy

    def normalized(self,x,y,role='scene',node=None):
        x,y=self.point(x,y,role,node)
        return x/self.w*720,y

    def body(self,body,role='scene',node=None):
        if not self.wide:return body
        dx,dy=self.shift(role,node)
        def coordinates(match):
            values=match[2].split(',')
            count=4 if match[1] in ('move','clip','iclip') else 2
            if len(values)<count:return match[0]
            try:
                for i in range(count):values[i]=f'{float(values[i])+(dx if i%2==0 else dy):.3f}'
            except ValueError:return match[0]
            return '\\'+match[1]+'('+','.join(values)+')'
        return re.sub(r'\\(pos|org|move|clip|iclip)\(([^)]+)\)',coordinates,body)

    def event(self, emit, role='scene', node=None):
        def wrapped(a,b,style,body,*args):
            return emit(a,b,style,self.body(body,role,node),*args)
        return wrapped

    def panel(self,node,width,height):
        x,y=self.point(node['cardX'],node['cardY'],node=node)
        return x-width/2,y-height/2,width,height
