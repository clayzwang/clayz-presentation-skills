"""Apply the approved page deductions before calculating training feedback."""

import copy
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import tempfile


MODULE_DIR = Path(__file__).resolve().parent
if not (MODULE_DIR / 'training_feedback.py').is_file():
    sys.path.insert(0, str(MODULE_DIR.parent / 'prepared-inputs/paired-r03/tool/scripts'))

import page_role_scoring
import training_feedback
import visual_scoring_r08


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{label} must be an integer in [{low}, {high}]')
    return value


@contextmanager
def weights_input(knowledge):
    """Project the release's byte-verified parent weight table for the scorer."""
    manifest_raw = (knowledge / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_raw)
    table_name = training_feedback.TABLE_NAME
    if table_name not in manifest['files']:
        yield knowledge, None
        return
    table_raw = training_feedback.read_pinned(knowledge, manifest, table_name)
    table = json.loads(table_raw)
    version = manifest['version']
    parent = table['knowledge_version']
    if parent == version:
        yield knowledge, None
        return
    revision = manifest.get('revision')
    if (parent != manifest.get('lineage', {}).get('base_version')
            or revision != 'native.03' or version != f'{parent}.{revision}'):
        raise ValueError('Weight table version is not the declared parent of this release')
    index_name = training_feedback.COMPOSITION_INDEX
    index_raw = training_feedback.read_pinned(knowledge, manifest, index_name)
    normalized_table = json.dumps({**table, 'knowledge_version': version},
                                  sort_keys=True, separators=(',', ':')).encode()
    normalized_manifest = copy.deepcopy(manifest)
    normalized_manifest['files'][table_name] = hashlib.sha256(normalized_table).hexdigest()
    with tempfile.TemporaryDirectory(prefix='rd78-weights-') as location:
        projection = Path(location)
        (projection / index_name).parent.mkdir()
        (projection / index_name).write_bytes(index_raw)
        (projection / table_name).write_bytes(normalized_table)
        (projection / 'manifest.json').write_text(json.dumps(normalized_manifest))
        provenance = {
            'original_knowledge_manifest_sha256': hashlib.sha256(manifest_raw).hexdigest(),
            'original_weight_table_sha256': hashlib.sha256(table_raw).hexdigest(),
            'original_weight_table_version': parent,
            'registered_knowledge_version': version,
            'projected_weight_table_sha256': normalized_manifest['files'][table_name],
            'projected_field': 'knowledge_version',
        }
        yield projection, provenance


def normalize_scores(page_order, raw_rows, visuals, page_roles, frozen_endpoints):
    """Bind observed objects, compute final points and validate each adjustment."""
    if list(page_order) != [row['page_id'] for row in raw_rows]:
        raise ValueError('Scoring must follow the complete delivered page order')
    if set(visuals) != set(page_order):
        raise ValueError('Each scored page needs the current image and editable-object inventory')
    rows = copy.deepcopy(raw_rows)
    for row in rows:
        page = row['page_id']
        seen = visuals[page]
        if row['image_sha256'] != seen['image_sha256']:
            raise ValueError(f'{page} scoring is bound to a different preview')
        numbers = row['scores']
        for dimension, limit in training_feedback.LIMITS.items():
            integer(numbers[dimension]['points'], 0, limit, dimension)
        classification = row['visual_classification']
        if classification['base_points'] != numbers['relationships']['points']:
            raise ValueError(f'{page} classification deduction changed its base')
        numbers['relationships']['points'] = max(
            0, classification['base_points'] - classification['deduction'])
        alignment = row['connector_alignment']
        connector = row['connector_scoring']
        adjustment = max(-2, min(2, alignment['before_deduction'] - alignment['deduction']))
        if connector['status'] not in {'observed', 'not_applicable', 'unobserved'}:
            raise ValueError(f'{page} connector observation status is invalid')
        line_ids = connector['object_ids']
        if (not isinstance(line_ids, list) or any(type(identity) is not int for identity in line_ids)
                or len(line_ids) != len(set(line_ids)) or not set(line_ids) <= set(seen['connector_ids'])
                or bool(line_ids) != (connector['status'] == 'observed')
                or not isinstance(connector['evidence'], str) or not connector['evidence'].strip()):
            raise ValueError(f'{page} connector score needs a current native object and visual observation')
        if connector['status'] == 'not_applicable' and seen['connector_ids']:
            raise ValueError(f'{page} contains native connectors')
        if connector.get('adjustment') not in (None, adjustment):
            raise ValueError(f'{page} connector score differs from effective alignment adjustment')
        connector['adjustment'] = adjustment
        numbers['visual']['points'] = max(0, min(30, numbers['visual']['points'] + adjustment))
        visual_scoring_r08.validate_page(row, seen['native_ids'], seen['connector_ids'])

    previews = [{'page_id': row['page_id'], 'image_sha256': row['image_sha256'],
                 'read_order': row['scores']['read_order']['points']} for row in rows]
    base_by_page = {page['page_id']: page['read_order'] for page in previews}
    if any(values['base_read_order'] != base_by_page.get(values['page_id'])
           for values in page_roles.values()):
        raise ValueError('Endpoint deduction must use the original page read-order base')
    fields = ('page_id', 'image_sha256', 'status', 'evidence')
    endpoint = page_role_scoring.score_page_roles(
        previews, {role: {key: values[key] for key in fields}
                   for role, values in page_roles.items()})
    for row in rows:
        row['scores']['read_order']['points'] = endpoint['read_order_by_page'][row['page_id']]
    verified_roles = page_role_scoring.verify_formal_scores(rows, page_roles, frozen_endpoints)
    totals, mean = training_feedback.score_pages(page_order, rows)
    return rows, {'page_roles': verified_roles, 'page_totals': totals,
                  'page_mean': {'numerator': mean.numerator, 'denominator': mean.denominator}}


def feedback(knowledge, page_order, rows, adoption, next_version, expected_scores, visuals):
    if not set(adoption) <= set(page_order):
        raise ValueError('Actual knowledge adoption cites an unrelated page')
    for page, candidates in adoption.items():
        for objects in candidates.values():
            if (not objects or any(type(identity) is not int for identity in objects)
                    or not set(objects) <= set(visuals[page]['native_ids'])):
                raise ValueError('Actual adoption cites absent native objects')
    with weights_input(knowledge) as (scoring_input, provenance):
        table, attribution = training_feedback.first_production_feedback(
            scoring_input, page_order, rows, adoption, next_version)
    if provenance is not None:
        attribution['weight_source_projection'] = provenance
    if any(attribution[key] != expected_scores[key] for key in ('page_totals', 'page_mean')):
        raise ValueError('Weight feedback must consume the formal scores after all adjustments')
    return table, attribution


def route_findings(run_id, issues, visuals, stage_artifacts):
    """Bind each assessment to observed evidence and the identified causal stage."""
    stage_order = ('logic', 'copy', 'art', 'output')
    seen_ids = set()
    scored_impacts = set()
    routed = []
    for issue in issues:
        identity = issue['id']
        page = issue['page_id']
        if (not identity or identity in seen_ids or issue['run_id'] != run_id
                or page not in visuals or issue['image_sha256'] != visuals[page]['image_sha256']):
            raise ValueError('Finding needs unique identity and the current run and image')
        seen_ids.add(identity)
        objects = issue['object_ids']
        if (not isinstance(objects, list) or any(type(item) is not int for item in objects)
                or not set(objects) <= set(visuals[page]['native_ids'])
                or not (objects or issue.get('region')) or not issue['observation'].strip()):
            raise ValueError('Finding needs observable current native objects or a visible region')
        points = integer(issue['deduction'], 0, 30, 'finding deduction')
        impact = (page, issue['impact'])
        if not issue['impact'].strip() or (points and impact in scored_impacts):
            raise ValueError('One page impact may be deducted only once')
        if points:
            scored_impacts.add(impact)
        actions = issue['actions']
        for action in actions:
            stage = action['stage']
            if (stage not in stage_order or action['source_sha256'] not in stage_artifacts.get(stage, set())
                    or not action['object_or_location'].strip() or not action['cause'].strip()
                    or not action['check'].strip()):
                raise ValueError('Stage action must cite current upstream evidence and a verifiable change')
        independent_causes = [action for action in actions if action['relation'] == 'cause']
        if actions and (not independent_causes
                        or any(action['relation'] not in {'cause', 'follow-through'} for action in actions)):
            raise ValueError('Dependent work requires at least one evidenced causal stage')
        owner = min((action['stage'] for action in independent_causes), key=stage_order.index,
                    default=None)
        if owner is None and not issue.get('unresolved_reason', '').strip():
            raise ValueError('Unresolved attribution needs an explicit evidence limitation')
        routed.append({**issue, 'earliest_evidenced_owner': owner})
    return routed
