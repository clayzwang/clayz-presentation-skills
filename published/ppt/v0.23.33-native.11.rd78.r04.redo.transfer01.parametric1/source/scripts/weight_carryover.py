#!/usr/bin/env python3
"""Verify that supplementation carries the first production's learned weights forward."""

import argparse
import json
from pathlib import Path

from training_feedback import read_weights


def verify_weight_carryover(first_knowledge, supplemented_knowledge):
    first, original = read_weights(first_knowledge)
    second, updated = read_weights(supplemented_knowledge)
    if not original['table_sha256'] or not updated['table_sha256']:
        raise ValueError('Both complete knowledge versions must contain their own verified weight table')
    if original['knowledge_version'] == updated['knowledge_version']:
        raise ValueError('The supplemented weight table must name its own knowledge version')
    changed = sorted(identity for identity, weight in first.items() if second.get(identity) != weight)
    if changed:
        raise ValueError('Supplementation changed first-production weights: ' + ', '.join(changed))
    added = sorted(second.keys() - first.keys())
    if any(second[identity] != '1.00' for identity in added):
        raise ValueError('New optional candidates must start at neutral weight')
    return {'status': 'verified', 'first_knowledge': original, 'supplemented_knowledge': updated,
            'carried_candidate_count': len(first), 'added_neutral_candidates': added,
            'changed_first_production_weights': []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('supplemented', type=Path)
    args = parser.parse_args()
    result = verify_weight_carryover(args.first, args.supplemented)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
