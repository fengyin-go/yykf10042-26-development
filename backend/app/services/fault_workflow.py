"""故障闭环领域服务：缺测待核回执、复测轮次、端口联单与结案核验。

现场动作（维保班接入/交回端口）只能通过联单上传来记录；通信检查和
故障上报的普通字段更新不会替代这两张联单。一个端口在同一时间只允许
一轮实际接入，交回联也只释放自己那一轮的端口占用。
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.store import store

DEVICE_RE = re.compile(r"C\d+", re.IGNORECASE)
PASS_VALUES = ("合格", "通过", "正常", "良好", "优秀", "稳定", "达标")
FAIL_VALUES = ("不合格", "未通过", "异常", "差", "劣", "故障", "中断")
UNMEASURED_VALUES = ("未测", "未测量", "未检测", "缺测", "未检", "无数据", "无", "—", "-", "/")
INTERNAL_MODULE = "fault_closure"


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


class FaultWorkflowService:
    """把故障待办、缺测回执、复测轮次和通信检查测量串成一条可核验的链路。"""

    # ---------- 基础读取 ----------

    def fault(self, fault_id: int | str) -> dict[str, Any] | None:
        number = _int(fault_id)
        return store.find("fault", number) if number is not None else None

    def _device(self, fault: dict[str, Any]) -> str:
        explicit = _text(fault.get("关联设备"))
        if explicit:
            return explicit.upper()
        for field in ("影响范围", "故障现象", "附注", "登记编号"):
            match = DEVICE_RE.search(_text(fault.get(field)))
            if match:
                return match.group(0).upper()
        return ""

    def _refs(self, fault: dict[str, Any], ledger: dict[str, Any] | None = None) -> set[str]:
        refs = {
            str(fault.get("id")),
            f"F{fault.get('id')}",
            _text(fault.get("登记编号")),
            _text(fault.get("登记编号")).upper(),
        }
        if ledger:
            refs.add(_text(ledger.get("回执编号")))
            refs.add(_text(ledger.get("回执编号")).upper())
        return {ref for ref in refs if ref}

    def _association(self, value: Any, fault: dict[str, Any], ledger: dict[str, Any]) -> bool | None:
        """True=明确关联本故障，False=明确关联别的故障，None=未填写。"""
        text = _text(value)
        if not text:
            return None
        return text.upper() in {ref.upper() for ref in self._refs(fault, ledger)}

    def _ledger(self, fault: dict[str, Any], create: bool = True) -> dict[str, Any] | None:
        rows = store.rows(INTERNAL_MODULE)
        for row in rows:
            if _int(row.get("故障ID")) == _int(fault.get("id")):
                return row
        if not create:
            return None
        code = _text(fault.get("登记编号")) or f"F{fault.get('id')}"
        ledger = {
            "id": max((_int(r.get("id")) or 0 for r in rows), default=0) + 1,
            "故障ID": _int(fault.get("id")),
            "回执编号": f"QC-{code}",
            "关联设备": self._device(fault),
            "回执状态": "待核",
            "工作状态": "待补测",
            "当前轮次": 0,
            "端口占用轮次": None,
            "采用测量": None,
            "实际继续轮次": None,
            "结案结论": "",
            "结案说明": "",
            "受理指纹": "",
            "已结案": False,
            "轮次": [],
            "测量": [],
            "结论记录": [],
            "复测申请": [],
        }
        rows.append(ledger)
        return ledger

    @staticmethod
    def _measure_conclusion(row: dict[str, Any]) -> str:
        explicit = _text(row.get("测量结论"))
        if explicit in ("合格", "不合格"):
            return explicit
        quality = _text(row.get("信号质量"))
        rate = _text(row.get("数据传输率"))
        if not quality and not rate:
            return "未测"
        if any(word in quality for word in UNMEASURED_VALUES) or (
            not quality and rate in UNMEASURED_VALUES
        ):
            return "未测"
        if any(word in quality for word in FAIL_VALUES):
            return "不合格"
        if quality and any(word in quality for word in PASS_VALUES):
            return "合格"
        return "合格"

    @staticmethod
    def _registered_device(row: dict[str, Any]) -> str:
        """取登记时的设备，而不是更正后的设备。"""
        for record in row.get("更正记录") or []:
            change = (record.get("变更") or {}).get("通信设备")
            if change and _text(change.get("原值")):
                return _text(change.get("原值")).upper()
        return _text(row.get("通信设备")).upper()

    def _sync_measurements(
        self,
        fault: dict[str, Any],
        ledger: dict[str, Any],
        *,
        persist: bool = False,
    ) -> None:
        """把通信检查里与本次故障设备相关的读数同步到回执台账。

        已经进入台账的读数即使后来更正成别的设备也要继续保留，用于说明
        “原误填记录”为何不能作为结案依据。
        """
        device = _text(ledger.get("关联设备")) or self._device(fault)
        ledger["关联设备"] = device
        current_round = self.round_for_new_measurement(fault)
        stored_by_id = {_int(m.get("通信检查ID")): m for m in ledger.get("测量", [])}
        for row in store.rows("commcheck"):
            row_id = _int(row.get("id"))
            if row_id is None:
                continue
            association = self._association(row.get("关联故障"), fault, ledger)
            current_device = _text(row.get("通信设备")).upper()
            stored = stored_by_id.get(row_id)
            include = (
                stored is not None
                or association is True
                or (association is None and current_device == device.upper())
            )
            if not include:
                continue
            explicit_round = _int(row.get("复测轮次"))
            if stored is None:
                stored = {
                    "测量编号": f"M{row_id}",
                    "通信检查ID": row_id,
                    "原始设备": self._registered_device(row),
                    "首见轮次": explicit_round or current_round,
                    "轮次": explicit_round or current_round,
                }
                ledger.setdefault("测量", []).append(stored)
                stored_by_id[row_id] = stored
            elif explicit_round:
                stored["轮次"] = explicit_round
            status = _text(row.get("status"))
            conclusion = self._measure_conclusion(row)
            stored.update(
                {
                    "登记编号": _text(row.get("登记编号")),
                    "当前设备": current_device,
                    "信号质量": _text(row.get("信号质量")),
                    "数据传输率": _text(row.get("数据传输率")),
                    "测量结论": conclusion,
                    "状态": status,
                    "检查时间": _text(row.get("检查时间")),
                }
            )
            void_reasons: list[str] = []
            if status == "已撤回":
                void_reasons.append("通信检查已撤回")
            if current_device and current_device != device.upper():
                void_reasons.append(
                    f"属于{current_device}，不是本次故障关联设备{device}"
                )
            stored["作废"] = bool(void_reasons)
            stored["作废原因"] = "；".join(void_reasons)
            stored["有效"] = (
                status == "已确认"
                and current_device == device.upper()
                and conclusion == "合格"
                and not stored["作废"]
                and association is not False
            )
            stored["本轮有效"] = bool(
                stored["有效"]
                and not stored.get("签收轮次")
                and stored.get("轮次") == current_round
            )
            if persist:
                if explicit_round is None and association is True:
                    row["复测轮次"] = stored.get("轮次")
                if association is None and current_device == device.upper():
                    row["关联故障"] = _text(ledger.get("回执编号"))

    # ---------- 结论与回执 ----------

    def _latest_round(self, ledger: dict[str, Any]) -> dict[str, Any] | None:
        rounds = ledger.get("轮次", [])
        return max(rounds, key=lambda r: _int(r.get("轮次")) or 0, default=None)

    def _active_round(self, ledger: dict[str, Any]) -> dict[str, Any] | None:
        """最近一轮已经上传开工联的轮次；已派单未接入的轮次不算。"""
        started = [r for r in ledger.get("轮次", []) if r.get("开工联")]
        return max(started, key=lambda r: _int(r.get("轮次")) or 0, default=None)

    def _current_round(self, ledger: dict[str, Any]) -> dict[str, Any] | None:
        """办理结案和归属读数时采用的轮次。

        以最近一轮“已开工”的轮次为准；仅登记派单、尚未实际接入的轮次
        不抢占当前轮，这样值班员可以先登记下一轮申请，而不会让上一轮
        已到场的联单和实测失效。全部未开工时才退回最近派单轮次。
        """
        return self._active_round(ledger) or self._latest_round(ledger)

    def round_for_new_measurement(self, fault: dict[str, Any]) -> int:
        """新登记读数应归属的轮次；尚未派单时为 0。"""
        ledger = self._ledger(fault, create=False)
        if ledger is None:
            return 0
        current = self._current_round(ledger)
        return _int(current.get("轮次")) if current else 0

    def resolve_fault(self, ref: Any) -> dict[str, Any] | None:
        """按故障ID、登记编号或回执编号定位故障。"""
        text = _text(ref)
        if not text:
            return None
        number = _int(text)
        if number is not None:
            found = store.find("fault", number)
            if found is not None:
                return found
        for fault in store.rows("fault"):
            if text.upper() in {
                _text(fault.get("登记编号")).upper(),
                f"F{fault.get('id')}",
            }:
                return fault
        for ledger in store.rows(INTERNAL_MODULE):
            if text.upper() == _text(ledger.get("回执编号")).upper():
                for fault in store.rows("fault"):
                    if _int(fault.get("id")) == _int(ledger.get("故障ID")):
                        return fault
        return None

    def _round_measurements(self, ledger: dict[str, Any], round_no: int) -> list[dict[str, Any]]:
        result = []
        for measurement in ledger.get("测量", []):
            if _int(measurement.get("轮次")) == round_no or _int(measurement.get("签收轮次")) == round_no:
                result.append(measurement)
        return result

    def _conclusion(self, ledger: dict[str, Any]) -> dict[str, Any]:
        """分别整理未测、未通过和作废，不把三种情况混成一句话。

        这轮复测的“测量”只认两类：交回联明确签收、且轮次等于当前轮的
        读数；或尚未签收、但明确归属当前轮的合格读数（用于“已报合格、
        交回联未到”的待核场景）。
        """
        current = self._current_round(ledger)
        round_no = _int(current.get("轮次")) if current else 0
        device = _text(ledger.get("关联设备")).upper()
        all_measurements = list(ledger.get("测量", []))
        # 尚未派单时（round_no=0），首轮复测前的读数都按初始核查处理。
        current_measurements = (
            [m for m in all_measurements if _int(m.get("轮次")) == round_no]
            if round_no
            else list(all_measurements)
        )
        started_this_round = bool(current and current.get("开工联"))
        returned_nothing = bool(current and current.get("交回联") and not current_measurements)
        missing: list[dict[str, Any]] = []
        if round_no == 0:
            missing.append(
                {
                    "类别": "未测",
                    "轮次": 0,
                    "说明": "尚未申请复测",
                }
            )
        elif not started_this_round:
            missing.append(
                {
                    "类别": "未测",
                    "轮次": round_no,
                    "说明": f"第{round_no}轮已派单但未收到开工联，尚未实际测量",
                }
            )
        elif started_this_round and (not current_measurements or returned_nothing):
            missing.append(
                {
                    "类别": "缺测",
                    "轮次": round_no,
                    "说明": (
                        f"第{round_no}轮交回联未附本轮实测"
                        if returned_nothing
                        else f"第{round_no}轮已开工，未收到测量"
                    ),
                }
            )
        failed = [
            self._measurement_view(m)
            for m in current_measurements
            if _text(m.get("当前设备")).upper() == device
            and not m.get("作废")
            and _text(m.get("状态")) == "已确认"
            and _text(m.get("测量结论")) == "不合格"
        ]
        # 之前轮次的未通过读数保留在回执里，但不再阻断后续轮次结案。
        failed_history = [
            self._measurement_view(m)
            for m in all_measurements
            if _text(m.get("当前设备")).upper() == device
            and not m.get("作废")
            and _text(m.get("状态")) == "已确认"
            and _text(m.get("测量结论")) == "不合格"
            and m not in current_measurements
        ]
        unmeasured_readings = [
            self._measurement_view(m)
            for m in current_measurements
            if _text(m.get("测量结论")) == "未测" and not m.get("作废")
        ]
        if unmeasured_readings:
            missing.append(
                {
                    "类别": "未测",
                    "轮次": round_no,
                    "说明": "已登记未测读数：" + "、".join(
                        str(m.get("测量编号")) for m in unmeasured_readings
                    ),
                }
            )
        voided_current = [
            self._measurement_view(m)
            for m in current_measurements
            if m.get("作废")
        ]
        voided = [
            self._measurement_view(m)
            for m in all_measurements
            if m.get("作废")
        ]
        # 历史上已作废/未通过的读数保留在分项里，便于追溯；主结论只由
        # 当前轮次决定，避免旧记录阻断新一轮结案。
        failed_out = failed + failed_history
        signed_valid = [m for m in current_measurements if m.get("有效") and m.get("维保签收")]
        unsigned_valid = [m for m in current_measurements if m.get("有效") and not m.get("维保签收")]
        if signed_valid:
            primary = "待核"
            basis = self._measurement_view(
                max(signed_valid, key=lambda m: _int(m.get("通信检查ID")) or 0)
            )
        elif unsigned_valid:
            primary = "待核"
            basis = self._measurement_view(
                max(unsigned_valid, key=lambda m: _int(m.get("通信检查ID")) or 0)
            )
        elif failed:
            primary = "未通过"
            basis = failed[-1]
        elif voided_current:
            primary = "作废"
            basis = voided_current[-1]
        elif missing:
            primary = missing[0]["类别"]
            basis = None
        else:
            primary = "未测"
            basis = None
        return {
            "主结论": primary,
            "采用候选": basis,
            "未测": [m for m in missing if m.get("类别") == "未测"],
            "缺测": [m for m in missing if m.get("类别") == "缺测"],
            "未通过": failed_out,
            "作废": voided,
            "说明": self._conclusion_text(primary, missing, failed_out, voided),
        }

    @staticmethod
    def _conclusion_text(
        primary: str,
        missing: list[dict[str, Any]],
        failed: list[dict[str, Any]],
        voided: list[dict[str, Any]],
    ) -> str:
        def names(items: list[dict[str, Any]]) -> str:
            if not items:
                return "无"
            return "、".join(
                f"{item.get('测量编号') or item.get('类别')}"
                f"（{item.get('说明') or item.get('当前设备') or '—'}）"
                for item in items
            )

        return (
            f"结论：{primary}；"
            f"未测：{names([m for m in missing if m.get('类别') == '未测'])}；"
            f"缺测：{names([m for m in missing if m.get('类别') == '缺测'])}；"
            f"未通过：{names(failed)}；"
            f"作废：{names(voided)}"
        )

    def _measurement_view(self, measurement: dict[str, Any]) -> dict[str, Any]:
        return {
            "测量编号": measurement.get("测量编号"),
            "通信检查ID": measurement.get("通信检查ID"),
            "登记编号": measurement.get("登记编号"),
            "原始设备": measurement.get("原始设备"),
            "当前设备": measurement.get("当前设备"),
            "设备": measurement.get("当前设备"),
            "轮次": measurement.get("轮次"),
            "签收轮次": measurement.get("签收轮次"),
            "信号质量": measurement.get("信号质量"),
            "数据传输率": measurement.get("数据传输率"),
            "测量结论": measurement.get("测量结论"),
            "状态": measurement.get("状态"),
            "有效": bool(measurement.get("有效")),
            "本轮有效": bool(measurement.get("本轮有效")),
            "作废": bool(measurement.get("作废")),
            "作废原因": measurement.get("作废原因", ""),
            "维保签收": bool(measurement.get("维保签收")),
        }

    def _port(self, ledger: dict[str, Any]) -> dict[str, Any]:
        device = _text(ledger.get("关联设备"))
        occupied_round = _int(ledger.get("端口占用轮次"))
        current = self._current_round(ledger)
        return {
            "设备": device,
            "端口": f"{device}-专用测试端口" if device else "",
            "占用": occupied_round is not None,
            "占用轮次": occupied_round,
            "当前轮次": _int(current.get("轮次")) if current else 0,
            "状态": (
                f"第{occupied_round}轮仍占用" if occupied_round is not None else "已交回/空闲"
            ),
        }

    def _round_view(self, round_row: dict[str, Any]) -> dict[str, Any]:
        return {
            "轮次": _int(round_row.get("轮次")),
            "状态": round_row.get("状态"),
            "派单时间": round_row.get("派单时间"),
            "开工联": round_row.get("开工联"),
            "交回联": round_row.get("交回联"),
            "备注": round_row.get("备注", ""),
        }

    def _receipt(self, fault: dict[str, Any], ledger: dict[str, Any]) -> dict[str, Any]:
        conclusion = self._conclusion(ledger)
        device = _text(ledger.get("关联设备")).upper()
        # 原误填：登记时填了别的设备、后来更正或撤回的读数，或当前仍填错。
        mis_entry = [
            self._measurement_view(m)
            for m in ledger.get("测量", [])
            if (
                _text(m.get("原始设备")).upper() != device
                or _text(m.get("当前设备")).upper() != device
            )
        ]
        return {
            "回执编号": ledger.get("回执编号"),
            "故障ID": fault.get("id"),
            "故障登记编号": fault.get("登记编号"),
            "关联设备": ledger.get("关联设备"),
            "回执状态": ledger.get("回执状态"),
            "工作状态": ledger.get("工作状态"),
            "当前轮次": _int(self._current_round(ledger).get("轮次")) if self._current_round(ledger) else 0,
            "结案结论": ledger.get("结案结论") or conclusion["主结论"],
            "结案说明": ledger.get("结案说明") or conclusion["说明"],
            "结案分项": ledger.get("结案分项") or {
                "未测": conclusion["未测"],
                "缺测": conclusion["缺测"],
                "未通过": conclusion["未通过"],
                "作废": conclusion["作废"],
            },
            "已结案": bool(ledger.get("已结案")),
            "采用测量": ledger.get("采用测量"),
            "实际继续轮次": ledger.get("实际继续轮次"),
            "端口": self._port(ledger),
            "轮次": [self._round_view(r) for r in ledger.get("轮次", [])],
            "测量": [self._measurement_view(m) for m in ledger.get("测量", [])],
            "未测": conclusion["未测"],
            "缺测": conclusion["缺测"],
            "未通过": conclusion["未通过"],
            "作废": [self._measurement_view(m) for m in ledger.get("测量", []) if m.get("作废")],
            "原误填记录": mis_entry,
            "原误填说明": self._mis_entry_text(mis_entry, device),
            "结论记录": list(ledger.get("结论记录", [])),
            "复测申请": list(ledger.get("复测申请", [])),
            "原回执": {
                "回执编号": ledger.get("回执编号"),
                "实际继续轮次": ledger.get("实际继续轮次"),
                "采用测量": ledger.get("采用测量"),
                "原误填记录": mis_entry,
                "原误填说明": self._mis_entry_text(mis_entry, device),
            },
        }

    @staticmethod
    def _mis_entry_text(items: list[dict[str, Any]], device: str) -> list[str]:
        result = []
        for item in items:
            if _text(item.get("原始设备")).upper() != _text(item.get("当前设备")).upper():
                result.append(
                    f"{item.get('测量编号')}：登记为{item.get('原始设备')}，"
                    f"更正后为{item.get('当前设备')}，当前{item.get('状态')}"
                )
            else:
                result.append(
                    f"{item.get('测量编号')}：属于{item.get('当前设备')}，"
                    f"与关联设备{device}不符"
                )
        return result

    def _fault_view(self, fault: dict[str, Any], ledger: dict[str, Any]) -> dict[str, Any]:
        port = self._port(ledger)
        return {
            "id": fault.get("id"),
            "登记编号": fault.get("登记编号"),
            "关联设备": ledger.get("关联设备"),
            "status": fault.get("status"),
            "工作状态": ledger.get("工作状态"),
            "当前轮次": _int(self._current_round(ledger).get("轮次")) if self._current_round(ledger) else 0,
            "端口状态": port["状态"],
            "结案结论": ledger.get("结案结论"),
            "采用测量": ledger.get("采用测量"),
        }

    def _mirror_fault(self, fault: dict[str, Any], ledger: dict[str, Any]) -> None:
        port = self._port(ledger)
        conclusion = self._conclusion(ledger)
        fault["关联设备"] = ledger.get("关联设备") or fault.get("关联设备")
        fault["工作状态"] = ledger.get("工作状态")
        fault["当前轮次"] = _int(self._current_round(ledger).get("轮次")) if self._current_round(ledger) else 0
        fault["端口状态"] = port["状态"]
        fault["结案结论"] = ledger.get("结案结论") or conclusion["主结论"]
        fault["采用测量"] = (
            f"{ledger['采用测量'].get('测量编号')}（{ledger['采用测量'].get('设备')}，"
            f"第{ledger['采用测量'].get('轮次')}轮）"
            if ledger.get("采用测量")
            else ""
        )
        # 回写故障待办时把三类结论分开说明，不合成一句。
        fault["缺测说明"] = self._breakdown_text(conclusion["缺测"], "无缺测")
        fault["未通过说明"] = self._breakdown_text(conclusion["未通过"], "无未通过")
        fault["作废说明"] = self._breakdown_text(conclusion["作废"], "无作废")
        fault["未测说明"] = self._breakdown_text(conclusion["未测"], "无未测")
        if ledger.get("已结案"):
            fault["status"] = "已确认"
            fault["pending"] = False
            fault["异常消除"] = True
        else:
            fault["pending"] = True

    @staticmethod
    def _breakdown_text(items: list[dict[str, Any]], empty: str) -> str:
        if not items:
            return empty
        return "、".join(
            str(item.get("测量编号") or item.get("类别") or "")
            + (f"（{item.get('说明')}）" if item.get("说明") else
               f"（{item.get('设备') or item.get('当前设备')}，第{item.get('轮次')}轮）")
            for item in items
        )

    def _log(
        self,
        ledger: dict[str, Any],
        action: str,
        conclusion: str,
        *,
        detail: str = "",
        missing: list[str] | None = None,
        operator: str = "",
    ) -> None:
        current = self._conclusion(ledger)
        ledger.setdefault("结论记录", []).append(
            {
                "时间": now_text(),
                "动作": action,
                "结论": conclusion,
                "缺测": [m.get("测量编号") or m.get("说明") for m in current["缺测"]],
                "未测": [m.get("测量编号") or m.get("说明") for m in current["未测"]],
                "未通过": [m.get("测量编号") for m in current["未通过"]],
                "作废": [m.get("测量编号") for m in current["作废"]],
                "说明": current["说明"],
                "缺失": list(missing or []),
                "办理人": operator,
                "详情": detail,
            }
        )

    def _result(
        self,
        fault: dict[str, Any],
        ledger: dict[str, Any],
        ok: bool,
        message: str,
        *,
        closed: bool | None = None,
        accepted: bool | None = None,
        missing: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        receipt = self._receipt(fault, ledger)
        return {
            "ok": ok,
            "message": message,
            "closed": bool(ledger.get("已结案")) if closed is None else closed,
            "accepted": (
                bool(ledger.get("回执状态") == "待核" or ledger.get("已结案"))
                if accepted is None
                else accepted
            ),
            "missing": list(missing or []),
            "port": self._port(ledger),
            "conclusion": {
                "主结论": receipt["结案结论"],
                "未测": receipt["未测"],
                "缺测": receipt["缺测"],
                "未通过": receipt["未通过"],
                "作废": receipt["作废"],
                "说明": receipt["结案说明"],
            },
            "fault": self._fault_view(fault, ledger),
            "receipt": receipt,
            **(extra or {}),
        }

    # ---------- 对外动作 ----------

    def get_workflow(self, fault_id: int | str) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger)
            self._mirror_fault(fault, ledger)
            return self._result(fault, ledger, True, "故障闭环回执读取成功")

    def list_workflows(self) -> list[dict[str, Any]]:
        """故障待办列表：每条故障附当前轮次、端口和结案结论。"""
        result = []
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            for fault in store.rows("fault"):
                ledger = self._ledger(fault, create=False)
                if ledger is None:
                    continue
                self._sync_measurements(fault, ledger)
                receipt = self._receipt(fault, ledger)
                result.append(
                    {
                        "故障ID": fault.get("id"),
                        "登记编号": fault.get("登记编号"),
                        "故障时间": fault.get("故障时间"),
                        "故障现象": fault.get("故障现象"),
                        "影响范围": fault.get("影响范围"),
                        "关联设备": ledger.get("关联设备"),
                        "status": fault.get("status"),
                        "回执编号": ledger.get("回执编号"),
                        "回执状态": ledger.get("回执状态"),
                        "工作状态": ledger.get("工作状态"),
                        "当前轮次": receipt["当前轮次"],
                        "端口状态": receipt["端口"]["状态"],
                        "结案结论": receipt["结案结论"],
                        "采用测量": receipt["采用测量"],
                        "待核": ledger.get("回执状态") == "待核",
                        "已结案": bool(ledger.get("已结案")),
                    }
                )
        return result

    def get_port(self, fault_id: int | str) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger)
            return {
                "ok": True,
                "message": f"{self._port(ledger)['状态']}",
                "port": self._port(ledger),
                "receipt": self._receipt(fault, ledger),
            }

    def request_retest(
        self,
        fault_id: int | str,
        *,
        remark: str = "",
        operator: str = "",
    ) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger, persist=True)
            if ledger.get("已结案"):
                return self._result(
                    fault, ledger, False, "故障已结案，不能申请复测", accepted=False
                )
            rounds = ledger.setdefault("轮次", [])
            number = max((_int(r.get("轮次")) or 0 for r in rounds), default=0) + 1
            rounds.append(
                {
                    "轮次": number,
                    "状态": "已派单",
                    "派单时间": now_text(),
                    "开工联": None,
                    "交回联": None,
                    "备注": remark or "按缺测待核故障回执申请复测",
                }
            )
            ledger["当前轮次"] = number
            ledger["工作状态"] = "已派单"
            ledger.setdefault("复测申请", []).append(
                {
                    "轮次": number,
                    "时间": now_text(),
                    "回执编号": ledger.get("回执编号"),
                    "说明": remark or "按缺测待核故障回执申请复测",
                    "办理人": operator,
                }
            )
            self._mirror_fault(fault, ledger)
            return self._result(
                fault,
                ledger,
                True,
                f"已按缺测待核故障回执登记第{number}轮复测申请",
                accepted=True,
                extra={"round": number},
            )

    def _find_round(self, ledger: dict[str, Any], number: int) -> dict[str, Any] | None:
        return next(
            (r for r in ledger.get("轮次", []) if _int(r.get("轮次")) == number), None
        )

    def upload_start_slip(
        self,
        fault_id: int | str,
        *,
        round_no: int | None = None,
        slip_no: str,
        signer: str = "",
        signed_at: str = "",
        remark: str = "",
    ) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger, persist=True)
            current = self._current_round(ledger)
            number = round_no if round_no is not None else (
                _int(current.get("轮次")) if current else None
            )
            if number is None:
                return self._result(
                    fault, ledger, False, "尚无复测轮次，请先按回执申请复测", accepted=False
                )
            round_row = self._find_round(ledger, number)
            if round_row is None:
                return self._result(
                    fault, ledger, False, f"第{number}轮尚未派单，不能上传开工联", accepted=False
                )
            existing = round_row.get("开工联")
            if existing:
                if _text(existing.get("联单编号")) == _text(slip_no):
                    return self._result(
                        fault,
                        ledger,
                        True,
                        f"第{number}轮开工联已登记，按原号继续",
                        accepted=True,
                        extra={"round": number, "idempotent": True},
                    )
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"第{number}轮已有开工联 {existing.get('联单编号')}，不能换号接入",
                    accepted=False,
                )
            if _text(round_row.get("状态")) == "已交回":
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"第{number}轮已交回端口，不能重新接入",
                    accepted=False,
                )
            occupied = _int(ledger.get("端口占用轮次"))
            if occupied is not None and occupied != number:
                previous = self._find_round(ledger, occupied)
                previous_done = bool(
                    previous
                    and previous.get("开工联")
                    and self._round_measurements(ledger, occupied)
                    and not previous.get("交回联")
                )
                handoff_used = any(r.get("接续接入") for r in ledger.get("轮次", []))
                # 维保班在上一轮现场做完、端口物理交回后可以直接接入下一轮，
                # 即使上一轮交回联还没回传。只允许一次接续；接续轮未交回前，
                # 再下一轮不得实际接入，避免一个端口同时挂两轮。
                if previous_done and not handoff_used:
                    previous["端口交接"] = f"第{number}轮接续接入时现场交回，交回联待补"
                else:
                    return self._result(
                        fault,
                        ledger,
                        False,
                        f"端口{self._port(ledger)['端口']}仍被第{occupied}轮占用，"
                        f"第{number}轮不能实际接入",
                        accepted=False,
                    )
            round_row["开工联"] = {
                "联单编号": _text(slip_no),
                "签收人": signer or "外部维保班",
                "签收时间": signed_at or now_text(),
                "上传时间": now_text(),
                "备注": remark,
            }
            round_row["状态"] = "已开工"
            round_row["接续接入"] = occupied is not None and occupied != number
            ledger["端口占用轮次"] = number
            ledger["当前轮次"] = number
            ledger["工作状态"] = "复测中"
            self._mirror_fault(fault, ledger)
            return self._result(
                fault,
                ledger,
                True,
                f"第{number}轮开工联已登记，{self._port(ledger)['端口']}由该轮接入",
                accepted=True,
                extra={"round": number, "idempotent": False},
            )

    def upload_return_slip(
        self,
        fault_id: int | str,
        *,
        round_no: int | None = None,
        slip_no: str,
        signer: str = "",
        signed_at: str = "",
        measurement_ref: str = "",
        remark: str = "",
    ) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger, persist=True)
            current = self._current_round(ledger)
            number = round_no if round_no is not None else (
                _int(current.get("轮次")) if current else None
            )
            if number is None:
                return self._result(
                    fault, ledger, False, "尚无复测轮次，不能上传交回联", accepted=False
                )
            round_row = self._find_round(ledger, number)
            if round_row is None:
                return self._result(
                    fault, ledger, False, f"第{number}轮尚未派单，不能上传交回联", accepted=False
                )
            existing = round_row.get("交回联")
            if existing:
                if _text(existing.get("联单编号")) == _text(slip_no):
                    return self._result(
                        fault,
                        ledger,
                        True,
                        f"第{number}轮交回联已登记，按原号继续",
                        accepted=True,
                        extra={"round": number, "idempotent": True},
                    )
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"第{number}轮已有交回联 {existing.get('联单编号')}，不能换号交回",
                    accepted=False,
                )
            if not round_row.get("开工联"):
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"第{number}轮尚未接入，不能先交回",
                    accepted=False,
                )
            measurement = self._resolve_measurement(ledger, measurement_ref) if measurement_ref else None
            if measurement_ref and measurement is None:
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"交回联签收的测量 {measurement_ref} 不在本故障回执中",
                    accepted=False,
                )
            if measurement is not None:
                if _text(measurement.get("当前设备")).upper() != _text(ledger.get("关联设备")).upper():
                    return self._result(
                        fault,
                        ledger,
                        False,
                        f"测量 {measurement.get('测量编号')} 属于{measurement.get('当前设备')}，"
                        f"不是本次故障关联设备{ledger.get('关联设备')}，不能签收",
                        accepted=False,
                    )
                if measurement.get("作废") or _text(measurement.get("状态")) != "已确认":
                    return self._result(
                        fault,
                        ledger,
                        False,
                        f"测量 {measurement.get('测量编号')} 已作废，不能作为本轮实测签收",
                        accepted=False,
                    )
                if _text(measurement.get("测量结论")) != "合格":
                    return self._result(
                        fault,
                        ledger,
                        False,
                        f"测量 {measurement.get('测量编号')} 未通过，不能作为合格实测签收",
                        accepted=False,
                    )
                measurement["维保签收"] = True
                measurement["签收轮次"] = number
                measurement["签收人"] = signer or "外部维保班"
                measurement["轮次"] = number
            round_row["交回联"] = {
                "联单编号": _text(slip_no),
                "签收人": signer or "外部维保班",
                "签收时间": signed_at or now_text(),
                "上传时间": now_text(),
                "测量编号": _text(measurement_ref),
                "备注": remark,
            }
            round_row["状态"] = "已交回"
            released = False
            occupied = _int(ledger.get("端口占用轮次"))
            if occupied == number:
                ledger["端口占用轮次"] = None
                released = True
            # 晚到的旧轮交回联不能释放后续轮次仍在使用的端口。
            self._mirror_fault(fault, ledger)
            note = (
                f"第{number}轮交回联已登记，端口已交回"
                if released
                else f"第{number}轮交回联已登记，但端口当前仍由第{occupied}轮占用，未释放"
            )
            return self._result(
                fault,
                ledger,
                True,
                note,
                accepted=True,
                extra={"round": number, "released_port": released, "idempotent": False},
            )

    def _resolve_measurement(
        self, ledger: dict[str, Any], ref: Any
    ) -> dict[str, Any] | None:
        text = _text(ref)
        if not text:
            return None
        number = _int(text)
        for measurement in ledger.get("测量", []):
            candidates = {
                _text(measurement.get("测量编号")),
                _text(measurement.get("通信检查ID")),
                _text(measurement.get("登记编号")),
            }
            if text in candidates or (
                number is not None and _int(measurement.get("通信检查ID")) == number
            ):
                return measurement
        return None

    def _closure_fingerprint(
        self, ledger: dict[str, Any], round_row: dict[str, Any] | None
    ) -> str:
        if round_row is None:
            return "no-round"
        start = round_row.get("开工联") or {}
        returned = round_row.get("交回联") or {}
        return "|".join(
            [
                str(round_row.get("轮次")),
                _text(start.get("联单编号")),
                _text(returned.get("联单编号")),
                _text(returned.get("测量编号")),
                str(ledger.get("端口占用轮次")),
                "closed" if ledger.get("已结案") else "open",
            ]
        )

    def close(
        self,
        fault_id: int | str,
        *,
        operator: str = "",
        remark: str = "",
    ) -> dict[str, Any]:
        with store.edit("fault", INTERNAL_MODULE, "commcheck"):
            fault = self.fault(fault_id)
            if fault is None:
                return {"ok": False, "message": f"故障上报 {fault_id} 不存在或已归档"}
            ledger = self._ledger(fault)
            assert ledger is not None
            self._sync_measurements(fault, ledger, persist=True)
            if ledger.get("已结案"):
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"{ledger.get('回执编号')} 已结案，重复结案不受理",
                    accepted=False,
                )
            round_row = self._current_round(ledger)
            conclusion = self._conclusion(ledger)
            number = _int(round_row.get("轮次")) if round_row else 0
            basis = conclusion.get("采用候选")
            if round_row is None:
                # 没有复测轮次时，初始核查读数无论合格与否都不能直接结案。
                # 主结论明确为“未测”，同时把已出现的未通过/作废分列出来。
                missing = ["复测轮次", "维保班签收的本轮实测", "端口交回记录"]
                ledger["结案结论"] = "未测"
                ledger["结案说明"] = (
                    f"未测：尚未申请复测，不能结案。仍缺：{'、'.join(missing)}。"
                    f"{conclusion['说明']}"
                )
                ledger["工作状态"] = "待补测"
                ledger["回执状态"] = "待核"
                ledger["受理指纹"] = ""
                self._log(
                    ledger,
                    "结案",
                    conclusion["主结论"],
                    detail=ledger["结案说明"],
                    missing=missing,
                    operator=operator,
                )
                self._mirror_fault(fault, ledger)
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"结案不受理：{conclusion['主结论']}。{ledger['结案说明']}",
                    closed=False,
                    accepted=False,
                    missing=missing,
                )
            valid_basis = conclusion["主结论"] == "待核" and basis is not None
            if not valid_basis:
                # 没有有效补测依据：分别写明未测、未通过或作废，并列出
                # 结案仍缺的现场材料（开工联、交回联、端口交回等）。
                primary = conclusion["主结论"]
                missing = self._missing_items(ledger, round_row, basis)
                ledger["结案结论"] = primary
                ledger["结案说明"] = conclusion["说明"] + (
                    f"；仍缺：{'、'.join(missing)}" if missing else ""
                )
                ledger["工作状态"] = "待补测"
                ledger["回执状态"] = "待核"
                ledger["结案分项"] = {
                    "未测": conclusion["未测"],
                    "缺测": conclusion["缺测"],
                    "未通过": conclusion["未通过"],
                    "作废": conclusion["作废"],
                }
                ledger["受理指纹"] = ""
                self._log(
                    ledger,
                    "结案",
                    primary,
                    detail=ledger["结案说明"],
                    missing=missing,
                    operator=operator,
                )
                self._mirror_fault(fault, ledger)
                return self._result(
                    fault,
                    ledger,
                    False,
                    f"结案不受理：{primary}。{ledger['结案说明']}",
                    closed=False,
                    accepted=False,
                    missing=missing,
                )

            fingerprint = self._closure_fingerprint(ledger, round_row)
            if ledger.get("回执状态") == "待核" and ledger.get("受理指纹") == fingerprint:
                return self._result(
                    fault,
                    ledger,
                    False,
                    "同一结案申请已受理并处于待核，重复提交不受理",
                    closed=False,
                    accepted=False,
                    missing=self._missing_items(ledger, round_row),
                )

            missing = self._missing_items(ledger, round_row, basis)
            if missing:
                ledger["结案结论"] = "待核"
                ledger["结案说明"] = f"待核：缺少{'、'.join(missing)}。{conclusion['说明']}"
                ledger["工作状态"] = "待核"
                ledger["回执状态"] = "待核"
                ledger["受理指纹"] = fingerprint
                self._log(
                    ledger,
                    "结案",
                    "待核",
                    detail=ledger["结案说明"],
                    missing=missing,
                    operator=operator,
                )
                self._mirror_fault(fault, ledger)
                return self._result(
                    fault,
                    ledger,
                    True,
                    f"结案受理为待核：缺少{'、'.join(missing)}",
                    closed=False,
                    accepted=True,
                    missing=missing,
                )

            adopted = basis
            # 更晚的轮次如果只登记了申请、尚未实际接入，结案时一并终止；
            # 已经开工的后续轮次绝不能被结案撤掉（那属于另一轮的现场作业）。
            for later in ledger.get("轮次", []):
                if _int(later.get("轮次")) <= number:
                    continue
                if later.get("开工联"):
                    ledger["结案说明"] = (
                        f"第{number}轮已齐备，但第{later.get('轮次')}轮已实际开工，"
                        "不能跨轮结案"
                    )
                    ledger["结案结论"] = "待核"
                    ledger["工作状态"] = "待核"
                    self._log(
                        ledger,
                        "结案",
                        "待核",
                        detail=ledger["结案说明"],
                        missing=[f"第{later.get('轮次')}轮实测与交回联"],
                        operator=operator,
                    )
                    self._mirror_fault(fault, ledger)
                    return self._result(
                        fault,
                        ledger,
                        False,
                        ledger["结案说明"],
                        closed=False,
                        accepted=False,
                        missing=[f"第{later.get('轮次')}轮实测与交回联"],
                    )
                later["状态"] = "已终止"
                later["备注"] = (
                    f"{later.get('备注', '')} 结案时第{number}轮已齐备，未开工轮次终止".strip()
                )
            ledger["已结案"] = True
            ledger["回执状态"] = "已结案"
            ledger["工作状态"] = "已结案"
            ledger["结案结论"] = "已结案"
            ledger["实际继续轮次"] = number
            ledger["结案分项"] = {
                "未测": conclusion["未测"],
                "缺测": conclusion["缺测"],
                "未通过": conclusion["未通过"],
                "作废": conclusion["作废"],
            }
            ledger["采用测量"] = {
                "测量编号": adopted.get("测量编号"),
                "通信检查ID": adopted.get("通信检查ID"),
                "登记编号": adopted.get("登记编号"),
                "设备": adopted.get("设备"),
                "轮次": number,
                "信号质量": adopted.get("信号质量"),
                "数据传输率": adopted.get("数据传输率"),
                "测量结论": adopted.get("测量结论"),
            }
            ledger["结案说明"] = (
                f"已采用第{number}轮{adopted.get('设备')}测量"
                f"{adopted.get('测量编号')}结案；{conclusion['说明']}"
            )
            self._log(
                ledger,
                "结案",
                "已结案",
                detail=ledger["结案说明"],
                operator=operator,
            )
            self._mirror_fault(fault, ledger)
            return self._result(
                fault,
                ledger,
                True,
                f"结案完成：采用第{number}轮{adopted.get('设备')}测量"
                f"{adopted.get('测量编号')}",
                closed=True,
                accepted=True,
                extra={"adopted": ledger["采用测量"]},
            )

    def _missing_items(
        self,
        ledger: dict[str, Any],
        round_row: dict[str, Any] | None,
        basis: dict[str, Any] | None = None,
    ) -> list[str]:
        if round_row is None:
            return ["复测轮次"]
        number = _int(round_row.get("轮次"))
        missing: list[str] = []
        if not round_row.get("开工联"):
            missing.append(f"第{number}轮开工联")
            missing.append(f"第{number}轮维保班签收的交回联")
            missing.append(f"第{number}轮有效合格测量")
            if _int(ledger.get("端口占用轮次")) is not None:
                missing.append(f"端口{self._port(ledger)['端口']}交回记录")
            return missing
        returned = round_row.get("交回联")
        if not returned:
            missing.append(f"第{number}轮维保班签收的交回联")
        elif not _text(returned.get("测量编号")):
            missing.append(f"第{number}轮交回联签收的本轮实测")
        else:
            measurement = self._resolve_measurement(ledger, returned.get("测量编号"))
            if measurement is None or not measurement.get("有效"):
                missing.append(f"第{number}轮交回联签收的有效实测")
            elif _int(measurement.get("签收轮次")) != number:
                missing.append(f"第{number}轮交回联签收的本轮实测")
        if basis is None:
            missing.append(f"第{number}轮有效合格测量")
        occupied = _int(ledger.get("端口占用轮次"))
        if occupied is not None:
            missing.append(f"端口{self._port(ledger)['端口']}交回记录")
        return missing

workflow = FaultWorkflowService()
