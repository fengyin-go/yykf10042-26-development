"""故障上报领域服务：确认故障后检查关联巡检报告，触发部件消耗警告。

故障的“结案”不在这里直接改状态：缺测、复测、联单和采用测量的核验
由 fault_workflow 服务负责，避免普通字段更新替代现场回执。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 关联设备用于把通信检查读数限定到本次故障；它不是普通表头字段，
# 但登记时必须保存，否则无法区分 C12 与 C21 的测量。
WORKFLOW_FIELDS = ("关联设备",)


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


class FaultService(BaseModuleService):
    MODULE = "fault"
    ENTITY = "故障上报"
    OPERATION_TERM = "确认故障"
    LIST_FIELDS = ["故障时间", "故障现象", "影响范围", "紧急程度", "关联设备", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["故障时间", "故障现象", "影响范围"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认故障": "已确认",
        "提交确认": "待确认",
        "提交结案": "已确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def related_inspections(self) -> list[dict[str, Any]]:
        """查找有异常的已确认巡检报告。"""
        return [r for r in store.rows("inspection")
                if _int(r.get("异常项数")) > 0 and r.get("status") == "已确认"]

    def low_spare_warning(self) -> list[str]:
        """查找部件现有量低于安全储备量的项。"""
        spare_rows = store.rows("sparepart")
        warnings = []
        for s in spare_rows:
            if s.get("status") == "已确认":
                qty = _int(s.get("现有数量"))
                safety = _int(s.get("安全存量"))
                if qty < safety:
                    warnings.append(s.get("备件名称", "未知"))
        return warnings

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        for field in WORKFLOW_FIELDS:
            if str(values.get(field) or "").strip():
                entry[field] = str(values.get(field)).strip().upper()
        return entry, missing

    def run_action(
        self, entry_id: int, action: str
    ) -> tuple[dict[str, Any] | None, str]:
        if action in ("提交结案", "结案"):
            return self._close(entry_id)
        return super().run_action(entry_id, action)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认" and entry.get("工作状态") in (
            "已派单", "复测中", "待核", "待补测", "已结案"
        ):
            return None, "该故障正在复测闭环中，请在故障待办中提交结案"
        if target == "已确认":
            low = self.low_spare_warning()
            if low:
                entry["附注"] = f"{entry.get('附注','')} [部件不足: {','.join(low)}]"
            entry["abnormal"] = True
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        return entry, f"{self.ENTITY}已{action}"

    def _close(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """故障待办里的“提交结案”走同一套闭环核验，结果写回故障记录。

        闭环判定本身在 fault_workflow 的一个事务里完成；这里只把办理回执
        镜像回故障记录，供普通列表直接查看。
        """
        from app.services.fault_workflow import workflow

        result = workflow.close(entry_id, operator="故障值班员")
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, result.get("message", "")
            entry["结案结果"] = {
                "ok": result.get("ok"),
                "accepted": result.get("accepted"),
                "closed": result.get("closed"),
                "missing": result.get("missing", []),
                "message": result.get("message"),
            }
        accepted = bool(result.get("ok") and result.get("accepted"))
        return (entry if accepted else None), result.get("message", "")
