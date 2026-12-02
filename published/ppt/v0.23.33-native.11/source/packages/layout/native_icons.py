"""Build grouped, editable icon parts and attach them to a labeled native node."""
from math import isfinite
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE


def attach_icon(shapes, node, design, *, size, inset, gap):
    """Coordinates are percentages of the icon square. Retain node ID for glue."""
    if node._element.getparent() is not shapes._spTree or not node.has_text_frame:
        raise ValueError("the labeled node must belong to the supplied shape collection")
    if size<=0 or min(inset,gap)<0 or size>node.height or size+inset+gap>=node.width:
        raise ValueError("icon must fit the node and leave space for the label")
    palette={key:RGBColor.from_string(value) for key,value in design["palette"].items()}
    parts=design["parts"]
    if not parts or len({part["name"] for part in parts})!=len(parts):
        raise ValueError("icon parts need distinct names")
    for part in parts:
        if part["paint"] not in palette:
            raise ValueError("unknown paint token")
        if "points" in part:
            pts=part["points"]
            if len(pts)<3 or any(len(p)!=2 or any(not 0<=v<=100 for v in p) for p in pts):
                raise ValueError("closed polygon requires normalized vertices")
        else:
            getattr(MSO_SHAPE,part["preset"])
            x,y,w,h=part["box"]
            if not (min(x,y)>=0 and min(w,h)>0 and x+w<=100 and y+h<=100):
                raise ValueError("preset outside the icon square")
        if not isfinite(part.get("rotation",0)):
            raise ValueError("invalid rotation")
    original_index=shapes._spTree.index(node._element)
    icon=shapes.add_group_shape()
    try:
        icon.name=design["name"]
        left=node.left+inset
        top=node.top+(node.height-size)//2
        for part in parts:
            if "points" in part:
                first,*tail=part["points"]
                builder=icon.shapes.build_freeform(*first,scale=size/100)
                builder.add_line_segments(tail,close=True)
                child=builder.convert_to_shape(left,top)
            else:
                x,y,w,h=part["box"]
                child=icon.shapes.add_shape(getattr(MSO_SHAPE,part["preset"]),
                    left+round(x*size/100),top+round(y*size/100),round(w*size/100),round(h*size/100))
            child.name=part["name"]
            child.rotation=part.get("rotation",0)
            child.fill.solid()
            child.fill.fore_color.rgb=palette[part["paint"]]
            child.line.fill.background()
            for ref in child._element.xpath("./p:style/a:effectRef"):
                ref.set("idx","0")
    except Exception:
        shapes._spTree.remove(icon._element)
        raise
    icon._element.recalculate_extents()
    node.text_frame.margin_left=inset+size+gap
    owner=shapes.add_group_shape([node,icon])
    owner.name=node.name+" · 组件"
    shapes._spTree.insert(original_index,owner._element)
    return owner
