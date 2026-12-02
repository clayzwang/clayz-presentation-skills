#!/usr/bin/env python3
"""Check Art reading and relation references against Copy and the actual PPTX."""

import argparse
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packages.workflow3.technical import NS, native_inventory


def page_objects_and_connectors(graph_pages, presentation):
    inventory = native_inventory(presentation)
    if len(graph_pages) != len(inventory):
        raise ValueError('Copy and the actual presentation have different page counts')
    maps = {}
    connectors = {}
    property_tag = '{' + NS['p'] + '}cNvPr'
    with ZipFile(presentation) as archive:
        for page, native in zip(graph_pages, inventory, strict=True):
            source = ET.fromstring(archive.read(native['member']))
            tree = source.find('p:cSld/p:spTree', NS)
            objects = {}
            for element in tree:
                if element.tag.rsplit('}', 1)[-1] not in {'sp', 'grpSp', 'cxnSp', 'pic', 'graphicFrame', 'contentPart'}:
                    continue
                for prop in element.iter(property_tag):
                    identity = int(prop.attrib['id'])
                    if identity in objects:
                        raise ValueError('Duplicate native object ID on the same slide')
                    objects[identity] = prop.attrib['name']
            maps[page['id']] = objects
            connectors[page['id']] = connector_references(tree, objects)
    return maps, connectors


def connector_references(tree, objects):
    observed = []
    for connector in tree.findall('.//p:cxnSp', NS):
        properties = connector.find('p:nvCxnSpPr', NS)
        if properties is None:
            continue
        object_id = int(properties.find('p:cNvPr', NS).attrib['id'])
        attachments = {}
        for name, tag in [('start', 'stCxn'), ('end', 'endCxn')]:
            node = properties.find(f'p:cNvCxnSpPr/a:{tag}', NS)
            if node is None:
                continue
            target_id = int(node.attrib['id'])
            index = node.get('idx')
            attachments[name] = {'id': target_id, 'name': objects.get(target_id),
                                 'connection_index': int(index) if index is not None else None}
        observed.append({'object_id': object_id, 'name': objects[object_id], 'xml_attachments': attachments})
    return observed


def has_object(ref, shapes):
    identity = ref.get('native_object_id')
    name = shapes.get(identity)
    return name is not None and ref.get('native_object_name', name) == name


def verify_direct_connectors(binding, geometry, connectors, slide_id):
    """Check declared direct connections against the same slide's stored endpoints."""
    checks = binding.get('native_connector_bindings', [])
    if not isinstance(checks, list):
        raise ValueError(f'{slide_id} direct connector bindings must be a list')
    if not checks:
        return 0
    sources = {row['native_object_id'] for row in binding.get('source_objects', []) if row['slide_id'] == slide_id}
    targets = {row['native_object_id'] for row in binding.get('target_objects', []) if row['slide_id'] == slide_id}
    seen = set()
    for check in checks:
        if not isinstance(check, dict) or set(check) != {'connector_id', 'start_object_id', 'end_object_id'}:
            raise ValueError(f'{slide_id} direct connector binding needs one connector and two native endpoints')
        identity = check['connector_id']
        if identity in seen or identity not in geometry or identity not in connectors:
            raise ValueError(f'{slide_id} direct connector is missing, reused, or outside the bound geometry')
        seen.add(identity)
        start, end = check['start_object_id'], check['end_object_id']
        if start not in sources or end not in targets or start == end:
            raise ValueError(f'{slide_id} direct connector does not identify the Copy source and target')
        attachments = connectors[identity]
        if (attachments.get('start', {}).get('id'), attachments.get('end', {}).get('id')) != (start, end):
            raise ValueError(f'{slide_id} direct connector XML endpoints differ from the declared relation')
    return len(seen)


def verify(graph, design, presentation):
    pages = graph['pages']
    planned = design['slides']
    if [page['id'] for page in pages] != [page['slide_id'] for page in planned]:
        raise ValueError('Copy and Art have different page order')
    objects, native_connectors = page_objects_and_connectors(pages, presentation)
    relations = {edge['id']: edge for edge in graph['connections']}
    result = []
    for page, art in zip(pages, planned, strict=True):
        slide_id = page['id']
        shape_ids = objects[slide_id]
        connectors = {row['object_id']: row['xml_attachments'] for row in native_connectors[slide_id]}
        reading = art.get('reading_sequence')
        sequence = reading.get('sequence') if isinstance(reading, dict) else reading
        mapping = art.get('copy_unit_map')
        medium = art.get('medium_execution_contract')
        if not isinstance(sequence, list) or not sequence or not isinstance(mapping, dict) or not mapping:
            raise ValueError(f'{slide_id} lacks reviewable reading and object evidence')
        if not isinstance(medium, dict) or not isinstance(medium.get('edge_bindings'), list):
            raise ValueError(f'{slide_id} lacks reviewable relationship evidence')
        if not set(mapping) <= set(page['node_ids']):
            raise ValueError(f'{slide_id} maps an object outside the current Copy page')
        for node, record in mapping.items():
            refs = record if isinstance(record, list) else [record]
            if not refs or not all(has_object(ref, shape_ids) for ref in refs):
                raise ValueError(f'{slide_id} maps {node} to an absent or changed PPTX object')
        drawn = 0
        direct = 0
        for binding in medium['edge_bindings']:
            edge = relations.get(binding['copy_edge_id'])
            geometry = binding.get('native_geometry_ids', [])
            if edge is None or any(identity not in shape_ids for identity in geometry):
                raise ValueError(f'{slide_id} cites an absent Copy relation or PPTX object')
            direct += verify_direct_connectors(binding, geometry, connectors, slide_id)
            if not geometry:
                continue
            drawn += 1
            for kind, key in (('sources', 'source_objects'), ('targets', 'target_objects')):
                refs = binding.get(key, [])
                if {ref['copy_node_id'] for ref in refs} != set(edge[kind]):
                    raise ValueError(f'{slide_id} maps a drawn relation to the wrong Copy endpoint')
                if not all(has_object(ref, objects.get(ref['slide_id'], {})) for ref in refs):
                    raise ValueError(f'{slide_id} maps a drawn relation to an absent or changed native endpoint')
        result.append({'slide_id': slide_id, 'reading_sequences': len(sequence), 'object_mappings': len(mapping),
                       'relationship_bindings': len(medium['edge_bindings']), 'bindings_with_native_geometry': drawn,
                       'verified_direct_connector_bindings': direct})
    return {'status': 'structural_evidence_verified', 'slides': result,
            'native_connector_attachments': native_connectors,
            'scope': 'Object and relation references only. XML attachments describe each connector object separately. '
                     'Visual meaning and evidence scope require an independent look at the actual render; '
                     'multi-segment path continuity and drag behavior require their own checks.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('graph', type=Path)
    parser.add_argument('design', type=Path)
    parser.add_argument('presentation', type=Path)
    args = parser.parse_args()
    graph = json.loads(args.graph.read_bytes())
    design = json.loads(args.design.read_bytes())
    print(json.dumps(verify(graph, design, args.presentation), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
