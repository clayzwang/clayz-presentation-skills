import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from scripts.verify_native_text_margins import inspect_insets, verify


P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'


@pytest.mark.parametrize(('attrs', 'status', 'side'), [
    ('lIns="91440" tIns="45720" rIns="91440" bIns="45720"', 'measured-match', []),
    ('lIns="0" tIns="45720" rIns="91440" bIns="45720"', 'mismatch', ['left']),
    ('lIns="91440" tIns="45720" rIns="91440"', 'unobserved', []),
])
def test_native_body_insets_are_read_individually(attrs, status, side):
    shape = ET.fromstring(f'<p:sp xmlns:p="{P}" xmlns:a="{A}">'
                          f'<p:txBody><a:bodyPr {attrs}/></p:txBody></p:sp>')
    result = inspect_insets(shape, .10, .05)
    assert result['status'] == status
    assert result['unequal_sides'] == side
    assert result['unresolved_sides'] == (['bottom'] if status == 'unobserved' else [])


def test_table_reads_tcpr_rather_than_text_body_padding():
    shape = ET.fromstring(f'<p:graphicFrame xmlns:p="{P}" xmlns:a="{A}">'
                          '<a:graphic><a:graphicData><a:tbl><a:tr><a:tc>'
                          '<a:txBody><a:bodyPr lIns="91440" tIns="45720" rIns="91440" bIns="45720"/></a:txBody>'
                          '<a:tcPr marL="91440" marT="0" marR="91440" marB="45720"/>'
                          '</a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
    result = inspect_insets(shape, .10, .05, (0, 0))
    assert result['status'] == 'mismatch' and result['unequal_sides'] == ['top']
    with pytest.raises(ValueError, match='does not exist'):
        inspect_insets(shape, .10, .05, (0, 1))


def test_reopens_the_nominated_native_object(tmp_path):
    deck = tmp_path / 'source.pptx'
    with ZipFile(deck, 'x') as package:
        package.writestr('ppt/presentation.xml', f'<p:presentation xmlns:p="{P}" xmlns:r="{R}">'
                         '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>')
        package.writestr('ppt/_rels/presentation.xml.rels', f'<Relationships xmlns="{RELS}">'
                         '<Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        package.writestr('ppt/slides/slide1.xml', f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
                         '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Text"/></p:nvSpPr>'
                         '<p:txBody><a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0"/></p:txBody></p:sp>'
                         '</p:spTree></p:cSld></p:sld>')
    result = verify(deck, 1, 2, .10, .05)
    assert result['status'] == 'mismatch'
    assert result['unequal_sides'] == ['left', 'top', 'right', 'bottom']
