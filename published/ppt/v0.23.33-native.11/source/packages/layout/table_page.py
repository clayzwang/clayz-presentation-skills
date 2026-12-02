"""Measure a title, hierarchical native table and its following text as one flow."""
from functools import lru_cache
from PIL import ImageFont
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt
from .text_flow import wrap


def read_grid(table):
    cells=[]
    for r,row in enumerate(table.rows):
        for c,cell in enumerate(row.cells):
            if not cell.is_spanned:
                cells.append(dict(row=r,col=c,rows=cell.span_height,cols=cell.span_width,text=cell.text))
    return dict(rows=len(table.rows),cols=len(table.columns),cells=cells,
                widths=[c.width.pt for c in table.columns])


@lru_cache(maxsize=32)
def _font(path,pt):
    return ImageFont.truetype(path,round(pt*2))


def height(text,width,pt,font_path):
    lines=wrap(text,_font(font_path,pt),width*2*.96,minimum_tail_em=0,protected_terms=())
    return max(1,len(lines))*pt*1.38


def plan(contents, style):
    grid=contents["grid"]
    width=style["width"]-2*style["margin"]
    weights=grid["widths"]
    if len(weights)!=grid["cols"] or min(weights)<=0:
        raise ValueError("invalid column widths")
    widths=[width*v/sum(weights) for v in weights]
    for index,minimum in style.get("column_minima",{}).items():
        index=int(index)
        if not 0<=index<len(widths) or not 0<minimum<width:
            raise ValueError("invalid column minimum")
    minima=[style.get("column_minima",{}).get(str(i),0) for i in range(len(widths))]
    if sum(minima)>=width:
        raise ValueError("column minima exhaust table width")
    fixed=set()
    while True:
        remaining=width-sum(minima[i] for i in fixed)
        weight=sum(v for i,v in enumerate(weights) if i not in fixed)
        widths=[minima[i] if i in fixed else remaining*v/weight for i,v in enumerate(weights)]
        small={i for i,v in enumerate(widths) if i not in fixed and v<minima[i]}
        if not small:break
        fixed.update(small)
    heights=[style["row_min"]]*grid["rows"]
    occupied=set()
    for cell in sorted(grid["cells"],key=lambda c:c["rows"]):
        r,c,rs,cs=(cell[k] for k in ("row","col","rows","cols"))
        if min(r,c)<0 or min(rs,cs)<1 or r+rs>grid["rows"] or c+cs>grid["cols"]:
            raise ValueError("cell outside grid")
        area={(i,j) for i in range(r,r+rs) for j in range(c,c+cs)}
        if occupied & area:
            raise ValueError("overlapping cells")
        occupied.update(area)
        font=style["bold"] if r<style["headers"] else style["regular"]
        need=height(cell["text"],sum(widths[c:c+cs])-2*style["cell_x"],style["cell_pt"],font)+2*style["cell_y"]
        heights[r+rs-1]+=max(0,need-sum(heights[r:r+rs]))
    if len(occupied)!=grid["rows"]*grid["cols"]:
        raise ValueError("incomplete table")
    top=style["top"];blocks={}
    for role in ("title","caption","table","conclusion"):
        if role=="table":
            h=sum(heights)
        else:
            h=height(contents[role],width-6,style[role+"_pt"],style["bold"] if role in ("title","caption") else style["regular"])+6
        blocks[role]=[style["margin"],top,width,h]
        top+=h+style["gaps"][role]
    if top>style["footer_y"]-style["footer_gap"]:
        raise ValueError(f"content ends at {top:.1f} pt; footer starts at {style['footer_y']:.1f} pt")
    return dict(blocks=blocks,widths=widths,heights=heights)


def _text(frame,text,size,family,bold,hue,align):
    frame.clear();frame.word_wrap=True;frame.auto_size=MSO_AUTO_SIZE.NONE
    for i,part in enumerate(text.split('\n')):
        p=frame.add_paragraph() if i else frame.paragraphs[0]
        p.alignment=align;p.line_spacing=1.0;p.space_before=Pt(0);p.space_after=Pt(0)
        run=p.add_run();run.text=part;run.font.size=Pt(size);run.font.bold=bold
        run.font.name=family;run.font.color.rgb=RGBColor.from_string(hue)
        east=OxmlElement('a:ea');east.set('typeface',family);run._r.get_or_add_rPr().append(east)


def write(slide,contents,style,layout):
    sh=slide.shapes
    for role in ('title','caption','conclusion','note','folio'):
        if role in ('note','folio'):
            x=style["margin"] if role=="note" else style["width"]-style["margin"]-50
            box=(x,style["footer_y"],style["width"]-2*style["margin"]-60 if role=="note" else 50,19)
        else:
            box=layout['blocks'][role]
        shape=sh.add_textbox(*(Pt(v) for v in box));shape.name=role
        tf=shape.text_frame;tf.margin_left=tf.margin_right=Pt(2);tf.margin_top=tf.margin_bottom=Pt(1)
        _text(tf,contents[role],style.get(role+"_pt",9),style['family'],role in ('title','caption'),
              '177673' if role=='caption' else '18363B',PP_ALIGN.RIGHT if role=='folio' else PP_ALIGN.LEFT)
    grid=contents['grid']
    frame=sh.add_table(grid['rows'],grid['cols'],*(Pt(v) for v in layout['blocks']['table']));frame.name='table'
    t=frame.table;t.first_row=False;t.horz_banding=False
    for col,width in zip(t.columns,layout['widths']):col.width=Pt(width)
    for row,h in zip(t.rows,layout['heights']):row.height=Pt(h)
    for spec in grid['cells']:
        r,c,rs,cs=(spec[k] for k in ('row','col','rows','cols'))
        cell=t.cell(r,c)
        if (rs,cs)!=(1,1):cell.merge(t.cell(r+rs-1,c+cs-1))
        head=r<style['headers'];cell.fill.solid()
        cell.fill.fore_color.rgb=RGBColor.from_string(('165A60' if r==0 else 'CDE3DF') if head else ('F0F5F3' if r%2==0 else 'FFFFFF'))
        cell.margin_left=cell.margin_right=Pt(style['cell_x']);cell.margin_top=cell.margin_bottom=Pt(style['cell_y'])
        if not head:
            tc=cell._tc.get_or_add_tcPr()
            for side in ("L","R","T","B"):
                edge=OxmlElement("a:ln"+side);edge.set("w","6350")
                fill=OxmlElement("a:solidFill");color=OxmlElement("a:srgbClr");color.set("val","D5E2DF")
                fill.append(color);edge.append(fill);tc.append(edge)
        cell.vertical_anchor=MSO_ANCHOR.MIDDLE
        _text(cell.text_frame,spec['text'],style['cell_pt'],style['family'],head,'FFFFFF' if r==0 else '18363B',PP_ALIGN.CENTER)
    return frame
