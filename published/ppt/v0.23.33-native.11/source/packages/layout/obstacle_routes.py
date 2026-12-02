"""Orthogonal routing for straight, attached connectors on an editable slide."""
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt
from .recover_objects import rectangle, bounds

DIRECTIONS=((0,-1),(-1,0),(0,1),(1,0))


def crosses(a,b,box):
    """Segment intersects the open interior of an axis-aligned keep-out box."""
    low,high=0.,1.
    for v,w,left,right in zip(a,b,box[:2],box[2:]):
        if w==v:
            if not left<v<right:
                return False
            continue
        t,u=sorted(((left-v)/(w-v),(right-v)/(w-v)))
        low,high=max(low,t),min(high,u)
    return low<high


def ports(box):
    l,t,r,b=box
    return [((l+r)//2,t),(l,(t+b)//2),((l+r)//2,b),(r,(t+b)//2)]


def outward(point, neighbor, site):
    dx,dy=DIRECTIONS[site]
    return (neighbor[0]-point[0])*dx+(neighbor[1]-point[1])*dy>0


def choose_route(start_box,end_box,obstacles,extent,old_sites,gap):
    best=None
    best_cost=None
    for first in (1,3):
        a=ports(start_box)[first]
        for last,b in enumerate(ports(end_box)):
            dx,dy=b[0]-a[0],b[1]-a[1]
            if not dx or not dy:
                continue
            if last not in (0,2):
                continue
            for points in ([a,(b[0],a[1]),b],):
                if not outward(a,points[1],first) or not outward(b,points[-2],last):
                    continue
                if any(not (0<=x<=extent[0] and 0<=y<=extent[1]) for x,y in points):
                    continue
                segments=list(zip(points,points[1:]))
                if any(p==q or any(crosses(p,q,box) for box in [start_box,end_box,*obstacles]) for p,q in segments):
                    continue
                length=sum(abs(x-u)+abs(y-v) for (x,y),(u,v) in segments)
                cost=(length+len(segments)*gap*2+sum(i!=j for i,j in zip((first,last),old_sites))*gap*2,points)
                if best_cost is None or cost<best_cost:
                    best_cost=cost
                    best=dict(sites=[first,last],points=points)
    return best


def plan_routes(slide,width,height,gap=Pt(9),allow_node_shift=False):
    if gap<=0:
        raise ValueError("positive clearance required")
    shapes={s.shape_id:s for s in slide.shapes}
    boxes={}
    for sid,s in shapes.items():
        if s.shape_type==MSO_SHAPE_TYPE.LINE or s.width<=0 or s.height<=0:
            continue
        l,t,r,b=bounds(s)
        boxes[sid]=(l-gap,t-gap,r+gap,b+gap)
    result={"routes":[],"review":[]}
    for sid,line in shapes.items():
        if line.shape_type!=MSO_SHAPE_TYPE.LINE:
            continue
        ends=line._element.xpath('.//a:stCxn | .//a:endCxn')
        if len(ends)!=2 or line._element.xpath('.//a:prstGeom[@prst!="line" and @prst!="straightConnector1"]'):
            continue
        nodes=[int(e.get("id")) for e in ends]
        sites=[int(e.get("idx")) for e in ends]
        if any(k not in shapes or not rectangle(shapes[k]) for k in nodes) or any(i not in range(4) for i in sites):
            continue
        a,b=(line.begin_x,line.begin_y),(line.end_x,line.end_y)
        others=[box for i,box in boxes.items() if i not in nodes]
        if not any(crosses(a,b,box) for box in others):
            continue
        path=choose_route(bounds(shapes[nodes[0]]),bounds(shapes[nodes[1]]),others,(width,height),sites,gap)
        shift=0
        if path is None and allow_node_shift and len(slide._element.xpath(
                f'.//a:stCxn[@id="{nodes[0]}"] | .//a:endCxn[@id="{nodes[0]}"]'))==1:
            l,t,r,bottom=bounds(shapes[nodes[0]])
            middle=(t+bottom)//2
            candidates=sorted({edge-middle for box in others for edge in (box[1],box[3])},key=abs)
            for delta in candidates:
                moved=(l,t+delta,r,bottom+delta)
                if moved[1]<0 or moved[3]>height:
                    continue
                if any(moved[0]<box[2] and moved[2]>box[0] and moved[1]<box[3] and moved[3]>box[1]
                       for box in [*others,bounds(shapes[nodes[1]])]):
                    continue
                path=choose_route(moved,bounds(shapes[nodes[1]]),others,(width,height),sites,gap)
                if path:
                    shift=delta
                    boxes[nodes[0]]=(l-gap,t+delta-gap,r+gap,bottom+delta+gap)
                    break
        if path is None:
            result["review"].append(sid)
        else:
            result["routes"].append(dict(id=sid,nodes=nodes,shift_y=shift,**path))
    return result


def write_routes(slide,plan):
    shapes={s.shape_id:s for s in slide.shapes}
    for spec in plan["routes"]:
        line=shapes[spec["id"]]
        shapes[spec["nodes"][0]].top+=spec.get("shift_y",0)
        points=spec["points"]
        (x,y),(u,v)=points[0],points[-1]
        count=len(points)-1
        if count not in (2,3,4) or x==u or y==v:
            raise ValueError("route cannot be represented by this native elbow")
        xf=line._element.spPr.xfrm
        xf.off.x=min(x,u);xf.off.y=min(y,v)
        xf.ext.cx=abs(u-x);xf.ext.cy=abs(v-y)
        xf.set("flipH","1" if x>u else "0")
        xf.set("flipV","1" if y>v else "0")
        geom=line._element.xpath("./p:spPr/a:prstGeom")[0]
        geom.set("prst",f"bentConnector{count}")
        av=geom.find(qn("a:avLst"))
        if av is None:
            av=OxmlElement("a:avLst");geom.insert(0,av)
        for child in list(av):
            av.remove(child)
        ratios=[]
        if count>=3:ratios.append((points[1][0]-x)/(u-x))
        if count==4:ratios.append((points[2][1]-y)/(v-y))
        for i,ratio in enumerate(ratios,1):
            adj=OxmlElement("a:gd");adj.set("name",f"adj{i}");adj.set("fmla",f"val {round(100000*ratio)}");av.append(adj)
        for el,site in zip(line._element.xpath(".//a:stCxn | .//a:endCxn"),spec["sites"]):
            el.set("idx",str(site))
        for effect in line._element.xpath("./p:style/a:effectRef"):
            effect.set("idx","0")
