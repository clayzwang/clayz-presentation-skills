#!/usr/bin/env python3
"""Read versioned layout weights and aggregate the first production's page evidence."""

import argparse
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
from pathlib import Path


LIMITS = {'read_order': 25, 'relationships': 25, 'text': 20, 'visual': 30}
TABLE_NAME = 'candidate-layout-weights.json'
TABLE_CONTRACT = 'ppt.layout-candidate-weights/1'
COMPOSITION_INDEX = 'composition/understandings.jsonl'


def read_pinned(root, manifest, relative):
    source = root / relative
    if source.resolve().relative_to(root.resolve()).as_posix() != relative:
        raise ValueError(f'Unexpected knowledge file location: {relative}')
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest['files'][relative]:
        raise ValueError(f'Knowledge file differs from the current manifest: {relative}')
    return data


def read_weights(root):
    """Use trained optional composition entries, excluding skills and principles."""
    manifest_bytes = (root / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    entries = read_pinned(root, manifest, COMPOSITION_INDEX)
    ids = {json.loads(line)['id'] for line in entries.splitlines() if line.strip()}
    if not ids:
        raise ValueError('The current composition index contains no candidates')
    if TABLE_NAME in manifest['files']:
        data = read_pinned(root, manifest, TABLE_NAME)
        table = json.loads(data)
        if (table['contract'] != TABLE_CONTRACT or table['knowledge_version'] != manifest['version']
                or table['default_weight'] != '1.00' or set(table['weights']) != ids):
            raise ValueError('The weights do not describe the current version and its exact candidate set')
        weights = table['weights']
        if any(not isinstance(value, str) or not Decimal(value).is_finite()
               or f'{Decimal(value):.2f}' != value for value in weights.values()):
            raise ValueError('Candidate weights must be finite decimal strings with two decimal places')
        table_sha = hashlib.sha256(data).hexdigest()
    else:
        if (root / TABLE_NAME).exists():
            raise ValueError('Unpinned weight table in the current knowledge package')
        weights = dict.fromkeys(ids, '1.00')
        table_sha = None
    return weights, {'knowledge_version': manifest['version'],
                     'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
                     'composition_index_sha256': manifest['files'][COMPOSITION_INDEX],
                     'table_sha256': table_sha, 'candidate_count': len(ids)}


def rank_candidates(root, choices):
    """Sort applicable optional choices by fit group, then weight within the group."""
    weights, provenance = read_weights(root)
    if not choices:
        raise ValueError('Provide the considered optional candidates with their assessed fit')
    decisions = [(page['page_id'], page['decision_id']) for page in choices]
    if len(set(decisions)) != len(decisions) or any(not all(key) for key in decisions):
        raise ValueError('Each page must record each candidate decision once')
    pages = []
    for page in choices:
        candidates = page['candidates']
        ids = [candidate['id'] for candidate in candidates]
        if not candidates or len(set(ids)) != len(ids) or not set(ids) <= weights.keys():
            raise ValueError(f"{page['page_id']} has duplicate or unknown optional candidates")
        if any(type(row['fit_group']) is not int or row['fit_group'] < 0
               or not isinstance(row['fit_reason'], str) or not row['fit_reason'].strip()
               for row in candidates):
            raise ValueError('Each candidate needs an applicability reason and its assessed fit group')
        ranked = sorted((row | {'weight': weights[row['id']]} for row in candidates),
                        key=lambda row: (row['fit_group'], -Decimal(row['weight'])))
        pages.append({'page_id': page['page_id'], 'decision_id': page['decision_id'], 'ranked': ranked})
    return {**provenance, 'pages': pages}


def score_pages(page_order, scores):
    """Compare all pages against the exact arithmetic mean of their whole-point totals."""
    if not page_order or list(page_order) != [page['page_id'] for page in scores] or len(set(page_order)) != len(page_order):
        raise ValueError('Scores must include every delivered page exactly once in order')
    totals = {}
    for page in scores:
        dimensions = page['scores']
        if set(dimensions) != set(LIMITS):
            raise ValueError(f"{page['page_id']} lacks a required score dimension")
        for key, row in dimensions.items():
            if (type(row['points']) is not int or not 0 <= row['points'] <= LIMITS[key]
                    or not isinstance(row['evidence'], str) or not row['evidence'].strip()):
                raise ValueError(f"{page['page_id']} score {key} needs bounded points and evidence")
        if any(not isinstance(page.get(key), list) for key in ('unknowns', 'disagreements')):
            raise ValueError('Record unknowns and disagreements explicitly for every page')
        totals[page['page_id']] = sum(row['points'] for row in dimensions.values())
    return totals, Fraction(sum(totals.values()), len(totals))


def first_production_feedback(root, page_order, scores, adoption, next_version):
    """Produce reusable weights and a separate, case-private scoring audit."""
    weights, provenance = read_weights(root)
    totals, mean = score_pages(page_order, scores)
    votes = {}
    audit = []
    for page in scores:
        page_id = page['page_id']
        applicable = page['applicable_ids']
        if len(set(applicable)) != len(applicable) or not set(applicable) <= weights.keys():
            raise ValueError(f'{page_id} contains an unknown or duplicate optional candidate')
        applied = adoption.get(page_id, {})
        if not set(applied) <= set(applicable):
            raise ValueError(f'{page_id} must account for all observed author adoptions')
        grouped = {}
        for claim in page['attributions']:
            candidate = claim['id']
            disposition = claim['disposition']
            if candidate not in applicable or claim['dimension'] not in LIMITS:
                raise ValueError(f'{page_id} attribution has an unknown candidate or score dimension')
            if disposition not in ('contribution', 'poor_fit', 'uncertain', 'unrelated', 'disputed'):
                raise ValueError(f'{page_id} contains an unsupported attribution type')
            object_ids = claim['object_ids']
            evidenced = (disposition in ('contribution', 'poor_fit') and bool(object_ids)
                         and set(object_ids) <= set(applied.get(candidate, ()))
                         and bool(claim['evidence'].strip()))
            grouped.setdefault(candidate, []).append((claim, evidenced))
        for candidate in applicable:
            claims = grouped.get(candidate, [])
            directions = {claim['disposition'] for claim, verified in claims if verified}
            ambiguous = any(claim['disposition'] == 'disputed' for claim, _ in claims)
            vote = 0
            if not ambiguous and len(directions) == 1:
                if totals[page_id] > mean and directions == {'contribution'}:
                    vote = 1
                if totals[page_id] < mean and directions == {'poor_fit'}:
                    vote = -1
            votes[candidate] = votes.get(candidate, 0) + vote
            audit.append({'id': candidate, 'page_id': page_id, 'score': totals[page_id],
                          'actual_native_objects': applied.get(candidate, []), 'vote': vote,
                          'attributions': [{'claim': claim, 'matches_actual_adoption': matched}
                                           for claim, matched in claims]})
    step = Decimal('0.01')
    updated = weights.copy()
    changes = []
    for candidate, balance in sorted(votes.items()):
        change = step * ((balance > 0) - (balance < 0))
        updated[candidate] = f'{Decimal(weights[candidate]) + change:.2f}'
        changes.append({'id': candidate, 'balance': balance,
                        'old': weights[candidate], 'new': updated[candidate]})
    table = {'contract': TABLE_CONTRACT, 'knowledge_version': next_version,
             'default_weight': '1.00', 'weights': dict(sorted(updated.items()))}
    evidence = {'input': provenance, 'rubric': LIMITS, 'page_totals': totals,
                'page_mean': {'numerator': mean.numerator, 'denominator': mean.denominator},
                'page_attributions': audit, 'updates': changes}
    return table, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('knowledge', type=Path)
    parser.add_argument('choices', type=Path)
    args = parser.parse_args()
    choices = json.loads(args.choices.read_bytes())
    print(json.dumps(rank_candidates(args.knowledge, choices), ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
