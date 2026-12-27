#!/usr/bin/env python3
"""个人服药记录回归：归属隔离、时间校验、筛选分页与药箱解绑后的历史快照。"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, func, select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AppUser, MedicationRecord  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(name)
    print(f"  {'✓' if ok else '✗'} {name} {detail}", flush=True)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parsed(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    suffix = str(time.time_ns())
    password = "medication-selftest-123456"
    created: list[int] = []
    client = TestClient(app)

    def register(name: str):
        response = client.post("/auth/register", json={
            "username": f"{name}_{suffix}", "password": password})
        if response.status_code == 201:
            created.append(response.json()["user_id"])
        return response

    try:
        print("个人服药记录 · 归属、时间与分页回归")
        user_a = register("med_a")
        user_b = register("med_b")
        check("两个普通用户注册成功",
              user_a.status_code == 201 and user_b.status_code == 201)
        ha = {"Authorization": f"Bearer {user_a.json()['access_token']}"}
        hb = {"Authorization": f"Bearer {user_b.json()['access_token']}"}
        search = client.get("/drugs/search", params={"q": "卡维地洛片"})
        hits = search.json().get("items", []) if search.status_code == 200 else []
        drug = next((item for item in hits if item["name"] == "卡维地洛片"), None)
        check("从图谱取得真实药物用于药箱与记录", drug is not None and bool(drug["id"]))
        if drug is None:
            return 1
        drug_id = drug["id"]

        check("未登录不能查看服药记录",
              client.get("/medication-records").status_code == 401)
        check("未登录不能登记服药",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(datetime.now(timezone.utc))
              }).status_code == 401)
        check("用户 A 将药物加入自己的药箱",
              client.post("/medicine-box", json={"drug_id": drug_id},
                          headers=ha).status_code == 201)

        now = datetime.now(timezone.utc)
        check("未加入本人药箱的药物不能登记",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(now - timedelta(hours=1))
              }, headers=hb).status_code == 404)
        check("不存在的药物不能登记",
              client.post("/medication-records", json={
                  "drug_id": "drug:not-exists", "taken_at": iso(now - timedelta(hours=1))
              }, headers=ha).status_code == 404)
        check("不带时区的服药时间被拒绝",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": "2026-12-01T08:00:00"
              }, headers=ha).status_code == 422)
        check("未来服药时间被拒绝",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(now + timedelta(hours=1))
              }, headers=ha).status_code == 422)
        check("超长剂量被拒绝",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(now - timedelta(minutes=1)),
                  "dosage": "x" * 121,
              }, headers=ha).status_code == 422)
        check("超长备注被拒绝",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(now - timedelta(minutes=1)),
                  "note": "x" * 501,
              }, headers=ha).status_code == 422)

        older = now - timedelta(hours=3)
        middle = now - timedelta(hours=2)
        newer = now - timedelta(hours=1)
        local_middle = middle.astimezone(timezone(timedelta(hours=8)))
        r = client.post("/medication-records", json={
            "drug_id": drug_id, "taken_at": local_middle.isoformat(),
            "dosage": "  1 片  ", "note": "  饭后服用  ",
        }, headers=ha)
        first = r.json() if r.status_code == 201 else {}
        check("登记成功并快照药名", r.status_code == 201
              and first.get("drug_id") == drug_id and first.get("drug_name") == "卡维地洛片")
        check("带时区偏移的时间按同一时刻入库",
              bool(first.get("taken_at"))
              and abs((parsed(first["taken_at"]) - middle).total_seconds()) < 0.001)
        check("剂量与备注去除首尾空白", first.get("dosage") == "1 片"
              and first.get("note") == "饭后服用")

        r = client.post("/medication-records", json={
            "drug_id": drug_id, "taken_at": iso(newer), "dosage": "   ", "note": "",
        }, headers=ha)
        second = r.json() if r.status_code == 201 else {}
        check("空白可选字段保存为空值",
              r.status_code == 201 and second.get("dosage") is None
              and second.get("note") is None)
        r = client.post("/medication-records", json={
            "drug_id": drug_id, "taken_at": iso(older),
        }, headers=ha)
        third = r.json() if r.status_code == 201 else {}
        check("可登记未填剂量与备注的记录", r.status_code == 201)

        listing = client.get("/medication-records", headers=ha)
        body = listing.json() if listing.status_code == 200 else {}
        check("列表按服药时间倒序并返回总数",
              listing.status_code == 200 and body.get("total") == 3
              and [item["id"] for item in body.get("items", [])]
              == [second.get("id"), first.get("id"), third.get("id")], str(body))
        limited = client.get("/medication-records", params={"limit": 2}, headers=ha).json()
        check("limit 只截断条目、不改变总数",
              limited.get("total") == 3 and len(limited.get("items", [])) == 2)
        ranged = client.get("/medication-records", params={
            "start": iso(now - timedelta(hours=2, minutes=30)),
            "end": iso(now),
        }, headers=ha).json()
        check("时间区间为起始含、结束不含",
              ranged.get("total") == 2
              and {item["id"] for item in ranged.get("items", [])}
              == {first.get("id"), second.get("id")}, str(ranged))
        check("开始时间不早于结束时间被拒绝",
              client.get("/medication-records", params={
                  "start": iso(now), "end": iso(now - timedelta(hours=1)),
              }, headers=ha).status_code == 422)
        check("无时区的查询范围被拒绝",
              client.get("/medication-records", params={
                  "start": "2026-12-01T00:00:00",
              }, headers=ha).status_code == 422)
        check("limit 越界被拒绝",
              client.get("/medication-records", params={"limit": 101},
                         headers=ha).status_code == 422)

        other = client.get("/medication-records", headers=hb).json()
        check("用户 B 看不到用户 A 的记录", other.get("total") == 0
              and other.get("items") == [])
        check("用户 B 不能删除用户 A 的记录",
              client.delete(f"/medication-records/{first['id']}",
                            headers=hb).status_code == 404)
        check("删除不存在记录返回 404",
              client.delete("/medication-records/999999999",
                            headers=ha).status_code == 404)
        check("越权删除失败后原记录仍在",
              client.get("/medication-records", headers=ha).json().get("total") == 3)

        check("记录不会改动药箱内容",
              len(client.get("/medicine-box", headers=ha).json()) == 1)
        check("用户可删除自己的记录",
              client.delete(f"/medication-records/{third['id']}",
                            headers=ha).status_code == 204)
        check("删除后总数减少且重复删除返回 404",
              client.get("/medication-records", headers=ha).json().get("total") == 2
              and client.delete(f"/medication-records/{third['id']}",
                                headers=ha).status_code == 404)

        check("用户从药箱移除药物",
              client.delete(f"/medicine-box/{drug_id}", headers=ha).status_code == 204)
        remaining = client.get("/medication-records", headers=ha).json()
        check("移出药箱后历史服药记录仍保留名称快照",
              remaining.get("total") == 2
              and all(item["drug_name"] == "卡维地洛片"
                      for item in remaining.get("items", [])))
        check("移出药箱后不能继续以该药登记",
              client.post("/medication-records", json={
                  "drug_id": drug_id, "taken_at": iso(now - timedelta(minutes=1)),
              }, headers=ha).status_code == 404)
    finally:
        if created:
            with SessionLocal() as db:
                db.execute(delete(AppUser).where(AppUser.id.in_(created)))
                db.commit()
                left = db.scalar(select(func.count(MedicationRecord.id)).where(
                    MedicationRecord.user_id.in_(created)))
                check("删除测试用户后个人服药记录随之外键级联清理", left == 0, str(left))
    print(f"\n通过 {len(PASSED)} 项，失败 {len(FAILED)} 项。")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
