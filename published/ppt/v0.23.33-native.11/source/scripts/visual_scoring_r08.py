"""Bind the R08 scoring addendum to actual native page observations."""

from hashlib import sha256


RULE_FILE = 'R08-visual-classification-and-connector-alignment.md'
BINDING = {
    'contract': 'ppt.visual-classification-and-connector-alignment/1',
    'first_round': 'R08',
    'source_sha256': 'a6263749278946d4afe8eb57b322105b068c62b22c43525d104d5e680d9ac68c',
}


def applies(round_name):
    return int(round_name.removeprefix('R')) >= 8


def rubric(path, round_name):
    if not applies(round_name):
        return None
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != BINDING['source_sha256']:
        raise ValueError('The approved R08 visual scoring addendum changed')
    return {
        **BINDING,
        'approved_rules': raw.decode('utf-8'),
        'visual_classification': {
            'base_points': '关系基分，0–25 整数，暂未计入本项影响。',
            'deduction': '本页分类扣分，0–4 正整数或零。关系最终分为 max(0, base_points - deduction)。',
            'status': 'clear、deficient、not_applicable 或 unobserved。仅 deficient 扣 1–4 分。',
            'object_ids': '明确或缺失的分类所涉及的真实原生对象 ID。clear 和 deficient 至少一项。',
            'observation': '冻结页图上实际看见的组、节点类别、可定位线索和回读情况。',
            'reason': '解释分类分值的依据，并说明观察范围。',
        },
        'connector_alignment': {
            'before_deduction': '其他可见连线视觉作用的净分，-2 至 +2 整数，暂未计入对齐。',
            'deduction': '本页对齐扣分，0–2 正整数或零。连线净调整为 clamp(before_deduction - deduction, -2, 2)。',
            'status': 'aligned、misaligned、purposeful_diagonal、not_applicable 或 unobserved。仅 misaligned 扣 1–2 分。',
            'object_ids': '用于几何观察的真实原生线 ID，须同时列于连线页级观察。',
            'observation': '冻结页图上实际所见。写清应有轴向、轴、端点、折转、读序及设计目的。',
            'reason': '解释对齐扣分或有意斜线理由，并保留未观察范围。',
        },
    }


def observed_record(row, field, value_key, statuses, native_ids, inactive):
    item = row.get(field)
    required = {value_key, 'deduction', 'status', 'object_ids', 'observation', 'reason'}
    page = row['page_id']
    if not isinstance(item, dict) or set(item) != required or item['status'] not in statuses:
        raise ValueError(f'{page} requires complete {field} evidence')
    if any(not isinstance(item[k], str) or not item[k].strip() for k in ('observation', 'reason')):
        raise ValueError(f'{page} {field} needs visual observation and a reason')
    ids = item['object_ids']
    if (not isinstance(ids, list) or any(type(k) is not int for k in ids)
            or len(set(ids)) != len(ids) or not set(ids) <= set(native_ids)):
        raise ValueError(f'{page} {field} must use actual native objects')
    if bool(ids) != (item['status'] not in inactive):
        raise ValueError(f'{page} {field} object evidence must match its observation status')
    return item


def validate_page(row, native_ids, native_connectors):
    """Require the two real observations and that their deductions reach formal totals."""
    page = row['page_id']
    inactive = {'not_applicable', 'unobserved'}
    classification = observed_record(row, 'visual_classification', 'base_points',
                                     {'clear', 'deficient'} | inactive, native_ids, inactive)
    base, penalty = classification['base_points'], classification['deduction']
    if (type(base) is not int or not 0 <= base <= 25 or type(penalty) is not int
            or penalty not in (range(1, 5) if classification['status'] == 'deficient' else (0,))):
        raise ValueError(f'{page} invalid visual classification deduction')
    if row['scores']['relationships']['points'] != max(0, base - penalty):
        raise ValueError(f'{page} relationship score must include the visual classification deduction')

    connectors = row['connector_scoring']
    alignment = observed_record(row, 'connector_alignment', 'before_deduction',
                                {'aligned', 'misaligned', 'purposeful_diagonal'} | inactive,
                                set(native_connectors) & set(connectors['object_ids']), inactive)
    before, penalty = alignment['before_deduction'], alignment['deduction']
    if (type(before) is not int or before not in range(-2, 3) or type(penalty) is not int
            or penalty not in ((1, 2) if alignment['status'] == 'misaligned' else (0,))):
        raise ValueError(f'{page} invalid connector alignment deduction')
    if connectors['status'] != 'observed' and (alignment['status'] not in inactive or before != 0):
        raise ValueError(f'{page} alignment scoring requires a matched visual connector observation')
    if connectors['status'] == 'observed' and alignment['status'] == 'not_applicable':
        raise ValueError(f'{page} observed connectors require an alignment judgment or documented uncertainty')
    if connectors['adjustment'] != max(-2, min(2, before - penalty)):
        raise ValueError(f'{page} page connector score must include the alignment deduction')
    return {'visual_classification': classification, 'connector_alignment': alignment}
