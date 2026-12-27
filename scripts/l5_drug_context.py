"""联用追问只接受紧邻一轮可核实的药名，不由生成模型挑选药物。"""

import re
from dataclasses import dataclass

from l5_entity_linking import resolve, scan


PAIR = re.compile(r'(?:这|那|上述|以上|前面|刚才)(?:个)?(?:两|二|2|俩)(?:种|个|款|味|类)?(?:药物|药品|药)?|两者|它们|这俩|它俩|二者|这[些几]种?药|这几款药')
SINGLE = re.compile(r'这(?:个|种|款)?药(?:物|品)?|那(?:个|种|款)?药(?:物|品)?|该药(?:物|品)?|(?<!其)它(?!们)')
COMBINE = re.compile(r'一起(?:服用|吃|用|喝|服|使用)|同服|合用|联用|同时(?:吃|用|服)|相互作用|配着吃')
OMITTED = re.compile(r'(?:那|请问|所以|那么)?(?:能不能|能否|可不可以|能|可以|有|有没有|会不会)?'
                      r'(?:一起(?:服用|吃|用|喝|服|使用)|同服|合用|联用|同时(?:吃|用|服用)|相互作用|配着吃)'
                      r'(?:有风险|有危险|有问题|安全吗|吗|呢|么)?[?？。]*')


def last_exchange(history):
    for index in range(len(history) - 1, -1, -1):
        if history[index][0] == 'user':
            return history[index:index + 2]
    return []


@dataclass(frozen=True)
class Mentions:
    drugs: tuple[str, ...]
    ambiguous: bool


def mentions(text, names, prefixes, aliases, max_len, drug_names):
    drugs = []
    ambiguous = False
    for _, _, piece, kind in scan(text, names, prefixes, max_len):
        result = resolve(piece, kind, ('Drug',), names, prefixes, aliases=aliases)
        if result['status'] == '需澄清':
            ambiguous = True
        node = result['node']
        if node and node in drug_names and node not in drugs:
            drugs.append(node)
    return Mentions(tuple(drugs), ambiguous)


def resolve_pair(question, current, previous):
    """返回完整问题；无法唯一确定两种不同药物时返回 None。"""
    pair = PAIR.search(question)
    single = SINGLE.search(question)
    omitted = OMITTED.fullmatch(re.sub(r'\s+', '', question))
    if not pair and not single and not omitted:
        return question
    if current.ambiguous or previous.ambiguous:
        return None
    if pair or omitted:
        if current.drugs or len(previous.drugs) != 2 or single:
            return None
        names = '和'.join(previous.drugs)
        return PAIR.sub(names, question, count=1) if pair else names + question
    if (len(current.drugs) == 1 and len(previous.drugs) == 1
            and previous.drugs[0] != current.drugs[0]):
        return SINGLE.sub(previous.drugs[0], question, count=1)
    return None
