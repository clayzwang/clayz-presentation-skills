"""Infer conservative editable groups and glue sites from existing slide fragments."""
from math import hypot
from pptx.enum.dml import MSO_FILL_TYPE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.oxml.xmlchemy import OxmlElement


def bounds(shape):
    return (shape.left, shape.top, shape.left + shape.width, shape.top + shape.height)


def contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def intersects(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def rectangle(shape):
    return (shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
            and shape.auto_shape_type == MSO_SHAPE.RECTANGLE and not shape.rotation)


def infer(slide, width, height):
    """Read top-level editable fragments. IDs are never used to choose membership."""
    shapes = list(slide.shapes)
    boxes = [bounds(s) for s in shapes]
    cards = []
    held = []
    for i, s in enumerate(shapes):
        if not rectangle(s) or s.text or s.fill.type not in (MSO_FILL_TYPE.SOLID, MSO_FILL_TYPE.GRADIENT, MSO_FILL_TYPE.PATTERNED) or not 0 < s.width*s.height < .5*width*height:
            continue
        members = []
        blocked = False
        for j in range(i+1, len(shapes)):
            child = shapes[j]
            if not intersects(boxes[i], boxes[j]):
                continue
            if (contains(boxes[i], boxes[j]) and child.has_text_frame and child.text.strip()
                    and not child.rotation):
                members.append(child.shape_id)
            else:
                blocked = True
        if members and blocked:
            held.append(dict(id=s.shape_id, reason="overlap or non-text part"))
        elif members:
            cards.append([s.shape_id, *members])
    counts = {}
    for card in cards:
        for member in card[1:]:
            counts[member] = counts.get(member, 0) + 1
    approved = []
    for card in cards:
        if any(counts[m] != 1 for m in card[1:]):
            held.append(dict(id=card[0],reason="multiple possible owners"))
        else:
            approved.append(card)
    covered = {m for c in approved for m in c[1:]}
    roots = {c[0] for c in approved}
    sites = []
    for s in shapes:
        if not rectangle(s) or s.shape_id in covered or not (s.text or s.shape_id in roots):
            continue
        l,t,r,b = bounds(s)
        for site,(x,y) in enumerate([((l+r)/2,t),(l,(t+b)/2),((l+r)/2,b),(r,(t+b)/2)]):
            sites.append((s.shape_id,site,x,y))
    edges = []
    tolerance = min(width,height)*.009
    for line in shapes:
        if line.shape_type != MSO_SHAPE_TYPE.LINE:
            continue
        xml = line._element
        if xml.xpath('.//a:stCxn | .//a:endCxn'):
            continue
        if not any(m.get("type","none")!="none" for m in xml.xpath('.//a:headEnd | .//a:tailEnd')):
            continue
        matches = []
        for x,y in [(line.begin_x,line.begin_y),(line.end_x,line.end_y)]:
            near = [(sid,k) for sid,k,u,v in sites if hypot(u-x,v-y)<=tolerance]
            if len(near)==1:
                matches.append(near[0])
        if len(matches)==2 and matches[0][0]!=matches[1][0]:
            edges.append([line.shape_id,*matches])
        else:
            held.append(dict(id=line.shape_id,reason="arrow endpoint ambiguous or outside tolerance"))
    return dict(groups=approved, edges=edges, review=held)


def apply(slide, plan):
    """Apply once to the exact slide supplied to infer, preserving connector styling."""
    shapes = {s.shape_id:s for s in slide.shapes}
    for line_id, start, end in plan["edges"]:
        props = shapes[line_id]._element.nvCxnSpPr.cNvCxnSpPr
        for tag,(sid,idx) in zip(("a:stCxn","a:endCxn"),(start,end)):
            el=OxmlElement(tag)
            el.set("id",str(sid))
            el.set("idx",str(idx))
            props.append(el)
    for ids in plan["groups"]:
        items=[shapes[i] for i in ids]
        parent=items[0]._element.getparent()
        pos=parent.index(items[0]._element)
        group=slide.shapes.add_group_shape(items)
        parent.insert(pos,group._element)
