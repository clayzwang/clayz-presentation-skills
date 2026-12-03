#!/usr/bin/env python3
"""Measure a label's placement among nominated, unrotated horizontal connectors."""

import argparse
import json
from math import isclose
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.verify_heading_clearance import NS, heading_words, native_inventory, normalized, top_level_shape


def label_geometry(word_boxes, connectors, assigned_id):
    """Compare drawn segments in PDF points, without inferring their semantics."""
    if not word_boxes or assigned_id not in connectors:
        raise ValueError('Measured label words and the assigned connector are required')
    left = min(box[0] for box in word_boxes)
    top = min(box[1] for box in word_boxes)
    right = max(box[2] for box in word_boxes)
    bottom = max(box[3] for box in word_boxes)
    center_y = (top + bottom) / 2
    distances = {
        identifier: abs(y - center_y)
        for identifier, (x0, x1, y) in connectors.items()
        if x0 < right and x1 > left
    }
    minimum = min(distances.values(), default=float('inf'))
    nearest = [
        identifier for identifier, distance in distances.items()
        if isclose(distance, minimum, rel_tol=0, abs_tol=1e-6)
    ]
    assigned_left, assigned_right, assigned_y = connectors[assigned_id]
    touches = assigned_id in distances and any(
        x0 < assigned_right and x1 > assigned_left and y0 <= assigned_y <= y1
        for x0, y0, x1, y1 in word_boxes
    )
    if assigned_id not in distances:
        status = 'assigned-segment-outside-label-span'
    elif touches:
        status = 'assigned-segment-touches-word'
    elif len(nearest) > 1:
        status = 'ambiguous-proximity'
    elif nearest == [assigned_id]:
        status = 'assigned-segment-nearest'
    else:
        status = 'competing-segment-nearer'
    return {'status': status, 'measured_label_box_pt': [left, top, right, bottom],
            'nearest_connector_ids': nearest, 'center_distances_pt': distances,
            'assigned_segment_touches_word_box': touches}


def object_box(shape, identifier, x_scale, y_scale):
    transform = shape.find('p:spPr/a:xfrm', NS)
    if transform is None or int(transform.get('rot', 0)) % 21600000:
        raise ValueError(f'{identifier} must identify an unrotated top-level native object')
    off, ext = (transform.find(f'a:{name}', NS) for name in ('off', 'ext'))
    if off is None or ext is None:
        raise ValueError(f'{identifier} must have a measured native object transform')
    left, top = int(off.attrib['x']) * x_scale, int(off.attrib['y']) * y_scale
    return left, top, left + int(ext.attrib['cx']) * x_scale, top + int(ext.attrib['cy']) * y_scale


def horizontal_segment(tree, identifier, x_scale, y_scale):
    connector = top_level_shape(tree, identifier)
    if connector.tag != f"{{{NS['p']}}}cxnSp":
        raise ValueError(f'{identifier} must identify a native connector')
    left, top, right, bottom = object_box(connector, identifier, x_scale, y_scale)
    if right <= left or bottom != top:
        raise ValueError(f'{identifier} must have a positive horizontal span and zero height')
    geometry = connector.find('p:spPr/a:prstGeom', NS)
    if geometry is None or geometry.get('prst') != 'line':
        raise ValueError(f'{identifier} must be a straight line connector')
    return left, right, top


def label_boxes(page, shape, position):
    left, top, right, bottom = position
    region = ET.Element('page')
    for word in page.findall('.//{*}word'):
        x0, y0, x1, y1 = (float(word.attrib[key]) for key in ('xMin', 'yMin', 'xMax', 'yMax'))
        if left <= (x0 + x1) / 2 <= right and top <= (y0 + y1) / 2 <= bottom:
            region.append(word)
    text = normalized(''.join(node.text or '' for node in shape.findall('./p:txBody//a:t', NS)))
    words = heading_words(region, text)
    return [tuple(float(word.attrib[key]) for key in ('xMin', 'yMin', 'xMax', 'yMax')) for word in words]


def verify(pptx, measured_pdf_xml, page_number, label_id, connector_id, competing_ids):
    slides = native_inventory(pptx)
    pages = ET.parse(measured_pdf_xml).getroot().findall('.//{*}page')
    if len(slides) != len(pages) or not 1 <= page_number <= len(slides):
        raise ValueError('The measured PDF and actual PPTX need the same valid page order')
    connector_ids = [connector_id, *competing_ids]
    if len(set(connector_ids)) != len(connector_ids):
        raise ValueError('Connector IDs must be distinct')
    page = pages[page_number - 1]
    with ZipFile(pptx) as archive:
        deck = ET.fromstring(archive.read('ppt/presentation.xml'))
        size = deck.find('p:sldSz', NS)
        slide = ET.fromstring(archive.read(slides[page_number - 1]['member']))
    if size is None:
        raise ValueError('The native slide size is required')
    x_scale = float(page.attrib['width']) / int(size.attrib['cx'])
    y_scale = float(page.attrib['height']) / int(size.attrib['cy'])
    tree = slide.find('p:cSld/p:spTree', NS)
    label = top_level_shape(tree, label_id)
    boxes = label_boxes(page, label, object_box(label, label_id, x_scale, y_scale))
    segments = {identifier: horizontal_segment(tree, identifier, x_scale, y_scale)
                for identifier in connector_ids}
    return {'page': page_number, 'label_id': label_id, 'assigned_connector_id': connector_id,
            'connectors_pdf_pt': segments, **label_geometry(boxes, segments, connector_id),
            'scope': 'Measured word boxes and nominated straight native lines on this page. '
                     'Check any other visual competitors separately. Proximity does not establish reader understanding.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx', type=Path)
    parser.add_argument('pdf_bounding_boxes', type=Path, help='Existing pdftotext -bbox-layout XML from the bound same-source PDF')
    parser.add_argument('page', type=int, help='Physical page number starting at one')
    parser.add_argument('label_id', type=int)
    parser.add_argument('assigned_connector_id', type=int)
    parser.add_argument('competing_connector_ids', type=int, nargs='*')
    args = parser.parse_args()
    value = verify(args.pptx, args.pdf_bounding_boxes, args.page, args.label_id,
                   args.assigned_connector_id, args.competing_connector_ids)
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
