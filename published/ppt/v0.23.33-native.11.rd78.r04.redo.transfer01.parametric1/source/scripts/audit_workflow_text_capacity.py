"""Measure matched PDF text against the current editable-slide text frames."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packages.validators.native_glyph_bounds import normalize


PDF = '{http://www.w3.org/1999/xhtml}'
EMU_PER_POINT = 12700


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def union(boxes):
    return [min(box[0] for box in boxes), min(box[1] for box in boxes),
            max(box[2] for box in boxes), max(box[3] for box in boxes)]


def rendered_lines(page):
    coords = ('xMin', 'yMin', 'xMax', 'yMax')
    return [[(normalize(word.text or ''), [float(word.attrib[key]) for key in coords])
             for word in line.iter(PDF + 'word')] for line in page.iter(PDF + 'line')]


def intersects(box, frame):
    return box[2] >= frame[0] and box[0] <= frame[2] and box[3] >= frame[1] and box[1] <= frame[3]


def candidates(text, lines, frame):
    choice = []
    for words in lines:
        for start in range(len(words)):
            token = ''
            for stop in range(start, len(words)):
                token += words[stop][0]
                if not text.startswith(token):
                    break
                if token == text:
                    box = union([word[1] for word in words[start:stop + 1]])
                    if intersects(box, frame):
                        choice.append(box)
                    break
    return choice


def wrapped_candidates(text, lines, frame):
    """Match a complete native text unit across adjacent local PDF lines."""
    local_lines = [[word for word in line if intersects(word[1], frame)] for line in lines]
    choices = []
    for start, line in enumerate(local_lines):
        if not line:
            continue
        words = list(line)
        for following in local_lines[start + 1:]:
            if not following:
                break
            words.extend(following)
            combined = ''.join(word[0] for word in words)
            if not text.startswith(combined):
                break
            if combined == text:
                choices.append(union([word[1] for word in words]))
                break
    return choices


def text_measurement(shape, lines, target):
    x, y, width, height = shape['frame_emu']
    left, top, right, bottom = shape['text_format']['insets_emu']
    frame = [value / EMU_PER_POINT for value in (x + left, y + top, x + width - right, y + height - bottom)]
    inside_width, inside_height = frame[2] - frame[0], frame[3] - frame[1]
    expected = [normalize(text) for text in shape['text_lines'] if normalize(text)]
    matches = [candidates(text, lines, frame) or wrapped_candidates(text, lines, frame)
               for text in expected]
    identity = {key: shape[key] for key in ('name', 'object_id')}
    if min(inside_width, inside_height) <= 0 or not matches or any(len(boxes) != 1 for boxes in matches):
        return {**identity, 'observed': False, 'candidate_counts': [len(boxes) for boxes in matches]}
    box = union([candidate[0] for candidate in matches])
    gaps = [box[0] - frame[0], box[1] - frame[1], frame[2] - box[2], frame[3] - box[3]]
    reserve = [1 - (box[2] - box[0]) / inside_width, 1 - (box[3] - box[1]) / inside_height]
    return {**identity, 'observed': True, 'inner_frame_pt': frame, 'pdf_metric_bbox_pt': box,
            'gaps_left_top_right_bottom_pt': gaps, 'reserve_width_height': reserve,
            'metric_overruns_over_1_pt': [side for side, gap in zip(('left', 'top', 'right', 'bottom'), gaps)
                                          if gap < -1],
            'below_design_reserve': min(reserve) < target}


def measure(pptx, pdf, inventory_path, manifest_path, target):
    inventory = json.loads(inventory_path.read_bytes())
    manifest = json.loads(manifest_path.read_bytes())
    expected = digest(pptx)
    if not 0 <= target < 1 or inventory['pptx']['sha256'] != expected or manifest['pptx']['sha256'] != expected:
        raise ValueError('The current editable PPTX must match both evidence files')
    pdf_sha = digest(pdf)
    if manifest['pdf']['sha256'] != pdf_sha:
        raise ValueError('The PDF must match the current render manifest')
    xml = subprocess.check_output(['pdftotext', '-bbox-layout', str(pdf), '-'])
    pages = list(ET.fromstring(xml).iter(PDF + 'page'))
    slides = inventory['slides_in_design_order']
    if len(slides) != len(pages) or [row['slide_id'] for row in slides] != [row['slide_id'] for row in manifest['slides']]:
        raise ValueError('The measured pages must match the current rendered page sequence')
    rows = []
    for slide, page in zip(slides, pages, strict=True):
        lines = rendered_lines(page)
        rows.append({'slide_id': slide['slide_id'], 'objects': [text_measurement(shape, lines, target) for shape in
                     slide['native_shapes'] if shape.get('editable_text') and shape.get('text_format')]})
    objects = [obj for page in rows for obj in page['objects']]
    observed = [obj for obj in objects if obj['observed']]
    return {'pptx_sha256': expected, 'pdf_sha256': pdf_sha, 'inventory_sha256': digest(inventory_path),
            'render_manifest_sha256': digest(manifest_path), 'reserve_target': target, 'pages': rows,
            'matched': len(observed), 'unresolved': len(objects) - len(observed),
            'overrun_objects': sum(bool(obj['metric_overruns_over_1_pt']) for obj in observed),
            'below_reserve_objects': sum(obj['below_design_reserve'] for obj in observed),
            'scope': 'PDF typographic metrics per shape. Inspect the actual render separately for visible clipping.'}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('pptx', 'pdf', 'inventory', 'render_manifest', 'output'):
        cli.add_argument(arg, type=Path)
    cli.add_argument('--reserve-target', type=float, default=0.1)
    args = cli.parse_args()
    result = measure(args.pptx, args.pdf, args.inventory, args.render_manifest, args.reserve_target)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({key: result[key] for key in ('matched', 'unresolved', 'overrun_objects', 'below_reserve_objects')}))
