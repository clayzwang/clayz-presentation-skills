#!/usr/bin/env python3
"""Locate measured text and a nominated separator on an already rendered page."""

import argparse
import json
from pathlib import Path
import sys
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packages.workflow3.technical import NS, native_inventory


def normalized(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def heading_words(page, heading):
    words = []
    text = ''
    for word in page.findall('.//{*}word'):
        value = normalized(''.join(word.itertext()))
        if value:
            first = len(text)
            text += value
            words.append((first, len(text), word))
    start = text.find(heading)
    if not heading or start < 0 or text.find(heading, start + 1) >= 0:
        raise ValueError('The native heading must match one measured text occurrence on the actual PDF page')
    end = start + len(heading)
    return [word for low, high, word in words if low < end and high > start]


def top_level_shape(tree, identifier):
    for shape in tree:
        property_id = shape.find('./*/p:cNvPr', NS)
        if property_id is not None and property_id.get('id') == str(identifier):
            return shape
    raise ValueError(f'Native top-level object {identifier} was not found on this page')


def verify(presentation, measured_text, page_number, heading_id, separator_id):
    slides = native_inventory(presentation)
    pages = ET.parse(measured_text).getroot().findall('.//{*}page')
    if len(slides) != len(pages) or not 1 <= page_number <= len(slides):
        raise ValueError('The measured PDF and the native presentation need the same valid page order')
    page = pages[page_number - 1]
    with ZipFile(presentation) as archive:
        deck = ET.fromstring(archive.read('ppt/presentation.xml'))
        size = deck.find('p:sldSz', NS)
        if size is None:
            raise ValueError('The native presentation needs an explicit canvas size')
        native = ET.fromstring(archive.read(slides[page_number - 1]['member']))
    tree = native.find('p:cSld/p:spTree', NS)
    heading = top_level_shape(tree, heading_id)
    rule = top_level_shape(tree, separator_id)
    transform = rule.find('p:spPr/a:xfrm', NS)
    if transform is None or int(transform.get('rot', 0)) % 21600000:
        raise ValueError('The current separator must have a measurable unrotated native rectangle or line')
    off, ext = (transform.find(f'a:{item}', NS) for item in ('off', 'ext'))
    width_scale = float(page.attrib['width']) / int(size.attrib['cx'])
    height_scale = float(page.attrib['height']) / int(size.attrib['cy'])
    left, top = float(off.attrib['x']) * width_scale, float(off.attrib['y']) * height_scale
    right = left + float(ext.attrib['cx']) * width_scale
    bottom = top + float(ext.attrib['cy']) * height_scale
    if right < left or bottom < top or (right == left and bottom == top):
        raise ValueError('The current separator must have a measurable horizontal or vertical span')
    if right == left:
        orientation = 'vertical'
    elif bottom == top:
        orientation = 'horizontal'
    else:
        orientation = 'rectangle'
    text = normalized(''.join(node.text or '' for node in heading.findall('.//a:t', NS)))
    words = heading_words(page, text)
    touching = []
    for word in words:
        x0, y0, x1, y1 = (float(word.attrib[name]) for name in ('xMin', 'yMin', 'xMax', 'yMax'))
        if x0 < right and x1 > left and y0 <= bottom and y1 >= top:
            touching.append({'text': ''.join(word.itertext()), 'box': [x0, y0, x1, y1]})
    return {'page': page_number, 'heading_id': heading_id, 'separator_id': separator_id,
            'status': 'overlap-observed' if touching else 'no-measured-overlap',
            'separator_box_pdf_pt': [left, top, right, bottom], 'separator_geometry': orientation,
            'intersecting_pdf_word_boxes': touching,
            'scope': 'Measured PDF word boxes against the named PPTX object transform. The visual stroke and cross-application behavior need separate observations.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx', type=Path)
    parser.add_argument('pdf_bounding_boxes', type=Path, help='Existing pdftotext -bbox-layout XML for this same-source PDF')
    parser.add_argument('page', type=int, help='Physical page number starting at one')
    parser.add_argument('heading_id', type=int)
    parser.add_argument('separator_id', type=int)
    args = parser.parse_args()
    print(json.dumps(verify(args.pptx, args.pdf_bounding_boxes, args.page, args.heading_id, args.separator_id),
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
