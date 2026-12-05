"""鱼苗入场按区核销 —— 场景与不变量测试。

覆盖需求叙述中的完整冲突链路：
8000 尾到港 / 北区申请 5000 / 离线终端入口点收 3000（带地点时间、撤销后补交）/
船上 2000 / 部分检疫撤销 / 南区分配冲突 / 点收单补交 / 凭回执核销 /
撤销恢复核查 / 改配通知接手 / 配额上限 / 原区原时间留档 / 禁止换区绕过撤销。

独立运行：``cd backend && .venv/bin/python -m pytest tests/test_fry_entry.py``。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

# 必须在导入 app.store（单例 Store 在导入时按 WORKBENCH_DB 建库）之前指定独立库。
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ.setdefault(
    "WORKBENCH_DB", str(Path(_TMP_DIR.name) / "fry_entry_acceptance.sqlite3")
)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)

CERT = "FRY-HN-20260825"
NB_APP = "APP-HN-20260825-NB"
NB_RCP = "RCP-HN-20260825-NB"
NB_TALLY = "TALLY-HN-20260825-NB-01"
REV = "REV-HN-20260825-01"
SN_RCP = "RCP-HN-20260825-SN"


class _ClientMixin:
    client: TestClient

    def post(self, path: str, body: dict | None = None):
        resp = self.client.post(path, json=body or {})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def get(self, path: str, **params):
        resp = self.client.get(path, params=params)
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()


class SeededConflictSceneTests(_ClientMixin, unittest.TestCase):
    """基于播种的 8000/5000/3000/2000 冲突现场，走通“恢复核查继续接收”分支。

    用例按编号顺序执行，共享同一播种库上的 FRY-HN-20260825 现场状态。
    """

    @classmethod
    def setUpClass(cls):
        cls.client = client

    def test_01_seed_scene_matches_narrative(self):
        snap = self.get(f"/api/fry-entry/batches/{CERT}")
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["case"]["原始尾数"], 8000)
        self.assertEqual(snap["case"]["入场状态"], "待改配")
        batch = snap["batch"]
        self.assertEqual(batch["撤销中尾数"], 2000)
        self.assertEqual(batch["仍有效尾数"], 6000)
        self.assertEqual(batch["原始申请合计"], 8000)
        self.assertEqual(batch["配额超配尾数"], 2000)
        # 北区查询：已点收 3000、船上未点收 2000、受阻 2000、当前可继续 0、短缺指向撤销单
        nb = self.get("/api/fry-entry/zone-status", cert=CERT, zone="北区")
        self.assertTrue(nb["ok"], nb)
        self.assertEqual(nb["申请尾数"], 5000)
        self.assertEqual(nb["已点收尾数"], 3000)
        self.assertEqual(nb["船上/未点收尾数"], 2000)
        self.assertEqual(nb["资格受阻尾数"], 2000)
        self.assertEqual(nb["还可接收尾数"], 0)
        self.assertFalse(nb["份额可继续"])
        self.assertIsNotNone(nb["短缺"])
        self.assertIn("恢复核查", nb["短缺"]["处理方式"])
        self.assertEqual(nb["短缺"]["撤销编号"], REV)
        # 接收清单同步投影
        rl = self.get("/api/fry-entry/receiving-list", cert=CERT)
        nb_row = next(x for x in rl["items"] if x["养殖区"] == "北区")
        self.assertEqual(nb_row["申请尾数"], 5000)
        self.assertEqual(nb_row["已点收尾数"], 3000)
        self.assertEqual(nb_row["已核销入场尾数"], 0)
        self.assertEqual(nb_row["待接收尾数"], 2000)
        self.assertEqual(nb_row["回执结论"], "待改配")
        # 任何回执都带明确结论标签
        receipts = self.get("/api/fry-entry/receipts", cert=CERT)["items"]
        self.assertEqual({r["回执编号"] for r in receipts}, {NB_RCP, SN_RCP})
        for r in receipts:
            self.assertIn(r["回执状态"], {"待检", "获准接收", "已入场", "待改配"})
            self.assertTrue(r.get("状态说明"))
        # 离线点收单本身带地点与时间、终端编号
        tally = next(t for t in self.get("/api/fry-entry/tally-slips", cert=CERT)["items"]
                     if t["点收单号"] == NB_TALLY)
        self.assertIn("入口", tally["地点"])
        self.assertEqual(tally["点收时间"], "2026-12-05 09:12:00")
        self.assertEqual(tally["终端编号"], "OFFLINE-COUNT-07")

    def test_02_offline_tally_backfill_idempotent_and_validated(self):
        # 同一终端流水号补交：幂等返回原单，不重复计数
        d = self.post("/api/fry-entry/tally-slips", {
            "申请编号": NB_APP, "终端流水号": "OC07-20261205-0912",
            "点收尾数": 3000, "地点": "北港码头北区入口点收台（3号计数口）",
            "点收时间": "2026-12-05 09:12:00", "终端编号": "OFFLINE-COUNT-07",
            "点收员": "韩立",
        })
        self.assertTrue(d["ok"], d["message"])
        self.assertEqual(d["entry"]["点收单号"], NB_TALLY)
        # 缺地点/时间的点收单必须被拒
        bad = self.post("/api/fry-entry/tally-slips",
                        {"申请编号": NB_APP, "点收尾数": 100, "地点": "", "点收时间": ""})
        self.assertFalse(bad["ok"])
        # 累计点收不得超过原申请 5000（已有 3000，再交 2001 超额）
        over = self.post("/api/fry-entry/tally-slips", {
            "申请编号": NB_APP, "点收尾数": 2001, "地点": "船舷",
            "点收时间": "2026-12-05 10:00:00"})
        self.assertFalse(over["ok"])
        self.assertIn("超过原申请", over["message"])

    def test_03_writeoff_3000_uses_original_zone_and_time(self):
        d = self.post("/api/fry-entry/write-offs",
                      {"点收单编号": NB_TALLY, "登记员": "北区登记员·周砚"})
        self.assertTrue(d["ok"], d["message"])
        self.assertEqual(d["entry"]["已入场尾数"], 3000)
        ledger = self.get("/api/fry-entry/ledger", cert=CERT)["items"]
        self.assertEqual(len(ledger), 1)
        rec = ledger[0]
        self.assertEqual(rec["养殖区"], "北区")          # 原区留档
        self.assertEqual(rec["尾数"], 3000)
        self.assertEqual(rec["点收时间"], "2026-12-05 09:12:00")  # 原时间，撤销后上传也不改
        self.assertIn("入口", rec["地点"])
        # 旧的 5000 申请没有把船上 2000 自动确认成功
        rl = self.get("/api/fry-entry/receiving-list", cert=CERT)
        nb_row = next(x for x in rl["items"] if x["养殖区"] == "北区")
        self.assertEqual(nb_row["已核销入场尾数"], 3000)
        self.assertEqual(nb_row["待接收尾数"], 2000)

    def test_04_revocation_blocks_boat_remainder_and_zone_switch(self):
        # 撤销生效期间对船上 2000（点收时间在撤销后）核销 -> 拦截
        d = self.post("/api/fry-entry/write-offs", {
            "回执编号": NB_RCP, "尾数": 2000, "养殖区": "北区",
            "点收时间": "2026-12-05 15:30:00", "地点": "北港码头2号泊位船舷"})
        self.assertFalse(d["ok"])
        self.assertIn("检疫撤销拦截", d["message"])
        # 凭北区回执给南区登记（换区登记）-> 拦截，且提示改配新回执
        d = self.post("/api/fry-entry/write-offs", {
            "回执编号": NB_RCP, "尾数": 2000, "养殖区": "南区"})
        self.assertFalse(d["ok"])
        self.assertIn("不能凭该回执为南区登记", d["message"])
        # 资格撤销期间开改配把 2000 转给南区 -> 拦截（规则 7）
        d = self.post("/api/fry-entry/reallocations", {
            "源申请编号": NB_APP, "改配尾数": 2000,
            "接收养殖区": "南区", "接收员": "林晚"})
        self.assertFalse(d["ok"])
        self.assertIn("检疫撤销拦截", d["message"])
        # 同一点收单重复核销 -> 拦截（不能重新提交已入场份额）
        d = self.post("/api/fry-entry/write-offs", {"点收单编号": NB_TALLY})
        self.assertFalse(d["ok"])
        self.assertIn("已全部核销", d["message"])
        # 台账仍只有 3000 一条，没有被改写到南区
        ledger = self.get("/api/fry-entry/ledger", cert=CERT)["items"]
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["养殖区"], "北区")

    def test_05_resume_then_complete_north_share(self):
        d = self.post(f"/api/fry-entry/revocations/{REV}/resume",
                      {"结束时间": "2026-12-05 16:00:00", "操作人": "检疫员·许岚"})
        self.assertTrue(d["ok"], d["message"])
        self.assertEqual(d["entry"]["状态"], "已结束")
        avail = self.get("/api/fry-entry/availability", cert=CERT)
        self.assertEqual(avail["仍有效尾数"], 8000)
        nb = self.get("/api/fry-entry/zone-status", cert=CERT, zone="北区")
        self.assertEqual(nb["资格受阻尾数"], 0)
        self.assertEqual(nb["还可接收尾数"], 2000)
        self.assertIsNone(nb["短缺"])
        # 船上 2000 到港点收（恢复后时间）并核销
        t = self.post("/api/fry-entry/tally-slips", {
            "申请编号": NB_APP, "点收尾数": 2000, "地点": "北港码头2号泊位船舷",
            "点收时间": "2026-12-05 16:40:00", "终端编号": "OFFLINE-COUNT-07", "点收员": "韩立"})
        self.assertTrue(t["ok"], t["message"])
        w = self.post("/api/fry-entry/write-offs", {"点收单编号": t["entry"]["点收单号"],
                                                     "登记员": "周砚"})
        self.assertTrue(w["ok"], w["message"])
        self.assertEqual(w["entry"]["回执状态"], "已入场")
        self.assertEqual(w["entry"]["已入场尾数"], 5000)
        snap = self.get(f"/api/fry-entry/batches/{CERT}")
        self.assertEqual(snap["case"]["入场状态"], "获准接收")
        ledger = sorted(self.get("/api/fry-entry/ledger", cert=CERT)["items"],
                        key=lambda x: x["点收时间"])
        self.assertEqual([(l["养殖区"], l["尾数"], l["点收时间"]) for l in ledger], [
            ("北区", 3000, "2026-12-05 09:12:00"),
            ("北区", 2000, "2026-12-05 16:40:00"),
        ])


class ReallocationPathTests(_ClientMixin, unittest.TestCase):
    """无撤销干扰时，未接收份额走改配通知交给南区接手并按新区留档。"""

    @classmethod
    def setUpClass(cls):
        cls.client = client

    def test_reallocation_handoff_archives_under_receiver_zone(self):
        cert = "FRY-RL-20261205"
        d = self.post("/api/fry-entry/applications", {
            "检疫编号": cert, "养殖区": "北区", "申请尾数": 5000,
            "原始尾数": 8000, "鱼苗品种": "石斑鱼", "来源苗场": "测试苗场"})
        self.assertTrue(d["ok"], d["message"])
        nb_rcp = d["entry"]["回执编号"]
        snap = self.get(f"/api/fry-entry/batches/{cert}")
        nb_app = snap["applications"][0]["申请编号"]
        # 北区先实际入场 3000（原时间留档）
        t = self.post("/api/fry-entry/tally-slips", {
            "申请编号": nb_app, "点收尾数": 3000, "地点": "北区入口点收台",
            "点收时间": "2026-12-05 09:00:00", "终端编号": "T-01"})
        self.assertTrue(t["ok"], t["message"])
        w = self.post("/api/fry-entry/write-offs", {"点收单编号": t["entry"]["点收单号"]})
        self.assertTrue(w["ok"], w["message"])
        # 剩余 2000 开改配通知给南区
        r = self.post("/api/fry-entry/reallocations", {
            "源申请编号": nb_app, "改配尾数": 2000,
            "接收养殖区": "南区", "接收员": "林晚",
            "通知时间": "2026-12-05 11:00:00", "原因": "北区船载段改南区接手"})
        self.assertTrue(r["ok"], r["message"])
        real_code = r["entry"]["改配编号"]
        nb_status = self.get("/api/fry-entry/zone-status", cert=cert, zone="北区")
        self.assertIsNotNone(nb_status["短缺"])
        self.assertEqual(nb_status["短缺"]["处理方式"], "改配通知接手")
        self.assertEqual(nb_status["短缺"]["接手养殖区"], "南区")
        self.assertEqual(nb_status["还可接收尾数"], 0)
        # 已入场的 3000 不能再改配
        r2 = self.post("/api/fry-entry/reallocations", {
            "源申请编号": nb_app, "改配尾数": 3000, "接收养殖区": "南区"})
        self.assertFalse(r2["ok"])
        # 南区接收员接手 -> 生成南区申请+回执
        a = self.post(f"/api/fry-entry/reallocations/{real_code}/accept",
                      {"接收员": "林晚", "接手时间": "2026-12-05 11:20:00"})
        self.assertTrue(a["ok"], a["message"])
        sn_rcp = a["entry"]["回执编号"]
        self.assertEqual(a["entry"]["养殖区"], "南区")
        # 南区凭新回执点收 2000 并核销
        t2 = self.post("/api/fry-entry/tally-slips", {
            "回执编号": sn_rcp, "点收尾数": 2000, "地点": "南区接收码头2号口",
            "点收时间": "2026-12-05 14:00:00", "终端编号": "T-02", "点收员": "林晚"})
        self.assertTrue(t2["ok"], t2["message"])
        self.assertEqual(t2["entry"]["养殖区"], "南区")
        w2 = self.post("/api/fry-entry/write-offs", {"点收单编号": t2["entry"]["点收单号"],
                                                       "登记员": "南区·阿海"})
        self.assertTrue(w2["ok"], w2["message"])
        self.assertEqual(w2["entry"]["回执状态"], "已入场")
        # 北区回执结清：3000 已入场 + 2000 转出 -> 已入场标签，原记录不变
        snap = self.get(f"/api/fry-entry/batches/{cert}")
        nb_receipt = next(x for x in snap["receipts"] if x["回执编号"] == nb_rcp)
        self.assertEqual(nb_receipt["回执状态"], "已入场")
        self.assertEqual(nb_receipt["已入场尾数"], 3000)
        self.assertEqual(nb_receipt["已转出尾数"], 2000)
        # 台账按原区原时间分别留档
        ledger = sorted(self.get("/api/fry-entry/ledger", cert=cert)["items"],
                        key=lambda x: x["点收时间"])
        self.assertEqual([(l["养殖区"], l["尾数"]) for l in ledger],
                         [("北区", 3000), ("南区", 2000)])
        self.assertEqual(ledger[0]["点收时间"], "2026-12-05 09:00:00")
        self.assertEqual(ledger[1]["点收时间"], "2026-12-05 14:00:00")
        # 配额不重复计算：该批净分配仍为 5000
        avail = self.get("/api/fry-entry/availability", cert=cert)
        self.assertEqual(avail["已分配尾数"], 5000)
        # 接收清单含两区且结论明确
        rl = self.get("/api/fry-entry/receiving-list", cert=cert)["items"]
        zones = {(x["养殖区"], x["回执结论"]) for x in rl}
        self.assertIn(("北区", "已入场"), zones)
        self.assertIn(("南区", "已入场"), zones)


class CapAndValidationTests(_ClientMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = client

    def test_apply_validation_and_hard_cap(self):
        cert = "FRY-CAP-20261205"
        bad = self.post("/api/fry-entry/applications", {"检疫编号": cert})
        self.assertFalse(bad["ok"])
        bad2 = self.post("/api/fry-entry/applications",
                         {"检疫编号": cert, "养殖区": "北区", "申请尾数": 0, "原始尾数": 8000})
        self.assertFalse(bad2["ok"])
        ok = self.post("/api/fry-entry/applications", {
            "检疫编号": cert, "养殖区": "北区", "申请尾数": 5000, "原始尾数": 8000})
        self.assertTrue(ok["ok"], ok["message"])
        # 两区合计 9000 > 原始有效 8000 -> 硬拒绝
        over = self.post("/api/fry-entry/applications",
                         {"检疫编号": cert, "养殖区": "南区", "申请尾数": 4000})
        self.assertFalse(over["ok"])
        self.assertIn("超过仍有效尾数", over["message"])
        fine = self.post("/api/fry-entry/applications",
                         {"检疫编号": cert, "养殖区": "南区", "申请尾数": 3000})
        self.assertTrue(fine["ok"], fine["message"])
        # 撤销数量不得超过原始批
        rev_over = self.post("/api/fry-entry/revocations",
                              {"检疫编号": cert, "撤销尾数": 9000})
        self.assertFalse(rev_over["ok"])
        rev = self.post("/api/fry-entry/revocations",
                       {"检疫编号": cert, "撤销尾数": 2000, "撤销时间": "2026-12-05 13:00:00"})
        self.assertTrue(rev["ok"], rev["message"])
        avail = self.get("/api/fry-entry/availability", cert=cert)
        self.assertEqual(avail["仍有效尾数"], 6000)
        self.assertEqual(avail["超配尾数"], 2000)

    def test_quarantine_time_gate_and_resume(self):
        cert = "FRY-TIME-20261205"
        self.post("/api/fry-entry/applications", {
            "检疫编号": cert, "养殖区": "北区", "申请尾数": 8000, "原始尾数": 8000})
        self.post("/api/fry-entry/revocations", {
            "检疫编号": cert, "撤销尾数": 2000, "撤销时间": "2026-12-05 13:00:00"})
        snap = self.get(f"/api/fry-entry/batches/{cert}")
        app_code = snap["applications"][0]["申请编号"]
        # 撤销前点收 300：撤销后才上传，按原时间放行
        t1 = self.post("/api/fry-entry/tally-slips", {
            "申请编号": app_code, "点收尾数": 300, "地点": "入口", "点收时间": "2026-12-05 09:00:00"})
        w1 = self.post("/api/fry-entry/write-offs", {"点收单编号": t1["entry"]["点收单号"]})
        self.assertTrue(w1["ok"], w1["message"])
        # 撤销区间内点收 200 -> 拦截
        t2 = self.post("/api/fry-entry/tally-slips", {
            "申请编号": app_code, "点收尾数": 200, "地点": "船舷", "点收时间": "2026-12-05 15:00:00"})
        w2 = self.post("/api/fry-entry/write-offs", {"点收单编号": t2["entry"]["点收单号"]})
        self.assertFalse(w2["ok"])
        # 结束撤销（结束时间早于该点收时刻则恢复放行）
        rev_code = self.get("/api/fry-entry/revocations", cert=cert)["items"][0]["撤销编号"]
        self.post(f"/api/fry-entry/revocations/{rev_code}/resume",
                  {"结束时间": "2026-12-05 14:00:00"})
        w3 = self.post("/api/fry-entry/write-offs", {"点收单编号": t2["entry"]["点收单号"]})
        self.assertTrue(w3["ok"], w3["message"])
        ledger = self.get("/api/fry-entry/ledger", cert=cert)["items"]
        self.assertEqual(sum(l["尾数"] for l in ledger), 500)

    def test_generic_resource_bridge(self):
        # 通用列表包含新模块
        resp = self.client.get("/api/fry_entry")
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(resp.json()["total"], 7)
        # 通用登记分派到入场申请
        resp = self.client.post("/api/fry_entry", json={"values": {
            "检疫编号": "FRY-GEN-20261205", "养殖区": "东区", "申请尾数": 1200,
            "原始尾数": 5000}})
        data = resp.json()
        self.assertTrue(data["ok"], data)
        self.assertIn("回执编号", data["entry"])
        # 通用动作桥接：对撤销单行执行“恢复核查”
        rev = self.post("/api/fry-entry/revocations", {
            "检疫编号": "FRY-GEN-20261205", "撤销尾数": 100, "撤销时间": "2026-12-05 10:00:00"})
        rev_id = rev["entry"]["id"]
        r = self.client.post(f"/api/fry_entry/{rev_id}/actions",
                             json={"action": "恢复核查"})
        data = r.json()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["entry"]["状态"], "已结束")
        # 未知动作被拒
        r = self.client.post(f"/api/fry_entry/{rev_id}/actions", json={"action": "凭空操作"})
        self.assertFalse(r.json()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
