"""问答、直接查询与药箱共用的相互作用结果。"""

DISCLAIMER = '本系统提供用药知识查询与风险提示，仅供参考，不替代医生或药师的专业判断。'
DDINTER_ATTRIBUTION = '药物相互作用数据来自 DDInter（CC BY-NC-SA 4.0）'
DISEASE_NOTICE = '这些关联来自 OpenCMKG，不是临床指南，也不是个人用药建议。请勿据此自行选药。'
QUERY_FAILED = '本次查询未能完成，暂时无法提供判断。请稍后重试。'

LEVEL_INFO = {
    'Major': ('高风险', '联用可能造成严重后果。请先咨询医生或药师；如已在用药，请勿自行调整剂量或停药。'),
    'Moderate': ('中等风险', '联用可能需要专业评估或监测。请咨询医生或药师，不要自行调整剂量。'),
    'Minor': ('轻微', '已记录轻微相互作用，实际影响因人而异。如有疑问，请咨询医生或药师。'),
    'Unknown': ('严重程度未知', '已有相互作用记录，但严重程度尚不明确。联用前请咨询医生或药师。'),
}


def covered_names(session, names):
    rows = session.run(
        'MATCH (drug:Drug) WHERE drug.name IN $names '
        'AND EXISTS { MATCH (drug)-[:INTERACTS_WITH]-(:Drug) } '
        'RETURN DISTINCT drug.name AS name', names=list(names))
    return {row['name'] for row in rows}


def guidance(found, level=None, *, missing=()):
    if found:
        level = level if level in LEVEL_INFO else 'Unknown'
        label, hint = LEVEL_INFO[level]
        result = 'unknown_severity' if level == 'Unknown' else 'graded'
        note = ''
    else:
        level = None
        result = 'insufficient_data' if missing else 'no_record'
        label = '数据不足' if missing else '暂无组合记录'
        note = (f"本系统缺少{'、'.join(missing)}的相互作用数据，暂无法评估这两种药物的联用风险。"
                if missing else '两种药物各有相互作用数据，但未查到这一组合的记录。')
        hint = '这不代表可以同服。联用前请核对药品说明书，并咨询医生或药师。'
    return dict(interaction_status=result, level=level, level_label=label, note=note,
                missing_drugs=[] if found else list(missing), risk_hint=hint)
