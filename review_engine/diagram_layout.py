"""Shared legible diagram labels; reflow only, never rewrite source wording."""
import math

REVISION = 'zoey-diagram-readable-20261125-v1'

def current(plan):
    return plan.get('diagramRevision') == REVISION

def dimensions(plan):
    return (420,156) if current(plan) else (372,128)

def labels(plan,node):
    width,_=dimensions(plan);stages=node['beats'];count=len(stages)
    for i,(at,text) in enumerate(stages):
        x=node['cardX']-width/2+round(width*(i+.5)/count)
        if not current(plan):
            yield dict(at=at,x=x,lines=[text],size=min(32,int((width/count-8)/max(1,len(text)))),ys=[node['cardY']+27])
            continue
        rows=max(1,math.ceil(len(text)/3));stride=math.ceil(len(text)/rows)
        lines=[text[j:j+stride] for j in range(0,len(text),stride)]
        # Source-bound director permits at most six characters per step. Retain
        # a bounded fallback for manually edited older nodes with longer labels.
        size=min(32,82/max(1,len(lines)))
        center=node['cardY']+25
        ys=[center+(j-(len(lines)-1)/2)*(size+4) for j in range(len(lines))]
        yield dict(at=at,x=x,lines=lines,size=size,ys=ys)
