from zipfile import ZipFile

import pytest

from scripts.verify_heading_clearance import verify


P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'


@pytest.mark.parametrize(('x', 'y', 'width', 'height', 'expected_geometry', 'word'), [
    (5, 25, 95, 1, 'rectangle', 'rows'),
    (5, 37, 95, 1, 'rectangle', None),
    (20, 5, 0, 55, 'vertical', 'rows'),
    (30, 5, 0, 55, 'vertical', None),
    (5, 25, 95, 0, 'horizontal', 'rows'),
])
def test_wrapped_text_and_separator_at_measured_positions(tmp_path, x, y, width, height, expected_geometry, word):
    deck = tmp_path / 'source.pptx'
    with ZipFile(deck, 'x') as package:
        package.writestr('ppt/presentation.xml', f'<p:presentation xmlns:p="{P}" xmlns:r="{R}">'
                         '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
                         '<p:sldSz cx="100" cy="100"/></p:presentation>')
        package.writestr('ppt/_rels/presentation.xml.rels', f'<Relationships xmlns="{RELS}">'
                         '<Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        package.writestr('ppt/slides/slide1.xml', f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Heading"/></p:nvSpPr>'
                         '<p:txBody><a:p><a:r><a:t>Two rows</a:t></a:r></a:p></p:txBody></p:sp>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Rule"/></p:nvSpPr>'
                         f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{width}" cy="{height}"/></a:xfrm></p:spPr>'
                         '</p:sp></p:spTree></p:cSld></p:sld>')
    measured = tmp_path / 'measured.xhtml'
    measured.write_text('<html><body><page width="100" height="100">'
                        '<word xMin="10" xMax="18" yMin="10" yMax="17">Two</word>'
                        '<word xMin="10" xMax="22" yMin="21" yMax="28">rows</word></page></body></html>')
    outcome = verify(deck, measured, 1, 2, 3)
    assert outcome['separator_geometry'] == expected_geometry
    assert outcome['status'] == ('overlap-observed' if word else 'no-measured-overlap')
    assert [item['text'] for item in outcome['intersecting_pdf_word_boxes']] == ([word] if word else [])
