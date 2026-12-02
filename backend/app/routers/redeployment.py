"""设备回收再部署专项接口。

覆盖场景：回收→再确认部署→补传中断重试→交界定位归属核实→补交采集凭据
→标记正常生成回执→按精度办理到场复核→坐标纠正后回执仍可回溯。

路由层只做参数接收和结果包装，业务判断全部在 services 内完成。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException

from app.schemas import (
    ActionResult,
    CoordinateCorrectionPayload,
    CredentialPayload,
    RetransmitPayload,
)
from app.services import SERVICES
from app.services.location_record import (
    ATTRIBUTION_CURRENT,
    ATTRIBUTION_PENDING,
    ATTRIBUTION_PREVIOUS,
    PRECISION_LEVELS,
)
from app.store import store

router = APIRouter(prefix="/api/redeployment", tags=["重部署信号核验"])


def _require(module: str, entry_id: int):
    row = store.find(module, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{module} 记录 {entry_id} 不存在")
    return row


@router.get("/devices/{device_id}/workbench")
def device_workbench(device_id: int) -> dict:
    """设备工作台：部署期时间线、本轮定位处理进度、信号回执。

    值班员在补传响应中断后，从设备页即可回查 L17、L18 的处理进度，
    并找到可以继续补交采集凭据的位置记录入口。
    """
    device = _require("tracking_device", device_id)
    dev_code = str(device.get("设备编号", ""))
    deployments = [
        d for d in store.rows("device_deployment")
        if str(d.get("设备编号", "")) == dev_code
    ]
    deployments.sort(key=lambda d: int(d.get("部署轮次") or 0))
    locations = [
        r for r in store.rows("location_record")
        if str(r.get("设备编号", "")) == dev_code
    ]
    locations.sort(key=lambda r: (str(r.get("记录时间", "")), int(r.get("id", 0))))

    active_id = device.get("当前部署期")
    current_round = [r for r in locations if r.get("关联部署期") == active_id]
    progress = [
        {
            "位置记录ID": r.get("id"),
            "原始报文编号": r.get("原始报文编号", ""),
            "记录时间": r.get("记录时间", ""),
            "定位精度": r.get("定位精度", ""),
            "归属核实状态": r.get("归属核实状态", ""),
            "数据状态": r.get("status", ""),
            "补传次数": r.get("补传次数", 0),
            "采集凭据编号": r.get("采集凭据编号", ""),
            "证据份数": len(r.get("证据列表") or []),
            "可补交凭据": not bool(r.get("采集凭据编号")),
            "详情入口": f"/api/redeployment/locations/{r.get('id')}",
        }
        for r in current_round
    ]
    pending_boundary = [
        r.get("id") for r in locations if r.get("归属核实状态") == ATTRIBUTION_PENDING
    ]
    receipts = [
        rc for rc in store.rows("signal_receipt")
        if str(rc.get("设备编号", "")) == dev_code
    ]
    return {
        "device": device,
        "active_deployment": next((d for d in deployments if d.get("id") == active_id), None),
        "deployments": deployments,
        "current_round_locations": progress,
        "pending_attribution_ids": pending_boundary,
        "receipts": receipts,
        "can_mark_normal": device.get("status") in ("已部署", "信号正常"),
        "mark_normal_hint": (
            "可增补回执（设备已信号正常，须指定本次采用的位置记录）"
            if device.get("status") == "信号正常"
            else "标记正常须核验本部署期内归属本轮且带证据的定位"
        ),
    }


@router.post("/locations/retransmit", response_model=ActionResult)
def retransmit_location(payload: RetransmitPayload) -> ActionResult:
    """现场补传定位报文。

    同一设备同一原始报文编号重复递交（响应中断后重试）只保留一条，
    重试记录写在证据列表与补传次数里；不同报文编号（如同分钟的 L18）独立留存。
    """
    values = payload.model_dump()
    service = SERVICES["location_record"]
    with store.edit("location_record"):
        # 事务已持有，直接走内部创建逻辑，避免再次开启写事务造成自锁
        entry, errors = service._create_entry(values)
    if errors:
        return ActionResult(ok=False, message="；".join(errors), entry=entry)
    duplicated = int(entry.get("补传次数") or 0) > 0
    message = (
        f"报文{entry.get('原始报文编号')}为重复递交，已按原报文编号去重（累计补传{entry.get('补传次数')}次），"
        "同一分钟的其他报文仍可独立补证"
        if duplicated else
        f"报文{entry.get('原始报文编号')}已接收，位置记录L{entry.get('id')}归属待核实，"
        "核实前不能用于本轮标记正常"
    )
    return ActionResult(ok=True, message=message, entry=entry)


@router.get("/locations/{location_id}")
def location_detail(location_id: int) -> dict:
    """位置记录详情页：两份有效证据、归属核实、坐标更正历史全部可查。"""
    row = _require("location_record", location_id)
    deployment = None
    if row.get("关联部署期"):
        deployment = store.find("device_deployment", int(row["关联部署期"]))
    receipts = [
        rc for rc in store.rows("signal_receipt")
        if rc.get("关联位置记录") == location_id
    ]
    return {
        "location": row,
        "deployment": deployment,
        "receipts": receipts,
        "attribution_options": [ATTRIBUTION_PENDING, ATTRIBUTION_CURRENT, ATTRIBUTION_PREVIOUS],
        "precision_options": list(PRECISION_LEVELS),
    }


@router.post("/locations/{location_id}/credential", response_model=ActionResult)
def submit_credential(location_id: int, payload: CredentialPayload) -> ActionResult:
    """补交现场采集凭据。响应中断后可再次递交，按凭据编号幂等。"""
    with store.edit("location_record"):
        row = store.find("location_record", location_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"位置记录 {location_id} 不存在")
        credential_no = payload.采集凭据编号.strip()
        if not credential_no or not payload.采集凭据.strip():
            return ActionResult(ok=False, message="采集凭据编号和凭据内容必须同时填写")
        existing = str(row.get("采集凭据编号", "")).strip()
        if existing and existing != credential_no:
            return ActionResult(
                ok=False,
                message=f"该位置记录已绑定采集凭据「{existing}」，每条定位留存一份采集凭据",
                entry=row,
            )
        if existing == credential_no:
            row.setdefault("证据列表", [])
            note = f"凭据补交重试:{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            if note not in row["证据列表"]:
                row["证据列表"].append(note)
            return ActionResult(ok=True, message=f"采集凭据「{credential_no}」已存在，本次为中断重试，未重复计条", entry=row)

        row["采集凭据编号"] = credential_no
        row["采集凭据"] = payload.采集凭据.strip()
        row.setdefault("证据列表", [])
        row["证据列表"].append(f"采集凭据:{credential_no}")
        if payload.定位精度 in PRECISION_LEVELS:
            row["定位精度"] = payload.定位精度
        if payload.备注说明:
            row["备注说明"] = f"{row.get('备注说明', '')}；{payload.备注说明}".strip("；")
        return ActionResult(
            ok=True,
            message=f"位置记录L{location_id}采集凭据「{credential_no}」已补交，与原始报文共同构成两份有效证据",
            entry=row,
        )


@router.post("/locations/{location_id}/correct-coordinate", response_model=ActionResult)
def correct_coordinate(location_id: int, payload: CoordinateCorrectionPayload) -> ActionResult:
    """纠正位置坐标；历史回执保存的是采用时坐标快照，回原回执仍能查到当时位置。"""
    with store.edit("location_record"):
        row = store.find("location_record", location_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"位置记录 {location_id} 不存在")
        if not payload.新经纬度.strip():
            return ActionResult(ok=False, message="新坐标不能为空")
        old = row.get("经纬度", "")
        row.setdefault("坐标更正记录", []).append({
            "原坐标": old,
            "新坐标": payload.新经纬度.strip(),
            "纠正说明": payload.纠正说明.strip(),
            "纠正时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        row["经纬度"] = payload.新经纬度.strip()
        affected = [
            rc.get("回执编号") for rc in store.rows("signal_receipt")
            if rc.get("关联位置记录") == location_id
        ]
        return ActionResult(
            ok=True,
            message=(
                f"位置记录L{location_id}坐标已纠正；历史回执{('、'.join(affected) + ' ')}"
                "保留采用时坐标快照，回原回执仍可查到当时采用的位置"
            ),
            entry=row,
        )


@router.get("/receipts/{receipt_id}")
def receipt_detail(receipt_id: int) -> dict:
    """信号回执详情：核对本次实际采用的定位、部署期与坐标快照。"""
    receipt = _require("signal_receipt", receipt_id)
    location = store.find("location_record", receipt.get("关联位置记录")) \
        if receipt.get("关联位置记录") else None
    deployment = store.find("device_deployment", receipt.get("关联部署期")) \
        if receipt.get("关联部署期") else None
    return {
        "receipt": receipt,
        "location": location,
        "deployment": deployment,
        "snapshot_differs": bool(
            location and receipt.get("坐标快照_经纬度")
            and location.get("经纬度") != receipt.get("坐标快照_经纬度")
        ),
    }
