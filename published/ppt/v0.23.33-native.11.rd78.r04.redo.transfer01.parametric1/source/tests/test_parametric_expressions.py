"""Exercise Art measurement, the normal Output command and saved native objects."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from pptx import Presentation
from pptx.oxml.ns import qn

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))
from packages.workflow3 import interfaces, io


def fixture():
    font = subprocess.check_output(['fc-match', '-f', '%{file}', 'DejaVu Sans'], text=True)
    return {
        'style': {'font': font, 'family': 'DejaVu Sans', 'width': 960, 'height': 540,
                  'margin': 36, 'top': 30, 'title_pt': 23, 'summary_pt': 14, 'node_pt': 10,
                  'footer_y': 512, 'chart_height': 238, 'col_gap': 30, 'row_gap': 12,
                  'min_node_width': 100, 'min_node_height': 32},
        'content': {
            'type': 'expression', 'title': 'Field readiness review', 'caption': 'Synthetic parameterized demo',
            'conclusion': 'Keep the ratings, dependencies and assembly editable.', 'source': 'Synthetic QA inputs.',
            'expressions': [
                {'id': 'qualification', 'kind': 'ratings', 'region': [0, 0, .36, .48], 'items': [
                    {'id': 'sensors', 'label': 'Sensors', 'value': .25},
                    {'id': 'power', 'label': 'Power', 'value': 0},
                    {'id': 'handoff', 'label': 'Handoff', 'value': None, 'value_label': 'Pending'}]},
                {'id': 'review', 'kind': 'relations', 'region': [.39, 0, .61, .48], 'nodes': [
                    {'id': 'inspect', 'label': 'Inspect', 'box': [.02, .41, .22, .27]},
                    {'id': 'log', 'label': 'Log results', 'box': [.70, .03, .24, .25]},
                    {'id': 'confirm', 'label': 'Confirm', 'box': [.70, .71, .24, .25]}], 'edges': [
                    {'id': 'next', 'start': 'inspect', 'end': 'log', 'start_side': 'right',
                     'end_side': 'left', 'route': 'elbow'}]},
                {'id': 'capabilities', 'kind': 'assembly', 'region': [0, .53, .39, .47], 'rows': 2, 'columns': 2,
                 'parts': [{'id': 'plan', 'row': 0, 'column': 0, 'label': 'Plan'},
                           {'id': 'people', 'row': 0, 'column': 1, 'label': 'People'},
                           {'id': 'tools', 'row': 1, 'column': 0, 'label': 'Tools'},
                           {'id': 'process', 'row': 1, 'column': 1, 'label': 'Process'}]},
                {'id': 'weekly', 'kind': 'data-chart', 'region': [.42, .53, .32, .47], 'chart_kind': 'column',
                 'categories': ['W1', 'W2', 'W3', 'W4'], 'series': 'Completed', 'values': [8, 0, None, 11]},
                {'id': 'queue', 'kind': 'data-table', 'region': [.77, .53, .23, .47],
                 'header': ['Area', 'Open'], 'rows': [['North', '2'], ['West', '3']]},
            ],
        },
    }


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def cli(*args, check=True):
    result = subprocess.run([sys.executable, '-B', str(TOOL/'scripts/native_chart_flow.py'), *map(str, args)],
                            capture_output=True, text=True, timeout=30)
    if check and result.returncode:
        raise AssertionError(result.stderr)
    return result


def build(folder, doc, tag='base'):
    source, layout, pptx, objects = (folder/f'{tag}-{name}' for name in
                                     ('source.json','layout.json','out.pptx','objects.json'))
    dump(source, doc)
    cli('art', source, layout)
    cli('output', source, layout, '--result', pptx, '--objects', objects)
    return source, layout, pptx, objects


def all_shapes(shapes):
    for shape in shapes:
        yield shape
        if hasattr(shape, 'shapes'):
            yield from all_shapes(shape.shapes)


def shape_map(path):
    shapes = list(all_shapes(Presentation(path).slides[0].shapes))
    statement = 'PowerPoint shapes must have unique numeric IDs'
    if len({shape.shape_id for shape in shapes}) != len(shapes):
        raise AssertionError(statement)
    if len({shape.name for shape in shapes}) != len(shapes):
        raise AssertionError('PowerPoint object names must be unique')
    return {s.name: s for s in shapes}


def guide(shape):
    return [n.get('fmla') for n in shape._element.xpath('.//a:prstGeom/a:avLst/a:gd')]


def edges(shape):
    # Custom DrawingML points are in the same units as our shape extents.
    path = shape._element.xpath('.//a:custGeom/a:pathLst/a:path')[0]
    def absolute(p):
        return int(p.get('x')) + shape.left, int(p.get('y')) + shape.top
    curves = []
    previous = absolute(path.xpath('./a:moveTo/a:pt')[0])
    for curve in path.xpath('./a:cubicBezTo'):
        points = [absolute(point) for point in curve.findall(qn('a:pt'))]
        curves.append((previous, *points))
        previous = points[-1]
    return curves


class ParametricExpressionTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.doc = fixture()

    def test_generated_objects_are_native_and_hash_bound(self):
        source, _, pptx, record = build(self.folder, self.doc)
        meta = json.loads(record.read_bytes())
        self.assertEqual(meta['source_sha256'], sha256(source.read_bytes()).hexdigest())
        self.assertEqual(meta['pptx_sha256'], sha256(pptx.read_bytes()).hexdigest())
        self.assertEqual(set(meta['expressions']), {'qualification','review','capabilities','weekly','queue'})
        shapes = shape_map(pptx)
        review = meta['expressions']['review']
        connector = shapes[review['edges']['next']['name']]
        self.assertEqual(int(connector._element.xpath('.//a:stCxn')[0].get('id')),
                         review['nodes']['inspect']['shape_id'])
        self.assertEqual(int(connector._element.xpath('.//a:endCxn')[0].get('id')),
                         review['nodes']['log']['shape_id'])
        self.assertEqual(list(shapes['expression/weekly'].chart.series[0].values), [8,0,None,11])
        self.assertEqual(shapes['expression/queue'].table.cell(2, 1).text, '3')
        self.assertEqual(shapes['expression/qualification/power/value'].text, '0%')
        self.assertEqual(shapes['expression/qualification/handoff/value'].text, 'Pending')

    def test_changed_rating_preserves_unrelated_native_objects(self):
        _, _, before, _ = build(self.folder, self.doc)
        self.doc['content']['expressions'][0]['items'][0]['value'] = .75
        _, _, after, _ = build(self.folder, self.doc, 'changed')
        a, b = shape_map(before), shape_map(after)
        self.assertEqual({k:v.shape_id for k,v in a.items()}, {k:v.shape_id for k,v in b.items()})
        fill = 'expression/qualification/sensors/fill'
        value = 'expression/qualification/sensors/value'
        self.assertEqual(guide(a[fill]), ['val 16200000', 'val 0'])
        self.assertEqual(guide(b[fill]), ['val 16200000', 'val 10800000'])
        self.assertEqual(b[value].text, '75%')
        for name in a.keys() - {fill,value}:
            if name == 'expression/qualification/sensors/mark':
                # The mark's group contains the intentionally edited fill.
                self.assertEqual(a[name].shape_id,b[name].shape_id)
                continue
            self.assertEqual(a[name]._element.xml,b[name]._element.xml,name)

    def test_reordering_and_resizing_keeps_shared_seams(self):
        _, _, before, _ = build(self.folder, self.doc)
        shapes = shape_map(before)
        a, b = (edges(shapes[f'expression/capabilities/{name}']) for name in ('plan','people'))
        self.assertEqual(a[1:5], [x[::-1] for x in b[-4:][::-1]])
        assembly = self.doc['content']['expressions'][2]
        assembly['columns'] = 3
        assembly['parts'].extend([
            {'id': 'feedback', 'row': 0, 'column': 2, 'label': 'Feedback'},
            {'id': 'delivery', 'row': 1, 'column': 2, 'label': 'Delivery'}])
        assembly['parts'].reverse()
        _, _, after, _ = build(self.folder, self.doc, 'six')
        shapes = shape_map(after)
        self.assertEqual(shapes['expression/capabilities/feedback'].text, 'Feedback')
        a, b = (edges(shapes[f'expression/capabilities/{name}']) for name in ('people','feedback'))
        self.assertEqual(a[1:5], [x[::-1] for x in b[-4:][::-1]])

    def test_reassigned_edge_keeps_its_identity_and_rebinds(self):
        _, _, initial, _ = build(self.folder, self.doc)
        self.doc['content']['expressions'][1]['edges'][0]['end'] = 'confirm'
        _, _, result, _ = build(self.folder, self.doc, 'rewired')
        a, b = shape_map(initial), shape_map(result)
        name = 'expression/review/edge/next'
        self.assertEqual(a[name].shape_id,b[name].shape_id)
        self.assertEqual(int(b[name]._element.xpath('.//a:endCxn')[0].get('id')),
                         b['expression/review/node/confirm'].shape_id)
        self.assertEqual(int(b[name]._element.xpath('.//a:stCxn')[0].get('id')),
                         b['expression/review/node/inspect'].shape_id)

    def test_art_outputs_reach_output_via_existing_role_projection(self):
        source, layout, pptx, _ = build(self.folder,self.doc)
        tree = self.folder/'run'
        tree.mkdir()
        config = self.folder/'config.json'
        dump(config, {})
        dump(tree/'run.json', {'config':io.snapshot(tree,config)})
        fake = {'files': {'design':io.snapshot(tree,layout),'renders':io.snapshot(tree,layout),
                          'expression-input':io.snapshot(tree,source),'expression-layout':io.snapshot(tree,layout)},
                'details':{'current_dependencies':{'rendered_pptx':io.snapshot(tree,pptx)},'pages':[]}}
        out = self.folder/'output'
        packet = interfaces.professional_projection(tree,'output',fake,out)
        selected = json.loads(Path(packet).read_bytes())['content_files']['production_resources']
        for role,actual in (('expression-input',source),('expression-layout',layout)):
            self.assertEqual(Path(selected[role]['path']).read_bytes(),actual.read_bytes())

    def test_stale_measurement_or_unknown_endpoint_is_rejected(self):
        source, layout, _, _ = build(self.folder, self.doc)
        self.doc['content']['expressions'][1]['edges'][0]['end'] = 'missing'
        dump(source, self.doc)
        out = self.folder/'rejected.pptx'
        failure = cli('output',source,layout,'--result',out,check=False)
        self.assertNotEqual(failure.returncode,0)
        self.assertIn('input changed; remeasure layout',failure.stderr)
        self.assertFalse(out.exists())
        failure = cli('art',source,self.folder/'invalid.json',check=False)
        self.assertIn('two distinct declared nodes',failure.stderr)

    def test_existing_chart_and_flow_inputs_use_the_same_command(self):
        for content in (
            {'type':'chart','caption':'Period','measure':'Count','unit':'items','source':'Fixture.',
             'data':{'categories':['W1','W2'],'values':[3,4],'series':'Count','kind':'column'}},
            {'type':'flow','title':'Sequence','caption':'Flow','conclusion':'Two steps','source':'Fixture.',
             'nodes':[{'id':'before','text':'Before'},{'id':'after','text':'After'}],
             'edges':[{'start':'before','end':'after','arrow':True}]},
        ):
            self.doc['content'] = content
            source, layout, result = [self.folder/name for name in ('legacy.json','legacy-layout.json','legacy.pptx')]
            dump(source,self.doc)
            cli('art',source,layout)
            cli('output',source,layout,'--result',result)
            self.assertEqual(len(Presentation(result).slides),1)


if __name__ == '__main__':
    unittest.main()
