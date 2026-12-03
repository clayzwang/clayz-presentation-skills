#!/usr/bin/env python3
"""Verify that content-page Storylines stay independent in the actual PPTX."""

import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import xml.etree.ElementTree as ET
from zipfile import ZipFile


NS = {
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}


def native_pages(archive):
    presentation = ET.fromstring(archive.read('ppt/presentation.xml'))
    rels = ET.fromstring(archive.read('ppt/_rels/presentation.xml.rels'))
    targets = {rel.attrib['Id']: rel.attrib['Target'] for rel in rels if rel.get('TargetMode') != 'External'}
    for slide in presentation.findall('p:sldIdLst/p:sldId', NS):
        target = targets[slide.attrib[f"{{{NS['r']}}}id"]]
        path = target[1:] if target.startswith('/') else posixpath.normpath(posixpath.join('ppt', target))
        if not path.startswith('ppt/slides/'):
            raise ValueError('Unexpected native slide part')
        yield ET.fromstring(archive.read(path))


def native_objects(tree, project_y):
    for element in tree:
        tag = element.tag.rsplit('}', 1)[-1]
        prop = element.find('./*/p:cNvPr', NS)
        if prop is None:
            continue
        coord = next((node for path in ('p:spPr/a:xfrm', 'p:grpSpPr/a:xfrm', 'p:xfrm')
                      if (node := element.find(path, NS)) is not None), None)
        offset = coord.find('a:off', NS) if coord is not None else None
        extent = coord.find('a:ext', NS) if coord is not None else None
        bounds = None
        if offset is not None and extent is not None and int(coord.get('rot', '0')) % 21600000 == 0:
            top, height = int(offset.attrib['y']), int(extent.attrib['cy'])
            bounds = tuple(sorted((project_y(top), project_y(top + height))))
        yield int(prop.attrib['id']), (element, tag, bounds)
        if tag == 'grpSp':
            child_offset = coord.find('a:chOff', NS) if coord is not None else None
            child_extent = coord.find('a:chExt', NS) if coord is not None else None
            if bounds is None or child_offset is None or child_extent is None or not int(child_extent.attrib['cy']):
                yield from native_objects(element, lambda _y: float('nan'))
            else:
                child_top, child_height = int(child_offset.attrib['y']), int(child_extent.attrib['cy'])
                flipped = coord.get('flipV') in ('1', 'true')

                def child_y(y):
                    ratio = (y - child_top) / child_height
                    return project_y(top + height * (1 - ratio if flipped else ratio))

                yield from native_objects(element, child_y)


def shape_ids(refs):
    return {row['native_object_id'] for row in (refs if isinstance(refs, list) else [refs])}


def read_title(shapes):
    text = []
    bottom = 0
    for element, kind, bounds in shapes:
        if kind != 'sp' or bounds is None or not bounds[1] > bounds[0] >= 0:
            raise ValueError('The Native Storyline needs independently positioned text')
        text.extend(item.text or '' for item in element.findall('.//a:t', NS))
        bottom = max(bottom, bounds[1])
    return ''.join(''.join(text).split()), bottom


def verify_copy(graph):
    """Retain body-to-Storyline support in the semantic graph."""
    evidence = {}
    for page in graph['pages']:
        if page['role'] != 'content':
            continue
        story = page['storyline_id']
        other_nodes = set(page['node_ids']) - {story}
        supporting = [
            edge['id'] for edge in graph['connections']
            if story in (ends := set(edge['sources'] + edge['targets'])) and ends & other_nodes
        ]
        if not supporting:
            raise ValueError(f"{page['id']} Copy graph lacks a same-page Storyline support relation")
        evidence[page['id']] = {'storyline_id': story, 'supporting_edge_ids': supporting}
    return evidence


def connector_geometry(shape):
    element, kind, _bounds = shape
    preset = element.find('p:spPr/a:prstGeom', NS)
    geometry = preset.get('prst', '').lower() if preset is not None else ''
    return kind == 'cxnSp' or 'connector' in geometry or 'arrow' in geometry or geometry in ('line', 'lineinv')


def verify(graph, design, source):
    pages = graph['pages']
    if [row['id'] for row in pages] != [row['slide_id'] for row in design['slides']]:
        raise ValueError('Copy and Art page order differ')
    edges = {row['id']: row for row in graph['connections']}
    nodes = {row['id']: row for row in graph['nodes']}
    supporting = verify_copy(graph)
    results = []
    with ZipFile(source) as archive:
        for page, art, slide in zip(pages, design['slides'], native_pages(archive), strict=True):
            if page['role'] != 'content':
                continue
            page_id = page['id']
            story = page['storyline_id']
            other_nodes = set(page['node_ids']) - {story}
            tree = slide.find('p:cSld/p:spTree', NS)
            items = list(native_objects(tree, lambda y: y))
            objects = dict(items)
            if len(objects) != len(items):
                raise ValueError(f'{page_id} duplicate native object ID')
            mapped = art['copy_unit_map']
            title_refs = mapped[story] if isinstance(mapped[story], list) else [mapped[story]]
            title_ids = [ref['native_object_id'] for ref in title_refs]
            if not title_ids or len(set(title_ids)) != len(title_ids):
                raise ValueError(f'{page_id} lacks an independently mapped native Storyline')
            title_text, title_bottom = read_title(objects[identity] for identity in title_ids)
            if title_text != ''.join(nodes[story]['text'].split()):
                raise ValueError(f'{page_id} native Storyline text differs from the separate Copy heading')

            def below_title(identity):
                bounds = objects[identity][2]
                return bounds is not None and bounds[0] >= title_bottom

            body_ids = {identity for node in other_nodes if node in mapped for identity in shape_ids(mapped[node])}
            if not body_ids or any(not below_title(identity) for identity in body_ids):
                raise ValueError(f'{page_id} mapped Copy body overlaps or precedes its independent Storyline')

            drawn_ids = set()
            supporting_groups = []
            for binding in art['medium_execution_contract']['edge_bindings']:
                geometry = set(binding.get('native_geometry_ids', []))
                if not geometry:
                    continue
                if any(not below_title(identity) for identity in geometry):
                    raise ValueError(f'{page_id} visible body relation enters the Storyline region')
                ends = binding['source_objects'] + binding['target_objects']
                edge = edges[binding['copy_edge_id']]
                if any(connector_geometry(objects[identity]) for identity in geometry):
                    if (story in edge['sources'] + edge['targets']
                            or any(ref['slide_id'] != page_id or ref['native_object_id'] not in body_ids for ref in ends)):
                        raise ValueError(f'{page_id} visible connection uses a Storyline or a non-body endpoint')
                elif binding['copy_edge_id'] in supporting[page_id]['supporting_edge_ids']:
                    supporting_groups.append(binding['copy_edge_id'])
                drawn_ids.update(geometry)

            attached = []
            unbound = []
            for identity, (element, kind, _bounds) in objects.items():
                if kind != 'cxnSp':
                    continue
                endpoints = {int(ref.attrib['id']) for spot in ('stCxn', 'endCxn')
                             for ref in element.findall(f'p:nvCxnSpPr/p:cNvCxnSpPr/a:{spot}', NS)}
                if endpoints and (not endpoints <= body_ids or not below_title(identity)):
                    raise ValueError(f'{page_id} native connector attaches to the Storyline or an unmapped substitute')
                if endpoints:
                    attached.append(identity)
                if identity not in drawn_ids and not endpoints:
                    arrow_ends = [node for end in ('headEnd', 'tailEnd')
                                  for node in element.findall(f'p:spPr/a:ln/a:{end}', NS)
                                  if node.get('type', 'none') != 'none']
                    if arrow_ends:
                        raise ValueError(f'{page_id} native directional connector lacks mapped body relation evidence')
                    unbound.append(identity)
            results.append({'page_id': page_id, 'storyline_object_ids': title_ids,
                            'body_object_ids': sorted(body_ids), 'relation_geometry_ids': sorted(drawn_ids),
                            'storyline_supporting_body_groupings': supporting_groups,
                            'body_connector_ids': attached, 'unbound_connectors_for_visual_review': unbound})
    return {'status': 'verified', 'pptx_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
            'content_pages': results,
            'scope': 'Copy mappings, XML positions and attachment IDs. Page rendering establishes visible intent '
                     'of unbound lines and whether spatial grouping conveys the intended business relations.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('graph', type=Path)
    parser.add_argument('design', type=Path)
    parser.add_argument('pptx', type=Path)
    args = parser.parse_args()
    result = verify(json.loads(args.graph.read_bytes()), json.loads(args.design.read_bytes()), args.pptx)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
