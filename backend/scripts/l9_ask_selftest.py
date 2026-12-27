#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L9/A · 问答接口自测（`POST /ask`）
=================================

这个接口是"把 `l5_pipeline.run_turn` 接进后端"的那一层，最容易出错的不是查询逻辑，
而是**接缝**。所以这里重点测接缝，而不是重测 L5（L5 有它自己的评测）。

覆盖：

* **鉴权**：没 token 必须 401（不能因为"能跑通"就把接口裸着）
* **单轮**：意图 / 实体 / Cypher / 行数 / 答案 都对
* **可解释性契约**：`cypher` 必须返回（提案里承诺"能展开看实际执行的 Cypher"）
* **不自评**：返回里**不能有** `result_ok` 这类金标准字段（线上没有金标准）
* **多轮改写**：带指代的追问要补成药名——⚠️ 这条曾经坏过：
  `rewrite_prompt` 要 `('user', 内容)` 这种**带角色**的记录，第一版传的是
  `(问题, 回答)` 二元组，于是用户那句被渲染成"助手说的"，指代补不出来。
* **无实体**：问图谱管不着的事，要明确拒答，不能编
* **参数校验**：空问题、超长问题 → 422

用法
----
    cd backend
    .venv\\Scripts\\python.exe scripts\\l9_ask_selftest.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient          # noqa: E402
from sqlalchemy import delete, select              # noqa: E402

from app.config import get_settings                # noqa: E402
from app.db import SessionLocal                    # noqa: E402
from app.main import app                           # noqa: E402
from app.models import AppUser                     # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    (PASSED if ok else FAILED).append(name)
    print(f"  {'✓' if ok else '✗'} {name}" + (f"   {detail}" if detail else ""),
          flush=True)
    return ok


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass

    st = get_settings()
    if not st.jwt_configured:
        print("✗ JWT_SECRET 未设置")
        return 2
    if not st.llm_configured:
        print("✗ LLM 未配置（问答离不开它）")
        return 2

    stamp = str(int(time.time()))
    user = f"l9a_{stamp}"
    pwd = "l9-ask-selftest-pw-123456"
    client = TestClient(app)

    print("L9/A · 问答接口自测")
    print(f"  模型        {st.llm_model}")
    print(f"  测试用户    {user}（跑完会删掉）")
    print()

    try:
        # ── 鉴权 ──
        print("── 鉴权 ──")
        r = client.post("/ask", json={"question": "卡维地洛和依度沙班能一起吃吗？"})
        check("没 token → 401", r.status_code == 401, f"→ {r.status_code}")

        r = client.post("/auth/register", json={"username": user, "password": pwd})
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # ── 单轮 ──
        print("\n── 单轮：相互作用 ──")
        t0 = time.time()
        r = client.post("/ask", headers=h,
                        json={"question": "卡维地洛和依度沙班能一起吃吗？"})
        dt = time.time() - t0
        check("单轮 200", r.status_code == 200, f"→ {r.status_code}  {dt:.1f}s")
        a = r.json() if r.status_code == 200 else {}
        check("意图 = 相互作用", a.get("intent") == "相互作用", str(a.get("intent")))
        check("实体两个都认出", set(a.get("entities") or []) >= {"卡维地洛片", "依度沙班"},
              str(a.get("entities")))
        check("step = ok", a.get("step") == "ok", str(a.get("step")))
        check("**返回了实际执行的 Cypher**（可解释性契约）",
              bool(a.get("cypher")) and "MATCH" in (a.get("cypher") or ""),
              (a.get("cypher") or "")[:60])
        check("有结果行", (a.get("row_count") or 0) >= 1, str(a.get("row_count")))
        check("答案里出现 Major", "Major" in (a.get("answer") or ""),
              (a.get("answer") or "")[:60])

        # ── 面向普通用户的三条硬要求（决策 #43）──
        # 用户实测时指出：原先答案是「根据图谱，A 与 B 之间存在 **Major** 级相互作用。」
        #   · `**` 被当文字显示（模板输出 markdown，页面按纯文本渲染）
        #   · `Major` 是英文码，界面上别处已经叫「高风险」
        #   · 用户问「能一起吃吗」，系统只陈述"存在相互作用"，**没回应问题**
        # 这三条不写进自测，改回去就没人拦。
        print("\n── 面向普通用户（决策 #43）──")
        ans = a.get("answer") or ""
        check("**答案里没有 markdown 星号**（`**` 会被原样显示）",
              "**" not in ans, [x for x in ans.split("\n") if "**" in x][:1])
        check("等级用中文「高风险」而不是英文码",
              "高风险" in ans and "「高风险」" in ans, ans[:40])
        check("**正面回应「能不能」**（给出行动建议）",
              "请勿自行调整剂量或停药" in ans)
        check("高风险提示要求专业评估，并返回分级状态",
              a.get('interaction_status') == 'graded' and "咨询医生" in ans)
        check("出处里保留原始等级 Major（可追溯到 DDInter）",
              "DDInter" in ans and "Major" in ans)

        # ── 不自评 ──
        print("\n── 线上接口不该自评 ──")
        check("**返回里没有 result_ok**（金标准字段不该外泄）",
              "result_ok" not in a)
        check("返回里有 faithful（忠实度是机械检查，可以给）",
              "faithful" in a, str(a.get("faithful")))

        # ── 多轮改写 ──
        print("\n── 多轮：带指代的追问 ──")
        r = client.post("/ask", headers=h, json={
            "question": "它和依度沙班能一起吃吗？",
            "history": [{"question": "我在吃卡维地洛片，想问问用药的事。",
                         "answer": "好的，请说。"}],
        })
        a2 = r.json() if r.status_code == 200 else {}
        rw = a2.get("rewritten") or ""
        check("多轮 200", r.status_code == 200, f"→ {r.status_code}")
        check("**改写把「它」补成了药名**（曾经坏过：history 要角色化）",
              "卡维地洛片" in rw and "它" not in rw, rw[:60])
        check("实体两个都认出（改写生效的证据）",
              set(a2.get("entities") or []) >= {"卡维地洛片", "依度沙班"},
              str(a2.get("entities")))
        check("多轮答案是 Major 相互作用", "Major" in (a2.get("answer") or ""),
              (a2.get("answer") or "")[:60])

        # ── 多轮：多药歧义必须先澄清，不得替用户挑药 ──
        print("\n── 多轮：多药歧义与候选确认 ──")
        ambiguous = client.post("/ask", headers=h, json={
            "question": "这两种药能一起吃吗？",
            "history": [{
                "question": "类风湿关节炎可以用哪些药？",
                "answer": "可选用骨肽片、双蚁祛湿通络胶囊、洛索洛芬钠胶囊等。",
            }],
        }).json()
        check("上文多种药时返回澄清且不改写成任意两种药",
              ambiguous.get("step") == "澄清"
              and ambiguous.get("rewritten") == "这两种药能一起吃吗？"
              and {"双蚁祛湿通络胶囊", "洛索洛芬钠胶囊"} <= set(ambiguous.get("drug_candidates") or [])
              and not ambiguous.get("entities") and not ambiguous.get("cypher")
              and not ambiguous.get("evidence"), str(ambiguous.get("drug_candidates")))
        check("澄清答复明确表示没有擅自查询",
              "多种药物" in (ambiguous.get("answer") or "")
              and "尚未查询" in (ambiguous.get("answer") or ""))

        print("\n── 药名简称歧义：分组候选与确认 ──")
        for question, expected in [('阿司匹林肠溶片 + 硫酸氢氯吡格雷片', 'Moderate'),
                                   ('华法林钠片 + 阿司匹林肠溶片', 'Major'),
                                   ('硫酸氢氯吡格雷片 + 奥美拉唑肠溶胶囊', 'Major')]:
            response = client.post('/ask', headers=h, json={'question': question}).json()
            evidence = response.get('evidence') or {}
            check(f'成分路径：{question}', evidence.get('interaction', {}).get('level') == expected
                  and len(evidence['nodes']) == 4 and len(evidence['edges']) == 3
                  and '按有效成分匹配' in response['answer'] and response['row_count'] == 1
                  and response['evidence_consistent'] and response['faithful'], str(response.get('answer')))
        mixed = client.post('/ask', headers=h, json={'question': '卡维地洛片和骨肽片能一起吃吗？'}).json()
        check('单药无覆盖：只点名缺数据的药物',
              mixed.get('interaction_status') == 'insufficient_data'
              and mixed['missing_drugs'] == ['骨肽片'] and '缺少骨肽片的相互作用数据' in mixed['answer'],
              mixed.get('answer', ''))
        insufficient = client.post('/ask', headers=h, json={'question': '骨肽片和去痛片能一起吃吗？'}).json()
        check('两药均无覆盖：不宣称无风险或已核验',
              insufficient.get('interaction_status') == 'insufficient_data'
              and set(insufficient['missing_drugs']) == {'骨肽片', '去痛片'}
              and '不代表可以同服' in insufficient['answer']
              and insufficient['faithful'] is None and insufficient['evidence_consistent'] is None,
              insufficient.get('answer', ''))
        name_clarify = client.post("/ask", headers=h, json={"question": "氯沙坦 + 非布司他"}).json()
        groups = name_clarify.get("drug_groups") or []
        check("简称氯沙坦返回完整药品选项，不替用户选",
              name_clarify.get("step") == "澄清" and name_clarify.get("intent") == "相互作用"
              and name_clarify.get("entities") == ["非布司他"] and len(groups) == 1
              and groups[0].get("term") == "氯沙坦"
              and set(groups[0].get("options") or []) == {"氯沙坦钾片", "氯沙坦钾氢氯噻嗪片"}
              and not name_clarify.get("cypher") and not name_clarify.get("evidence"), str(groups))
        chosen_full = client.post("/ask", headers=h, json={"question": "氯沙坦钾片 + 非布司他"}).json()
        check("用户确认完整药名后按所选药品查询",
              chosen_full.get("step") != "澄清"
              and set(chosen_full.get("entities") or []) == {"氯沙坦钾片", "非布司他"}
              and bool(chosen_full.get("cypher")), str(chosen_full.get("entities")))

        selected = client.post("/ask", headers=h, json={
            "question": "双蚁祛湿通络胶囊和洛索洛芬钠胶囊能一起吃吗？",
            "history": [{"question": "这两种药能一起吃吗？", "answer": ambiguous.get("answer") or ""}],
        }).json()
        check("用户明确选择两种药后按这两个实体查询",
              selected.get("step") != "澄清"
              and set(selected.get("entities") or []) == {"双蚁祛湿通络胶囊", "洛索洛芬钠胶囊"}
              and bool(selected.get("cypher")), str(selected.get("entities")))

        exact_two = client.post("/ask", headers=h, json={
            "question": "这两种药能一起吃吗？",
            "history": [{
                "question": "医生开了哪些药？",
                "answer": "医生开了骨肽片和依度沙班。",
            }],
        }).json()
        check("上文恰好两种药时可确定性补全并查询",
              exact_two.get("rewritten") == "骨肽片和依度沙班能一起吃吗？"
              and set(exact_two.get("entities") or []) == {"骨肽片", "依度沙班"},
              str(exact_two.get("rewritten")))

        only_one = client.post("/ask", headers=h, json={
            "question": "这两种药能一起吃吗？",
            "history": [{
                "question": "医生开了什么药？",
                "answer": "医生开了骨肽片。",
            }],
        }).json()
        check("上文只有一种药时追问另一种而不是重复查询",
              only_one.get("step") == "澄清"
              and only_one.get("drug_candidates") == ["骨肽片"]
              and "另一种药是什么" in (only_one.get("answer") or "")
              and not only_one.get("cypher"))

        # ── 无实体 / 拒答 ──
        print("\n── 图谱管不着的问题 ──")
        r = client.post("/ask", headers=h, json={"question": "今天天气怎么样？"})
        a3 = r.json() if r.status_code == 200 else {}
        check("非医药问题走领域拒答（不进入实体识别）",
              a3.get("step") == "领域拒答" and a3.get("intent") == "其他",
              f"step={a3.get('step')}  {(a3.get('answer') or '')[:40]}")
        check("拒答也带免责声明", "仅供参考" in (a3.get("answer") or ""))
        check("领域拒答没有执行查询或生成证据",
              not a3.get("cypher") and not a3.get("evidence") and a3.get("faithful") is None
              and not a3.get("entities") and a3.get("row_count") == 0)

        print("\n── 领域边界：混合任务 / 话题切换 ──")
        mixed = client.post("/ask", headers=h, json={
            "question": "布洛芬是什么药？顺便推荐一部电影。"}).json()
        check("药品信息混合娱乐任务整轮拒答，不回答其中一半",
              mixed.get("step") == "领域拒答" and mixed.get("intent") == "其他"
              and "推荐" not in (mixed.get("answer") or "")
              and not mixed.get("cypher"))
        switched = client.post("/ask", headers=h, json={
            "question": "给我讲个笑话吧。",
            "history": [{"question": "卡维地洛和依度沙班能一起吃吗？",
                         "answer": "通常建议避免同时使用。"}],
        }).json()
        check("多轮对话中途切换非医药话题，新问题直接拒答且不被旧药名污染",
              switched.get("step") == "领域拒答"
              and switched.get("rewritten") == "给我讲个笑话吧。"
              and not switched.get("cypher") and not switched.get("evidence"))

        # ── 参数校验 ──
        print("\n── 参数校验 ──")
        r = client.post("/ask", headers=h, json={"question": ""})
        check("空问题 → 422", r.status_code == 422, f"→ {r.status_code}")
        r = client.post("/ask", headers=h, json={"question": "药" * 201})
        check("超长问题(201字) → 422", r.status_code == 422, f"→ {r.status_code}")

        # ── 索引重建 ──
        print("\n── 索引缓存 ──")
        r = client.post("/ask/reload-index", headers=h)
        check("普通账号不能重建全局索引", r.status_code == 403,
              str(r.json() if r.status_code == 200 else r.status_code))

        # ── 问答页依赖的持久化契约（L7 的验收：刷新/重登不丢历史）──
        # 前端按「user → assistant」配对还原成一轮；这依赖两件事：
        #   ① 消息按**时间正序**返回（后端是取最近 N 条再 reversed，见 conversations.py）
        #   ② assistant 消息里带回了 rewritten_query / cypher / evidence
        # 这两条一旦被改坏，前端会静默地把"回答"配到错的"提问"上——**不报错，只是乱**。
        print("\n── 持久化契约（前端刷新恢复历史依赖它）──")
        r = client.post("/conversations", headers=h, json={"title": ""})
        cid = (r.json() or {}).get("id") if r.status_code == 201 else None
        check("建会话 → 201", r.status_code == 201 and cid is not None,
              f"→ {r.status_code} id={cid}")
        q_text = "卡维地洛和依度沙班能一起吃吗？"
        client.post(f"/conversations/{cid}/messages", headers=h,
                    json={"role": "user", "content": q_text})
        client.post(f"/conversations/{cid}/messages", headers=h,
                    json={"role": "assistant", "content": a.get("answer") or "",
                          "rewritten_query": a.get("rewritten"),
                          "cypher": a.get("cypher"), "evidence": a.get("evidence")})
        r = client.get(f"/conversations/{cid}/messages", headers=h)
        msgs = r.json() if r.status_code == 200 else []
        check("读回来 2 条", len(msgs) == 2, str(len(msgs)))
        check("**按时间正序**（user 在前）——前端配对全靠这个",
              len(msgs) == 2 and msgs[0]["role"] == "user"
              and msgs[1]["role"] == "assistant",
              str([m["role"] for m in msgs]))
        check("user 消息内容对得上", msgs and msgs[0]["content"] == q_text)
        check("assistant 消息**带回了 Cypher**（刷新后还能展开看依据）",
              len(msgs) == 2 and bool(msgs[1].get("cypher")),
              str(msgs[1].get("cypher"))[:40] if len(msgs) == 2 else "")
        check("assistant 消息**带回了 evidence**（刷新后还能画证据子图）",
              len(msgs) == 2 and bool(msgs[1].get("evidence")))
        r = client.get("/conversations", headers=h)
        lst = r.json() if r.status_code == 200 else []
        check("会话列表里能看到它，且 message_count = 2",
              bool(lst) and lst[0]["id"] == cid and lst[0]["message_count"] == 2,
              str([(x["id"], x["message_count"]) for x in lst[:2]]))

        r = client.post("/conversations", headers=h, json={"title": "候选恢复"})
        ccid = (r.json() or {}).get("id")
        clarification = {
            "intent": "相互作用", "entities": ["非布司他"],
            "drug_groups": groups, "drug_candidates": [],
        }
        client.post(f"/conversations/{ccid}/messages", headers=h,
                    json={"role": "user", "content": "氯沙坦 + 非布司他"})
        r = client.post(f"/conversations/{ccid}/messages", headers=h,
                        json={"role": "assistant", "content": name_clarify.get("answer") or "",
                              "rewritten_query": name_clarify.get("rewritten"),
                              "clarification": clarification})
        saved = r.json() if r.status_code == 201 else {}
        read_back = client.get(f"/conversations/{ccid}/messages", headers=h).json()
        check("候选分组随会话保存且不混入图谱证据",
              r.status_code == 201 and saved.get("clarification") == clarification
              and saved.get("evidence") is None
              and len(read_back) == 2
              and read_back[1].get("clarification") == clarification
              and not read_back[1].get("evidence"), str(read_back))

        # ── 回归：默认 limit 不得截断历史（这是用户真实遇到的 bug）──
        # `/conversations/{id}/messages` 曾默认 limit=6（=3 轮）。前端不带参数，
        # 于是第 4 轮之前**凭空消失**——而会话按钮上明明写着「(18)」，自相矛盾。
        # 现在再写 5 轮（共 12 条），要求"不带 limit"能拿到全部。
        print("\n── 回归：默认 limit 不得截断历史 ──")
        for k in range(5):
            client.post(f"/conversations/{cid}/messages", headers=h,
                        json={"role": "user", "content": f"第 {k} 轮问题"})
            client.post(f"/conversations/{cid}/messages", headers=h,
                        json={"role": "assistant", "content": f"第 {k} 轮回答"})
        r = client.get(f"/conversations/{cid}/messages", headers=h)
        msgs2 = r.json() if r.status_code == 200 else []
        check("**不带 limit** 也拿到全部 12 条（默认不再截断）",
              len(msgs2) == 12, f"实际 {len(msgs2)} 条")
        check("仍是时间正序（首条 user、末条 assistant）",
              bool(msgs2) and msgs2[0]["role"] == "user"
              and msgs2[-1]["role"] == "assistant",
              f"首 {msgs2[0]['role'] if msgs2 else '?'} / 末 {msgs2[-1]['role'] if msgs2 else '?'}")
        r = client.get(f"/conversations/{cid}/messages?limit=2", headers=h)
        m2 = r.json() if r.status_code == 200 else []
        check("显式 limit=2 仍只取最后 2 条（少数几条的用法没被破坏）",
              len(m2) == 2 and m2[-1]["content"] == "第 4 轮回答",
              str([x["content"] for x in m2]))

        # ── 回归：英文名（name_en）必须能被识别 ──
        # 真实反馈：系统能回答「林丹的英文名是 Lindane」，却认不出「Lindane能治什么」，
        # 因为实体链接索引里只有 n.name。图里 1,803/5,696 个药有英文名。
        print("\n── 回归：英文药名可识别 ──")
        r = client.post("/ask", json={"question": "Lindane 和 奋乃静片 能一起吃吗？"},
                        headers=h)
        d = r.json() if r.status_code == 200 else {}
        ents = d.get("entities") or []
        check("英文名 Lindane 被解析成中文节点「林丹」", "林丹" in ents, str(ents))
        check("中英混问能同时认出两个药", "奋乃静片" in ents and len(ents) >= 2, str(ents))
        check("中英混问真能查到相互作用（不是空结果）",
              (d.get("row_count") or 0) >= 1, str(d.get("row_count")))

        drug = client.post("/ask", json={"question": "林丹的英文名是什么？"}, headers=h).json()
        check("同名药物的英文名由图谱给出", drug.get('step') == 'ok'
              and 'Lindane' in drug.get('answer', '') and bool(drug.get('evidence')))
        person = client.post("/ask", json={"question": "羽毛球运动员林丹拿过几次奥运冠军？"},
                             headers=h).json()
        check("明确询问同名运动员时拒答，不查询药物",
              person.get("step") == "领域拒答" and not person.get("cypher"))
        r = client.post("/ask", json={"question": "不存在药能治什么病？"}, headers=h)
        missing = r.json() if r.status_code == 200 else {}
        ans = missing.get("answer") or ""
        check("未识别药品时提示核对名称，不冒充域外拒答",
              missing.get("step") == "无实体" and "暂未识别" in ans and missing.get('faithful') is None
              and "不代表没有相关信息" in ans and "不属于本系统的用药问答范围" not in ans,
              f"step={missing.get('step')} {(ans or '')[:60]}")

        # ── 回归：多轮历史的长度契约 ──
        # 曾经的真实 bug：前端把**全部**轮次当 history 发出去，
        # 而 AskRequest.history 的上限是 10 → 聊到第 11 轮时每次提问都 422，
        # 用户看到的是「提问失败：history: List should have at most 10 items…」。
        # 现在前端只发最近 6 条（HISTORY_TURNS），这里把两端的契约都钉住：
        #   ≤10 条必须正常作答；>10 条必须**明确 422**（而不是被静默截断后照常回答）。
        # ── 回归：/ask 的拼音兜底（唯一命中才采用，且必须明说）──
        # 真实需求：「卡维地洛」被打成「卡位低落」——读起来一样，三个字都不一样。
        # 与"药品检索"的安全不对称：检索里多给候选没关系，问答里错认一个实体
        # 会直接变成答案的主语，所以只采用**同音精确且唯一**的匹配。
        print("\n── 回归：/ask 拼音兜底 ──")
        d = client.post("/ask", json={"question": "卡位低落和依度沙班能一起吃吗？"},
                        headers=h).json()
        ents = d.get("entities") or []
        check("同音错别字被按读音认出来", "卡维地洛片" in ents, str(ents))
        check("认出之后真能查到相互作用（不是空结果）",
              (d.get("row_count") or 0) >= 1, str(d.get("row_count")))
        check("答案里**明说**是按读音理解的（用户有机会发现认错）",
              "按读音理解" in (d.get("answer") or ""),
              (d.get("answer") or "")[:50])
        d2 = client.post("/ask", json={"question": "卡维地洛和依度沙班能一起吃吗？"},
                         headers=h).json()
        check("正常写法**不出现**「按读音」提示（不冒充）",
              "按读音理解" not in (d2.get("answer") or ""),
              (d2.get("answer") or "")[:40])

        print("\n── 回归：多轮历史长度契约 ──")
        turns6 = [{"question": f"第{i}轮问", "answer": f"第{i}轮答"} for i in range(6)]
        r = client.post("/ask", json={"question": "卡维地洛和依度沙班能一起吃吗？",
                                      "history": turns6}, headers=h)
        check("history 6 条 → 正常作答（前端实际发送的规模）",
              r.status_code == 200, str(r.status_code))

        turns11 = [{"question": f"第{i}轮问", "answer": f"第{i}轮答"} for i in range(11)]
        r = client.post("/ask", json={"question": "卡维地洛和依度沙班能一起吃吗？",
                                      "history": turns11}, headers=h)
        check("history 11 条 → 显式 422（上限 10，不静默截断）",
              r.status_code == 422, str(r.status_code))

    finally:
        with SessionLocal() as db:
            db.execute(delete(AppUser).where(AppUser.username == user))
            db.commit()
            left = db.execute(select(AppUser.id).where(
                AppUser.username == user)).scalars().all()
        print("\n── 清理 ──")
        check("测试用户已删除", not left)

    print()
    print("── 汇总 ──")
    print(f"  通过 {len(PASSED)}  失败 {len(FAILED)}")
    if FAILED:
        for n in FAILED:
            print(f"    ✗ {n}")
        return 1
    print("✓ 问答接口自测全过")
    return 0


if __name__ == "__main__":
    from unittest.mock import patch
    with patch('app.routers.ask.record_ask'):
        raise SystemExit(main())
