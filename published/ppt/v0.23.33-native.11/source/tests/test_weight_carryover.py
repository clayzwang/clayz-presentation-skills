"""Verify that a second score cannot change the first production's versioned weights."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from training_feedback import COMPOSITION_INDEX, TABLE_CONTRACT, TABLE_NAME
from weight_carryover import verify_weight_carryover


def package(path, version, values, include_table=True):
    folder = path / 'composition'
    folder.mkdir(parents=True, exist_ok=True)
    index = b'\n'.join(json.dumps({'id': identity}).encode() for identity in values)
    (path / COMPOSITION_INDEX).write_bytes(index)
    files = {COMPOSITION_INDEX: hashlib.sha256(index).hexdigest()}
    if include_table:
        table = json.dumps({'contract': TABLE_CONTRACT, 'knowledge_version': version,
                            'default_weight': '1.00', 'weights': values}).encode()
        (path / TABLE_NAME).write_bytes(table)
        files[TABLE_NAME] = hashlib.sha256(table).hexdigest()
    (path / 'manifest.json').write_text(json.dumps({'version': version, 'files': files}))


class WeightCarryoverTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.first = Path(folder.name) / 'first'
        self.supplemented = Path(folder.name) / 'supplemented'
        package(self.first, 'first', {'CU0001': '1.01', 'CU0002': '0.99', 'CU0003': '1.00'})

    def test_preserve_first_production_and_start_new_option_at_neutral(self):
        package(self.supplemented, 'supplement',
                {'CU0001': '1.01', 'CU0002': '0.99', 'CU0003': '1.00', 'CU0004': '1.00'})
        proof = verify_weight_carryover(self.first, self.supplemented)
        self.assertEqual(proof['carried_candidate_count'], 3)
        self.assertEqual(proof['added_neutral_candidates'], ['CU0004'])
        self.assertNotEqual(proof['first_knowledge']['table_sha256'], proof['supplemented_knowledge']['table_sha256'])

    def test_second_score_is_not_a_weight_update(self):
        package(self.supplemented, 'supplement', {'CU0001': '1.02', 'CU0002': '0.99', 'CU0003': '1.00'})
        with self.assertRaisesRegex(ValueError, 'changed first-production weights: CU0001'):
            verify_weight_carryover(self.first, self.supplemented)

    def test_successor_loads_its_pinned_table(self):
        package(self.supplemented, 'supplement', {'CU0001': '1.01', 'CU0002': '0.99'}, include_table=False)
        with self.assertRaisesRegex(ValueError, 'their own verified weight table'):
            verify_weight_carryover(self.first, self.supplemented)


if __name__ == '__main__':
    unittest.main()
