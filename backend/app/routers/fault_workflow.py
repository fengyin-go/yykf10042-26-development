"""故障闭环接口：缺测待核回执、复测派单、联单上传、端口查询与结案。

这些接口不替代通用的故障上报/通信检查登记接口，而是处理它们不覆盖的
现场流转：外部维保班的开工联、交回联只能在这里登记，普通记录更新不会
代办这两项现场动作。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.commcheck import CommcheckService
from app.services.fault_workflow import workflow
from app.services import service_for

router = APIRouter(prefix="/api/fault-workflow", tags=["故障闭环"])


class RetestRequest(BaseModel):
    remark: str = ""
    operator: str = ""


class StartSlipRequest(BaseModel):
    round: int | None = None
    slip_no: str
    signer: str = ""
    signed_at: str = ""
    remark: str = ""


class ReturnSlipRequest(BaseModel):
    round: int | None = None
    slip_no: str
    signer: str = ""
    signed_at: str = ""
    measurement: str = ""
    remark: str = ""


class CloseRequest(BaseModel):
    operator: str = ""
    remark: str = ""


class AmendRequest(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    operator: str = ""
    reason: str = ""


@router.get("")
def list_workflows() -> list[dict[str, Any]]:
    return workflow.list_workflows()


@router.get("/{fault_id}")
def get_workflow(fault_id: str) -> dict[str, Any]:
    return workflow.get_workflow(fault_id)


@router.get("/{fault_id}/port")
def get_port(fault_id: str) -> dict[str, Any]:
    return workflow.get_port(fault_id)


@router.get("/{fault_id}/receipt")
def get_receipt(fault_id: str) -> dict[str, Any]:
    result = workflow.get_workflow(fault_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message", "故障不存在"))
    return result["receipt"]


@router.post("/{fault_id}/retest")
def request_retest(fault_id: str, payload: RetestRequest) -> dict[str, Any]:
    return workflow.request_retest(
        fault_id, remark=payload.remark, operator=payload.operator
    )


@router.post("/{fault_id}/rounds/start-slip")
def upload_start_slip(fault_id: str, payload: StartSlipRequest) -> dict[str, Any]:
    return workflow.upload_start_slip(
        fault_id,
        round_no=payload.round,
        slip_no=payload.slip_no,
        signer=payload.signer,
        signed_at=payload.signed_at,
        remark=payload.remark,
    )


@router.post("/{fault_id}/rounds/return-slip")
def upload_return_slip(fault_id: str, payload: ReturnSlipRequest) -> dict[str, Any]:
    return workflow.upload_return_slip(
        fault_id,
        round_no=payload.round,
        slip_no=payload.slip_no,
        signer=payload.signer,
        signed_at=payload.signed_at,
        measurement_ref=payload.measurement,
        remark=payload.remark,
    )


@router.post("/{fault_id}/close")
def close_fault(fault_id: str, payload: CloseRequest) -> dict[str, Any]:
    return workflow.close(fault_id, operator=payload.operator, remark=payload.remark)


@router.post("/commcheck/{entry_id}/amend")
def amend_commcheck(entry_id: int, payload: AmendRequest) -> dict[str, Any]:
    service = service_for("commcheck")
    if not isinstance(service, CommcheckService):
        raise HTTPException(status_code=500, detail="通信检查服务未注册")
    return service.amend(entry_id, payload.model_dump())
