"""Art prepares a reviewable flow plan; Output writes the reviewed source-bound plan."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from packages.layout.flow_authoring import adjustable_heading, flow_plan, reflow_prose
from pptx.util import Pt
from packages.layout.native_icons import attach_icon
from packages.layout.recover_objects import apply
from packages.layout.obstacle_routes import plan_routes, write_routes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("art","output"))
    parser.add_argument("source",type=Path)
    parser.add_argument("plan",type=Path)
    parser.add_argument("--page",type=int,default=1)
    parser.add_argument("--result",type=Path)
    parser.add_argument("--route-only", action="store_true",help="route existing bound connectors without restyling the diagram")
    parser.add_argument("--allow-node-shift",action="store_true",help="permit the planner to move an isolated start node vertically for clearance")
    args=parser.parse_args()
    if args.plan.resolve()==args.source.resolve():
        parser.error("source and plan require different paths")
    p=Presentation(args.source)
    digest=hashlib.sha256(args.source.read_bytes()).hexdigest()
    if args.stage=="art":
        if not 1<=args.page<=len(p.slides):
            parser.error("page outside source")
        slide=p.slides[args.page-1]
        plan=flow_plan(slide,p.slide_width,p.slide_height)
        ids={endpoint[0] for _,a,b in plan['edges'] for endpoint in (a,b)}
        for sh in slide.shapes:
            ids.update(int(e.get("id")) for e in sh._element.xpath(".//a:stCxn | .//a:endCxn"))
        titles=[s.shape_id for s in slide.shapes if s.has_text_frame and s.text
                and s.width>.75*p.slide_width and s.top<.15*p.slide_height]
        plan.update(source_sha256=digest,page=args.page,reflow=sorted(ids),
                    heading=titles[0] if len(titles)==1 else None)
        if args.route_only:
            plan.update(heading=None,reflow=[],edges=[],groups=[])
        plan["routing"]=plan_routes(slide,p.slide_width,p.slide_height,allow_node_shift=args.allow_node_shift)
        args.plan.write_text(json.dumps(plan,indent=2,ensure_ascii=False))
        return
    if args.result is None or args.result.resolve() in (args.source.resolve(),args.plan.resolve()):
        parser.error("provide a separate output path")
    plan=json.loads(args.plan.read_text())
    if digest!=plan["source_sha256"] or not 1<=plan["page"]<=len(p.slides):
        parser.error("plan/source mismatch")
    slide=p.slides[plan["page"]-1]
    shapes={s.shape_id:s for s in slide.shapes}
    if plan["heading"] is not None:
        s=shapes[plan["heading"]]
        if s.shape_type==MSO_SHAPE_TYPE.TEXT_BOX:
            s._element.nvSpPr.cNvSpPr.attrib.pop("txBox",None)
            if s._element.spPr.find(qn('a:prstGeom')) is None:
                geom=OxmlElement('a:prstGeom');geom.set('prst','rect')
                s._element.spPr.insert_element_before(geom,'a:noFill','a:solidFill','a:gradFill','a:ln')
        adjustable_heading(s)
    for sid in plan["reflow"]:
        if shapes[sid].has_text_frame:
            reflow_prose(shapes[sid])
    apply(slide,plan)
    if "routing" in plan:
        write_routes(slide,plan["routing"])
    for spec in plan.get("icons",[]):
        node=shapes[spec["node_id"]]
        attach_icon(slide.shapes,node,spec["design"],size=Pt(spec["size_pt"]),
                    inset=Pt(spec["inset_pt"]),gap=Pt(spec["gap_pt"]))
    p.save(args.result)


if __name__=="__main__":
    main()
