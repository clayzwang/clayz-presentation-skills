"""Native geometry, group-aware endpoints and data objects for Art and Output."""
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement


def _child(parent, tag, **attrs):
    element = OxmlElement(tag)
    for name, value in attrs.items():
        element.set(name, str(value))
    parent.append(element)
    return element


def cubic_shape(shapes, box, *, viewbox, start, segments, close=False):
    """Create an editable DrawingML path with cubic control points in local units."""
    width, height = viewbox
    if min(width, height) <= 0 or not segments:
        raise ValueError("positive viewbox and at least one cubic required")
    if len(start) != 2 or any(len(seg) != 6 for seg in segments):
        raise ValueError("expected start (x,y) and cubic (x1,y1,x2,y2,x,y)")
    shape = shapes.add_shape(MSO_SHAPE.RECTANGLE, *box)
    props = shape._element.spPr
    preset = props.find(qn("a:prstGeom"))
    geom = OxmlElement("a:custGeom")
    props.replace(preset, geom)
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        _child(geom, "a:" + tag)
    _child(geom, "a:rect", l="l", t="t", r="r", b="b")
    path = _child(_child(geom, "a:pathLst"), "a:path", w=width, h=height,
                  fill="norm" if close else "none")
    _child(_child(path, "a:moveTo"), "a:pt", x=start[0], y=start[1])
    for segment in segments:
        curve = _child(path, "a:cubicBezTo")
        for x, y in zip(segment[::2], segment[1::2]):
            _child(curve, "a:pt", x=x, y=y)
    if close:
        _child(path, "a:close")
    return shape


def _anchor(node, side, container):
    indices = {"top": 0, "left": 1, "bottom": 2, "right": 3}
    if node.auto_shape_type not in (MSO_SHAPE.RECTANGLE, MSO_SHAPE.DIAMOND):
        raise ValueError("supported outlines are rectangle and diamond")
    def unrotated(xfrm):
        if xfrm is not None and (int(xfrm.get("rot", "0")) or any(
                xfrm.get(k) in ("1", "true") for k in ("flipH", "flipV"))):
            raise ValueError("rotated or flipped endpoints are unsupported")
    unrotated(node._element.spPr.xfrm)
    x, y = {"top": (.5, 0), "left": (0, .5), "bottom": (.5, 1),
            "right": (1, .5)}[side]
    x, y = node.left + x * node.width, node.top + y * node.height
    parent = node._element.getparent()
    while parent is not container:
        if parent.tag != qn("p:grpSp"):
            raise ValueError("connector must belong to a common ancestor")
        xf = parent.grpSpPr.xfrm
        unrotated(xf)
        x = xf.off.x + (x - xf.chOff.x) * xf.ext.cx / xf.chExt.cx
        y = xf.off.y + (y - xf.chOff.y) * xf.ext.cy / xf.chExt.cy
        parent = parent.getparent()
    return int(x), int(y), indices[side]


def join_nodes(shapes, binding, nodes, *, start_side, end_side,
               route=MSO_CONNECTOR.STRAIGHT):
    """Bind a relation to real nodes, including descendants of distinct groups."""
    a, b = (nodes[binding[key]] for key in ("start_object_id", "end_object_id"))
    x, y, i = _anchor(a, start_side, shapes._spTree)
    u, v, j = _anchor(b, end_side, shapes._spTree)
    line = shapes.add_connector(route, x, y, u, v)
    line.name = binding["connector_id"]
    props = line._element.nvCxnSpPr.cNvCxnSpPr
    _child(props, "a:stCxn", id=a.shape_id, idx=i)
    _child(props, "a:endCxn", id=b.shape_id, idx=j)
    _child(line.line._get_or_add_ln(), "a:tailEnd", type="triangle")
    return line


def two_stop_gradient(shape, first, last, angle=0):
    shape.fill.gradient()
    shape.fill.gradient_angle = angle
    stops = shape.fill.gradient_stops
    if len(stops) != 2:
        raise ValueError("expected a fresh two-stop gradient")
    for stop, color in zip(stops, (first, last)):
        stop.color.rgb = RGBColor.from_string(color)


def metric_panel(shapes, box, categories, series_name, values=None, *, kind="column"):
    """No numeric input is required on the masked path. Return a chart or table."""
    if not categories or kind not in ("column", "line"):
        raise ValueError("provide categories and a supported chart type")
    if values is None:
        table = shapes.add_table(2, len(categories), *box).table
        for col, category in enumerate(categories):
            table.cell(0, col).text = category
            table.cell(1, col).text = "x"
        return table
    if len(values) != len(categories):
        raise ValueError("each category requires a value")
    data = CategoryChartData()
    data.categories = categories
    data.add_series(series_name, values)
    chart_type = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED,
                  "line": XL_CHART_TYPE.LINE_MARKERS}[kind]
    chart = shapes.add_chart(chart_type, *box, data).chart
    chart.plots[0].has_data_labels = True
    chart.plots[0].data_labels.show_value = True
    return chart


def merged_headers(table, spans):
    """Merge declared header spans and put text into their origin cell."""
    occupied = set()
    for top, left, bottom, right, text in spans:
        if not (0 <= top <= bottom < len(table.rows) and 0 <= left <= right < len(table.columns)):
            raise ValueError("header span is out of bounds")
        area = {(r, c) for r in range(top, bottom+1) for c in range(left, right+1)}
        if occupied & area or any(table.cell(r, c).text or table.cell(r, c).is_spanned
                                  or table.cell(r, c).is_merge_origin for r, c in area):
            raise ValueError("header spans require distinct empty cells")
        occupied.update(area)
    for top, left, bottom, right, text in spans:
        cell = table.cell(top, left)
        if (top, left) != (bottom, right):
            cell.merge(table.cell(bottom, right))
        cell.text = text


def composition_bar(shapes, box, category, components):
    """Draw one editable 100% bar. Each component supplies (label, amount, hex color)."""
    from math import isfinite
    from pptx.enum.chart import XL_TICK_MARK, XL_TICK_LABEL_POSITION

    components = list(components)
    if len(components) < 2 or not category or min(box[2:]) <= 0:
        raise ValueError("provide a category, positive chart dimensions and at least two parts")
    if any(not name or not isfinite(value) or value < 0 for name, value, _ in components):
        raise ValueError("parts require labels and finite nonnegative amounts")
    if not any(value > 0 for _, value, _ in components):
        raise ValueError("a share requires a positive total")
    colors = [RGBColor.from_string(color) for _, _, color in components]
    data = CategoryChartData()
    data.categories = [category]
    for name, value, _ in components:
        data.add_series(name, [value])
    chart = shapes.add_chart(XL_CHART_TYPE.BAR_STACKED_100, *box, data).chart
    chart.has_title = False
    chart.has_legend = False
    for axis in (chart.category_axis, chart.value_axis):
        axis.visible = False
        axis._element.xpath("./c:delete")[0].set("val", "1")
        axis.major_tick_mark = XL_TICK_MARK.NONE
        axis.minor_tick_mark = XL_TICK_MARK.NONE
        axis.tick_label_position = XL_TICK_LABEL_POSITION.NONE
        axis.format.line.fill.background()
    for ref in chart._chartSpace.xpath(".//c:axId | .//c:crossAx"):
        ref.set("val", str(int(ref.get("val")) % 2**32))
    chart.value_axis.has_major_gridlines = False
    chart.plots[0].gap_width = 0
    area = chart._chartSpace.xpath(".//c:plotArea")[0]
    layout = OxmlElement("c:layout")
    area.insert(0, layout)
    manual = _child(layout, "c:manualLayout")
    for tag, val in (("layoutTarget","inner"), ("xMode","edge"), ("yMode","edge"),
                     ("x","0.01"), ("y","0.12"), ("w","0.98"), ("h","0.76")):
        _child(manual, "c:" + tag, val=val)
    for series, color in zip(chart.series, colors):
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = color
    return chart
