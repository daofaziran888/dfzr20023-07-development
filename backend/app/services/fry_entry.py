"""鱼苗入场按区核销领域服务。

围绕同一检疫编号的苗批，维护五类业务对象（都存在 ``fry_entry`` 模块的一张
记录表里，用 ``kind`` 区分）：

- ``case``         苗批入场案件（一个检疫编号一条，原始尾数按原始苗批锁定）
- ``application``  养殖区分区接收申请 / 份额（如北区 5000 尾）
- ``receipt``      苗种入场回执（按申请签发，养殖区凭它登记核销）
- ``tally``        接收台点收单（含地点、时间，支持离线计数终端补交）
- ``revocation``   苗场 / 检疫部门的部分检疫撤销（可结束、恢复核查）
- ``reallocation`` 改配通知（未接收份额交由另一养殖区接收员接手）
- ``ledger``       实际接收入场留档（只追加，按原区原时间封存）

核心不变量见模块内各 ``_do_*`` 方法与 ``build_snapshot``。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 回执 / 案件入场状态词表（与需求文案一致）
STATUS_PENDING_INSPECT = "待检"
STATUS_APPROVED = "获准接收"
STATUS_ENTERED = "已入场"
STATUS_REALLOC = "待改配"
RECEIPT_STATUSES = [STATUS_PENDING_INSPECT, STATUS_APPROVED, STATUS_ENTERED, STATUS_REALLOC]
CASE_STATUSES = [STATUS_PENDING_INSPECT, STATUS_APPROVED, STATUS_REALLOC]

KIND_CASE = "case"
KIND_APPLICATION = "application"
KIND_RECEIPT = "receipt"
KIND_TALLY = "tally"
KIND_REVOCATION = "revocation"
KIND_REALLOCATION = "reallocation"
KIND_LEDGER = "ledger"

KIND_LABELS = {
    KIND_CASE: "入场案件",
    KIND_APPLICATION: "接收申请",
    KIND_RECEIPT: "入场回执",
    KIND_TALLY: "点收单",
    KIND_REVOCATION: "检疫撤销",
    KIND_REALLOCATION: "改配通知",
    KIND_LEDGER: "入场台账",
}

REV_ACTIVE = "生效中"
REV_ENDED = "已结束"
REAL_WAITING = "待接手"
REAL_ACCEPTED = "已接手"
REAL_CANCELLED = "已取消"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm_time(value: Any, default: str | None = None) -> str:
    """把客户端传入的时间归一为 ``YYYY-MM-DD HH:MM:SS``；无法解析时用 default/当前时间。"""
    if value is None or str(value).strip() == "":
        return default or now_str()
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text[: len(datetime.now().strftime(fmt))] if fmt == "%Y-%m-%d" else text, fmt)
            if fmt == "%Y-%m-%d":
                return dt.strftime("%Y-%m-%d 00:00:00")
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    # 已经是标准串或其它可读形式，原样保留
    return text


def parse_time(value: str) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        try:
            return datetime.strptime(str(value)[:16], "%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            return None


def to_int(value: Any, field: str, *, minimum: int = 1) -> tuple[int | None, str | None]:
    try:
        if isinstance(value, bool):
            raise ValueError
        num = int(str(value).strip())
    except (ValueError, TypeError):
        return None, f"{field}需为有效整数"
    if num < minimum:
        return None, f"{field}必须大于等于{minimum}"
    return num, None


def pick(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None and str(payload[key]).strip() != "":
            return payload[key]
    return default


class FryEntryService(BaseModuleService):
    """鱼苗入场办理、回执签发、按区核销与撤销/改配冲突处理。"""

    MODULE = "fry_entry"
    ENTITY = "苗种入场回执"
    LIST_FIELDS = [
        "记录类型", "检疫编号", "养殖区", "回执编号", "申请编号",
        "点收单号", "撤销编号", "改配编号", "status",
    ]
    REQUIRED_FIELDS = ["检疫编号"]
    STATUS_ORDER = CASE_STATUSES
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------
    # 通用存取
    # ------------------------------------------------------------------
    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [r for r in rows if expected.casefold() in str(r.get(field, "")).casefold()]
        if keyword:
            hay = ["检疫编号", "回执编号", "申请编号", "点收单号", "撤销编号", "改配编号", "养殖区"]
            rows = [
                r for r in rows
                if any(keyword.casefold() in str(r.get(f, "")).casefold() for f in hay)
            ]
        if status:
            rows = [r for r in rows if r.get("status") == status or r.get("回执状态") == status
                    or r.get("入场状态") == status]
        rows = sorted(rows, key=lambda r: int(r.get("id", 0)))
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return next((r for r in store.rows(self.MODULE) if int(r.get("id", 0)) == entry_id), None)

    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(r.get("id", 0)) for r in rows), default=0) + 1

    def _new_row(self, rows: list[dict[str, Any]], kind: str, **fields: Any) -> dict[str, Any]:
        row = {
            "id": self._next_id(rows),
            "kind": kind,
            "记录类型": KIND_LABELS[kind],
            "status": fields.pop("status", ""),
            "pending": fields.pop("pending", False),
            "abnormal": fields.pop("abnormal", False),
        }
        row.update(fields)
        rows.append(row)
        return row

    @staticmethod
    def _cert_tail(cert: str) -> str:
        return cert.replace("FRY-", "").replace(" ", "")

    def _code(self, prefix: str, cert: str, new_id: int) -> str:
        return f"{prefix}-{self._cert_tail(cert)}-{new_id:04d}"

    # ------------------------------------------------------------------
    # 查找
    # ------------------------------------------------------------------
    @staticmethod
    def _of_kind(rows: list[dict[str, Any]], kind: str, cert: str | None = None) -> list[dict[str, Any]]:
        out = [r for r in rows if r.get("kind") == kind]
        if cert is not None:
            out = [r for r in out if r.get("检疫编号") == cert]
        return sorted(out, key=lambda r: int(r.get("id", 0)))

    def _find_case(self, rows: list[dict[str, Any]], cert: str) -> dict[str, Any] | None:
        return next((r for r in self._of_kind(rows, KIND_CASE, cert)), None)

    def _find_by_code(self, rows: list[dict[str, Any]], code: str) -> dict[str, Any] | None:
        if not code:
            return None
        code = str(code).strip()
        keys = ("回执编号", "申请编号", "点收单号", "撤销编号", "改配编号", "终端流水号")
        for row in rows:
            for key in keys:
                if str(row.get(key, "") or "") == code:
                    return row
        # 也允许直接传数字 id
        try:
            target = int(code)
        except (ValueError, TypeError):
            return None
        return next((r for r in rows if int(r.get("id", 0)) == target), None)

    def _find_receipt(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        code = pick(p, "回执编号", "receipt_code", "receipt")
        if code:
            code = str(code).strip()
            receipt = next((r for r in self._of_kind(rows, KIND_RECEIPT)
                            if str(r.get("回执编号", "") or "") == code), None)
            if receipt is None:
                # 兼容传入数字 id
                try:
                    receipt = next((r for r in self._of_kind(rows, KIND_RECEIPT)
                                    if int(r.get("id", 0)) == int(code)), None)
                except (ValueError, TypeError):
                    receipt = None
            if receipt is None:
                return None, f"未找到苗种入场回执：{code}"
            return receipt, ""
        app_code = pick(p, "申请编号", "application_code", "application")
        if app_code:
            app = next((a for a in self._of_kind(rows, KIND_APPLICATION)
                        if str(a.get("申请编号", "") or "") == str(app_code).strip()), None)
            if app is None:
                return None, f"未找到原接收申请：{app_code}"
            receipt = next(
                (r for r in self._of_kind(rows, KIND_RECEIPT, app.get("检疫编号"))
                 if r.get("申请编号") == app.get("申请编号")),
                None,
            )
            if receipt is None:
                return None, f"申请 {app_code} 尚未签发苗种入场回执"
            return receipt, ""
        tally_code = pick(p, "点收单编号", "tally_code", "tally")
        if tally_code:
            tally = next((t for t in self._of_kind(rows, KIND_TALLY)
                          if str(t.get("点收单号", "") or "") == str(tally_code).strip()), None)
            if tally is None:
                return None, f"未找到点收单：{tally_code}"
            receipt = next(
                (r for r in self._of_kind(rows, KIND_RECEIPT, tally.get("检疫编号"))
                 if r.get("回执编号") == tally.get("回执编号")),
                None,
            )
            if receipt is None:
                return None, "点收单未关联苗种入场回执"
            return receipt, ""
        return None, "登记核销必须提供回执编号、申请编号或点收单编号"

    def _fry_batch(self, cert: str) -> dict[str, Any] | None:
        return next(
            (r for r in store.rows("fry_batch") if str(r.get("检疫编号", "")) == cert),
            None,
        )

    # ------------------------------------------------------------------
    # 数量核算：检疫可用数量一律按原始苗批计算
    # ------------------------------------------------------------------
    def _active_revocations(self, rows: list[dict[str, Any]], cert: str) -> list[dict[str, Any]]:
        return [r for r in self._of_kind(rows, KIND_REVOCATION, cert)
                if r.get("状态") == REV_ACTIVE]

    def _revoked_qty(self, rows: list[dict[str, Any]], cert: str) -> int:
        return sum(int(r.get("撤销尾数", 0)) for r in self._active_revocations(rows, cert))

    def _original_qty(self, case: dict[str, Any]) -> int:
        return int(case.get("原始尾数", 0) or 0)

    def valid_qty(self, rows: list[dict[str, Any]], cert: str, case: dict[str, Any] | None = None) -> int:
        """仍有效尾数 = 原始苗批尾数 − 生效中检疫撤销尾数（不为负）。"""
        case = case or self._find_case(rows, cert)
        original = self._original_qty(case) if case else 0
        return max(0, original - self._revoked_qty(rows, cert))

    @staticmethod
    def _entered_by_app(rows: list[dict[str, Any]], app_code: str) -> int:
        return sum(int(l.get("尾数", 0)) for l in rows
                   if l.get("kind") == KIND_LEDGER and l.get("申请编号") == app_code)

    @staticmethod
    def _counted_by_app(rows: list[dict[str, Any]], app_code: str) -> int:
        return sum(int(t.get("点收尾数", 0)) for t in rows
                   if t.get("kind") == KIND_TALLY and t.get("申请编号") == app_code)

    @staticmethod
    def _transferred_by_app(rows: list[dict[str, Any]], app_code: str) -> int:
        return sum(int(r.get("改配尾数", 0)) for r in rows
                   if r.get("kind") == KIND_REALLOCATION
                   and r.get("源申请编号") == app_code
                   and r.get("状态") in (REAL_WAITING, REAL_ACCEPTED))

    def _transferred_for_receipt(self, rows: list[dict[str, Any]], receipt: dict[str, Any]) -> int:
        """该回执对应份额已通过改配通知转出的尾数（待接手/已接手均占份额）。"""
        cert = receipt.get("检疫编号", "")
        rcp_code = receipt.get("回执编号", "")
        app_code = receipt.get("申请编号", "")
        total = 0
        for notice in self._of_kind(rows, KIND_REALLOCATION, cert):
            if notice.get("状态") not in (REAL_WAITING, REAL_ACCEPTED):
                continue
            if notice.get("源回执编号") == rcp_code or notice.get("源申请编号") == app_code:
                total += int(notice.get("改配尾数", 0))
        return total

    def _apps(self, rows: list[dict[str, Any]], cert: str) -> list[dict[str, Any]]:
        return self._of_kind(rows, KIND_APPLICATION, cert)

    @staticmethod
    def _is_receiver_app(app: dict[str, Any]) -> bool:
        """改配接手时为接收区新建的申请份额（带改配编号/接手标记）。"""
        return bool(app.get("改配编号")) or app.get("改配接手") is True

    def allocated_original(self, rows: list[dict[str, Any]], cert: str) -> int:
        """原始分区申请合计（不含改配接手后新建的接收区申请）。"""
        return sum(int(a.get("申请尾数", 0)) for a in self._apps(rows, cert)
                   if a.get("状态") != "已驳回" and not self._is_receiver_app(a))

    def allocated_gross(self, rows: list[dict[str, Any]], cert: str) -> int:
        """净有效分配合计：原始申请 − 改配转出预留 + 改配接手新区申请。

        改配只是份额在养殖区之间转移，不能让两区分配合计被重复计算；
        待接手通知先从源份额预留，已接手通知由接收区新申请等额承接。
        """
        original = self.allocated_original(rows, cert)
        transferred = sum(
            int(n.get("改配尾数", 0))
            for n in self._of_kind(rows, KIND_REALLOCATION, cert)
            if n.get("状态") in (REAL_WAITING, REAL_ACCEPTED)
        )
        receiver = sum(
            int(a.get("申请尾数", 0)) for a in self._apps(rows, cert)
            if a.get("状态") != "已驳回" and self._is_receiver_app(a)
        )
        return max(0, original - transferred + receiver)

    def _app_residual(self, rows: list[dict[str, Any]], app: dict[str, Any]) -> int:
        """合同份额中尚未实际入场、也未改配转出的尾数。"""
        return max(0, int(app.get("申请尾数", 0))
                   - self._entered_by_app(rows, app["申请编号"])
                   - self._transferred_by_app(rows, app["申请编号"]))

    def _blocked_attribution(self, rows: list[dict[str, Any]], cert: str) -> dict[str, int]:
        """把生效撤销数量按申请先后（申请时间、id）依次落到各申请“尚未点收”的份额上。

        已经在入口点收（有点收单）的尾数按原时间证据视为已发生，不参与撤销拦截；
        这保证“回执在检疫撤销之后才上传”的 3000 尾仍按原时间留档。
        """
        blocked: dict[str, int] = {}
        remaining = self._revoked_qty(rows, cert)
        pending = []
        for app in self._apps(rows, cert):
            uncounted = max(0, int(app.get("申请尾数", 0))
                            - self._counted_by_app(rows, app["申请编号"]))
            if uncounted > 0:
                pending.append((str(app.get("申请时间", "")), int(app.get("id", 0)),
                                app["申请编号"], uncounted))
        for _t, _id, code, uncounted in sorted(pending):
            take = min(uncounted, max(0, remaining))
            if take:
                blocked[code] = take
                remaining -= take
        return blocked

    def _quarantine_clear_at(self, rows: list[dict[str, Any]], cert: str, moment: str) -> dict[str, Any] | None:
        """返回在 ``moment`` 时刻仍处于撤销区间内的撤销单；无则 None。"""
        when = parse_time(moment) or parse_time(norm_time(moment))
        for rev in self._active_revocations(rows, cert):
            start = parse_time(str(rev.get("撤销时间", "")))
            if start is None or when is None:
                # 时间不可比时按当前生效处理（保守拦截）
                return rev
            if when < start:
                continue
            if rev.get("状态") == REV_ENDED and rev.get("结束时间"):
                end = parse_time(str(rev.get("结束时间")))
                if end is not None and when >= end:
                    continue
            return rev
        return None

    # ------------------------------------------------------------------
    # 状态对账：每次写操作后把案件 / 回执状态推进到正确词表
    # ------------------------------------------------------------------
    def reconcile(self, rows: list[dict[str, Any]], cert: str) -> dict[str, Any] | None:
        case = self._find_case(rows, cert)
        if case is None:
            return None
        blocked_map = self._blocked_attribution(rows, cert)
        valid = self.valid_qty(rows, cert, case)
        gross = self.allocated_gross(rows, cert)
        over_cap = max(0, gross - valid)

        for receipt in self._of_kind(rows, KIND_RECEIPT, cert):
            app = next((a for a in self._apps(rows, cert)
                        if a.get("申请编号") == receipt.get("申请编号")), None)
            entered = int(receipt.get("已入场尾数", 0))
            transferred = self._transferred_for_receipt(rows, receipt)
            receipt["已转出尾数"] = transferred
            issued = int(receipt.get("签发尾数", 0))
            settled = entered + transferred >= issued and issued > 0
            if settled:
                receipt["回执状态"] = STATUS_ENTERED
                receipt["status"] = STATUS_ENTERED
                receipt["pending"] = False
                receipt["abnormal"] = False
                receipt["状态说明"] = (
                    f"回执 {receipt['回执编号']} 已结清：原区 {receipt.get('养殖区')} "
                    f"实际入场 {entered} 尾并按原时间留档"
                    + (f"，改配转出 {transferred} 尾" if transferred else "")
                    + "。"
                )
                continue
            app_code = receipt.get("申请编号", "")
            blocked = blocked_map.get(app_code, 0) if app else 0
            if blocked > 0 or over_cap > 0:
                receipt["回执状态"] = STATUS_REALLOC
                receipt["status"] = STATUS_REALLOC
                receipt["pending"] = True
                receipt["abnormal"] = True
                parts = []
                if entered:
                    parts.append(f"已凭点收单核销入场 {entered} 尾（原区原时间留档，不受撤销影响）")
                if blocked:
                    parts.append(f"尚有 {blocked} 尾等待接收且资格处于检疫撤销中")
                if over_cap > 0:
                    parts.append(f"两区分配合计 {gross} 尾超过仍有效尾数 {valid} 尾（超配 {over_cap} 尾）")
                notice = next((r for r in self._of_kind(rows, KIND_REALLOCATION, cert)
                               if r.get("源申请编号") == app_code
                               and r.get("状态") in (REAL_WAITING, REAL_ACCEPTED)), None)
                if notice:
                    parts.append(f"已开改配通知 {notice['改配编号']}，由{notice.get('接收养殖区')}接收员接手")
                else:
                    parts.append("需撤销结束恢复核查，或开具改配通知交由仍有有效份额的养殖区接手")
                receipt["状态说明"] = "；".join(parts) + "。"
            else:
                receipt["回执状态"] = STATUS_APPROVED
                receipt["status"] = STATUS_APPROVED
                receipt["pending"] = True
                receipt["abnormal"] = False
                remain = max(0, issued - entered - transferred)
                receipt["状态说明"] = (
                    f"回执 {receipt['回执编号']} 获准接收：{receipt.get('养殖区')} "
                    f"已入场 {entered} 尾，剩余可凭点收单登记核销 {remain} 尾。"
                )

        # 申请行汇总
        for app in self._apps(rows, cert):
            app["已入场尾数"] = self._entered_by_app(rows, app["申请编号"])
            app["已转出尾数"] = self._transferred_by_app(rows, app["申请编号"])
            if app.get("状态") not in ("已驳回",):
                receipt = next((r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                                if r.get("申请编号") == app.get("申请编号")), None)
                if receipt is not None:
                    app["状态"] = receipt.get("回执状态", app.get("状态", "已签发"))

        # 案件级入场状态：待检 -> 获准接收 / 待改配
        receipts = self._of_kind(rows, KIND_RECEIPT, cert)
        if not receipts:
            case["入场状态"] = STATUS_PENDING_INSPECT
        elif any(r.get("回执状态") == STATUS_REALLOC for r in receipts) or over_cap > 0 or self._revoked_qty(rows, cert) > 0:
            # 有生效撤销或超配即进入待改配核查；全部回执已入场且撤销结束才回到获准接收
            active_rev = self._active_revocations(rows, cert)
            any_blocked = bool(blocked_map) or over_cap > 0
            if active_rev or any_blocked:
                case["入场状态"] = STATUS_REALLOC
            else:
                case["入场状态"] = STATUS_APPROVED
        else:
            case["入场状态"] = STATUS_APPROVED
        case["status"] = case["入场状态"]
        case["pending"] = case["入场状态"] != STATUS_ENTERED
        case["abnormal"] = case["入场状态"] == STATUS_REALLOC
        return case

    # ------------------------------------------------------------------
    # 办理鱼苗入场：按检疫编号受理分区申请并签发回执
    # ------------------------------------------------------------------
    def _ensure_case(self, rows: list[dict[str, Any]], p: dict[str, Any], cert: str,
                     qty: int) -> tuple[dict[str, Any] | None, str | None]:
        case = self._find_case(rows, cert)
        if case is not None:
            return case, None
        fb = self._fry_batch(cert)
        original = pick(p, "原始尾数", "original_qty", "苗批数量")
        try:
            original_qty = int(original) if original not in (None, "") else int((fb or {}).get("投放数量", 0) or 0)
        except (ValueError, TypeError):
            return None, "原始苗批尾数需为有效整数"
        if original_qty <= 0:
            return None, f"检疫编号 {cert} 未匹配到鱼苗批次且未提供有效的原始尾数"
        case = self._new_row(
            rows, KIND_CASE,
            status=STATUS_PENDING_INSPECT, pending=True, abnormal=False,
            检疫编号=cert,
            苗批id=(fb or {}).get("id") if fb else pick(p, "苗批id"),
            鱼苗品种=pick(p, "鱼苗品种", "品种", default=(fb or {}).get("鱼苗品种", "")),
            来源苗场=pick(p, "来源苗场", default=(fb or {}).get("来源苗场", "")),
            原始尾数=original_qty,
            到港时间=norm_time(pick(p, "到港时间"), default=now_str()),
            到港地点=pick(p, "到港地点", default=""),
            入场状态=STATUS_PENDING_INSPECT,
            创建时间=now_str(),
            备注=pick(p, "备注", default=""),
        )
        return case, None

    def _do_apply(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        cert = str(pick(p, "检疫编号", "cert", "quarantine_no", default="") or "").strip()
        if not cert:
            return None, "办理鱼苗入场必须提供检疫编号"
        zone = str(pick(p, "养殖区", "zone", "接收区", default="") or "").strip()
        if not zone:
            return None, "必须提供申请接收的养殖区（如北区、南区）"
        qty_val = pick(p, "申请尾数", "数量", "申请数量", "qty", "tails")
        qty, err = to_int(qty_val, "申请尾数")
        if err:
            return None, err
        if qty > 500000:
            return None, "单区申请尾数不宜超过50万尾"
        case, cerr = self._ensure_case(rows, p, cert, qty)
        if case is None:
            return None, cerr or "苗批案件初始化失败"

        # 硬约束：两区分配加起来不能超过仍有效的尾数（按原始苗批 − 生效撤销）
        valid = self.valid_qty(rows, cert, case)
        gross_after = self.allocated_gross(rows, cert) + qty
        if gross_after > valid:
            return None, (
                f"分配超额：检疫编号 {cert} 原始苗批 {case['原始尾数']} 尾，"
                f"生效检疫撤销 {self._revoked_qty(rows, cert)} 尾，仍有效尾数 {valid} 尾；"
                f"现有两区分配合计 {self.allocated_gross(rows, cert)} 尾，本次{zone}申请 {qty} 尾后 "
                f"合计 {gross_after} 尾，超过仍有效尾数 {gross_after - valid} 尾，不能签发获准接收回执；"
                f"请先结束撤销恢复核查，或凭改配通知调整份额。"
            )

        app_id = self._next_id(rows)
        app_code = str(pick(p, "申请编号", "application_code") or self._code("APP", cert, app_id))
        if self._find_by_code(rows, app_code) is not None:
            return None, f"申请编号 {app_code} 已存在，不能重复提交"
        app_time = norm_time(pick(p, "申请时间", "时间"), default=now_str())
        app = self._new_row(
            rows, KIND_APPLICATION,
            status="已签发", pending=True, abnormal=False,
            申请编号=app_code, 检疫编号=cert, 养殖区=zone,
            养殖区编号=pick(p, "养殖区编号", "zone_code", default=""),
            申请尾数=qty, 申请时间=app_time,
            申请人=pick(p, "申请人", "申请员", "操作人", default=""),
            状态="已签发", 已入场尾数=0, 已转出尾数=0,
            回执编号="", 备注=pick(p, "备注", default=""),
        )
        rcp_id = self._next_id(rows)
        rcp_code = str(pick(p, "回执编号", "receipt_code") or self._code("RCP", cert, rcp_id))
        receipt = self._new_row(
            rows, KIND_RECEIPT,
            status=STATUS_APPROVED, pending=True, abnormal=False,
            回执编号=rcp_code, 检疫编号=cert, 申请编号=app_code, 养殖区=zone,
            签发尾数=qty, 已入场尾数=0, 已转出尾数=0,
            回执状态=STATUS_APPROVED,
            签发时间=now_str(), 签发人=pick(p, "签发人", "操作员", default="接收台"),
            改配通知编号=None,
            状态说明=f"回执 {rcp_code} 已按检疫编号 {cert} 签发，供{zone}登记核销 {qty} 尾。",
            备注=pick(p, "备注", default=""),
        )
        app["回执编号"] = rcp_code
        self.reconcile(rows, cert)
        return receipt, (
            f"已按检疫编号 {cert} 为{zone}签发苗种入场回执 {rcp_code}（{qty}尾），"
            f"养殖区可凭该回执与点收单办理登记核销。"
        )

    # ------------------------------------------------------------------
    # 离线终端点收单补交（必须关联原申请，带地点和时间）
    # ------------------------------------------------------------------
    def _do_submit_tally(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        app = None
        receipt = None
        rcp_code = pick(p, "回执编号", "receipt_code", "receipt")
        app_code = pick(p, "申请编号", "application_code")
        if rcp_code:
            receipt, rmsg = self._find_receipt(rows, {"回执编号": rcp_code})
            if receipt is None:
                return None, rmsg
        if app_code:
            app = next((a for a in self._of_kind(rows, KIND_APPLICATION)
                        if str(a.get("申请编号", "") or "") == str(app_code).strip()), None)
            if app is None:
                return None, f"未找到原接收申请：{app_code}"
            if receipt is not None and receipt.get("申请编号") != app.get("申请编号"):
                # 改配接手后生成的新回执挂在接收区新申请下；以回执实际归属为准
                app = next((a for a in self._of_kind(rows, KIND_APPLICATION, receipt.get("检疫编号"))
                            if a.get("申请编号") == receipt.get("申请编号")), app)
        elif receipt is not None:
            app = next((a for a in self._apps(rows, receipt["检疫编号"])
                        if a.get("申请编号") == receipt.get("申请编号")), None)
        if app is None:
            return None, "补交点收单必须关联原申请（提供申请编号或苗种入场回执编号）"
        cert = app["检疫编号"]
        zone = app["养殖区"]
        if receipt is None or receipt.get("申请编号") != app.get("申请编号"):
            receipt = next((r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                            if r.get("申请编号") == app["申请编号"]), None)

        # 离线终端流水号 / 点收单号幂等：重复上传同一张点收单不得重复计数
        serial = pick(p, "终端流水号", "terminal_serial")
        tally_code = pick(p, "点收单号", "tally_code")
        for code_val in (tally_code, serial):
            if code_val:
                existing = self._find_by_code(rows, str(code_val))
                if existing is not None and existing.get("kind") == KIND_TALLY:
                    if existing.get("上传状态") != "已上传":
                        existing["上传状态"] = "已上传"
                        existing["status"] = "已上传"
                        existing["上传时间"] = now_str()
                    self.reconcile(rows, cert)
                    return existing, (
                        f"点收单 {existing.get('点收单号')}（终端流水号 {existing.get('终端流水号')}）"
                        f"已存在，按原地点/时间记录核对，未重复登记。"
                    )

        qty, err = to_int(pick(p, "点收尾数", "数量", "tally_qty", "尾数"), "点收尾数")
        if err:
            return None, err
        location = str(pick(p, "地点", "点收地点", "location", default="") or "").strip()
        if not location:
            return None, "点收单必须填写点收地点（如北区入口点收台、船舷）"
        tally_time = norm_time(pick(p, "点收时间", "时间", "count_time"), default=None)
        if not pick(p, "点收时间", "时间", "count_time"):
            return None, "点收单必须填写点收时间"

        already = self._counted_by_app(rows, app["申请编号"])
        if already + qty > int(app["申请尾数"]):
            return None, (
                f"点收累计 {already + qty} 尾超过原申请 {app['申请编号']} 的申请尾数 "
                f"{app['申请尾数']} 尾；点收单必须使用原申请补交，不能借旧申请超额确认。"
            )

        new_id = self._next_id(rows)
        code = str(tally_code or self._code("TALLY", cert, new_id))
        if self._find_by_code(rows, code) is not None:
            return None, f"点收单号 {code} 已存在"
        tally = self._new_row(
            rows, KIND_TALLY,
            status="已上传", pending=False, abnormal=False,
            点收单号=code,
            终端流水号=str(serial or ""),
            检疫编号=cert, 申请编号=app["申请编号"],
            回执编号=(receipt or {}).get("回执编号", ""),
            养殖区=zone,
            点收尾数=qty, 已核销尾数=0,
            地点=location, 点收时间=tally_time, 上传时间=now_str(),
            终端编号=str(pick(p, "终端编号", "terminal_id", default="") or ""),
            点收员=str(pick(p, "点收员", "计数员", "操作员", default="") or ""),
            来源=str(pick(p, "来源", default="离线计数终端补交") or "离线计数终端补交"),
            上传状态="已上传",
            备注=pick(p, "备注", default=""),
        )
        self.reconcile(rows, cert)
        return tally, (
            f"已用原申请 {app['申请编号']} 补交{zone}点收单 {code}：{qty}尾，"
            f"地点「{location}」，点收时间 {tally_time}"
            + (f"，终端 {tally.get('终端编号')}" if tally.get("终端编号") else "")
            + "；可凭苗种入场回执办理登记核销。"
        )

    # ------------------------------------------------------------------
    # 养殖区凭回执 + 点收单登记核销，生成不可变入场台账
    # ------------------------------------------------------------------
    def _do_writeoff(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        receipt, msg = self._find_receipt(rows, p)
        if receipt is None:
            return None, msg
        cert = receipt["检疫编号"]

        tally = None
        tally_code = pick(p, "点收单编号", "tally_code")
        if tally_code:
            found = self._find_by_code(rows, str(tally_code))
            if found is None or found.get("kind") != KIND_TALLY:
                return None, f"未找到点收单：{tally_code}"
            tally = found
            if tally.get("回执编号") and tally["回执编号"] != receipt["回执编号"]:
                return None, "点收单与所凭回执不匹配"

        qty_val = pick(p, "尾数", "核销尾数", "数量", "qty")
        if qty_val is None and tally is not None:
            qty = int(tally["点收尾数"]) - int(tally.get("已核销尾数", 0))
            if qty <= 0:
                return None, f"点收单 {tally['点收单号']} 已全部核销，不能重复提交"
        else:
            qty, err = to_int(qty_val, "核销尾数")
            if err:
                return None, err

        zone = str(pick(p, "养殖区", "zone", "登记区", default=receipt.get("养殖区", "")) or "").strip()
        if zone != receipt.get("养殖区"):
            return None, (
                f"回执 {receipt['回执编号']} 签发给{receipt.get('养殖区')}，不能凭该回执为{zone}登记；"
                f"换区接收必须凭改配通知接手后签发的新回执办理——"
                f"等待接收且资格已撤销的鱼苗不得通过换区登记取得新的入场许可。"
            )

        # 关键时序校验：点收发生时刻若正处于检疫撤销区间，则禁止登记；
        # 撤销之后才上传的、撤销前已点收的记录按原时间放行留档。
        moment = (tally.get("点收时间") if tally else None) or norm_time(pick(p, "点收时间", "登记时间"))
        blocking_rev = self._quarantine_clear_at(rows, cert, moment)
        if blocking_rev is not None:
            return None, (
                f"登记核销被检疫撤销拦截：点收时间 {moment} 处于撤销单 {blocking_rev['撤销编号']} "
                f"（撤销 {blocking_rev['撤销尾数']} 尾，{blocking_rev.get('撤销时间')} 生效）区间；"
                f"等待接收且资格已撤销的鱼苗不能登记入场，也不能换区取得许可；"
                f"请待撤销结束恢复核查后再核销，或先处理改配。"
            )

        entered = int(receipt.get("已入场尾数", 0))
        transferred = self._transferred_for_receipt(rows, receipt)
        receipt["已转出尾数"] = transferred
        remain = int(receipt["签发尾数"]) - entered - transferred
        if qty > remain:
            return None, (
                f"核销 {qty} 尾超过回执 {receipt['回执编号']} 剩余可核销 {remain} 尾"
                f"（签发 {receipt['签发尾数']}，已入场 {entered}，已改配转出 {transferred}）；"
                f"已经入场的份额不能重新提交。"
            )
        if tally is not None:
            tally_remain = int(tally["点收尾数"]) - int(tally.get("已核销尾数", 0))
            if qty > tally_remain:
                return None, f"核销 {qty} 尾超过点收单 {tally['点收单号']} 未核销数量 {tally_remain} 尾"

        ledger_id = self._next_id(rows)
        ledger_code = self._code("LED", cert, ledger_id)
        location = (tally.get("地点") if tally else None) or str(pick(p, "地点", default="") or "")
        count_time = (tally.get("点收时间") if tally else None) or moment
        ledger = self._new_row(
            rows, KIND_LEDGER,
            status="已留档", pending=False, abnormal=False,
            台账编号=ledger_code, 检疫编号=cert,
            回执编号=receipt["回执编号"], 申请编号=receipt.get("申请编号", ""),
            点收单号=(tally or {}).get("点收单号", ""),
            养殖区=receipt["养殖区"],  # 原区封存，撤销后也不改写
            尾数=qty,
            点收时间=count_time,
            入场时间=norm_time(pick(p, "登记时间", "入场时间"), default=now_str()),
            地点=location,
            终端编号=(tally or {}).get("终端编号", ""),
            登记员=str(pick(p, "登记员", "操作员", default=(tally or {}).get("点收员", "")) or ""),
            留档时间=now_str(),
            备注="实际接收入场留档：按原养殖区、原点收时间封存，检疫撤销后不得改区改写。",
        )
        if tally is not None:
            tally["已核销尾数"] = int(tally.get("已核销尾数", 0)) + qty
        receipt["已入场尾数"] = entered + qty
        app = next((a for a in self._apps(rows, cert)
                    if a.get("申请编号") == receipt.get("申请编号")), None)
        if app is not None:
            app["已入场尾数"] = self._entered_by_app(rows, app["申请编号"])
        self.reconcile(rows, cert)
        return receipt, (
            f"{receipt['养殖区']}凭回执 {receipt['回执编号']} 登记核销 {qty} 尾，"
            f"已按原区原时间留档（台账 {ledger_code}，点收时间 {count_time}"
            + (f"，地点 {location}" if location else "")
            + f"）；该回执累计入场 {receipt['已入场尾数']}/{receipt['签发尾数']} 尾。"
        )

    # ------------------------------------------------------------------
    # 检疫撤销登记与撤销结束（恢复核查）
    # ------------------------------------------------------------------
    def _do_create_revocation(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        cert = str(pick(p, "检疫编号", "cert", default="") or "").strip()
        if not cert:
            return None, "登记检疫撤销必须提供检疫编号"
        case = self._find_case(rows, cert)
        if case is None:
            return None, f"未找到检疫编号 {cert} 的入场案件，请先办理鱼苗入场"
        qty, err = to_int(pick(p, "撤销尾数", "数量", "revoked_qty"), "撤销尾数")
        if err:
            return None, err
        active_sum = self._revoked_qty(rows, cert)
        if active_sum + qty > int(case["原始尾数"]):
            return None, (
                f"累计撤销尾数 {active_sum + qty} 超过原始苗批 {case['原始尾数']} 尾；"
                f"检疫可用数量按原始苗批计算。"
            )
        rev_id = self._next_id(rows)
        code = str(pick(p, "撤销编号", "revocation_code") or self._code("REV", cert, rev_id))
        if self._find_by_code(rows, code) is not None:
            return None, f"撤销编号 {code} 已存在"
        rev = self._new_row(
            rows, KIND_REVOCATION,
            status=REV_ACTIVE, pending=True, abnormal=True,
            撤销编号=code, 检疫编号=cert, 撤销尾数=qty,
            撤销原因=str(pick(p, "撤销原因", "原因", default="苗场部分检疫撤销") or "苗场部分检疫撤销"),
            签发机构=str(pick(p, "签发机构", "来源", "苗场", default="") or ""),
            操作人=str(pick(p, "操作人", "检疫员", default="") or ""),
            撤销时间=norm_time(pick(p, "撤销时间", "时间"), default=now_str()),
            状态=REV_ACTIVE, 结束时间=None, 结束操作人="", 恢复说明="",
            备注=pick(p, "备注", default=""),
        )
        self.reconcile(rows, cert)
        return rev, (
            f"已登记 {cert} 部分检疫撤销 {code}：撤销 {qty} 尾并即时生效，"
            f"仍有效尾数降为 {self.valid_qty(rows, cert, case)} 尾；"
            f"受影响的等待份额转入待改配核查，已入场台账不受影响。"
        )

    def _do_resume_revocation(self, rows: list[dict[str, Any]], rev_ref: str,
                              p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        rev = self._find_by_code(rows, str(rev_ref))
        if rev is None or rev.get("kind") != KIND_REVOCATION:
            return None, f"未找到检疫撤销单：{rev_ref}"
        if rev.get("状态") == REV_ENDED:
            return rev, f"撤销单 {rev['撤销编号']} 已结束，核查已恢复，无需重复操作。"
        rev["状态"] = REV_ENDED
        rev["status"] = REV_ENDED
        rev["pending"] = False
        rev["abnormal"] = False
        rev["结束时间"] = norm_time(pick(p, "结束时间", "恢复时间"), default=now_str())
        rev["结束操作人"] = str(pick(p, "操作人", "恢复操作人", default="") or "")
        rev["恢复说明"] = str(pick(p, "恢复说明", "备注", default="检疫撤销结束，恢复核查。") or "检疫撤销结束，恢复核查。")
        cert = rev["检疫编号"]
        self.reconcile(rows, cert)
        return rev, (
            f"检疫撤销 {rev['撤销编号']} 已结束，恢复核查：{cert} 仍有效尾数恢复为 "
            f"{self.valid_qty(rows, cert)} 尾；原申请中尚未入场的份额可继续点收、登记核销，"
            f"已入场留档保持原区原时间不变。"
        )

    # ------------------------------------------------------------------
    # 改配通知：未接收份额交由另一养殖区接收员接手
    # ------------------------------------------------------------------
    def _do_create_reallocation(self, rows: list[dict[str, Any]], p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        cert = str(pick(p, "检疫编号", "cert", default="") or "").strip()
        app = None
        src_app_code = pick(p, "源申请编号", "申请编号", "source_application")
        src_rcp_code = pick(p, "源回执编号", "回执编号", "source_receipt")
        if src_app_code:
            found = self._find_by_code(rows, str(src_app_code))
            if found is not None and found.get("kind") == KIND_APPLICATION:
                app = found
        elif src_rcp_code:
            rcp = self._find_by_code(rows, str(src_rcp_code))
            if rcp is not None and rcp.get("kind") == KIND_RECEIPT:
                app = next((a for a in self._apps(rows, rcp["检疫编号"])
                            if a.get("申请编号") == rcp.get("申请编号")), None)
                cert = cert or rcp["检疫编号"]
        if app is None:
            return None, "开具改配通知必须指定源申请编号或源回执编号（对应原申请份额）"
        cert = cert or app["检疫编号"]
        qty, err = to_int(pick(p, "改配尾数", "转出尾数", "数量", "qty"), "改配尾数")
        if err:
            return None, err
        target_zone = str(pick(p, "接收养殖区", "接收区", "改配到", "target_zone", default="") or "").strip()
        if not target_zone:
            return None, "改配通知必须指定接手的接收养殖区"
        if target_zone == app.get("养殖区"):
            return None, f"改配接收区 {target_zone} 与原申请区相同，无需改配"

        transferred = self._transferred_by_app(rows, app["申请编号"])
        entered = self._entered_by_app(rows, app["申请编号"])
        contractual_remain = int(app["申请尾数"]) - entered - transferred
        if qty > contractual_remain:
            return None, (
                f"改配 {qty} 尾超过源申请 {app['申请编号']} 的未入场份额 {contractual_remain} 尾"
                f"（申请 {app['申请尾数']}，已入场 {entered}，已改配转出 {transferred}）；"
                f"已经实际入场的尾数按原区原时间留档，不能改配。"
            )
        # 规则：资格已撤销的等待份额不能借改配/换区取得入场许可
        blocked_map = self._blocked_attribution(rows, cert)
        blocked = blocked_map.get(app["申请编号"], 0)
        counted = self._counted_by_app(rows, app["申请编号"])
        uncounted = max(0, int(app["申请尾数"]) - counted)
        movable_valid = max(0, uncounted - blocked)
        if blocked > 0 and qty > movable_valid:
            return None, (
                f"改配被检疫撤销拦截：源份额 {app['申请编号']} 中尚有 {blocked} 尾等待接收且资格已撤销"
                f"（当前可合法改配的有效未点收份额仅 {movable_valid} 尾）；"
                f"资格已撤销的鱼苗不能通过换区/改配登记取得新的入场许可，"
                f"请先结束检疫撤销、恢复核查后再改配。"
            )

        real_id = self._next_id(rows)
        code = str(pick(p, "改配编号", "reallocation_code") or self._code("REAL", cert, real_id))
        if self._find_by_code(rows, code) is not None:
            return None, f"改配编号 {code} 已存在"
        notice = self._new_row(
            rows, KIND_REALLOCATION,
            status=REAL_WAITING, pending=True, abnormal=False,
            改配编号=code, 检疫编号=cert,
            源申请编号=app["申请编号"], 源回执编号=app.get("回执编号", ""),
            源养殖区=app.get("养殖区", ""),
            接收养殖区=target_zone,
            接收员=str(pick(p, "接收员", "接手人", "handler", default="") or ""),
            改配尾数=qty,
            原因=str(pick(p, "原因", "改配原因", default="分区接收冲突，改由接收区接手") or "分区接收冲突，改由接收区接手"),
            通知时间=norm_time(pick(p, "通知时间", "时间"), default=now_str()),
            状态=REAL_WAITING, 接手时间=None, 新回执编号="",
            备注=pick(p, "备注", default=""),
        )
        # 源回执挂上通知编号并对账
        src_rcp = next((r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                        if r.get("申请编号") == app["申请编号"]), None)
        if src_rcp is not None:
            src_rcp["改配通知编号"] = code
        self.reconcile(rows, cert)
        return notice, (
            f"已开具改配通知 {code}：{app.get('养殖区')} 未接收份额 {qty} 尾改由{target_zone}"
            f"接收员{(' ' + notice['接收员']) if notice['接收员'] else ''}接手；"
            f"接收员在接收台确认接手后将生成{target_zone}的苗种入场回执，凭单登记核销。"
        )

    def _do_accept_reallocation(self, rows: list[dict[str, Any]], code_ref: str,
                                 p: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        notice = self._find_by_code(rows, str(code_ref))
        if notice is None or notice.get("kind") != KIND_REALLOCATION:
            return None, f"未找到改配通知：{code_ref}"
        if notice.get("状态") == REAL_ACCEPTED:
            return notice, f"改配通知 {notice['改配编号']} 已被{notice.get('接收养殖区')}接手，新回执 {notice.get('新回执编号')}。"
        if notice.get("状态") == REAL_CANCELLED:
            return None, f"改配通知 {notice['改配编号']} 已取消，不能接手"
        cert = notice["检疫编号"]
        qty = int(notice["改配尾数"])
        # 接手时再次校验有效池（撤销可能在通知开具后新增）
        valid = self.valid_qty(rows, cert)
        # 改配是份额在区间转移，净分配不变；但若新增撤销导致该段仍被拦截，拒绝接手入场
        blocked_map = self._blocked_attribution(rows, cert)
        app = next((a for a in self._apps(rows, cert)
                    if a.get("申请编号") == notice.get("源申请编号")), None)
        blocked = blocked_map.get(notice.get("源申请编号", ""), 0) if app else 0
        counted = self._counted_by_app(rows, notice.get("源申请编号", "")) if app else 0
        uncounted = max(0, int(app["申请尾数"]) - counted) if app else qty
        movable = max(0, uncounted - blocked)
        if blocked > 0 and qty > movable:
            return None, (
                f"改配通知 {notice['改配编号']} 对应份额当前有 {blocked} 尾资格处于检疫撤销中，"
                f"不能接手取得入场许可；请先恢复核查。"
            )

        receiver_zone = notice["接收养殖区"]
        accept_time = norm_time(pick(p, "接手时间", "时间"), default=now_str())
        receiver = str(pick(p, "接收员", default=notice.get("接收员", "")) or "")
        # 为接手养殖区建立本区申请份额（溯源保留源申请编号），新回执挂在该申请下，
        # 这样后续点收/核销/台账都会按接收区与接手后的时间留档。
        new_app = self._new_row(
            rows, KIND_APPLICATION,
            status="已签发", pending=True, abnormal=False,
            申请编号="", 检疫编号=cert, 养殖区=receiver_zone, 养殖区编号="",
            申请尾数=qty, 申请时间=accept_time, 申请人=receiver,
            状态="已签发", 已入场尾数=0, 已转出尾数=0, 回执编号="",
            改配编号=notice["改配编号"], 源申请编号=notice.get("源申请编号", ""),
            备注=f"凭改配通知 {notice['改配编号']} 接手{notice.get('源养殖区', '')}未接收份额。",
        )
        new_app_code = self._code("APP", cert, int(new_app["id"]))
        new_app["申请编号"] = new_app_code
        new_receipt = self._new_row(
            rows, KIND_RECEIPT,
            status=STATUS_APPROVED, pending=True, abnormal=False,
            回执编号="", 检疫编号=cert,
            申请编号=new_app_code,
            养殖区=receiver_zone,
            签发尾数=qty, 已入场尾数=0, 已转出尾数=0,
            回执状态=STATUS_APPROVED,
            签发时间=now_str(), 签发人=receiver or "接收台",
            改配通知编号=notice["改配编号"], 源申请编号=notice.get("源申请编号", ""),
            状态说明=(f"凭改配通知 {notice['改配编号']} 由{notice['源养殖区']}转入，"
                      f"供{receiver_zone}登记核销 {qty} 尾。"),
            备注="改配接手生成的新回执；实际入场按接收区与接手后点收时间留档。",
        )
        new_code = self._code("RCP", cert, int(new_receipt["id"]))
        new_receipt["回执编号"] = new_code
        new_app["回执编号"] = new_code
        notice["状态"] = REAL_ACCEPTED
        notice["status"] = REAL_ACCEPTED
        notice["pending"] = False
        notice["abnormal"] = False
        notice["接手时间"] = accept_time
        notice["接收员"] = receiver
        notice["新申请编号"] = new_app_code
        notice["新回执编号"] = new_code
        self.reconcile(rows, cert)
        return new_receipt, (
            f"{receiver_zone}接收员已接手改配通知 {notice['改配编号']}（{qty}尾），"
            f"已建立{receiver_zone}接收申请 {new_app_code} 并签发苗种入场回执 {new_code}；"
            f"后续点收核销将按{receiver_zone}和实际点收时间留档，原北区已入场记录不变。"
        )

    def _do_cancel_reallocation(self, rows: list[dict[str, Any]], code_ref: str) -> tuple[dict[str, Any] | None, str]:
        notice = self._find_by_code(rows, str(code_ref))
        if notice is None or notice.get("kind") != KIND_REALLOCATION:
            return None, f"未找到改配通知：{code_ref}"
        if notice.get("状态") != REAL_WAITING:
            return None, f"改配通知 {notice['改配编号']} 当前状态 {notice.get('状态')}，不能取消"
        notice["状态"] = REAL_CANCELLED
        notice["status"] = REAL_CANCELLED
        notice["pending"] = False
        self.reconcile(rows, notice["检疫编号"])
        return notice, f"改配通知 {notice['改配编号']} 已取消，源份额恢复由原养殖区继续处理。"

    # ------------------------------------------------------------------
    # 对外事务入口
    # ------------------------------------------------------------------
    def apply_entry(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_apply(store.rows(self.MODULE), payload)

    def submit_tally(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_submit_tally(store.rows(self.MODULE), payload)

    def write_off(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_writeoff(store.rows(self.MODULE), payload)

    def create_revocation(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_create_revocation(store.rows(self.MODULE), payload)

    def resume_revocation(self, ref: str, payload: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_resume_revocation(store.rows(self.MODULE), ref, payload or {})

    def create_reallocation(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_create_reallocation(store.rows(self.MODULE), payload)

    def accept_reallocation(self, ref: str, payload: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_accept_reallocation(store.rows(self.MODULE), ref, payload or {})

    def cancel_reallocation(self, ref: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._do_cancel_reallocation(store.rows(self.MODULE), ref)

    def refresh(self, cert: str) -> dict[str, Any] | None:
        """只读查询前把种子/历史记录的派生状态对账落库。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            return self.reconcile(rows, cert)

    # ------------------------------------------------------------------
    # 查询视图
    # ------------------------------------------------------------------
    def list_cases(self) -> list[dict[str, Any]]:
        return self._of_kind(store.rows(self.MODULE), KIND_CASE)

    def list_artifacts(self, kind: str | None = None, cert: str | None = None) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        if kind:
            return self._of_kind(rows, kind, cert)
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def _receiving_list(self, rows: list[dict[str, Any]], cert: str) -> list[dict[str, Any]]:
        """养殖区接收清单：确认结果由回执 + 台账实时投影同步。"""
        result = []
        for app in self._apps(rows, cert):
            zone = app.get("养殖区", "")
            ledger_rows = [l for l in self._of_kind(rows, KIND_LEDGER, cert)
                           if l.get("申请编号") == app.get("申请编号")]
            tally_rows = [t for t in self._of_kind(rows, KIND_TALLY, cert)
                          if t.get("申请编号") == app.get("申请编号")]
            receipt = next((r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                            if r.get("申请编号") == app.get("申请编号")), None)
            entered = sum(int(l.get("尾数", 0)) for l in ledger_rows)
            counted = sum(int(t.get("点收尾数", 0)) for t in tally_rows)
            transferred = self._transferred_by_app(rows, app["申请编号"])
            # 物理待接收 = 申请份额 − 已点收（含已核销）− 已改配转出；
            # 已点收但尚未登记核销的部分单列“待核销尾数”。
            pending = max(0, int(app["申请尾数"]) - counted - transferred)
            pending_writeoff = max(0, counted - entered)
            notices = [r for r in self._of_kind(rows, KIND_REALLOCATION, cert)
                       if r.get("源申请编号") == app.get("申请编号")
                       and r.get("状态") in (REAL_WAITING, REAL_ACCEPTED)]
            verdict = STATUS_ENTERED if receipt and receipt.get("回执状态") == STATUS_ENTERED else (
                STATUS_REALLOC if receipt and receipt.get("回执状态") == STATUS_REALLOC else STATUS_APPROVED)
            result.append({
                "养殖区": zone,
                "养殖区编号": app.get("养殖区编号", ""),
                "检疫编号": cert,
                "申请编号": app.get("申请编号"),
                "回执编号": app.get("回执编号") or (receipt or {}).get("回执编号", ""),
                "申请尾数": int(app.get("申请尾数", 0)),
                "已点收尾数": counted,
                "待核销尾数": pending_writeoff,
                "已核销入场尾数": entered,
                "已改配转出尾数": transferred,
                "待接收尾数": pending,
                "回执结论": verdict,
                "改配通知": [{"改配编号": n["改配编号"], "接收养殖区": n["接收养殖区"],
                              "改配尾数": n["改配尾数"], "状态": n["状态"], "接收员": n.get("接收员", "")}
                             for n in notices],
                "入场记录": [{
                    "台账编号": l.get("台账编号"), "尾数": l.get("尾数"),
                    "点收时间": l.get("点收时间"), "地点": l.get("地点"),
                    "登记员": l.get("登记员"), "回执编号": l.get("回执编号"),
                } for l in sorted(ledger_rows, key=lambda x: str(x.get("点收时间", "")))],
                "最近更新时间": now_str(),
            })
        # 改配接手后在接收区新签发的回执（其申请编号溯源到原申请，区不同）
        for receipt in self._of_kind(rows, KIND_RECEIPT, cert):
            if not receipt.get("改配通知编号"):
                continue
            if any(item["回执编号"] == receipt["回执编号"] for item in result):
                continue
            ledger_rows = [l for l in self._of_kind(rows, KIND_LEDGER, cert)
                            if l.get("回执编号") == receipt.get("回执编号")]
            entered = sum(int(l.get("尾数", 0)) for l in ledger_rows)
            result.append({
                "养殖区": receipt.get("养殖区", ""),
                "养殖区编号": "",
                "检疫编号": cert,
                "申请编号": receipt.get("申请编号", ""),
                "回执编号": receipt.get("回执编号"),
                "申请尾数": int(receipt.get("签发尾数", 0)),
                "已点收尾数": entered,
                "待核销尾数": 0,
                "已核销入场尾数": entered,
                "已改配转出尾数": 0,
                "待接收尾数": max(0, int(receipt.get("签发尾数", 0)) - entered),
                "回执结论": receipt.get("回执状态", STATUS_APPROVED),
                "改配通知": [{"改配编号": receipt.get("改配通知编号"), "接收养殖区": receipt.get("养殖区"),
                              "改配尾数": receipt.get("签发尾数"), "状态": REAL_ACCEPTED, "接收员": receipt.get("签发人", "")}],
                "入场记录": [{
                    "台账编号": l.get("台账编号"), "尾数": l.get("尾数"),
                    "点收时间": l.get("点收时间"), "地点": l.get("地点"),
                    "登记员": l.get("登记员"), "回执编号": l.get("回执编号"),
                } for l in sorted(ledger_rows, key=lambda x: str(x.get("点收时间", "")))],
                "最近更新时间": now_str(),
                "改配接手": True,
            })
        return sorted(result, key=lambda x: x["养殖区"])

    def zone_status(self, cert: str, zone: str) -> dict[str, Any]:
        """北区/任意养殖区在接收与撤销相遇时的可接数量与短缺处理查询。"""
        rows = list(store.rows(self.MODULE))
        case = self._find_case(rows, cert)
        if case is None:
            return {"ok": False, "message": f"未找到检疫编号 {cert} 的苗批入场案件"}
        self.refresh(cert)
        rows = list(store.rows(self.MODULE))
        blocked_map = self._blocked_attribution(rows, cert)
        apps = [a for a in self._apps(rows, cert) if a.get("养殖区") == zone]
        if not apps:
            # 可能是改配接手后的新区（新回执挂在该区）
            rcp = next((r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                        if r.get("养殖区") == zone and r.get("改配通知编号")), None)
            if rcp is None:
                return {"ok": False, "message": f"养殖区 {zone} 在检疫编号 {cert} 下没有接收申请或回执"}
            return {
                "ok": True, "检疫编号": cert, "养殖区": zone,
                "申请尾数": int(rcp.get("签发尾数", 0)),
                "已入场尾数": int(rcp.get("已入场尾数", 0)),
                "还可接收尾数": max(0, int(rcp["签发尾数"]) - int(rcp.get("已入场尾数", 0))),
                "资格受阻尾数": 0, "份额可继续": rcp.get("回执状态") == STATUS_APPROVED,
                "回执": [rcp], "短缺": None,
            }
        applied = sum(int(a["申请尾数"]) for a in apps)
        entered = sum(self._entered_by_app(rows, a["申请编号"]) for a in apps)
        counted = sum(self._counted_by_app(rows, a["申请编号"]) for a in apps)
        transferred = sum(self._transferred_by_app(rows, a["申请编号"]) for a in apps)
        blocked = sum(blocked_map.get(a["申请编号"], 0) for a in apps)
        uncounted = max(0, applied - counted)
        # 本区别份额当前还能继续点收的数量：未点收部分扣除撤销拦截与已改配转出
        continuable = max(0, uncounted - blocked - transferred)
        receipts = [r for r in self._of_kind(rows, KIND_RECEIPT, cert)
                    if r.get("申请编号") in {a["申请编号"] for a in apps}]
        notices = [n for n in self._of_kind(rows, KIND_REALLOCATION, cert)
                   if n.get("源申请编号") in {a["申请编号"] for a in apps}
                   and n.get("状态") in (REAL_WAITING, REAL_ACCEPTED)]
        active_revs = self._active_revocations(rows, cert)
        valid = self.valid_qty(rows, cert, case)
        effective_alloc = self.allocated_gross(rows, cert)
        pending_remain = max(0, applied - entered - transferred)

        shortage = None
        live_conflict = blocked > 0 or effective_alloc > valid
        if notices:
            n = notices[0]
            accepted = n.get("状态") == REAL_ACCEPTED
            shortage = {
                "短缺尾数": int(n.get("改配尾数", 0)),
                "处理方式": "改配通知已接手" if accepted else "改配通知接手",
                "改配通知编号": n["改配编号"],
                "接手养殖区": n["接收养殖区"],
                "接收员": n.get("接收员", ""),
                "通知状态": n["状态"],
                "说明": (
                    f"短缺份额 {n.get('改配尾数', 0)} 尾已开改配通知 {n['改配编号']}，"
                    + (f"由{n['接收养殖区']}（{n.get('接收员', '') or '接收员'}）接手处理。"
                       if accepted else f"待{n['接收养殖区']}接收员凭通知接手。")
                ),
            }
        elif live_conflict:
            if active_revs:
                r = active_revs[0]
                shortage = {
                    "短缺尾数": blocked or pending_remain,
                    "处理方式": "撤销结束后恢复核查",
                    "撤销编号": r["撤销编号"],
                    "撤销尾数": int(r["撤销尾数"]),
                    "撤销时间": r.get("撤销时间"),
                    "签发机构": r.get("签发机构", ""),
                    "处理人": r.get("操作人", ""),
                    "说明": (f"尚有 {blocked or pending_remain} 尾等待接收且资格被撤销单 {r['撤销编号']} 冻结；"
                            f"撤销结束恢复核查后，原{zone}份额可继续接收。"),
                }
            else:
                shortage = {
                    "短缺尾数": pending_remain,
                    "处理方式": "配额冲突待协调",
                    "说明": "两区分配合计超过仍有效尾数，需调整分配或等待撤销恢复。",
                }
        return {
            "ok": True,
            "检疫编号": cert,
            "养殖区": zone,
            "原始尾数": int(case["原始尾数"]),
            "仍有效尾数": valid,
            "撤销中尾数": self._revoked_qty(rows, cert),
            "两区净分配合计": effective_alloc,
            "申请尾数": applied,
            "已点收尾数": counted,
            "已入场尾数": entered,
            "已改配转出尾数": transferred,
            "船上/未点收尾数": uncounted,
            "资格受阻尾数": blocked,
            "还可接收尾数": continuable,
            "份额可继续": continuable > 0 and shortage is None,
            "回执": receipts,
            "点收单": [t for t in self._of_kind(rows, KIND_TALLY, cert)
                      if t.get("申请编号") in {a["申请编号"] for a in apps}],
            "改配通知": notices,
            "检疫撤销": active_revs,
            "短缺": shortage,
            "查询说明": (
                f"{zone}申请 {applied} 尾，已实际入场 {entered} 尾（原区原时间留档），"
                f"入口已点收待核销 {max(0, counted - entered)} 尾，未点收 {uncounted} 尾"
                + (f"，已改配转出 {transferred} 尾" if transferred else "")
                + f"；资格受阻 {blocked} 尾，当前凭本区别份额还可继续接收 {continuable} 尾。"
                + (f"短缺处理：{shortage['说明']}" if shortage else "份额有效，可继续点收核销。")
            ),
        }

    def build_snapshot(self, cert: str, *, persist: bool = True) -> dict[str, Any]:
        if persist:
            case = self.refresh(cert)
        else:
            with store.edit(self.MODULE):
                case = self.reconcile(store.rows(self.MODULE), cert)
        rows = list(store.rows(self.MODULE))
        if case is None:
            return {"ok": False, "message": f"未找到检疫编号 {cert} 的鱼苗入场案件"}
        blocked_map = self._blocked_attribution(rows, cert)
        return {
            "ok": True,
            "检疫编号": cert,
            "case": case,
            "batch": {
                "检疫编号": cert,
                "鱼苗品种": case.get("鱼苗品种", ""),
                "来源苗场": case.get("来源苗场", ""),
                "原始尾数": int(case.get("原始尾数", 0)),
                "撤销中尾数": self._revoked_qty(rows, cert),
                "仍有效尾数": self.valid_qty(rows, cert, case),
                "原始申请合计": self.allocated_original(rows, cert),
                "两区分配合计": self.allocated_gross(rows, cert),
                "已入场尾数": sum(int(l.get("尾数", 0)) for l in self._of_kind(rows, KIND_LEDGER, cert)),
                "配额超配尾数": max(0, self.allocated_gross(rows, cert) - self.valid_qty(rows, cert, case)),
                "撤销拦截归属": blocked_map,
            },
            "applications": self._apps(rows, cert),
            "receipts": self._of_kind(rows, KIND_RECEIPT, cert),
            "tally_slips": self._of_kind(rows, KIND_TALLY, cert),
            "revocations": self._of_kind(rows, KIND_REVOCATION, cert),
            "reallocations": self._of_kind(rows, KIND_REALLOCATION, cert),
            "ledger": self._of_kind(rows, KIND_LEDGER, cert),
            "receiving_list": self._receiving_list(rows, cert),
        }

    def availability(self, cert: str) -> dict[str, Any]:
        rows = list(store.rows(self.MODULE))
        case = self._find_case(rows, cert)
        if case is None:
            return {"ok": False, "message": f"未找到检疫编号 {cert} 的鱼苗入场案件"}
        valid = self.valid_qty(rows, cert, case)
        allocated = self.allocated_gross(rows, cert)
        return {
            "ok": True,
            "检疫编号": cert,
            "原始尾数": int(case["原始尾数"]),
            "撤销中尾数": self._revoked_qty(rows, cert),
            "仍有效尾数": valid,
            "原始申请合计": self.allocated_original(rows, cert),
            "已分配尾数": allocated,
            "剩余可分配尾数": max(0, valid - allocated),
            "超配尾数": max(0, allocated - valid),
            "核算口径": "检疫可用数量按原始苗批计算；两区分配合计不得超过仍有效尾数（原始尾数−生效撤销）；改配在区际转移份额，不重复占用。",
        }

    # ------------------------------------------------------------------
    # 通用资源路由桥接：POST /api/fry_entry 与 /api/fry_entry/{id}/actions
    # ------------------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        rows = store.rows(self.MODULE)
        # 通用登记按字段特征分派到对应领域动作
        if pick(values, "地点") and (pick(values, "点收时间", "时间") or pick(values, "点收单号")):
            artifact, msg = self._do_submit_tally(rows, values)
        elif pick(values, "撤销尾数"):
            artifact, msg = self._do_create_revocation(rows, values)
        elif pick(values, "改配尾数"):
            artifact, msg = self._do_create_reallocation(rows, values)
        elif pick(values, "检疫编号") and pick(values, "养殖区") and pick(values, "申请尾数", "数量", "回执尾数"):
            artifact, msg = self._do_apply(rows, values)
        else:
            return None, ["fry_entry 登记需提供检疫编号+养殖区+申请尾数（回执），或点收单（地点+时间+数量），或撤销/改配字段"]
        if artifact is None:
            return None, [msg]
        return artifact, []

    def run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):  # type: ignore[override]
        values = values or {}
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            row = self.get_entry(entry_id)
            if row is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            kind = row.get("kind")
            action = action.strip()
            if action in ("登记核销", "核销登记", "确认入场", "凭回执核销"):
                p = dict(values)
                p.setdefault("回执编号", row.get("回执编号"))
                artifact, msg = self._do_writeoff(rows, p)
            elif action in ("结束撤销", "撤销结束", "恢复核查", "恢复检疫核查"):
                if kind == KIND_REVOCATION:
                    artifact, msg = self._do_resume_revocation(rows, row["撤销编号"], values)
                else:
                    rev = next((r for r in self._active_revocations(rows, row.get("检疫编号", ""))), None)
                    if rev is None:
                        return None, "当前没有生效中的检疫撤销，无需恢复核查"
                    artifact, msg = self._do_resume_revocation(rows, rev["撤销编号"], values)
            elif action in ("接手改配", "接收改配通知", "确认接手"):
                if kind != KIND_REALLOCATION:
                    return None, "该动作只能对改配通知执行"
                artifact, msg = self._do_accept_reallocation(rows, row["改配编号"], values)
            elif action in ("取消改配", "撤销改配通知"):
                if kind != KIND_REALLOCATION:
                    return None, "该动作只能对改配通知执行"
                artifact, msg = self._do_cancel_reallocation(rows, row["改配编号"])
            elif action in ("补交点收单", "上传点收单"):
                p = dict(values)
                p.setdefault("申请编号", row.get("申请编号") if kind == KIND_APPLICATION else None)
                artifact, msg = self._do_submit_tally(rows, p)
            elif action in ("签发回执", "办理入场"):
                p = dict(values)
                p.setdefault("检疫编号", row.get("检疫编号"))
                p.setdefault("养殖区", row.get("养殖区"))
                p.setdefault("申请尾数", row.get("申请尾数", row.get("签发尾数")))
                artifact, msg = self._do_apply(rows, p)
            else:
                return None, f"动作「{action}」不属于鱼苗入场核销流程可执行范围"
            return artifact, msg




