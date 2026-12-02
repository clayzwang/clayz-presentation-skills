"""Compare current Copy with the exact native objects registered by Art."""

from decimal import Decimal
from pathlib import Path
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET


NS = {
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
}
NUMERIC = re.compile(r'[+\-−]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?')


def compact(text):
    return re.sub(r'\s+', '', text)


def text_of(node):
    return ''.join(item.text or '' for item in node.findall('.//a:t', NS))


def same_cell(source, shown):
    if type(source) not in (int, float):
        return compact(str(source)) == compact(shown)
    shown = shown.strip()
    return (NUMERIC.fullmatch(shown) is not None
            and Decimal(shown.replace(',', '').replace('−', '-')) == Decimal(str(source)))


def objects(slide):
    result = {}
    for tag, properties in (('sp', 'nvSpPr'), ('graphicFrame', 'nvGraphicFramePr')):
        for node in slide.findall(f'.//p:{tag}', NS):
            item = node.find(f'p:{properties}/p:cNvPr', NS)
            if item is None:
                continue
            key = int(item.get('id')), item.get('name')
            if key in result:
                raise ValueError('duplicate native object identity')
            result[key] = node
    return result


def bound_object(ref, by_id):
    return by_id[(ref['native_object_id'], ref['native_object_name'])]


def verify_matrix(node, refs, by_id):
    table = node['content']
    row_axis, col_axis = table['axes']
    table_ref, = [ref for ref in refs if ref['target_type'] == 'table']
    metadata_ref, = [ref for ref in refs if ref['target_type'] == 'table_metadata']
    matrix = bound_object(table_ref, by_id).find('.//a:tbl', NS)
    if matrix is None:
        raise ValueError('bound editable table is absent')
    rows = [[text_of(cell) for cell in row.findall('a:tc', NS)] for row in matrix.findall('a:tr', NS)]
    nr, nc = len(row_axis['labels']) + 1, len(col_axis['labels']) + 1
    location = table_ref['native_location']
    if (len(rows) != nr or any(len(row) != nc for row in rows)
            or location['range'] != dict(row_start=0, row_end=nr, column_start=0, column_end=nc)):
        raise ValueError('bound native table dimensions differ from Copy')
    if (not all(same_cell(v, actual) for v, actual in zip(
            [row_axis['name'], *col_axis['labels']], rows[0], strict=True))
            or not all(same_cell(v, row[0]) for v, row in zip(row_axis['labels'], rows[1:], strict=True))):
        raise ValueError('bound native table row or column labels differ from Copy')
    if location.get('column_axis_name') != col_axis['name']:
        raise ValueError('bound column axis descriptor differs from Copy')
    metadata = compact(text_of(bound_object(metadata_ref, by_id)))
    if (set(metadata_ref['native_location']['fields']) != {'period', 'unit'}
            or any(compact(table[key]) not in metadata for key in ('period', 'unit'))):
        raise ValueError('bound period or unit is missing from the editable table caption')
    reformats = []
    for i, (expected_row, actual_row) in enumerate(zip(table['values'], rows[1:], strict=True)):
        for j, (expected, actual) in enumerate(zip(expected_row, actual_row[1:], strict=True)):
            if not same_cell(expected, actual):
                raise ValueError(f'bound editable cell ({i}, {j}) differs from Copy')
            if compact(str(expected)) != compact(actual):
                reformats.append({'coordinate': [i, j], 'expected': expected, 'actual': actual})
    return {'axis_descriptor': col_axis['name'], 'native_header': rows[0],
            'visible_period': table['period'], 'visible_unit': table['unit'],
            'cells': (nr - 1) * (nc - 1), 'numeric_display_differences': reformats}


def verify_fragments(expected, refs, by_id):
    cursor = 0
    observed = []
    ordered = sorted(refs, key=lambda ref: ref['native_location']['source_text_range'])
    used = set()
    for ref in ordered:
        start, end = ref['native_location']['source_text_range']
        key = ref['native_object_id'], ref['native_object_name']
        if start != cursor or not start < end <= len(expected) or key in used:
            raise ValueError('bound source ranges overlap, repeat, or leave a gap')
        actual = text_of(bound_object(ref, by_id))
        if compact(actual) != compact(expected[start:end]):
            raise ValueError('bound editable text fragment differs from its Copy range')
        used.add(key)
        observed.append({'object': key[1], 'range': [start, end]})
        cursor = end
    if cursor != len(expected):
        raise ValueError('bound source ranges do not cover Copy')
    return observed


def inspect_fidelity(pptx, graph, design, inventory, model):
    graph_ids = [str(page['id']) for page in graph['pages']]
    if graph_ids != [str(slide['slide_id']) for slide in design['slides']]:
        raise ValueError('current Art design and Copy page order differ')
    nodes = {node['id']: node for node in graph['nodes']}
    evidence = {'tables': [], 'split_text': [], 'legacy_nodes': 0}
    errors = []
    with ZipFile(Path(pptx)) as archive:
        for page, art, current in zip(graph['pages'], design['slides'], inventory, strict=True):
            by_id = objects(ET.fromstring(archive.read(current['member'])))
            text = compact(current['native_text'])
            chart = {compact(v) for v in current['native_chart_values']}
            for nid in page['node_ids']:
                node = nodes[nid]
                refs = art.get('copy_unit_map', {}).get(nid) or []
                refs = [refs] if isinstance(refs, dict) else refs
                table = node['kind'] == 'body' and node['content']['type'] == 'table'
                types = [ref.get('target_type') for ref in refs]
                try:
                    if table and len(node['content']['axes']) == 2 and sorted(types) == ['table', 'table_metadata']:
                        evidence['tables'].append({'page': page['id'], 'node': nid,
                                                   **verify_matrix(node, refs, by_id)})
                        continue
                    if not table and len(refs) > 1 and all(
                            ref.get('target_type') == 'text'
                            and 'source_text_range' in ref.get('native_location', {}) for ref in refs):
                        evidence['split_text'].append({'page': page['id'], 'node': nid,
                                                       'fragments': verify_fragments(model.node_text(node), refs, by_id)})
                        continue
                except (KeyError, TypeError, ValueError) as error:
                    errors.append({'slide_id': page['id'], 'copy_id': nid, 'reason': str(error)})
                    continue
                tokens = model.table_tokens(node) if table else [{'copy_id': nid, 'text': model.node_text(node)}]
                for token in tokens:
                    value = compact(token['text'])
                    if value not in text and value not in chart:
                        errors.append({'slide_id': page['id'], **token})
                evidence['legacy_nodes'] += 1
    return evidence, errors


