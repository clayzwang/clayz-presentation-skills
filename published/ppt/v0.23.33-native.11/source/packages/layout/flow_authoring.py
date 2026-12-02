"""Art planning and native writing for editable, top-level flow diagrams."""
from collections import defaultdict
from math import hypot
import re

from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from .recover_objects import bounds, infer, rectangle


def flow_plan(slide, width, height):
    plan = infer(slide, width, height)
    shapes = {s.shape_id: s for s in slide.shapes}
    excluded = {sid for card in plan["groups"] for sid in card[1:]}
    ports = []
    for s in shapes.values():
        if rectangle(s) and s.text.strip() and s.shape_id not in excluded:
            l,t,r,b = bounds(s)
            for i,(x,y) in enumerate([((l+r)/2,t),(l,(t+b)/2),((l+r)/2,b),(r,(t+b)/2)]):
                ports.append((s.shape_id,i,x,y))
    claimed = {edge[0] for edge in plan["edges"]}
    known_nodes = {end[0] for edge in plan["edges"] for end in edge[1:]}
    undirected = []
    for s in shapes.values():
        if s.shape_type != MSO_SHAPE_TYPE.LINE or s.shape_id in claimed:
            continue
        existing = s._element.xpath('.//a:stCxn | .//a:endCxn')
        if len(existing)==2:
            known_nodes.update(int(el.get("id")) for el in existing)
            continue
        if existing or s._element.xpath('.//a:headEnd[@type!="none"] | .//a:tailEnd[@type!="none"]'):
            continue
        pts = [(s.begin_x,s.begin_y),(s.end_x,s.end_y)]
        ends=[]
        for j,(x,y) in enumerate(pts):
            dx,dy = pts[1-j][0]-x,pts[1-j][1]-y
            matches=[(sid,k) for sid,k,u,v in ports if hypot(x-u,y-v)<=min(width,height)*.009
                     and (-dy,-dx,dy,dx)[k]>0]
            if len(matches)==1:
                ends.append(matches[0])
        if len(ends)==2 and ends[0][0]!=ends[1][0]:
            undirected.append([s.shape_id,*ends])
    # Unmarked segments need corroboration from an already supported network.
    while undirected:
        supported=[e for e in undirected if known_nodes.intersection((e[1][0],e[2][0]))]
        if not supported:
            break
        for edge in supported:
            plan["edges"].append(edge)
            known_nodes.update((edge[1][0],edge[2][0]))
            undirected.remove(edge)
    plan["review"].extend({"id":e[0],"reason":"isolated unmarked segment"} for e in undirected)
    neighbors=defaultdict(set)
    for _,a,b in plan["edges"]:
        neighbors[a[0]].add(b[0])
        neighbors[b[0]].add(a[0])
    plan["neighbors"]={sid:sorted(others) for sid,others in neighbors.items()}
    return plan


def reflow_prose(shape):
    """Remove probable print wrapping while preserving runs, fields and paragraphs."""
    changes=0
    for p in shape.text_frame.paragraphs:
        for br in list(p._p.xpath('./a:br')):
            left,right=br.getprevious(),br.getnext()
            if left is None or right is None or left.tag!=qn('a:r') or right.tag!=qn('a:r'):
                continue
            before,after=left.findtext(qn('a:t')) or '',right.findtext(qn('a:t')) or ''
            if not before or not after or re.search(r'[。！？；：:]\s*$',before):
                continue
            if re.match(r'\s*([•●▪]|[0-9一二三]+[、.)])',after):
                continue
            if not (re.search(r'[\u3400-\u9fff，、（(\s]$',before) or re.match(r'[\u3400-\u9fff，。、）)\s]',after)):
                continue
            p._p.remove(br)
            changes+=1
    if changes:
        shape.text_frame.word_wrap=True
    return changes


def adjustable_heading(shape, *, depth=.22, colors=('D5EFEA','EBF5F2','FAF8F1')):
    """Use a native home-plate handle and three editable stops on an existing heading."""
    if not 0<depth<.5 or len(colors)!=3 or not all(re.fullmatch('[0-9A-Fa-f]{6}',v) for v in colors):
        raise ValueError("expected three RGB colors and a tip depth between 0 and .5")
    props=shape._element.spPr
    geom=props.find(qn('a:prstGeom'))
    if geom is None:
        raise ValueError("preset heading shape required")
    geom.set('prst','homePlate')
    av=geom.find(qn('a:avLst'))
    if av is None:
        av=OxmlElement('a:avLst')
        geom.insert(0,av)
    av.clear()
    guide=OxmlElement('a:gd')
    guide.set('name','adj');guide.set('fmla','val '+str(round(depth*100000)))
    av.append(guide)
    shape.fill.gradient()
    shape.fill.gradient_angle=0
    stops=props.xpath('./a:gradFill/a:gsLst')[0]
    stops.clear()
    for pos,color in zip((0,52000,100000),colors):
        gs=OxmlElement('a:gs');gs.set('pos',str(pos))
        rgb=OxmlElement('a:srgbClr');rgb.set('val',color)
        gs.append(rgb);stops.append(gs)
    shape.line.fill.background()
    for ref in shape._element.xpath('./p:style/a:effectRef'):
        ref.set('idx','0')
