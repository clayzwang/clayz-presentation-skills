"""Art measures a content-bound layout; Output produces the editable slide."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pptx import Presentation
from pptx.util import Pt
from packages.layout.chart_flow_pages import plan,write


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('art','output'));cli.add_argument('input',type=Path)
    cli.add_argument('layout',type=Path);cli.add_argument('--result',type=Path)
    cli.add_argument('--objects', type=Path, help='Save the expression object map alongside the written PPTX')
    args=cli.parse_args()
    raw=args.input.read_bytes();doc=json.loads(raw);style=doc['style'];content=doc['content']
    digest=hashlib.sha256(raw).hexdigest()
    if args.layout.resolve()==args.input.resolve():cli.error('input and layout must differ')
    if args.objects and (args.stage!='output' or content['type']!='expression' or
                         args.objects.resolve() in {args.input.resolve(), args.layout.resolve(),
                                                    args.result.resolve() if args.result else None}):
        cli.error('use a separate object-map file with expression output')
    if args.stage=='art':
        measured=plan(content,style)
        args.layout.write_text(json.dumps(dict(source_sha256=digest,layout=measured),indent=2))
        return
    if not args.result or args.result.resolve() in [args.input.resolve(),args.layout.resolve()]:
        cli.error('supply a separate output presentation')
    frozen=json.loads(args.layout.read_text())
    if frozen['source_sha256']!=digest:cli.error('input changed; remeasure layout')
    p=Presentation();p.slide_width=Pt(style['width']);p.slide_height=Pt(style['height'])
    slide=p.slides.add_slide(p.slide_layouts[6]);objects=write(slide,content,style,frozen['layout'])
    from packages.layout.edge_placement import apply_placements
    apply_placements(slide.shapes,doc.get("placements",[]))
    p.save(args.result)
    if args.objects:
        args.objects.write_text(json.dumps({
            'contract': 'io.clayz.presentation.expression-objects/1.0',
            'source_sha256': digest,
            'pptx_sha256': hashlib.sha256(args.result.read_bytes()).hexdigest(),
            'expressions': objects,
        }, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


if __name__=='__main__':main()
