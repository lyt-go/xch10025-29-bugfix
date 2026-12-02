"""位置记录领域服务：设备→位置数据，是L1链中间节点，清洗后供迁徙路线绘制和数据分析使用。
跨模块约束：设备编号→tracking_device(设备编号，已部署/信号正常)。

重部署修复：位置记录必须能关联到具体部署期。
- 现场补传报文带原始报文编号，按「设备编号+原始报文编号」幂等去重，
  补传中断后再次递交不会产生重复定位；
- 交界定位先进入「待核实归属」，经两窗核实后才能核为本轮/上一轮，
  归属未核清的定位不能作为本轮信号正常的回执依据；
- 采集凭据（现场补证）可在中断后继续补交，与原始报文共同构成两份有效证据。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

ATTRIBUTION_PENDING = "待核实归属"
ATTRIBUTION_CURRENT = "已核实-本轮"
ATTRIBUTION_PREVIOUS = "已核实-上一轮"
ATTRIBUTION_STATES = (ATTRIBUTION_PENDING, ATTRIBUTION_CURRENT, ATTRIBUTION_PREVIOUS)
PRECISION_LEVELS = ("分区级", "点位级")


class LocationRecordService(BaseModuleService):
    MODULE = "location_record"
    ENTITY = "位置数据"
    LIST_FIELDS = [
        "设备编号", "经纬度", "海拔高度", "移动速度", "温度读数", "记录时间",
        "数据来源", "备注说明", "原始报文编号", "关联部署期", "归属核实状态",
        "定位精度", "采集凭据编号",
    ]
    REQUIRED_FIELDS = ["设备编号", "经纬度", "海拔高度"]
    STATUS_ORDER = ["已接收", "已清洗", "已标注", "异常数据"]
    ACTION_RULES = {
        "清洗数据": "已清洗", "标注异常": "已标注", "重采样数据": "异常数据",
        "核实为本轮": "已清洗", "核实为上一轮": "已清洗",
    }
    NEGATIVE_ACTIONS = ["重采样数据"]

    CROSS_VALIDATE = {
        "设备编号": ("tracking_device", "设备编号", ["已部署", "信号正常"]),
    }

    def _run_action(self, entry_id: int, action: str):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        dev_code = str(entry.get("设备编号", ""))
        speed_raw = str(entry.get("移动速度", "0")).replace("km/h", "").strip()

        if action == "清洗数据":
            # 速度合理性检查
            try:
                speed_val = float(speed_raw)
            except ValueError:
                entry["status"] = "异常数据"
                entry["pending"] = False
                entry["abnormal"] = True
                return entry, "移动速度格式异常，已自动标记为异常数据"
            if speed_val > 80:
                return None, f"移动速度{speed_val}km/h异常（超过80km/h），请标注异常或人工核验后重新清洗"
            if speed_val < 0:
                return None, f"移动速度{speed_val}km/h为负值异常，请检查数据源"

        if action == "标注异常":
            if not str(entry.get("备注说明", "")).strip():
                return None, "标注异常时必须填写异常说明到备注字段"

        if action == "重采样数据":
            # 重采样归为异常数据
            entry["abnormal"] = True
            entry["pending"] = False

        if action == "核实为本轮":
            device = next(
                (d for d in store.rows("tracking_device")
                 if str(d.get("设备编号", "")) == dev_code),
                None,
            )
            if device is None or not device.get("当前部署期"):
                return None, f"设备{dev_code}当前没有进行中的部署期，无法核实为本轮定位"
            deployment = next(
                (d for d in store.rows("device_deployment")
                 if d.get("id") == device.get("当前部署期") and d.get("status") == "进行中"),
                None,
            )
            if deployment is None:
                return None, f"设备{dev_code}当前部署期已结束，无法核实为本轮定位"
            entry["关联部署期"] = deployment["id"]
            entry["归属核实状态"] = ATTRIBUTION_CURRENT
            entry.setdefault("证据列表", [])
            evidence = f"归属核实:第{deployment.get('部署轮次')}轮部署期{deployment.get('部署期编号')}"
            if evidence not in entry["证据列表"]:
                entry["证据列表"].append(evidence)
            return entry, (
                f"位置记录L{entry_id}已核实属于本轮部署期「{deployment.get('部署期编号')}」，"
                "可作为本轮信号正常的候选回执依据"
            )

        if action == "核实为上一轮":
            device = next(
                (d for d in store.rows("tracking_device")
                 if str(d.get("设备编号", "")) == dev_code),
                None,
            )
            previous = [
                d for d in store.rows("device_deployment")
                if str(d.get("设备编号", "")) == dev_code and d.get("status") == "已结束"
            ]
            if not previous:
                return None, f"设备{dev_code}没有已结束的历史部署期，无法核实为上一轮定位"
            deployment = previous[-1]
            entry["关联部署期"] = deployment["id"]
            entry["归属核实状态"] = ATTRIBUTION_PREVIOUS
            entry.setdefault("证据列表", [])
            evidence = f"归属核实:历史部署期{deployment.get('部署期编号')}"
            if evidence not in entry["证据列表"]:
                entry["证据列表"].append(evidence)
            return entry, (
                f"位置记录L{entry_id}已核实属于上一轮部署期「{deployment.get('部署期编号')}」，"
                "仅可在历史轨迹中按该部署期查询，不能用于本轮标记正常"
            )

        entry["status"] = target
        entry["pending"] = target not in ("已标注", "异常数据")
        return entry, f"{self.ENTITY}已{action}"

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing
        validation_errors = self._run_cross_validation(values)
        if validation_errors:
            return None, validation_errors

        dev_code = str(values.get("设备编号", "")).strip()
        message_no = str(values.get("原始报文编号", "")).strip()
        rows = store.rows(self.MODULE)

        # 补传幂等：同设备同原始报文编号视为同一条报文，中断重递交只更新不新增
        if message_no:
            duplicate = next(
                (r for r in rows
                 if str(r.get("设备编号", "")) == dev_code
                 and str(r.get("原始报文编号", "")) == message_no),
                None,
            )
            if duplicate is not None:
                retry = int(duplicate.get("补传次数") or 0) + 1
                duplicate["补传次数"] = retry
                duplicate.setdefault("证据列表", [])
                note = f"补传重试{retry}次:{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                if note not in duplicate["证据列表"]:
                    duplicate["证据列表"].append(note)
                return duplicate, []

        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False

        device = next(
            (d for d in store.rows("tracking_device")
             if str(d.get("设备编号", "")) == dev_code),
            None,
        )
        active_deployment = None
        if device and device.get("当前部署期"):
            active_deployment = next(
                (d for d in store.rows("device_deployment")
                 if d.get("id") == device.get("当前部署期") and d.get("status") == "进行中"),
                None,
            )

        entry["证据列表"] = [f"原始报文:{message_no}"] if message_no else []
        entry["坐标更正记录"] = []
        entry["补传次数"] = 0
        entry["采集凭据"] = str(values.get("采集凭据", "")).strip()
        entry["采集凭据编号"] = str(values.get("采集凭据编号", "")).strip()
        if entry["采集凭据编号"]:
            entry["证据列表"].append(f"采集凭据:{entry['采集凭据编号']}")
        precision = str(values.get("定位精度", "")).strip()
        entry["定位精度"] = precision if precision in PRECISION_LEVELS else "分区级"

        if message_no:
            # 现场补传报文（尤其两轮部署交界）：归属先挂起，核实前不得用于本轮标记正常
            entry["关联部署期"] = active_deployment["id"] if active_deployment else None
            entry["归属核实状态"] = ATTRIBUTION_PENDING
        elif active_deployment is not None:
            # 系统实时下行数据：直接归属当前部署期
            entry["关联部署期"] = active_deployment["id"]
            entry["归属核实状态"] = ATTRIBUTION_CURRENT
            entry["证据列表"].append(
                f"归属核实:第{active_deployment.get('部署轮次')}轮部署期{active_deployment.get('部署期编号')}"
            )
        else:
            entry["关联部署期"] = None
            entry["归属核实状态"] = ATTRIBUTION_PENDING

        rows.append(entry)
        return entry, []
