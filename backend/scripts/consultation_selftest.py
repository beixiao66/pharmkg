#!/usr/bin/env python3
"""医生问诊端到端回归：角色、参与者隔离、并发接诊和消息状态机。"""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.consultation_events import _listeners  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AppUser  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(name)
    print(f"  {'✓' if ok else '✗'} {name} {detail}", flush=True)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    suffix = str(time.time_ns())
    password = "consult-selftest-123456"
    created: list[int] = []
    client = TestClient(app)

    def register(name: str, role: str = "user", hospital: str | None = None):
        payload = {"username": f"{name}_{suffix}", "password": password, "role": role}
        if hospital:
            payload["hospital"] = hospital
        response = client.post("/auth/register", json=payload)
        if response.status_code == 201:
            created.append(response.json()["user_id"])
        return response

    try:
        print("医生问诊 · 权限与状态回归")
        missing_hospital = register("bad_doc", "doctor")
        check("医生注册必须有医院", missing_hospital.status_code == 422)
        patient = register("patient")
        other_patient = register("other_patient")
        doctor = register("doctor", "doctor", "演示医院")
        other_doctor = register("other_doctor", "doctor", "另一演示医院")
        check("患者与医生注册成功", all(r.status_code == 201 for r in
              [patient, other_patient, doctor, other_doctor]))
        check("医生角色与医院回传", doctor.json().get("role") == "doctor"
              and doctor.json().get("hospital") == "演示医院")
        check("普通用户角色回传", patient.json().get("role") == "user")
        hp = {"Authorization": f"Bearer {patient.json()['access_token']}"}
        ho = {"Authorization": f"Bearer {other_patient.json()['access_token']}"}
        hd = {"Authorization": f"Bearer {doctor.json()['access_token']}"}
        hdo = {"Authorization": f"Bearer {other_doctor.json()['access_token']}"}
        with SessionLocal.begin() as db:
            for account in (doctor, other_doctor):
                db.get(AppUser, account.json()['user_id']).doctor_status = 'approved'
        created_payload = {"subject": "发热用药咨询", "content": "医生您好，请问如何服药？"}
        check("医生不能发起患者问诊",
              client.post("/consultations", json=created_payload, headers=hd).status_code == 403)
        check("纯空白问诊内容被校验拒绝",
              client.post("/consultations", json={"subject": "  ", "content": "   "},
                          headers=hp).status_code == 422)
        r = client.post("/consultations", json=created_payload, headers=hp)
        check("患者发起问诊 201", r.status_code == 201, str(r.status_code))
        cid = r.json()["id"]
        check("新建问诊状态为待接诊", r.json()["status"] == "open")
        check("未接诊医生可看到待接诊列表",
              any(row["id"] == cid for row in client.get("/consultations", headers=hd).json()))
        pending = next(row for row in client.get("/consultations", headers=hd).json()
                       if row["id"] == cid)
        check("待接诊列表对未接诊医生遮蔽患者与主诉",
              pending["subject"] == f"待接诊问诊 #{cid}" and pending["patient_name"] == "待接诊"
              and pending["user_id"] is None and pending["last_message"] is None
              and pending["unread_count"] == 0, str(pending))
        own = next(row for row in client.get("/consultations", headers=hp).json()
                   if row["id"] == cid)
        check("患者可看到自己的完整问诊摘要且自身消息不计未读",
              own["subject"] == "发热用药咨询" and own["user_id"] == patient.json()["user_id"]
              and own["last_message"] == "医生您好，请问如何服药？"
              and own["unread_count"] == 0, str(own))
        check("未接诊医生不能读取会话消息",
              client.get(f"/consultations/{cid}/messages", headers=hd).status_code == 404)
        check("未接诊医生不能回复",
              client.post(f"/consultations/{cid}/messages", json={"content": "回复"}, headers=hd).status_code == 404)
        check("未接诊患者不能追加消息",
              client.post(f"/consultations/{cid}/messages", json={"content": "追加"}, headers=hp).status_code == 409)
        check("其他患者不能读取问诊消息",
              client.get(f"/consultations/{cid}/messages", headers=ho).status_code == 404)
        check("其他患者不能发送消息",
              client.post(f"/consultations/{cid}/messages", json={"content": "越权"}, headers=ho).status_code == 404)
        check("普通用户不能接诊",
              client.post(f"/consultations/{cid}/accept", headers=hp).status_code == 403)
        check("医生不能读取不存在的问诊",
              client.get("/consultations/999999999/messages", headers=hd).status_code == 404)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda headers: TestClient(app).post(f"/consultations/{cid}/accept", headers=headers),
                [hd, hdo]))
        codes = sorted(r.status_code for r in results)
        check("两名医生并发接诊只有一人成功", codes == [200, 409], str(codes))
        winner = hd if results[0].status_code == 200 else hdo
        loser = hdo if winner is hd else hd
        assigned = next(row for row in client.get("/consultations", headers=winner).json()
                        if row["id"] == cid)
        check("接诊后医生才看到完整主诉且首条消息计为未读",
              assigned["subject"] == "发热用药咨询" and assigned["patient_name"]
              == patient.json()["username"] and assigned["user_id"] == patient.json()["user_id"]
              and assigned["unread_count"] == 1, str(assigned))
        check("待接诊列表在接诊后从其他医生处消失",
              all(row["id"] != cid for row in client.get("/consultations",
                                                         headers=loser).json()))
        check("问诊分配后其他医生看不到",
              client.get(f"/consultations/{cid}/messages", headers=loser).status_code == 404)
        check("已分配医生不能再次接诊",
              client.post(f"/consultations/{cid}/accept", headers=winner).status_code == 409)
        messages = client.get(f"/consultations/{cid}/messages", headers=winner).json()
        first_id = messages[0]["id"]
        check("查看消息列表本身不会清除未读",
              next(row for row in client.get("/consultations", headers=winner).json()
                   if row["id"] == cid)["unread_count"] == 1)
        check("其他患者不能标记已读",
              client.post(f"/consultations/{cid}/read", params={"through": first_id},
                          headers=ho).status_code == 404)
        check("已读游标必须指向本会话消息",
              client.post(f"/consultations/{cid}/read", params={"through": 999999999},
                          headers=winner).status_code == 404)
        check("医生可标记已显示消息为已读",
              client.post(f"/consultations/{cid}/read", params={"through": first_id},
                          headers=winner).status_code == 204)
        check("标记已读后未读归零",
              next(row for row in client.get("/consultations", headers=winner).json()
                   if row["id"] == cid)["unread_count"] == 0)
        check("重复标记已读保持幂等",
              client.post(f"/consultations/{cid}/read", params={"through": first_id},
                          headers=winner).status_code == 204)
        r = client.post(f"/consultations/{cid}/messages", json={"content": "建议按说明书服用。"}, headers=winner)
        check("接诊医生可回复患者", r.status_code == 201 and r.json()["sender_role"] == "doctor")
        doctor_message_id = r.json()["id"]
        check("医生回复后患者未读增加",
              next(row for row in client.get("/consultations", headers=hp).json()
                   if row["id"] == cid)["unread_count"] == 1)
        check("患者查看消息不代替显式已读",
              client.get(f"/consultations/{cid}/messages", headers=hp).status_code == 200
              and next(row for row in client.get("/consultations", headers=hp).json()
                       if row["id"] == cid)["unread_count"] == 1)
        check("患者可标记医生消息已读",
              client.post(f"/consultations/{cid}/read", params={"through": doctor_message_id},
                          headers=hp).status_code == 204
              and next(row for row in client.get("/consultations", headers=hp).json()
                       if row["id"] == cid)["unread_count"] == 0)
        r = client.post(f"/consultations/{cid}/messages", json={"content": "补充症状。"}, headers=hp)
        check("患者可在问诊中继续补充", r.status_code == 201 and r.json()["sender_role"] == "user")
        patient_message_id = r.json()["id"]
        check("纯空白消息被校验拒绝",
              client.post(f"/consultations/{cid}/messages", json={"content": "   "},
                          headers=hp).status_code == 422)
        check("患者补充后医生未读增加",
              next(row for row in client.get("/consultations", headers=winner).json()
                   if row["id"] == cid)["unread_count"] == 1)
        check("旧已读游标不会误清后来的新消息",
              client.post(f"/consultations/{cid}/read", params={"through": first_id},
                          headers=winner).status_code == 204
              and next(row for row in client.get("/consultations", headers=winner).json()
                       if row["id"] == cid)["unread_count"] == 1)
        check("推进已读游标后未读归零",
              client.post(f"/consultations/{cid}/read", params={"through": patient_message_id},
                          headers=winner).status_code == 204
              and next(row for row in client.get("/consultations", headers=winner).json()
                       if row["id"] == cid)["unread_count"] == 0)
        rows = client.get(f"/consultations/{cid}/messages", headers=hp).json()
        check("双方消息按顺序保留", [row["sender_role"] for row in rows] == ["user", "doctor", "user"])
        tail = client.get(f"/consultations/{cid}/messages", params={"after": doctor_message_id},
                          headers=hp).json()
        check("消息接口支持按游标增量获取",
              [row["id"] for row in tail] == [patient_message_id], str(tail))
        check("列表带出最近消息与医生信息",
              client.get("/consultations", headers=hp).json()[0]["last_message"] == "补充症状。")
        check("其他医生不能关闭问诊",
              client.post(f"/consultations/{cid}/close", headers=loser).status_code == 404)
        r = client.post(f"/consultations/{cid}/close", headers=hp)
        check("患者可结束问诊", r.status_code == 200 and r.json()["status"] == "closed")
        check("结束后医生不能再发消息",
              client.post(f"/consultations/{cid}/messages", json={"content": "结束"}, headers=winner).status_code == 409)
        check("结束后患者不能再发消息",
              client.post(f"/consultations/{cid}/messages", json={"content": "结束"}, headers=hp).status_code == 409)

        print("医生问诊 · 实时事件")
        patient_token = patient.json()["access_token"]
        doctor_token = winner["Authorization"].split(" ", 1)[1]
        with TestClient(app).websocket_connect("/consultations/events") as invalid_ws:
            invalid_ws.send_text("not-a-valid-token")
            try:
                invalid_ws.receive_text()
                invalid_code = None
            except WebSocketDisconnect as exc:
                invalid_code = exc.code
            check("WebSocket 无效令牌以 4401 关闭", invalid_code == 4401, str(invalid_code))

        live_http = TestClient(app)
        with TestClient(app).websocket_connect("/consultations/events") as patient_ws:
            patient_ws.send_text(patient_token)
            check("患者 WebSocket 鉴权后收到 ready", patient_ws.receive_text() == "ready")
            with TestClient(app).websocket_connect("/consultations/events") as doctor_ws:
                doctor_ws.send_text(doctor_token)
                check("医生 WebSocket 鉴权后收到 ready", doctor_ws.receive_text() == "ready")
                r = live_http.post("/consultations", json={
                    "subject": "实时问诊测试", "content": "第一条实时消息"}, headers=hp)
                live_cid = r.json()["id"]
                check("新问诊推送给患者与待接诊医生",
                      patient_ws.receive_text() == "changed"
                      and doctor_ws.receive_text() == "changed")
                r = live_http.post(f"/consultations/{live_cid}/accept", headers=winner)
                check("接诊事件推送给双方",
                      r.status_code == 200 and patient_ws.receive_text() == "changed"
                      and doctor_ws.receive_text() == "changed")
                r = live_http.post(f"/consultations/{live_cid}/messages",
                                   json={"content": "医生的实时回复"}, headers=winner)
                live_message_id = r.json()["id"]
                check("新消息事件推送给双方",
                      r.status_code == 201 and patient_ws.receive_text() == "changed"
                      and doctor_ws.receive_text() == "changed")
                r = live_http.post(f"/consultations/{live_cid}/read",
                                   params={"through": live_message_id}, headers=hp)
                check("已读状态变化推送给本人其他端",
                      r.status_code == 204 and patient_ws.receive_text() == "changed")
                doctor_ws.send_text("unexpected-client-frame")
                try:
                    doctor_ws.receive_text()
                    wrong_frame_code = None
                except WebSocketDisconnect as exc:
                    wrong_frame_code = exc.code
                check("WebSocket 拒绝未约定的客户端帧", wrong_frame_code == 1008,
                      str(wrong_frame_code))
        time.sleep(0.15)
        check("WebSocket 断开后不遗留监听器", len(_listeners) == 0, str(len(_listeners)))
    finally:
        if created:
            with SessionLocal() as db:
                db.execute(delete(AppUser).where(AppUser.id.in_(created)))
                db.commit()
    print(f"\n通过 {len(PASSED)} 项，失败 {len(FAILED)} 项。")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
