"""设备部署期领域服务。

同一台追踪设备回收后再次确认部署会开启一条新的部署期记录；
位置记录通过「关联部署期」挂到具体部署期上，信号校验只能取本轮部署期内、
归属已核为本轮的定位，从根上杜绝上一轮留存位置把新一轮误判为信号正常。
历史轨迹仍可按原部署期逐期查询。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DeviceDeploymentService(BaseModuleService):
    MODULE = "device_deployment"
    ENTITY = "设备部署期"
    LIST_FIELDS = [
        "部署期编号", "设备编号", "部署轮次", "部署日期",
        "部署开始时间", "部署结束时间", "负责人", "备注说明",
    ]
    REQUIRED_FIELDS = ["部署期编号", "设备编号", "部署轮次", "部署开始时间"]
    STATUS_ORDER = ["进行中", "已结束"]
    ACTION_RULES = {"结束部署期": "已结束"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action == "结束部署期" and not entry.get("部署结束时间"):
            return None, "请先登记回收时间再结束部署期"
        entry["status"] = target
        entry["pending"] = False
        return entry, f"{self.ENTITY}已{action}"

    def _create_entry(self, values):
        # 部署期由「确认部署」动作在设备服务内统一开立，不开放手工登记，
        # 避免出现没有对应设备动作的孤立部署期。
        return None, ["设备部署期由追踪设备的「确认部署」动作自动开立，不支持手工登记"]
