"""Touch axis-aligned native object bounds without resizing or changing the reference."""
from math import isfinite

def place_against(reference, moving, side, gap=0):
    if side not in ('left','right','top','bottom') or not isfinite(gap) or gap < 0:
        raise ValueError('Specify a side and a finite nonnegative gap')
    for box in [reference,moving]:
        if len(box)!=4 or not all(isfinite(v) for v in box) or min(box[2:])<=0:
            raise ValueError('A positive axis-aligned box is required')
    x,y,w,h=reference
    u,v,mw,mh=moving
    if side=='left': u=x-gap-mw
    elif side=='right': u=x+w+gap
    elif side=='top': v=y-gap-mh
    else: v=y+h+gap
    return u,v,mw,mh

def apply_placements(shapes, specifications):
    from pptx.util import Pt
    index={}
    for shape in shapes:
        index.setdefault(shape.name,[]).append(shape)
    for spec in specifications:
        ref,mov=spec['reference'],spec['moving']
        if ref==mov or len(index.get(ref,[]))!=1 or len(index.get(mov,[]))!=1:
            raise ValueError('Reference and moving shape names must be distinct and unique')
        a,b=index[ref][0],index[mov][0]
        if a.rotation or b.rotation:
            raise ValueError('Rotated visual bounds require a separate layout calculation')
        box=lambda s:(s.left,s.top,s.width,s.height)
        x,y,_,_=place_against(box(a),box(b),spec['side'],Pt(spec.get('gap_pt',0)))
        b.left,b.top=round(x),round(y)
