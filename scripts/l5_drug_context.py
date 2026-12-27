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
COMBINE_WORD = r'(?:一起(?:服用|吃|用|喝|服|使用)?|同服|合用|联用|同时(?:服用|吃|用|服)|配着吃)'
RISK_WORD = (r'(?:有(?:没有|什么)?(?:相互作用(?:风险)?|相互作用记录|风险|危险|问题)(?:吗|呢|么)?'
             r'|安全吗|会(?:不会)?(?:有)?(?:相互作用|风险|危险|问题)'
             r'|(?:可以|行|好)吗|吗|呢|么)')
MODAL = r'(?:能不能|可不可以|能否|能|可以|会不会|会)'
SAFE_SUFFIX = re.compile(
    rf'\s*(?:'
    rf'{MODAL}?\s*{COMBINE_WORD}\s*(?:{RISK_WORD})?'
    rf'|{MODAL}\s*有(?:没有|什么)?(?:相互作用(?:风险)?|相互作用记录|风险|危险|问题)'
    rf'|有(?:没有|什么)?(?:相互作用(?:风险)?|相互作用记录|风险|危险|问题)(?:{MODAL})?'
    rf'|相互作用(?:是什么|有哪些)?|安全吗'
    rf')\s*[？?。.!！]*\s*'
)


PREFIX_PATTERN = r'(?:请问|你好[,，]?|帮我看看|我想问(?:一下)?|想问(?:一下)?)[,，]?\s*'
NAME_PATTERN = r'[A-Za-z0-9\u4e00-\u9fff·-]{1,64}?'
PAIR_SHAPE = re.compile(
    rf'^\s*(?:{PREFIX_PATTERN})?(?P<left>{NAME_PATTERN})\s*(?P<sep>[+＋])\s*'
    rf'(?P<right>{NAME_PATTERN})(?:\s*{SAFE_SUFFIX.pattern})?\s*$')
WORD_PAIR_SHAPE = re.compile(
    rf'^\s*(?:{PREFIX_PATTERN})?(?P<left>{NAME_PATTERN})\s*(?P<sep>[和与跟及同])\s*'
    rf'(?P<right>{NAME_PATTERN})\s*{SAFE_SUFFIX.pattern}\s*$')


def explicit_pair_question(question, drug_names=None):
    """先预筛句式；仅两个不同的完整药名可以跳过模型分类。"""
    match = PAIR_SHAPE.fullmatch(question) or WORD_PAIR_SHAPE.fullmatch(question)
    if not match:
        return False
    return match['left'] != match['right'] and (drug_names is None or
            (match['left'] in drug_names and match['right'] in drug_names))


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
