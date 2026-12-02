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
    args=cli.parse_args()
    raw=args.input.read_bytes();doc=json.loads(raw);style=doc['style'];content=doc['content']
    digest=hashlib.sha256(raw).hexdigest()
    if args.layout.resolve()==args.input.resolve():cli.error('input and layout must differ')
    if args.stage=='art':
        measured=plan(content,style)
        args.layout.write_text(json.dumps(dict(source_sha256=digest,layout=measured),indent=2))
        return
    if not args.result or args.result.resolve() in [args.input.resolve(),args.layout.resolve()]:
        cli.error('supply a separate output presentation')
    frozen=json.loads(args.layout.read_text())
    if frozen['source_sha256']!=digest:cli.error('input changed; remeasure layout')
    p=Presentation();p.slide_width=Pt(style['width']);p.slide_height=Pt(style['height'])
    slide=p.slides.add_slide(p.slide_layouts[6]);write(slide,content,style,frozen['layout'])
    p.save(args.result)


if __name__=='__main__':main()
