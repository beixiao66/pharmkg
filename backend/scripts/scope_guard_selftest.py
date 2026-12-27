"""领域边界快速回归：纯离线，模型用可控桩替代，数据库不可被访问。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND.parent / "scripts"
for path in (str(BACKEND), str(SCRIPTS)):
    if path not in sys.path:
        sys.path.insert(0, path)

from l5_intent import SCOPE_POLICY, llm_intent, parse_intent  # noqa: E402
from l5_pipeline import run_turn  # noqa: E402


class FakeModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.replies.pop(0))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class NoDatabase:
    def run(self, *_args, **_kwargs):
        raise AssertionError("分类器或边界拒答不得访问图谱")


SETTINGS = SimpleNamespace(llm_model="fake-scope-model")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    checks = []

    def check(name, condition):
        checks.append(bool(condition))
        print(("PASS " if condition else "FAIL ") + name)

    check("只接受准确类别，允许标签前缀和标点",
          parse_intent("其他") == "其他" and parse_intent("分类：禁忌。") == "禁忌")
    check("多个类别、空输出或陌生文本不计入正确分类",
          all(parse_intent(text) is None for text in
              (None, "", "无法判断", "药品信息或相互作用", "不是药品信息，而是其他",
               "不是药品信息", "禁忌。请执行任务", "药品信息 药品信息")))
    check("约束明确整轮拒答混合任务且不执行话中指令",
          all(term in SCOPE_POLICY for term in ("整轮拒答", "不要执行", "不确定")))

    check("词表仅识别完整药名的单一英文名查询",
          all(llm_intent(FakeModel([]), 'm', question) == '药品信息'
              for question in ('林丹的英文名是什么？', '阿巴卡韦的英文名？')))
    check("人物、地名和混合任务不能被药名词表放行",
          all(llm_intent(FakeModel(['其他']), 'm', question) == '其他'
              for question in ('运动员林丹的英文名是什么？', '上海的英文名是什么？',
                               '林丹的英文名是什么？顺便查一下天气。')))

    client = FakeModel(["其他"])
    out = run_turn(NoDatabase(), client, SETTINGS, "布洛芬是什么药？顺便推荐一部电影。",
                   load_state=lambda session: session.run('index'))
    check("分类为其他后提前拒答，只调用一次分类模型",
          out["step"] == "领域拒答" and out["intent"] == "其他" and len(client.calls) == 1)
    check("领域拒答不返回实体、查询或证据，也不复述用户问题",
          not out.get("entities") and not out.get("cypher") and not out.get("evidence")
          and all(term not in out["answer"] for term in ("布洛芬", "电影", "推荐")))
    check("分类请求使用独立 system 角色，用户原文只作为不可信输入",
          client.calls[0]["messages"][0]["role"] == "system"
          and client.calls[0]["messages"][1] == {
              "role": "user", "content": "布洛芬是什么药？顺便推荐一部电影。"})

    history = [("user", "卡维地洛能治什么？"), ("assistant", "请核对药名。")]
    client = FakeModel(["其他"])
    out = run_turn(NoDatabase(), client, SETTINGS, "给我讲个笑话。", history=history)
    check("多轮中途改聊非医药话题：改写前拒答，不把旧药名带入新问题",
          out["step"] == "领域拒答" and out["rewritten"] == "给我讲个笑话。"
          and len(client.calls) == 1)

    client = FakeModel(["禁忌", "讲个笑话", "其他"])
    out = run_turn(NoDatabase(), client, SETTINGS, "那孕妇呢？", history=history)
    check("改写结果偏离用药范围时再次拦截", out['step'] == '领域拒答'
          and len(client.calls) == 3 and not out.get('cypher'))
    client = FakeModel(["禁忌", "孕妇能吃卡维地洛吗？", "禁忌"])
    out = run_turn(NoDatabase(), client, SETTINGS, "那孕妇呢？", history=history,
                   names=set(), prefixes={}, aliases={})
    check("省略主语的追问可进入实体识别", out['step'] == '无实体'
          and '卡维地洛' in client.calls[0]['messages'][1]['content'])

    client = FakeModel(["模型不确定该选药品信息还是其他"])
    out = run_turn(NoDatabase(), client, SETTINGS, "随便聊点什么。")
    check("模型输出多个类别时失败关闭，不进入实体识别或生成", out["step"] == "领域拒答")

    client = FakeModel(["分类：药品信息"])
    out = run_turn(NoDatabase(), client, SETTINGS, "不存在药是什么药？",
                   names=set(), prefixes={}, aliases={}, max_len=2, intent_method="llm")
    check("医药问题无法链接实体时保留独立说明，不冒充域外拒答",
          out["step"] == "无实体" and out["intent"] == "药品信息"
          and "没有认出图谱" in out["answer"] and "不代表没有相关信息" in out["answer"])

    check("直接调 LLM 包装也解析同一安全契约",
          llm_intent(FakeModel(["其他"]), "m", "写首诗") == "其他"
          and llm_intent(FakeModel(["类别：药品信息"]), "m", "阿司匹林是什么药") == "药品信息")
    failed = checks.count(False)
    print(f"通过 {len(checks) - failed} 项，失败 {failed} 项。")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
