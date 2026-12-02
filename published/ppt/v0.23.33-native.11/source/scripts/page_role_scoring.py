"""Bind and score report openings and closings without inferring reader judgments."""

import re


RULE_FILE = 'R09-approved-page-role-method.md'
BINDING = {
    'contract': 'ppt.training-page-role-scoring/1',
    'first_round': 'R09',
    'source_sha256': '784f486a67874dfaa71a4cf861fb683ee1f4a4b65525e9485358c7e56da426fa',
}
DEDUCTIONS = {'met': 0, 'partial': 3, 'missed': 6, 'unjudged': None}
ROLES = ('cover', 'closing')
COPY_GUIDANCE = (
    '首页首先让读者认出整稿对象和必要范围。尾页优先说出与全篇证据和限定一致、可复述的核心结论。'
    '与当前 Copy 原生图一同写入同一交付目录的 page-roles.json。'
    '格式为 {graph_sha256, roles:{cover:{page_id, expected},closing:{page_id, expected}}}。'
    'graph_sha256 是最终 Copy 图的 SHA256。两端使用实际首页和尾页的 ID，'
    'expected 分别写读者应认识的主题和应带走的全篇结论。一页稿分别记录两项。'
    'role-files.json 保留既有原生接口。每次实际 Copy 修订用当前图重新交接这份文件。'
)
ART_GUIDANCE = (
    '读取本次 Art 输入目录中的 copy-page-roles.json。首页用视觉第一层呈现 Copy 预期主题，'
    '尾页把与全稿一致的可复述判断放在视觉第一层。用实际全页原图核对并如实记录先看到的内容及限制。'
    '在本次 role-files.json 旁写 page-role-render-check.json。格式为 '
    '{copy_roles_sha256,render_manifest_sha256,roles:{cover:{page_id,image_sha256,first_visible},'
    'closing:{page_id,image_sha256,first_visible}}}。两个指纹分别取投影的 Copy 预期文件和本作者实际渲染清单。'
    '按实际清单首尾页填写原图指纹和观察。此为作者自查，独立读者另作判断。'
)
FIRST_GUIDANCE = (
    '先单独打开第 1 张实际页图。立刻写同一角色输出目录的 first-page-role-cover.json，'
    '忠实记录第一眼看到什么、认为全稿讲什么。按实际顺序读完整份后，以末页写 first-page-role-closing.json，'
    '记录第一眼看到什么及能带走的一句话。每份格式 '
    '{view_sha256,page_id,image_sha256,first_seen,takeaway,unavailable_reason}。'
    'view_sha256 取当前首读投影文件的 SHA256。first_seen/takeaway 保留观察原话。'
    '有观察时 unavailable_reason 为 null，无法形成观察时填具体原因。'
    '一页稿仍分别记录两项。按既有要求单独写首读答复和覆盖。'
    '首读只使用当前投影中的页图，直到本阶段结束。'
)
SCORING_GUIDANCE = (
    '逐项对照冻结首读原话、Copy 预期和当前整稿。'
    '在正式逐页评分 JSON 顶层加 page_roles，按 cover、closing 各登记 '
    '{page_id,image_sha256,status,evidence,base_read_order,reader_evidence_sha256}。'
    '证据指纹使用该职责冻结首读文件的 SHA256，没有该文件时用 null。'
    'status 为 met、partial、missed 或 unjudged，对应扣 0、3、6 或暂不扣分。'
    '冻结首读缺少第一眼或复述证据只可记 unjudged。evidence 写出具体差别或未核原因。'
    'base_read_order 先排除同一首尾职责影响，再按现有 25 分尺度评分。'
    '正式读序为基分减该职责扣分，下限 0。一页双职责使用同一基分和较大扣分。正文及其他维度沿用既有尺度。'
)


def applies(round_name):
    return int(round_name.removeprefix('R')) >= 9


def substantive(value):
    return isinstance(value, str) and bool(value.strip())


def endpoints(pages):
    ids = [page['page_id'] for page in pages]
    if not ids or len(ids) != len(set(ids)) or not all(substantive(value) for value in ids):
        raise ValueError('An ordered presentation must have distinct page IDs')
    return dict(zip(ROLES, (pages[0], pages[-1]), strict=True))


def check_roles(roles, pages, fields, *, images=False):
    if not isinstance(roles, dict) or set(roles) != set(ROLES):
        raise ValueError('Both endpoint roles must be recorded')
    for role, endpoint in endpoints(pages).items():
        row = roles[role]
        if (not isinstance(row, dict) or set(row) != fields or row['page_id'] != endpoint['page_id']
                or (images and row['image_sha256'] != endpoint['image_sha256'])):
            raise ValueError(f'{role} evidence must address the actual presentation endpoint')


def bind_copy(graph_sha256, graph, supplied):
    if set(supplied) != {'graph_sha256', 'roles'} or supplied['graph_sha256'] != graph_sha256:
        raise ValueError('Copy endpoint expectations must bind the final graph bytes')
    pages = [{'page_id': page['id']} for page in graph['pages']]
    check_roles(supplied['roles'], pages, {'page_id', 'expected'})
    if not all(substantive(row['expected']) for row in supplied['roles'].values()):
        raise ValueError('Copy must articulate both reader expectations')
    return supplied


def bind_art(copy_sha256, copy_roles, manifest_sha256, pages, supplied):
    if (set(supplied) != {'copy_roles_sha256', 'render_manifest_sha256', 'roles'}
            or (supplied['copy_roles_sha256'], supplied['render_manifest_sha256']) != (copy_sha256, manifest_sha256)):
        raise ValueError('Art endpoint checks must bind current Copy expectations and renders')
    check_roles(copy_roles, pages, {'page_id', 'expected'})
    check_roles(supplied['roles'], pages, {'page_id', 'image_sha256', 'first_visible'}, images=True)
    if not all(substantive(row['first_visible']) for row in supplied['roles'].values()):
        raise ValueError('Art must record both full-page render observations')
    return supplied


def blind_view(packet, packet_sha256):
    expected = {'user_request', 'pages', 'pptx', 'pdf'}
    if (packet['phase'] != 'first' or packet['role'] not in {'audit', 'final'}
            or set(packet['files']) != expected or packet['original_context_id'] is not None):
        raise ValueError('A neutral endpoint view requires the original visual first-reader projection')
    fields = ('slide_id', 'path', 'bytes', 'sha256')
    pages = [{key: page[key] for key in fields} for page in packet['files']['pages']]
    endpoints([{'page_id': page['slide_id']} for page in pages])
    return {'run_id': packet['run_id'], 'role': packet['role'], 'packet_sha256': packet_sha256,
            'guidance': FIRST_GUIDANCE, 'pages': pages}


def validate_impression(row, page, view_sha256):
    if (set(row) != {'view_sha256', 'page_id', 'image_sha256', 'first_seen', 'takeaway', 'unavailable_reason'}
            or (row['view_sha256'], row['page_id'], row['image_sha256'])
            != (view_sha256, page['page_id'], page['image_sha256'])):
        raise ValueError('First-glance evidence must bind the neutral view and actual endpoint image')
    if row['unavailable_reason'] is None:
        if not all(substantive(row[field]) for field in ('first_seen', 'takeaway')):
            raise ValueError('First-glance evidence needs both observations or an explicit limitation')
    elif (not substantive(row['unavailable_reason'])
          or not all(row[field] is None or substantive(row[field]) for field in ('first_seen', 'takeaway'))):
        raise ValueError('Use a substantive evidence limitation and preserve any available observation')
    return row


def score_page_roles(rendered_pages, judgments):
    check_roles(judgments, rendered_pages, {'page_id', 'image_sha256', 'status', 'evidence'}, images=True)
    if any(type(p['read_order']) is not int or not 0 <= p['read_order'] <= 25 for p in rendered_pages):
        raise ValueError('Read-order points must be integers from 0 to 25')
    if any(not re.fullmatch('[0-9a-f]{64}', p['image_sha256']) for p in rendered_pages):
        raise ValueError('Every rendered page requires a SHA256')
    results, deductions = [], {}
    for role in ROLES:
        judgment = judgments[role]
        if judgment['status'] not in DEDUCTIONS or not substantive(judgment['evidence']):
            raise ValueError('A recognized status and evidence are required')
        penalty = DEDUCTIONS[judgment['status']]
        page_id = judgment['page_id']
        deductions[page_id] = max(deductions.get(page_id, 0), penalty or 0)
        results.append({'role': role, **judgment, 'deduction': penalty})
    return {'judgments': results, 'read_order_by_page': {
        page['page_id']: max(0, page['read_order'] - deductions.get(page['page_id'], 0))
        for page in rendered_pages}}


def verify_formal_scores(rows, judgments, frozen):
    previews = [{'page_id': row['page_id'], 'image_sha256': row['image_sha256'],
                 'read_order': row['scores']['read_order']['points']} for row in rows]
    fields = {'page_id', 'image_sha256', 'status', 'evidence'}
    check_roles(judgments, previews, fields | {'base_read_order', 'reader_evidence_sha256'}, images=True)
    bases = {}
    for role, row in judgments.items():
        observation = frozen[role]
        available = observation is not None and observation['observation']['unavailable_reason'] is None
        if (row['reader_evidence_sha256'] != (observation['file']['sha256'] if observation else None)
                or (not available and row['status'] != 'unjudged')):
            raise ValueError(f'{role} formal score lacks its actual frozen first-glance evidence')
        if bases.setdefault(row['page_id'], row['base_read_order']) != row['base_read_order']:
            raise ValueError('Both roles of a one-page presentation must share a single read-order base')
    baselines = [{**page, 'read_order': bases.get(page['page_id'], page['read_order'])} for page in previews]
    result = score_page_roles(baselines, {role: {key: row[key] for key in fields} for role, row in judgments.items()})
    if result['read_order_by_page'] != {p['page_id']: p['read_order'] for p in previews}:
        raise ValueError('Formal read-order points must include the verified endpoint deduction')
    return [{**row, 'base_read_order': bases[row['page_id']],
             'reader_evidence_sha256': judgments[row['role']]['reader_evidence_sha256']}
            for row in result['judgments']]
