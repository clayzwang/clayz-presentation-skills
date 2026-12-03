from copy import deepcopy
from zipfile import ZipFile

import pytest

from scripts.verify_art_relationships import verify


P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'


@pytest.fixture
def packet(tmp_path):
    pptx = tmp_path / 'render-source.pptx'
    with ZipFile(pptx, 'x') as archive:
        archive.writestr('ppt/presentation.xml',
                         f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>'
                         '<p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>')
        archive.writestr('ppt/_rels/presentation.xml.rels',
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        archive.writestr('ppt/slides/slide1.xml',
                         f'<p:sld xmlns:p="{P}"><p:cSld><p:spTree>'
                         '<p:nvGrpSpPr><p:cNvPr id="1" name="Reserved"/></p:nvGrpSpPr>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Source"/></p:nvSpPr></p:sp>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Target"/></p:nvSpPr></p:sp>'
                         '<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="4" name="Cue"/></p:nvCxnSpPr></p:cxnSp>'
                         '</p:spTree></p:cSld></p:sld>')
    graph = {'pages': [{'id': 'main', 'node_ids': ['source', 'target']}],
             'connections': [{'id': 'flow', 'sources': ['source'], 'targets': ['target']}]}
    source = {'copy_node_id': 'source', 'native_object_id': 2, 'native_object_name': 'Source', 'slide_id': 'main'}
    target = {'copy_node_id': 'target', 'native_object_id': 3, 'native_object_name': 'Target', 'slide_id': 'main'}
    edge = {'copy_edge_id': 'flow', 'native_geometry_ids': [4],
            'source_objects': [source], 'target_objects': [target]}
    design = {'slides': [{'slide_id': 'main', 'reading_sequence': {'sequence': [source, target]},
                          'copy_unit_map': {'source': [source], 'target': [target]},
                          'medium_execution_contract': {'edge_bindings': [edge]}}]}
    return graph, design, pptx


def test_review_projection_keeps_actual_shapes_and_endpoints(packet):
    result = verify(*packet)
    assert result['slides'][0]['bindings_with_native_geometry'] == 1
    assert 'Visual meaning' in result['scope']


@pytest.mark.parametrize(('mutation', 'message'), [
    ('projection', 'lacks reviewable reading and object evidence'),
    ('geometry', 'absent Copy relation or PPTX object'),
    ('wrong_object', 'wrong Copy endpoint'),
    ('wrong_native', 'absent or changed native endpoint'),
])
def test_invalid_evidence_is_rejected(packet, mutation, message):
    graph, design, pptx = packet
    changed = deepcopy(design)
    slide = changed['slides'][0]
    edge = slide['medium_execution_contract']['edge_bindings'][0]
    if mutation == 'projection':
        del slide['reading_sequence']
    elif mutation == 'geometry':
        edge['native_geometry_ids'] = [1]
    elif mutation == 'wrong_object':
        edge['target_objects'][0] = {**edge['target_objects'][0], 'copy_node_id': 'source'}
    else:
        edge['target_objects'][0] = {**edge['target_objects'][0], 'native_object_id': 5}
    with pytest.raises(ValueError, match=message):
        verify(graph, changed, pptx)


def test_text_and_position_can_keep_a_relation_without_a_geometry_quota(packet):
    graph, design, pptx = packet
    edge = design['slides'][0]['medium_execution_contract']['edge_bindings'][0]
    edge['native_geometry_ids'] = []
    assert verify(graph, design, pptx)['slides'][0]['bindings_with_native_geometry'] == 0


def test_connector_evidence_distinguishes_individual_attachment_from_segmented_path(packet, tmp_path):
    graph, design, baseline = packet
    presentation = tmp_path / 'anchored.pptx'
    page = 'ppt/slides/slide1.xml'
    header = f'<p:sld xmlns:p="{P}" xmlns:a="{A}">'
    start = '<a:stCxn id="2" idx="1"/>'
    end = '<a:endCxn id="3" idx="2"/>'

    def line(identity, name, attachments):
        return (f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="{identity}" name="{name}"/>'
                f'<p:cNvCxnSpPr>{attachments}</p:cNvCxnSpPr></p:nvCxnSpPr></p:cxnSp>')

    with ZipFile(baseline) as source, ZipFile(presentation, 'x') as target:
        for name in source.namelist():
            payload = source.read(name)
            if name == page:
                xml = payload.decode().replace(f'<p:sld xmlns:p="{P}">', header)
                extra = line(5, 'First segment', start) + line(6, 'Last segment', end) + line(7, 'Single connector', start + end)
                payload = xml.replace('</p:spTree>', extra + '</p:spTree>').encode()
            target.writestr(name, payload)
    observed = verify(graph, design, presentation)['native_connector_attachments']['main']
    assert [(line['object_id'], set(line['xml_attachments'])) for line in observed] == [
        (4, set()), (5, {'start'}), (6, {'end'}), (7, {'start', 'end'})]
    assert observed[-1]['xml_attachments'] == {
        'start': {'id': 2, 'name': 'Source', 'connection_index': 1},
        'end': {'id': 3, 'name': 'Target', 'connection_index': 2}}
    edge = design['slides'][0]['medium_execution_contract']['edge_bindings'][0]
    edge['native_geometry_ids'] = [5, 6, 7]
    expectation = {'connector_id': 7, 'start_object_id': 2, 'end_object_id': 3}
    edge['native_connector_bindings'] = [expectation]
    assert verify(graph, design, presentation)['slides'][0]['verified_direct_connector_bindings'] == 1

    edge['native_connector_bindings'] = [{**expectation, 'connector_id': 5}]
    with pytest.raises(ValueError, match='XML endpoints differ'):
        verify(graph, design, presentation)

    edge['native_connector_bindings'] = [{**expectation, 'start_object_id': 3, 'end_object_id': 2}]
    with pytest.raises(ValueError, match='does not identify the Copy source and target'):
        verify(graph, design, presentation)

    edge['native_connector_bindings'] = [expectation, expectation]
    with pytest.raises(ValueError, match='direct connector is missing, reused'):
        verify(graph, design, presentation)


def test_direct_endpoint_seal_rejects_an_unattached_connector(packet):
    graph, design, presentation = packet
    edge = design['slides'][0]['medium_execution_contract']['edge_bindings'][0]
    edge['native_connector_bindings'] = [{'connector_id': 4, 'start_object_id': 2, 'end_object_id': 3}]
    with pytest.raises(ValueError, match='XML endpoints differ'):
        verify(graph, design, presentation)
