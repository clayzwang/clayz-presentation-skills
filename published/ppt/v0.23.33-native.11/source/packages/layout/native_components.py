"""Editable components shared by Art prototypes and Output, using slide-local IDs."""
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt
from .native_text import configure_frame, configure_paragraph


def component_label(shape, paragraphs, *, align, vertical, margins_pt, line_multiple):
    """Author new paragraphs inside their owner. Returns paragraphs for run styling."""
    frame = shape.text_frame
    if frame.text or len(frame.paragraphs) != 1:
        raise ValueError("component_label requires a new, empty text frame")
    paragraphs = list(paragraphs)
    if not paragraphs or not all(isinstance(p, str) for p in paragraphs):
        raise ValueError("supply at least one paragraph of text")
    if line_multiple <= 0:
        raise ValueError("line_multiple must be positive")
    frame.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                             "bottom": MSO_ANCHOR.BOTTOM}[vertical]
    frame.margin_left, frame.margin_top, frame.margin_right, frame.margin_bottom = (
        Pt(value) for value in margins_pt)
    configure_frame(frame, wrap=True)
    for index, text in enumerate(paragraphs):
        paragraph = frame.add_paragraph() if index else frame.paragraphs[0]
        configure_paragraph(paragraph, align=align)
        paragraph.line_spacing = float(line_multiple)
        paragraph.add_run().text = text
    return frame.paragraphs


def join_rectangles(shapes, binding, nodes, *, start_side, end_side,
                    route=MSO_CONNECTOR.STRAIGHT, arrow=True):
    """Draw an Art endpoint binding inside the same slide or group as its nodes."""
    start = nodes[binding["start_object_id"]]
    end = nodes[binding["end_object_id"]]
    sites = {"top": 0, "left": 1, "bottom": 2, "right": 3}
    first, last = sites[start_side], sites[end_side]
    for node in (start, end):
        if node._element.getparent() is not shapes._spTree or node.auto_shape_type != MSO_SHAPE.RECTANGLE:
            raise ValueError("both endpoints must be sibling rectangles of the connector")
    connector = shapes.add_connector(route, 0, 0, 1, 1)
    connector.name = binding["connector_id"]
    connector.begin_connect(start, first)
    connector.end_connect(end, last)
    if arrow:
        marker = OxmlElement("a:tailEnd")
        marker.set("type", "triangle")
        connector.line._get_or_add_ln().append(marker)
    return connector
