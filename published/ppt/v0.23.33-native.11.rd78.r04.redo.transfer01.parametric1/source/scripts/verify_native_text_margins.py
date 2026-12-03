#!/usr/bin/env python3
"""Compare planned insets with stored native text-frame or table-cell margins."""

import argparse
import json
from math import isfinite
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.verify_heading_clearance import NS, native_inventory, top_level_shape

SIDES = ('left', 'top', 'right', 'bottom')
EMU_PER_INCH = 914400


def inspect_insets(shape, horizontal_inch, vertical_inch, cell=None):
    values = (horizontal_inch, vertical_inch)
    if any(not isfinite(value) or value < 0 for value in values):
        raise ValueError('Planned insets must be finite and nonnegative')
    expected = dict(zip(SIDES, (round(value * EMU_PER_INCH) for value in values * 2), strict=True))
    if cell is None:
        if shape.tag != f"{{{NS['p']}}}sp":
            raise ValueError('A native text shape or an explicit native table cell is required')
        properties = shape.find('p:txBody/a:bodyPr', NS)
        names = ('lIns', 'tIns', 'rIns', 'bIns')
    else:
        row, column = cell
        tables = shape.findall('./a:graphic/a:graphicData/a:tbl', NS)
        if len(tables) != 1 or min(row, column) < 0:
            raise ValueError('A nonnegative row and column in one native table are required')
        rows = tables[0].findall('./a:tr', NS)
        cells = rows[row].findall('./a:tc', NS) if row < len(rows) else []
        if column >= len(cells):
            raise ValueError('The requested native table cell does not exist')
        properties = cells[column].find('./a:tcPr', NS)
        names = ('marL', 'marT', 'marR', 'marB')
    stored = {
        side: int(properties.attrib[name]) if properties is not None and name in properties.attrib else None
        for side, name in zip(SIDES, names, strict=True)
    }
    unresolved = [side for side in SIDES if stored[side] is None]
    unequal = [side for side in SIDES if stored[side] is not None and stored[side] != expected[side]]
    status = 'mismatch' if unequal else ('unobserved' if unresolved else 'measured-match')
    return {'status': status, 'planned_emu': expected, 'stored_emu': stored,
            'unequal_sides': unequal, 'unresolved_sides': unresolved,
            'scope': 'Explicit PPTX attributes only. Missing or inherited values and actual rendered capacity need separate observation.'}


def verify(pptx, page, object_id, horizontal_inch, vertical_inch, cell=None):
    slides = native_inventory(pptx)
    if not 1 <= page <= len(slides):
        raise ValueError('A valid physical PPTX page is required')
    with ZipFile(pptx) as archive:
        slide = ET.fromstring(archive.read(slides[page - 1]['member']))
    shape = top_level_shape(slide.find('p:cSld/p:spTree', NS), object_id)
    return {'page': page, 'object_id': object_id, 'cell_zero_based': cell,
            **inspect_insets(shape, horizontal_inch, vertical_inch, cell)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx', type=Path)
    parser.add_argument('page', type=int, help='Physical slide number starting at one')
    parser.add_argument('object_id', type=int)
    parser.add_argument('horizontal_inch', type=float)
    parser.add_argument('vertical_inch', type=float)
    parser.add_argument('--cell', nargs=2, type=int, metavar=('ROW', 'COLUMN'))
    args = parser.parse_args()
    print(json.dumps(verify(args.pptx, args.page, args.object_id, args.horizontal_inch,
                            args.vertical_inch, args.cell), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
