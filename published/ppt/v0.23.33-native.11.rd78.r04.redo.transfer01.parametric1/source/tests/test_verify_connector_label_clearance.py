from zipfile import ZipFile

import pytest

from scripts.verify_connector_label_clearance import label_geometry, verify


P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'


@pytest.mark.parametrize(('assigned', 'competitor', 'status', 'nearest'), [
    ((10, 90, 35), (10, 90, 17), 'competing-segment-nearer', [4]),
    ((10, 90, 24), (10, 90, 15), 'assigned-segment-nearest', [3]),
    ((10, 90, 24), (10, 90, 16), 'ambiguous-proximity', [3, 4]),
    ((10, 90, 19), (10, 90, 23), 'assigned-segment-touches-word', [3]),
    ((35, 90, 24), (10, 90, 35), 'assigned-segment-outside-label-span', [4]),
    ((35, 90, 24), (40, 90, 35), 'assigned-segment-outside-label-span', []),
])
def test_measured_label_disambiguates_parallel_segments(assigned, competitor, status, nearest):
    result = label_geometry([(15, 18, 30, 22)], {3: assigned, 4: competitor}, 3)
    assert result['status'] == status
    assert result['nearest_connector_ids'] == nearest


def native_connector(identifier, y, height=0):
    return (
        f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="{identifier}" name="Arrow{identifier}"/></p:nvCxnSpPr>'
        f'<p:spPr><a:xfrm><a:off x="10" y="{y}"/><a:ext cx="80" cy="{height}"/></a:xfrm>'
        '<a:prstGeom prst="line"/></p:spPr></p:cxnSp>'
    )


@pytest.mark.parametrize('unsupported_height', [0, 4])
def test_reads_actual_native_ids_and_matching_pdf_boxes(tmp_path, unsupported_height):
    deck = tmp_path / 'source.pptx'
    with ZipFile(deck, 'x') as package:
        package.writestr('ppt/presentation.xml', f'<p:presentation xmlns:p="{P}" xmlns:r="{R}">'
                         '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
                         '<p:sldSz cx="100" cy="100"/></p:presentation>')
        package.writestr('ppt/_rels/presentation.xml.rels', f'<Relationships xmlns="{RELS}">'
                         '<Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        package.writestr('ppt/slides/slide1.xml', f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Label"/></p:nvSpPr>'
                         '<p:spPr><a:xfrm><a:off x="10" y="14"/><a:ext cx="35" cy="6"/></a:xfrm></p:spPr>'
                         '<p:txBody><a:p><a:r><a:t>Service fee</a:t></a:r></a:p></p:txBody></p:sp>'
                         f'{native_connector(3, 30, unsupported_height)}{native_connector(4, 15)}'
                         '</p:spTree></p:cSld></p:sld>')
    measured = tmp_path / 'measured.xhtml'
    measured.write_text('<html><body><page width="200" height="200">'
                        '<word xMin="30" xMax="48" yMin="33" yMax="37">Service</word>'
                        '<word xMin="51" xMax="60" yMin="33" yMax="37">fee</word>'
                        '<word xMin="30" xMax="48" yMin="73" yMax="77">Service</word>'
                        '<word xMin="51" xMax="60" yMin="73" yMax="77">fee</word></page></body></html>')
    if unsupported_height:
        with pytest.raises(ValueError, match='zero height'):
            verify(deck, measured, 1, 2, 3, [4])
    else:
        result = verify(deck, measured, 1, 2, 3, [4])
        assert result['status'] == 'competing-segment-nearer'
        assert result['nearest_connector_ids'] == [4]
        assert result['center_distances_pt'] == {3: 25, 4: 5}
