"""Measure Art's expression parameters and create editable PowerPoint objects."""

from math import isfinite
from string import hexdigits

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from .native_components import join_rectangles
from .native_details import cubic_shape, metric_panel
from .table_page import _text, height


SIDES = {'left', 'right', 'top', 'bottom'}
INK = '163B40'
ACCENT = '167A75'
PART_COLORS = ('CBE4E0', 'E0EDD2', 'F7E6C4', 'DCE9F6')


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _name(value):
    return isinstance(value, str) and value.strip() == value and bool(value) and '/' not in value


def _ids(rows):
    _check(isinstance(rows, list) and rows, 'An expression requires a nonempty list of identified objects')
    names = [item['id'] for item in rows]
    _check(all(_name(name) for name in names) and len(names) == len(set(names)),
           'Object IDs must be nonempty, unique and contain no slash')
    return set(names)


def _box(parent, relative):
    _check(isinstance(relative, (list, tuple)) and len(relative) == 4 and all(map(_number, relative)),
           'A box requires four finite coordinates')
    x, y, w, h = relative
    _check(min(x, y) >= 0 and min(w, h) > 0 and x + w <= 1.000000001 and y + h <= 1.000000001,
           'A positive box in relative coordinates must fit its parent')
    left, top, width, height = parent
    return [left + x * width, top + y * height, w * width, h * height]


def _rating_text(row):
    if row['value'] is None:
        return row.get('value_label', '未评估')
    return row.get('value_label', f'{row["value"]:.0%}')


def _plan_ratings(data, area, style):
    rows = data['items']
    _ids(rows)
    for row in rows:
        v = row['value']
        _check(v is None or (_number(v) and 0 <= v <= 1), 'Rating values must be null or between zero and one')
        _check(isinstance(row['label'], str) and isinstance(_rating_text(row), str),
               'Ratings require text labels')
    orientation = data.get('orientation', 'vertical')
    _check(orientation in ('vertical', 'horizontal'), 'Unknown rating orientation')
    size = style['node_pt']
    count = len(rows)
    left, top, width, available = area
    boxes = {}
    if orientation == 'vertical':
        step = available / count
        d = min(24, step - 8)
        label_width = 0.52 * width
        value_width = width - label_width - d - 20
        _check(d >= 12 and value_width >= 30, 'Rating rows do not fit the Art region')
        for i, row in enumerate(rows):
            y = top + i * step
            _check(height(row['label'], label_width - 12, size, style['font']) <= step - 6 and
                   height(_rating_text(row), value_width - 12, size, style['font']) <= step - 6,
                   f'Rating row {row["id"]} needs more room')
            boxes[row['id']] = {'label': [left, y, label_width, step],
                                'mark': [left + label_width + 8, y + (step - d) / 2, d, d],
                                'value': [left + label_width + d + 16, y, value_width, step]}
    else:
        step = width / count
        d = min(32, step - 8, available * .32)
        label_h = (available - d - 12) / 2
        _check(d >= 12 and label_h > size and step >= 36, 'Rating columns do not fit the Art region')
        for i, row in enumerate(rows):
            x = left + i * step
            _check(max(height(text, step - 16, size, style['font'])
                       for text in (row['label'], _rating_text(row))) <= label_h - 6,
                   f'Rating column {row["id"]} needs more room')
            boxes[row['id']] = {'label': [x + 3, top, step - 6, label_h],
                                'mark': [x + (step - d) / 2, top + label_h + 6, d, d],
                                'value': [x + 3, top + label_h + d + 12, step - 6, label_h]}
    return boxes


def _plan_relations(data, area, style):
    nodes, edges = data['nodes'], data['edges']
    ids = _ids(nodes)
    if edges:
        _ids(edges)
    boxes = {}
    for node in nodes:
        box = _box(area, node['box'])
        label = node['label']
        _check(isinstance(label, str) and box[2] >= 22 and box[3] >= 18,
               'Relation nodes require editable text and a visible box')
        _check(height(label, box[2] - 12, style['node_pt'], style['font']) <= box[3] - 6,
               f'Node {node["id"]} needs more room')
        boxes[node['id']] = box
    for edge in edges:
        _check(edge['start'] != edge['end'] and {edge['start'], edge['end']} <= ids,
               'A relation must connect two distinct declared nodes')
        _check({edge['start_side'], edge['end_side']} <= SIDES, 'A relation requires two valid connection sides')
        _check(edge.get('route', 'straight') in ('straight', 'elbow'), 'Unknown connector route')
        _check(type(edge.get('arrow', True)) is bool, 'Connector arrow flag must be boolean')
    return boxes


def _plan_assembly(data, area, style):
    parts = data['parts']
    _ids(parts)
    rows, cols = data['rows'], data['columns']
    _check(type(rows) is int and type(cols) is int and rows > 0 and cols > 0 and rows * cols == len(parts),
           'Assembly rows and columns must match the number of pieces')
    depth = data.get('join_depth', .16)
    _check(_number(depth) and 0 <= depth <= .25, 'Assembly join_depth must be between zero and 0.25')
    used = set()
    _, _, width, available = area
    w, h = width / cols, available / rows
    _check(min(w, h) >= 35, 'Assembly pieces do not fit the Art region')
    for part in parts:
        r, c = part['row'], part['column']
        _check(type(r) is int and type(c) is int and 0 <= r < rows and 0 <= c < cols and (r, c) not in used,
               'Assembly slots must be unique and within the grid')
        used.add((r, c))
        paint = part.get('fill')
        _check(paint is None or (isinstance(paint, str) and len(paint) == 6 and all(v in hexdigits for v in paint)),
               'An assembly fill must be a six-digit RGB color')
        _check(isinstance(part['label'], str) and
               height(part['label'], w - 14, style['node_pt'], style['font']) <= h - 14,
               f'Assembly label {part["id"]} needs more room')
    return [int(Pt(v)) for v in area]


def _plan_chart(data, area, style):
    categories, values = data['categories'], data['values']
    _check(isinstance(categories, list) and len(categories) >= 2 and len(categories) == len(values)
           and all(isinstance(x, str) for x in categories) and len(set(categories)) == len(categories)
           and all(v is None or _number(v) for v in values), 'A chart needs unique labels and finite or null values')
    _check(data['chart_kind'] in ('line', 'column') and isinstance(data['series'], str),
           'A chart needs a series name and a supported chart kind')
    _check(area[2] / len(categories) >= 28 and area[3] >= 72, 'Chart labels need a larger Art region')
    return area


def _plan_table(data, area, style):
    header, rows = data['header'], data['rows']
    _check(isinstance(header, list) and header and isinstance(rows, list) and rows and
           all(isinstance(row, list) and len(row) == len(header) for row in rows) and
           all(isinstance(cell, str) for row in (header, *rows) for cell in row),
           'A table needs a header and rectangular text rows')
    width, height_pt = area[2:]
    step = height_pt / (len(rows) + 1)
    col = width / len(header)
    _check(col > 26 and step >= style['node_pt'] + 6 and all(
        height(cell, col - 7, style['node_pt'], style['font']) <= step - 5
        for row in (header, *rows) for cell in row), 'Table cells need a larger Art region')
    return area


def _box_units(box):
    return [Pt(v) for v in box]


def _paint(shape, fill, outline=None):
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(fill)
    for effect in shape._element.xpath('./p:style/a:effectRef'):
        effect.set('idx', '0')
    if outline is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = RGBColor.from_string(outline)
        shape.line.width = Pt(.8)
    return shape


def _label(shape, label, style, *, center=False):
    tf = shape.text_frame
    tf.margin_left = tf.margin_right = Pt(5 if center else 6)
    tf.margin_top = tf.margin_bottom = Pt(3)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    _text(tf, label, style['node_pt'], style['family'], False, INK,
          PP_ALIGN.CENTER if center else PP_ALIGN.LEFT)
    return shape


def _object(shape, name):
    shape.name = name
    return {'name': name, 'shape_id': shape.shape_id, 'type': shape.shape_type.name}


def _write_ratings(shapes, data, boxes, style, prefix):
    result = {}
    center = data.get('orientation', 'vertical') == 'horizontal'
    for item in data['items']:
        ident = item['id']
        view = boxes[ident]
        mark_box = _box_units(view['mark'])
        base = shapes.add_shape(MSO_SHAPE.OVAL, *mark_box)
        base = _paint(base, 'FFFFFF', ACCENT)
        value = item['value']
        marker = shapes.add_shape(MSO_SHAPE.OVAL if value == 1 else MSO_SHAPE.PIE, *mark_box)
        if value is None or value == 0:
            marker.fill.background()
            marker.line.fill.background()
        else:
            _paint(marker, ACCENT)
            if value < 1:
                # In python-pptx an adjustment of 216 is 360 degrees.
                marker.adjustments[0] = 162
                marker.adjustments[1] = (162 + 216 * value) % 216
        group = shapes.add_group_shape([base, marker])
        result[ident] = {
            'mark': _object(group, f'{prefix}/{ident}/mark'),
            'outline': _object(base, f'{prefix}/{ident}/outline'),
            'fill': _object(marker, f'{prefix}/{ident}/fill'),
            'label': _object(_label(shapes.add_textbox(*_box_units(view['label'])), item['label'], style,
                                    center=center), f'{prefix}/{ident}/label'),
            'value': _object(_label(shapes.add_textbox(*_box_units(view['value'])), _rating_text(item), style,
                                    center=center), f'{prefix}/{ident}/value'),
        }
    return result


def _write_relations(shapes, data, boxes, style, prefix):
    nodes = {}
    result = {'nodes': {}, 'edges': {}}
    for item in data['nodes']:
        ident = item['id']
        shape = shapes.add_shape(MSO_SHAPE.RECTANGLE, *_box_units(boxes[ident]))
        nodes[ident] = _label(_paint(shape, 'E4F0EE', '8AB2AE'), item['label'], style, center=True)
        result['nodes'][ident] = _object(shape, f'{prefix}/node/{ident}')
    for edge in data['edges']:
        tag = f'{prefix}/edge/{edge["id"]}'
        binding = {'start_object_id': edge['start'], 'end_object_id': edge['end'], 'connector_id': tag}
        shape = join_rectangles(shapes, binding, nodes, start_side=edge['start_side'],
                                end_side=edge['end_side'], arrow=edge.get('arrow', True),
                                route=(MSO_CONNECTOR.ELBOW if edge.get('route') == 'elbow'
                                       else MSO_CONNECTOR.STRAIGHT))
        shape.line.color.rgb = RGBColor.from_string(ACCENT)
        shape.line.width = Pt(1.5)
        result['edges'][edge['id']] = {**_object(shape, tag), 'start': edge['start'], 'end': edge['end']}
    return result


def _shared_edge(a, b, amplitude, *, horizontal):
    """One canonical curve per grid edge. The neighboring part reverses it."""
    def point(fraction, bulge):
        x = round(a[0] + fraction * (b[0] - a[0]))
        y = round(a[1] + fraction * (b[1] - a[1]))
        offset = round(amplitude * bulge)
        return (x, y + offset) if horizontal else (x + offset, y)

    if not amplitude:
        return [(a, point(1/3, 0), point(2/3, 0), b)]
    return [(a, point(.10, 0), point(.20, 0), point(.30, 0)),
            (point(.30, 0), point(.41, 0), point(.34, 1), point(.50, 1)),
            (point(.50, 1), point(.66, 1), point(.59, 0), point(.70, 0)),
            (point(.70, 0), point(.80, 0), point(.90, 0), b)]


def _reverse(curves):
    return [c[::-1] for c in curves[::-1]]


def _write_assembly(shapes, data, area, style, prefix):
    left, top, width, height_pt = area
    rows, cols = data['rows'], data['columns']
    x = [left + round(width * i / cols) for i in range(cols + 1)]
    y = [top + round(height_pt * i / rows) for i in range(rows + 1)]
    amplitude = round(min(width / cols, height_pt / rows) * data.get('join_depth', .16))
    h = {(r, c): _shared_edge((x[c], y[r]), (x[c+1], y[r]),
                             amplitude * (-1 if (r+c) % 2 else 1) if 0 < r < rows else 0,
                             horizontal=True) for r in range(rows+1) for c in range(cols)}
    v = {(r, c): _shared_edge((x[c], y[r]), (x[c], y[r+1]),
                             amplitude * (-1 if (r+c) % 2 else 1) if 0 < c < cols else 0,
                             horizontal=False) for r in range(rows) for c in range(cols+1)}
    result = {}
    for part in data['parts']:
        r, c, ident = part['row'], part['column'], part['id']
        outline = h[r, c] + v[r, c+1] + _reverse(h[r+1, c]) + _reverse(v[r, c])
        left, top = x[c] - amplitude, y[r] - amplitude
        width, tall = x[c+1] - x[c] + 2 * amplitude, y[r+1] - y[r] + 2 * amplitude
        scale = (width, tall)
        local = lambda pt: (pt[0] - left, pt[1] - top)
        segments = [tuple(unit for pt in curve[1:] for unit in local(pt)) for curve in outline]
        shape = cubic_shape(shapes, (left, top, width, tall), viewbox=scale,
                            start=local(outline[0][0]), segments=segments, close=True)
        _paint(shape, part.get('fill') or PART_COLORS[(2*r+c) % len(PART_COLORS)], 'FFFFFF')
        _label(shape, part['label'], style, center=True)
        shape.text_frame.margin_left = shape.text_frame.margin_right = amplitude + Pt(6)
        result[ident] = _object(shape, f'{prefix}/{ident}')
    return result


def _write_chart(shapes, data, area, style, prefix):
    chart = metric_panel(shapes, _box_units(area), data['categories'], data['series'],
                         data['values'], kind=data['chart_kind'])
    chart.font.name = style['family']
    chart.font.size = Pt(style['node_pt'])
    return _object(shapes[-1], prefix)


def _write_table(shapes, data, area, style, prefix):
    rows = [data['header'], *data['rows']]
    frame = shapes.add_table(len(rows), len(rows[0]), *_box_units(area))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            cell = frame.table.cell(i, j)
            cell.margin_left = cell.margin_right = Pt(4)
            cell.margin_top = cell.margin_bottom = Pt(2)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string('D5E9E5' if i == 0 else
                                                            ('F1F6F5' if i % 2 else 'FFFFFF'))
            _text(cell.text_frame, text, style['node_pt'], style['family'], i == 0, INK, PP_ALIGN.LEFT)
    return _object(frame, prefix)


EXPRESSIONS = {'ratings': (_plan_ratings, _write_ratings),
               'relations': (_plan_relations, _write_relations),
               'assembly': (_plan_assembly, _write_assembly),
               'data-chart': (_plan_chart, _write_chart),
               'data-table': (_plan_table, _write_table)}


def measure(expressions, body, style):
    _ids(expressions)
    plans = {}
    for item in expressions:
        kind = item['kind']
        _check(kind in EXPRESSIONS, f'Unknown expression family {kind}')
        area = _box(body, item.get('region', [0, 0, 1, 1]))
        plans[item['id']] = EXPRESSIONS[kind][0](item, area, style)
    return plans


def write(shapes, expressions, plans, style):
    result = {}
    for item in expressions:
        ident = item['id']
        result[ident] = EXPRESSIONS[item['kind']][1](
            shapes, item, plans[ident], style, f'expression/{ident}')
    return result
