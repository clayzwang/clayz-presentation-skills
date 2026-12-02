"""Regression fixtures for separate Storylines and evidence-based layout choices."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from storyline_check import NS, verify
from training_feedback import (COMPOSITION_INDEX, LIMITS, TABLE_CONTRACT, TABLE_NAME,
                               first_production_feedback, rank_candidates, read_weights, score_pages)


def json_bytes(value):
    return json.dumps(value, sort_keys=True).encode()


def candidate_package(root, version='v1', weights=None):
    index = root / COMPOSITION_INDEX
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_bytes(b'\n'.join(json_bytes({'id': name}) for name in 'abcdefg'))
    files = {COMPOSITION_INDEX: hashlib.sha256(index.read_bytes()).hexdigest()}
    if weights is not None:
        raw = json_bytes({'contract': TABLE_CONTRACT, 'knowledge_version': version,
                          'default_weight': '1.00', 'weights': weights})
        (root / TABLE_NAME).write_bytes(raw)
        files[TABLE_NAME] = hashlib.sha256(raw).hexdigest()
    (root / 'manifest.json').write_bytes(json_bytes({'files': files, 'version': version}))


def claim(identity, disposition, objects=(7,)):
    return {'id': identity, 'dimension': 'relationships', 'disposition': disposition,
            'object_ids': list(objects), 'evidence': 'Observed on the actual page'}


def score(page, points, observations):
    return {'page_id': page, 'unknowns': [], 'disagreements': [],
            'scores': {key: {'points': value, 'evidence': 'Read actual page'}
                       for key, value in zip(LIMITS, points, strict=True)},
            'applicable_ids': sorted({row['id'] for row in observations}),
            'attributions': observations}


def observation_fixture():
    return [
        score('cover', (25, 25, 20, 30), [claim('a', 'contribution'), claim('a', 'contribution'),
                                         claim('b', 'contribution'), claim('c', 'contribution'),
                                         claim('d', 'uncertain'), claim('e', 'contribution', (99,)),
                                         claim('f', 'contribution'), claim('f', 'disputed')]),
        score('body', (0, 0, 0, 0), [claim('b', 'poor_fit'), claim('c', 'poor_fit'),
                                    claim('c', 'poor_fit'), claim('d', 'unrelated'),
                                    claim('g', 'poor_fit')]),
        score('closing', (12, 13, 10, 15), [claim('e', 'poor_fit')]),
    ]


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        candidate_package(self.root)

    def test_all_pages_and_exact_mean(self):
        rows = observation_fixture()
        totals, mean = score_pages(['cover', 'body', 'closing'], rows)
        self.assertEqual(totals, {'cover': 100, 'body': 0, 'closing': 50})
        self.assertEqual(mean, 50)
        with self.assertRaisesRegex(ValueError, 'every delivered page'):
            score_pages(['cover', 'body', 'closing'], rows[:-1])

    def test_votes_deduplicate_and_take_one_step(self):
        pages = observation_fixture()
        adoption = {row['page_id']: {item: [7] for item in row['applicable_ids']} for row in pages}
        table, evidence = first_production_feedback(self.root, ['cover', 'body', 'closing'], pages, adoption, 'v2')
        self.assertEqual(table['weights'], {'a': '1.01', 'b': '1.00', 'c': '1.00',
                                           'd': '1.00', 'e': '1.00', 'f': '1.00', 'g': '0.99'})
        votes = {(row['page_id'], row['id']): row['vote'] for row in evidence['page_attributions']}
        self.assertEqual((votes['cover', 'a'], votes['body', 'c'], votes['closing', 'e']), (1, -1, 0))
        self.assertEqual((votes['cover', 'd'], votes['cover', 'e'], votes['cover', 'f']), (0, 0, 0))
        self.assertEqual(evidence['page_mean'], {'numerator': 50, 'denominator': 1})

    def test_prior_weights_move_only_one_step_per_round(self):
        candidate_package(self.root, 'previous', dict.fromkeys('abcdefg', '0.99'))
        rows = [score('a', (25, 25, 20, 30), [claim('a', 'contribution')]),
                score('b', (25, 25, 20, 30), [claim('a', 'contribution')]),
                score('c', (0, 0, 0, 0), [])]
        table, evidence = first_production_feedback(self.root, list('abc'), rows, {'a': {'a': [7]}, 'b': {'a': [7]}}, 'v2')
        self.assertEqual(table['weights']['a'], '1.00')
        self.assertEqual(evidence['updates'][0]['balance'], 2)
        self.assertEqual(evidence['page_mean'], {'numerator': 200, 'denominator': 3})

    def test_application_precedes_weight_with_versioned_reopen(self):
        weights = dict.fromkeys('abcdefg', '1.00') | {'a': '0.99', 'b': '1.02', 'c': '1.10'}
        candidate_package(self.root, 'v2', weights)
        choices = [{'page_id': 'p1', 'decision_id': 'three-branches', 'candidates': [
            {'id': k, 'fit_group': fit, 'fit_reason': explanation} for k, fit, explanation in
            [('a', 0, 'Comparable business roles'), ('b', 0, 'Same business roles shown another way'),
             ('c', 1, 'Sequential treatment is a weaker match')]
        ]}]
        with TemporaryDirectory() as tmp:
            reopened = Path(tmp)
            archive = self.root / 'knowledge.zip'
            with ZipFile(archive, 'w') as output:
                for relative in (COMPOSITION_INDEX, TABLE_NAME, 'manifest.json'):
                    output.write(self.root / relative, relative)
            with ZipFile(archive) as source:
                source.extractall(reopened)
            ranked = rank_candidates(reopened, choices)
            self.assertEqual((reopened / TABLE_NAME).read_bytes(), (self.root / TABLE_NAME).read_bytes())
        self.assertEqual([row['id'] for row in ranked['pages'][0]['ranked']], ['b', 'a', 'c'])
        self.assertEqual(ranked['knowledge_version'], 'v2')
        self.assertEqual(ranked['table_sha256'], hashlib.sha256((self.root / TABLE_NAME).read_bytes()).hexdigest())

    def test_weights_require_exact_pinned_bytes(self):
        candidate_package(self.root, 'v2', dict.fromkeys('abcdefg', '1.00'))
        with (self.root / TABLE_NAME).open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(ValueError, 'differs from the current manifest'):
            read_weights(self.root)


def presentation_fixture(destination, start=3, end=4, split_title=False):
    namespace = ' '.join(f'xmlns:{key}="{value}"' for key, value in NS.items())

    def shape(identity, top, height, label):
        return (f'<p:sp><p:nvSpPr><p:cNvPr id="{identity}" name="object-{identity}"/></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="0" y="{top}"/><a:ext cx="100" cy="{height}"/></a:xfrm></p:spPr>'
                f'<p:txBody><a:p><a:r><a:t>{label}</a:t></a:r></a:p></p:txBody></p:sp>')

    connector = (
        '<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="6" name="path"/><p:cNvCxnSpPr>'
        f'<a:stCxn id="{start}" idx="0"/><a:endCxn id="{end}" idx="0"/></p:cNvCxnSpPr></p:nvCxnSpPr>'
        '<p:spPr><a:xfrm><a:off x="100" y="22"/><a:ext cx="60" cy="0"/></a:xfrm></p:spPr></p:cxnSp>'
    )
    title = [shape(2, 1, 5, 'Page'), shape(7, 6, 5, 'claim')] if split_title else [shape(2, 1, 10, 'Page claim')]
    shapes = [*title, shape(3, 20, 15, 'First'),
              shape(4, 20, 15, 'Second'), shape(5, 12, 1, '')]
    with ZipFile(destination, 'w') as package:
        package.writestr('ppt/presentation.xml', f'<p:presentation {namespace}><p:sldIdLst>'
                         '<p:sldId id="1" r:id="rId1"/></p:sldIdLst></p:presentation>')
        package.writestr('ppt/_rels/presentation.xml.rels',
                         '<Relationships><Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        package.writestr('ppt/slides/slide1.xml', f'<p:sld {namespace}><p:cSld><p:spTree>'
                         + ''.join(shapes) + connector + '</p:spTree></p:cSld></p:sld>')


class StorylineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.presentation = Path(self.tmp.name) / 'case.pptx'
        self.graph = {
            'pages': [{'id': 'p', 'role': 'content', 'storyline_id': 'h', 'node_ids': ['h', 'a', 'b']}],
            'nodes': [{'id': 'h', 'text': 'Page claim'}, {'id': 'a', 'text': 'First'}, {'id': 'b', 'text': 'Second'}],
            'connections': [
                {'id': 'support', 'sources': ['a', 'b'], 'targets': ['h']},
                {'id': 'actual-body', 'sources': ['a'], 'targets': ['b']},
            ],
        }
        self.design = {'slides': [
            {'slide_id': 'p', 'copy_unit_map': {node: [{'native_object_id': identity}]
                                               for node, identity in [('h', 2), ('a', 3), ('b', 4)]},
             'medium_execution_contract': {'edge_bindings': [
                 {'copy_edge_id': 'actual-body', 'native_geometry_ids': [6],
                  'source_objects': [{'native_object_id': 3, 'slide_id': 'p'}],
                  'target_objects': [{'native_object_id': 4, 'slide_id': 'p'}]},
             ]}},
        ]}

    def test_body_connection_and_separate_storyline(self):
        presentation_fixture(self.presentation)
        proof = verify(self.graph, self.design, self.presentation)
        self.assertEqual(proof['content_pages'][0]['body_connector_ids'], [6])
        self.assertEqual(proof['content_pages'][0]['storyline_object_ids'], [2])

    def test_independent_storyline_can_span_native_text_objects(self):
        presentation_fixture(self.presentation, split_title=True)
        self.design['slides'][0]['copy_unit_map']['h'].append({'native_object_id': 7})
        proof = verify(self.graph, self.design, self.presentation)
        self.assertEqual(proof['content_pages'][0]['storyline_object_ids'], [2, 7])

    def test_native_connection_cannot_attach_to_title(self):
        presentation_fixture(self.presentation, start=2)
        with self.assertRaisesRegex(ValueError, 'native connector attaches'):
            verify(self.graph, self.design, self.presentation)

    def test_below_title_proxy_is_not_a_body_endpoint(self):
        presentation_fixture(self.presentation, start=5)
        with self.assertRaisesRegex(ValueError, 'unmapped substitute'):
            verify(self.graph, self.design, self.presentation)

    def test_connection_cannot_render_semantic_title_support_as_arrow(self):
        presentation_fixture(self.presentation)
        binding = self.design['slides'][0]['medium_execution_contract']['edge_bindings'][0]
        binding['copy_edge_id'] = 'support'
        with self.assertRaisesRegex(ValueError, 'visible connection uses a Storyline'):
            verify(self.graph, self.design, self.presentation)


if __name__ == '__main__':
    unittest.main()
