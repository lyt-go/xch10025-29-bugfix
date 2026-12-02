"""信号回执领域服务。

值班员核对本轮定位证据后把设备「标记正常」时生成一条回执，回执固化：
- 所属部署期（哪一轮部署）
- 实际采用的位置记录与原始报文编号
- 采用时的坐标快照（之后位置坐标被纠正，回执仍能查到当时采用的位置）
- 定位精度：分区级只够分区巡查/分区复核；点位级才能办逐点确认。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store

# 复核动作对定位精度的准入：逐点确认必须有点位级有效回执。
REVIEW_PRECISION_RULES = {
    "分区复核": ("分区级", "点位级"),
    "逐点确认": ("点位级",),
}


class SignalReceiptService(BaseModuleService):
    MODULE = "signal_receipt"
    ENTITY = "信号回执"
    LIST_FIELDS = [
        "回执编号", "设备编号", "部署期编号", "部署轮次", "位置记录ID",
        "原始报文编号", "定位精度", "采用坐标", "复核状态", "确认人", "确认时间",
    ]
    REQUIRED_FIELDS = ["回执编号", "设备编号", "部署期编号", "位置记录ID"]
    STATUS_ORDER = ["待复核", "分区复核", "点位复核", "已归档"]
    ACTION_RULES = {"分区复核": "分区复核", "逐点确认": "点位复核", "归档回执": "已归档"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action in REVIEW_PRECISION_RULES:
            precision = str(entry.get("定位精度", ""))
            allowed = REVIEW_PRECISION_RULES[action]
            if precision not in allowed:
                if action == "逐点确认":
                    return None, (
                        f"回执{entry.get('回执编号')}采用的定位精度为「{precision}」，"
                        "不能办理逐点确认；请改用记录了点位精度的有效回执"
                    )
                return None, f"回执定位精度「{precision}」不满足{action}要求"
        entry["status"] = target
        entry["pending"] = target == "待复核"
        return entry, f"{self.ENTITY}已{action}"

    def _create_entry(self, values):
        # 回执只能由追踪设备「标记正常」动作在校验通过后生成。
        return None, ["信号回执由追踪设备的「标记正常」动作核验定位证据后自动生成，不支持手工登记"]

    # ── 供设备服务调用的只读查询 ──
    def receipts_for_deployment(self, deployment_id: int) -> list[dict]:
        return [
            row for row in store.rows(self.MODULE)
            if row.get("关联部署期") == deployment_id
        ]
