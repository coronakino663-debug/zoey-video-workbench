"""Shared scene transform in the 720 x 1280 design canvas (screen Y points down)."""
import math

REVISION = 'zoey-scene-motion-20261125-v3'


def native_time(segment,offset_ms):
    """Video keyframes use the media clock; text and stills normally start at zero."""
    source=getattr(segment,'source_timerange',None)
    return (source.start if source is not None else 0)+round(offset_ms*1000)


def pose(node, at, x=360, y=640, width=720):
    scale=node.get('scale',.8)
    phase=(at-node['start'])/1000*2*math.pi*node.get('shakeHz',1.6)
    angle=node.get('shakeDegrees',.35)*math.sin(phase)
    radians=math.radians(angle)
    dx=2*scale*math.sin(phase);dy=2*scale*math.cos(phase)
    px=(x-width/2)*scale;py=(y-640)*scale
    # Rotate every scene layer around the shared canvas centre, then translate it.
    return dict(scale=scale,angle=angle,x=px*math.cos(radians)-py*math.sin(radians)+dx,
                y=px*math.sin(radians)+py*math.cos(radians)+dy)


def preview_filter(node,width,height,design_width=720):
    scale=node.get('scale',.8)
    phase=f"(t-{node['start']/1000})*2*PI*{node.get('shakeHz',1.6)}"
    angle=node.get('shakeDegrees',.35)*math.pi/180
    # Shrink first so rotation never crops the original image. Black remains outside.
    # Leave four pixels on each side for the small translated canvas crop.
    return (f'scale=trunc(iw*{scale}/2)*2:trunc(ih*{scale}/2)*2,'
            f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,'
            f"rotate='{angle}*sin({phase})':c=black,"
            f'pad={width+8}:{height+8}:4:4:black,'
            f"crop={width}:{height}:'4-{2*scale*width/design_width}*sin({phase})':'4-{2*scale*height/1280}*cos({phase})'")
