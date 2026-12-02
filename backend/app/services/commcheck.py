"""通信检查领域服务：登记传输率与信号质量，并保留故障复测的归属与更正痕迹。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 这些字段不进入普通列表表头，但必须随登记/更正一起保存，
# 否则无法判断一条读数属于哪个故障、哪一轮复测。
WORKFLOW_FIELDS = ("关联故障", "复测轮次", "测量结论", "原始设备")
AMENDABLE_FIELDS = (
    "检查时间",
    "通信设备",
    "信号质量",
    "数据传输率",
    "登记编号",
    "负责人",
    "附注",
    "关联故障",
    "复测轮次",
    "测量结论",
)


class CommcheckService(BaseModuleService):
    MODULE = "commcheck"
    ENTITY = "通信检查"
    OPERATION_TERM = "确认通信"
    ACTION_HOLD = None
    LIST_FIELDS = ["检查时间", "通信设备", "信号质量", "数据传输率", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["检查时间", "通信设备", "信号质量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认通信": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        for field in WORKFLOW_FIELDS:
            if str(values.get(field) or "").strip():
                entry[field] = values.get(field)
        entry.setdefault("原始设备", str(entry.get("通信设备") or "").upper())
        entry["更正记录"] = []
        return entry, missing

    def amend_entry(
        self, entry_id: int, values: dict[str, Any], *, operator: str = "", reason: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """更正检查员填错的读数；保留更正前后的值，撤回仍走普通动作。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            changes: dict[str, dict[str, Any]] = {}
            for field in AMENDABLE_FIELDS:
                if field not in values:
                    continue
                before = entry.get(field)
                after = values.get(field)
                if str(before if before is not None else "") == str(after if after is not None else ""):
                    continue
                changes[field] = {"原值": before, "新值": after}
                entry[field] = after
            if not changes:
                return entry, "没有需要更正的字段"
            entry.setdefault("更正记录", []).append(
                {
                    "时间": datetime.now().isoformat(timespec="seconds"),
                    "办理人": operator,
                    "原因": reason,
                    "变更": changes,
                }
            )
            # 改过设备或读数后，原来的“已确认”不再可信，需要重新确认；
            # 这样更正过的读数不会被当成有效测量直接用于结案。
            if entry.get("status") == "已确认" and any(
                field in changes for field in ("通信设备", "信号质量", "数据传输率", "测量结论")
            ):
                entry["status"] = "待确认"
                entry["pending"] = True
                entry["重新确认要求"] = True
            return entry, f"{self.ENTITY}已更正 {len(changes)} 个字段"

    def amend(self, entry_id: int, values: dict[str, Any]) -> dict[str, Any]:
        entry, message = self.amend_entry(
            entry_id,
            values.get("values") or {},
            operator=str(values.get("operator") or ""),
            reason=str(values.get("reason") or ""),
        )
        return {
            "ok": entry is not None,
            "message": message,
            "entry": entry,
        }
