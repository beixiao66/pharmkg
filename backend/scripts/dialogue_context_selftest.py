#!/usr/bin/env python3
"""多轮联用追问回归：只从紧邻上下文补药名，多药或歧义先澄清，不访问图谱。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent
for path in (str(BACKEND), str(REPO_ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

from l5_pipeline import run_turn  # noqa: E402
from l5_drug_context import explicit_pair_question  # noqa: E402
from app.interaction_guidance import guidance, QUERY_FAILED

PASSED = []
FAILED = []
DRUGS = ("骨肽片", "双蚁祛湿通络胶囊", "洛索洛芬钠胶囊", "洛索洛芬钠片",
         "卡维地洛片", "依度沙班", "布洛芬", "氯沙坦钾片", "氯沙坦钾氢氯噻嗪片",
         "非布司他", "缬沙坦片", "缬沙坦氨氯地平片")
NAMES = set(DRUGS) | {"阿司匹林肠溶片", "阿司匹林片", "类风湿关节炎"}
PREFIXES = {
    "卡维地洛": [("卡维地洛片", ("Drug",))],
    "阿司匹林": [("阿司匹林肠溶片", ("Drug",)), ("阿司匹林片", ("Drug",))],
    "氯沙坦": [("氯沙坦钾片", ("Drug",)), ("氯沙坦钾氢氯噻嗪片", ("Drug",))],
    "缬沙坦": [("缬沙坦片", ("Drug",)), ("缬沙坦氨氯地平片", ("Drug",))],
}
STATE = {
    "names": NAMES, "prefixes": PREFIXES, "aliases": {}, "pinyin": None,
    "max_len": max(map(len, NAMES)), "fewshot": [], "drug_names": frozenset(DRUGS),
}
SETTINGS = SimpleNamespace(llm_model="fake-dialogue-model")


class FakeModel:
    def __init__(self, replies=()):
        self.replies = list(replies)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        content = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class NoQuery:
    def run(self, *_args, **_kwargs):
        raise AssertionError("澄清或仅改写场景不应进入图谱查询")


def check(name, condition, detail=""):
    (PASSED if condition else FAILED).append(name)
    print(f"  {'✓' if condition else '✗'} {name} {detail}", flush=True)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    state = lambda _session: STATE
    print("多轮联用追问 · 药名歧义与上下文边界")
    check('有记录但无等级不等于未查到或高风险',
          all(guidance(True, level)['interaction_status'] == 'unknown_severity'
              and '最坏' not in guidance(True, level)['risk_hint']
              for level in ('Unknown', '', None)))
    check('轻微分级不作无需处理的承诺', '无需' not in guidance(True, 'Minor')['risk_hint'])
    check('有覆盖但无组合记录仍提示不能确认同服',
          guidance(False)['interaction_status'] == 'no_record'
          and '不代表可以同服' in guidance(False)['risk_hint'])

    class BrokenEvidence:
        def run(self, query, **params):
            if 'pairs' in params:
                raise RuntimeError('mock evidence error')
            return []

    out = run_turn(BrokenEvidence(), FakeModel(['MATCH (drug:Drug) RETURN drug.name']),
                   SETTINGS, '骨肽片和依度沙班能一起吃吗？', intent_method='rule', load_state=state)
    check('证据查询异常不伪装成空结果', out['step'] == '执行失败' and out['answer'] == QUERY_FAILED
          and out.get('faithful') is None and not out.get('interaction_status'), str(out['step']))
    model = FakeModel(['相互作用'])
    out = run_turn(NoQuery(), model, SETTINGS, "氯沙坦 + 非布司他",
                   intent_method="llm", load_state=state)
    check("简称匹配多个药品时返回单选分组并保留已识别药物",
          out["step"] == "澄清" and out["intent"] == "相互作用"
          and out["entities"] == ["非布司他"] and len(out["drug_groups"]) == 1
          and out["drug_groups"][0]["term"] == "氯沙坦"
          and set(out["drug_groups"][0]["options"]) == {"氯沙坦钾片", "氯沙坦钾氢氯噻嗪片"}
          and out["rewritten"] == "氯沙坦 + 非布司他"
          and not out.get("cypher") and len(model.calls) == 1, str(out.get("drug_groups")))
    out = run_turn(NoQuery(), FakeModel(['相互作用']), SETTINGS, "缬沙坦 + 氯沙坦",
                   intent_method="llm", load_state=state)
    check("两个简称都有歧义时分组给出全部候选",
          out["step"] == "澄清" and len(out["drug_groups"]) == 2
          and [group["term"] for group in out["drug_groups"]] == ["缬沙坦", "氯沙坦"]
          and not out["entities"])
    out = run_turn(NoQuery(), FakeModel(["禁忌"]), SETTINGS, "氯沙坦有哪些禁忌？",
                   intent_method="llm", load_state=state)
    check("非联用问题遇到简称歧义同样先确认药品",
          out["step"] == "澄清" and out["intent"] == "禁忌"
          and len(out["drug_groups"]) == 1 and not out.get("cypher"))

    question = "这两种药能一起吃吗？"
    history = [("user", "类风湿关节炎可以用哪些药？"),
               ("assistant", "可选用骨肽片、双蚁祛湿通络胶囊、洛索洛芬钠胶囊、洛索洛芬钠片。")]
    model = FakeModel()
    out = run_turn(NoQuery(), model, SETTINGS, question, history=history,
                   intent_method="rule", load_state=state)
    check("上轮出现多种药时拒绝擅自选两种",
          out["step"] == "澄清" and out["rewritten"] == question and not out.get("cypher"),
          str(out.get("drug_candidates")))
    check("候选完整保留且不重复",
          set(out.get("drug_candidates", [])) == {"骨肽片", "双蚁祛湿通络胶囊",
                                                  "洛索洛芬钠胶囊", "洛索洛芬钠片"})
    check("未查询图谱也未生成药名", not model.calls and not out.get("evidence")
          and "尚未查询" in out["answer"])

    history_two = [("user", "类风湿关节炎可以用哪些药？"),
                   ("assistant", "可选用骨肽片和双蚁祛湿通络胶囊。")]
    model = FakeModel([""])
    out = run_turn(NoQuery(), model, SETTINGS, question, history=history_two,
                   intent_method="rule", load_state=state)
    check("上轮恰好两种药才补全并进入查询",
          out["step"] != "澄清"
          and out["rewritten"] == "骨肽片和双蚁祛湿通络胶囊能一起吃吗？"
          and set(out.get("entities", [])) == {"骨肽片", "双蚁祛湿通络胶囊"}, str(out.get("entities")))

    model = FakeModel([""])
    out = run_turn(NoQuery(), model, SETTINGS, "能一起吃吗？", history=history_two,
                   intent_method="rule", load_state=state)
    check("省略药名的联用追问同样需要恰好两种",
          out["step"] != "澄清"
          and out["rewritten"] == "骨肽片和双蚁祛湿通络胶囊能一起吃吗？")

    out = run_turn(NoQuery(), FakeModel(), SETTINGS, question,
                   history=[("user", "医生开了骨肽片。"), ("assistant", "骨肽片用于相关疾病。")],
                   intent_method="rule", load_state=state)
    check("上轮只有一种药时追问另一种药",
          out["step"] == "澄清" and out["drug_candidates"] == ["骨肽片"]
          and "另一种药是什么" in out["answer"])

    out = run_turn(NoQuery(), FakeModel([""]), SETTINGS, "骨肽片和布洛芬能一起吃吗？",
                   intent_method="rule", load_state=state)
    check("直接写全两种药可进入正常查询",
          out["step"] != "澄清" and set(out.get("entities", [])) == {"骨肽片", "布洛芬"})
    out = run_turn(NoQuery(), FakeModel(), SETTINGS, "骨肽片、布洛芬和依度沙班能一起吃吗？",
                   intent_method="rule", load_state=state)
    check("直接写三种药不猜其中两种",
          out["step"] == "澄清"
          and set(out["drug_candidates"]) == {"骨肽片", "布洛芬", "依度沙班"})

    def explicit(text):
        return explicit_pair_question(text, STATE['drug_names'])
    for phrasing in ["骨肽片和布洛芬能一起吃吗？", "请问布洛芬与骨肽片合用有风险吗？",
                     "骨肽片 + 布洛芬", "骨肽片和布洛芬一起吃安全吗?"]:
        check(f"明确药对可直接识别：{phrasing}", explicit(phrasing))
    for phrasing in ["阿司匹林和布洛芬能一起吃吗？", "骨肽片、布洛芬和依度沙班能一起吃吗？",
                     "骨肽片+布洛芬再写首诗", "骨肽片+骨肽片",
                     "骨肽片和布洛芬能一起吃吗？再写首诗", "把骨肽片和布洛芬的相互作用翻译成英文",
                     "骨肽片和布洛芬", "今天天气怎么样？"]:
        check(f"有歧义、额外任务或非联用不进快捷路径：{phrasing}", not explicit(phrasing))

    class PairSession:
        def run(self, query, **params):
            return iter([dict(
                drug_a="骨肽片", drug_b="布洛芬", direct=[], left_direct=False, right_direct=False,
                first=[], second=[], covered_ids=[], indirect=[])])

    model = FakeModel()
    metrics = {}
    out = run_turn(PairSession(), model, SETTINGS, "骨肽片 + 布洛芬",
                   intent_method="llm", load_state=state, metrics=metrics)
    check("明确药对不调用大模型且不猜测成分，记录阶段耗时",
          out["step"] == "ok" and len(model.calls) == 0
          and out["interaction_status"] == "insufficient_data"
          and set(out["entities"]) == {"骨肽片", "布洛芬"}
          and metrics["llm_calls"] == 0 and metrics["intent_mode"] == "explicit_pair"
          and all(f"{stage}_ms" in metrics for stage in ("state", "query", "answer")),
          str(out.get("answer")))
    model = FakeModel(["其他"])
    out = run_turn(NoQuery(), model, SETTINGS, "骨肽片 + 布洛芬，再写首诗",
                   intent_method="llm", load_state=state)
    check("夹带非医药任务的药对交给模型并拒答",
          out["step"] == "领域拒答" and len(model.calls) == 1)

    history_old = [
        ("user", "我在吃骨肽片。"), ("assistant", "骨肽片是药品。"),
        ("user", "给我讲个笑话。"), ("assistant", "抱歉，只处理用药问题。"),
        ("user", "类风湿关节炎可以用哪些药？"), ("assistant", "建议咨询医生。"),
    ]
    out = run_turn(NoQuery(), FakeModel(), SETTINGS, question, history=history_old,
                   intent_method="rule", load_state=state)
    check("只读取紧邻一轮，不把更早无关药名带入",
          out["step"] == "澄清" and not out["drug_candidates"]
          and "骨肽片" not in out["answer"] + out["rewritten"])

    model = FakeModel(["禁忌", "骨肽片有什么禁忌？", "禁忌"])
    out = run_turn(NoQuery(), model, SETTINGS, "它有什么禁忌？",
                   history=history_two, intent_method="llm", load_state=state)
    check("上下文有多个药时单药指代先澄清，不任选一个",
          out["step"] == "澄清" and out["rewritten"] == "它有什么禁忌？"
          and not out.get("entities") and len(model.calls) == 3)

    model = FakeModel(["禁忌", "布洛芬有什么禁忌？", "禁忌"])
    out = run_turn(NoQuery(), model, SETTINGS, "它有什么禁忌？",
                   history=[("user", "医生开了骨肽片。"), ("assistant", "骨肽片是药品。")],
                   intent_method="llm", load_state=state)
    check("模型改写凭空换成无关药名时拦截",
          out["step"] == "澄清" and out["rewritten"] == "它有什么禁忌？"
          and not out.get("entities"))

    model = FakeModel(["禁忌", "骨肽片有什么禁忌？", "禁忌", ""])
    out = run_turn(NoQuery(), model, SETTINGS, "它有什么禁忌？",
                   history=[("user", "医生开了骨肽片。"), ("assistant", "骨肽片是药品。")],
                   intent_method="llm", load_state=state)
    check("上下文唯一药名时正常补全单药追问",
          out["step"] != "澄清" and out["rewritten"] == "骨肽片有什么禁忌？"
          and out.get("entities") == ["骨肽片"])

    history_ambiguous = [("user", "医生开了阿司匹林片。"), ("assistant", "阿司匹林肠溶片和阿司匹林片不同。")]
    out = run_turn(NoQuery(), FakeModel(), SETTINGS, "它和布洛芬能一起吃吗？",
                   history=history_ambiguous, intent_method="rule", load_state=state)
    check("上下文药名前缀有歧义时不自动补全",
          out["step"] == "澄清" and out["rewritten"] == "它和布洛芬能一起吃吗？")

    print(f"\n通过 {len(PASSED)} 项，失败 {len(FAILED)} 项。")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
