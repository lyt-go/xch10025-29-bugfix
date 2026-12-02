"""追踪设备领域服务：设备必须绑定已登记物种，部署后向位置记录提供数据，是L1链和L4链的关键节点。
跨模块约束：佩戴对象→species_register(物种名称)，部署需装备管理确认。

重部署信号校验修复要点：
- 每次「确认部署」开立一条设备部署期（device_deployment），回收时结束该部署期；
- 「标记正常」只能采用关联到当前部署期、且归属已核实为本轮的定位，
  上一轮留存的定位（含设备编号相同的旧报文）不再能让新一轮提前变成信号正常；
- 标记正常生成信号回执（signal_receipt），固化部署期、实际采用的定位及坐标快照。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 归属已核实为本轮、且可作为本轮信号回执依据的定位状态
ATTRIBUTION_CURRENT = "已核实-本轮"


class TrackingDeviceService(BaseModuleService):
    MODULE = "tracking_device"
    ENTITY = "设备档案"
    LIST_FIELDS = ["设备编号", "设备类型", "佩戴对象", "信号频率", "电池续航", "部署日期", "负责人", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "佩戴对象"]
    STATUS_ORDER = ["待部署", "已部署", "信号正常", "已回收"]
    ACTION_RULES = {"确认部署": "已部署", "标记正常": "信号正常", "回收设备": "已回收"}
    NEGATIVE_ACTIONS = []

    CROSS_VALIDATE = {
        "佩戴对象": ("species_register", "物种名称", ["已入库", "已更新", "已存档"]),
    }

    # ── 跨模块写操作需要分别进入各自模块的事务，这里整体重写动作入口 ──
    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        context = context or {}
        if action == "确认部署":
            return self._confirm_deployment(entry_id)
        if action == "回收设备":
            return self._recycle_device(entry_id)
        if action == "标记正常":
            return self._mark_signal_normal(entry_id, context)
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action)

    # ── 部署期与定位证据辅助 ──
    @staticmethod
    def _active_deployment(entry: dict) -> dict | None:
        deployment_id = entry.get("当前部署期")
        if not deployment_id:
            return None
        return next(
            (d for d in store.rows("device_deployment")
             if d.get("id") == deployment_id and d.get("status") == "进行中"),
            None,
        )

    @staticmethod
    def _eligible_locations(dev_code: str, deployment_id: int) -> list[dict]:
        """本轮部署期内可作为信号正常回执依据的定位：
        关联当前部署期 + 归属核实为本轮 + 非异常数据 + 至少留存一份证据。"""
        return [
            r for r in store.rows("location_record")
            if str(r.get("设备编号", "")) == dev_code
            and r.get("关联部署期") == deployment_id
            and r.get("归属核实状态") == ATTRIBUTION_CURRENT
            and r.get("status") != "异常数据"
            and list(r.get("证据列表") or [])
        ]

    def _confirm_deployment(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            if entry.get("status") not in ("待部署", "已回收"):
                return None, f"设备当前状态为「{entry.get('status')}」，仅待部署或已回收设备可以确认部署"
            if not entry.get("部署日期"):
                return None, "请先填写部署日期再确认部署"
            # 验证佩戴对象物种状态
            species = str(entry.get("备注说明", ""))
            for prefix in ("归约物种:", "归约物种："):
                if prefix in species:
                    sp = species.split(prefix)[-1].split(";")[0].split("，")[0].strip()
                    species_rows = self.find_module_entities("species_register", "物种名称", sp)
                    if not species_rows:
                        return None, f"物种「{sp}」未在物种登记中找到，请先登记物种"
                    if species_rows[0].get("status") == "已存档":
                        return None, f"物种「{sp}」已存档，不允许部署新设备"
                    break
            # 同设备不允许并存两个进行中的部署期
            dev_code = str(entry.get("设备编号", ""))
            ongoing = [
                d for d in store.rows("device_deployment")
                if str(d.get("设备编号", "")) == dev_code and d.get("status") == "进行中"
            ]
            if ongoing:
                return None, f"设备{dev_code}部署期「{ongoing[0].get('部署期编号')}」尚未结束，请先回收设备"
            round_no = int(entry.get("部署轮次") or 0) + 1
            entry["_pending_round"] = round_no

        # 开立新部署期（独立事务，保证位置记录能关联到持久化后的部署期）
        with store.edit("device_deployment"):
            dev_rows = store.rows("device_deployment")
            entry = self.get_entry(entry_id)
            dev_code = str(entry.get("设备编号", ""))
            round_no = int(entry.pop("_pending_round", 0)) or 1
            deployment = {
                "id": max((int(r.get("id", 0)) for r in dev_rows), default=0) + 1,
                "status": "进行中", "pending": True, "abnormal": False,
                "部署期编号": f"DP-{dev_code}-R{round_no}",
                "设备编号": dev_code,
                "部署轮次": round_no,
                "部署日期": entry.get("部署日期", ""),
                "部署开始时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "部署结束时间": "",
                "负责人": entry.get("负责人", ""),
                "备注说明": f"第{round_no}轮部署（回收后再部署）" if round_no > 1 else f"第{round_no}轮部署",
            }
            dev_rows.append(deployment)
            deployment_id = deployment["id"]

        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            entry.pop("_pending_round", None)
            entry["status"] = "已部署"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["当前部署期"] = deployment_id
            entry["部署轮次"] = round_no
            return entry, (
                f"{self.ENTITY}已确认部署，第{round_no}轮部署期「DP-{dev_code}-R{round_no}」已开立；"
                "标记信号正常须核验本部署期内归属本轮的定位证据"
            )

    def _recycle_device(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            dev_code = str(entry.get("设备编号", ""))
            loc_rows = store.rows("location_record")
            abnormal = [r for r in loc_rows
                        if str(r.get("设备编号", "")) == dev_code and r.get("status") == "异常数据"]
            if abnormal:
                return None, f"设备{dev_code}仍有{len(abnormal)}条异常位置记录未处理，请先处理异常数据"
            deployment_id = entry.get("当前部署期")

        if deployment_id:
            with store.edit("device_deployment"):
                deployment = next(
                    (d for d in store.rows("device_deployment") if d.get("id") == deployment_id),
                    None,
                )
                if deployment and deployment.get("status") == "进行中":
                    deployment["status"] = "已结束"
                    deployment["pending"] = False
                    deployment["部署结束时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            entry["status"] = "已回收"
            entry["pending"] = False
            entry["abnormal"] = entry.get("电池续航", "") == "已耗尽"
            entry["当前部署期"] = None
            return entry, f"{self.ENTITY}已回收设备，本轮部署期已结束，历史轨迹仍可按原部署期查询"

    def _mark_signal_normal(
        self, entry_id: int, context: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            # 已部署设备首次标记正常；已信号正常设备允许凭后到的高精度合格定位增补回执
            appending = entry.get("status") == "信号正常"
            if entry.get("status") not in ("已部署", "信号正常"):
                return None, f"设备当前状态为「{entry.get('status')}」，仅已部署设备可以标记正常"
            deployment = self._active_deployment(entry)
            if deployment is None:
                return None, "设备缺少进行中的部署期，请先确认部署再标记信号正常"
            dev_code = str(entry.get("设备编号", ""))
            deployment_id = int(deployment["id"])
            eligible = self._eligible_locations(dev_code, deployment_id)
            if not eligible:
                return None, (
                    f"设备{dev_code}本轮部署期「{deployment['部署期编号']}」内，"
                    "尚无归属核实为本轮且带证据的有效定位；上一轮留存定位不能作为本轮信号正常依据，"
                    "请先在位置记录中补传并核实本轮定位证据"
                )
            existing_receipts = [
                rc for rc in store.rows("signal_receipt")
                if rc.get("关联部署期") == deployment_id
            ]
            used_location_ids = {rc.get("关联位置记录") for rc in existing_receipts}
            chosen_id = context.get("location_id")
            chosen = None
            if chosen_id is not None:
                try:
                    chosen_id = int(chosen_id)
                except (TypeError, ValueError):
                    return None, "指定的位置记录ID格式不正确"
                chosen = next((r for r in eligible if r.get("id") == chosen_id), None)
                if chosen is None:
                    return None, (
                        f"位置记录{chosen_id}不属于当前部署期「{deployment['部署期编号']}」、"
                        "归属未核实为本轮或证据不足，不能作为本次信号正常的回执依据"
                    )
                if chosen_id in used_location_ids:
                    return None, (
                        f"位置记录L{chosen_id}已在本部署期生成过回执，"
                        "同一部署期内每条定位只出一张回执"
                    )
            elif appending:
                return None, "增补回执必须明确指定本次采用的位置记录ID"
            elif len(eligible) == 1:
                chosen = eligible[0]
            else:
                ids = "、".join(f"L{r['id']}(报文{r.get('原始报文编号', '—')})" for r in eligible)
                return None, (
                    f"本轮已有{len(eligible)}条合格定位（{ids}），一次标记正常只能取一条作为回执依据，"
                    "请在标记正常对话框中明确选择本次实际采用的定位"
                )

        # 生成信号回执，固化当次实际采用的定位与坐标快照
        with store.edit("signal_receipt"):
            receipt_rows = store.rows("signal_receipt")
            entry = self.get_entry(entry_id)
            deployment = self._active_deployment(entry)
            chosen = store.find("location_record", int(chosen["id"]))
            dev_code = str(entry.get("设备编号", ""))
            round_no = int(deployment.get("部署轮次") or 0)
            seq = sum(1 for r in receipt_rows if r.get("关联部署期") == deployment["id"]) + 1
            receipt = {
                "id": max((int(r.get("id", 0)) for r in receipt_rows), default=0) + 1,
                "status": "待复核", "pending": True, "abnormal": False,
                "回执编号": f"RC-{dev_code}-R{round_no}-{seq:03d}",
                "设备编号": dev_code,
                "部署期编号": deployment.get("部署期编号", ""),
                "部署轮次": round_no,
                "位置记录ID": chosen.get("id"),
                "原始报文编号": chosen.get("原始报文编号", ""),
                "定位精度": chosen.get("定位精度", ""),
                "采用坐标": chosen.get("经纬度", ""),
                "复核状态": "待复核",
                "确认人": context.get("operator") or entry.get("负责人", ""),
                "确认时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                # 关联与快照字段
                "关联部署期": deployment["id"],
                "关联位置记录": chosen.get("id"),
                "坐标快照_经纬度": chosen.get("经纬度", ""),
                "坐标快照_海拔": chosen.get("海拔高度", ""),
                "坐标快照_记录时间": chosen.get("记录时间", ""),
                "采集凭据编号": chosen.get("采集凭据编号", ""),
                "备注说明": (
                    f"本轮回执实际采用位置记录L{chosen.get('id')}（报文{chosen.get('原始报文编号', '—')}）；"
                    f"定位精度{chosen.get('定位精度', '—')}"
                ),
            }
            receipt_rows.append(receipt)

        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            if appending:
                # 增补回执不改变设备状态，只补充本轮实际采用定位的证据
                return entry, (
                    f"增补回执{receipt['回执编号']}已生成：本轮采用位置记录"
                    f"L{receipt['关联位置记录']}（报文{receipt['原始报文编号']}，"
                    f"精度{receipt['定位精度']}），部署期{receipt['部署期编号']}；设备保持信号正常"
                )
            entry["status"] = "信号正常"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, (
                f"{self.ENTITY}已标记正常，回执{receipt['回执编号']}已生成："
                f"本轮采用位置记录L{receipt['关联位置记录']}（报文{receipt['原始报文编号']}，"
                f"精度{receipt['定位精度']}），部署期{receipt['部署期编号']}"
            )

    def _run_action(self, entry_id: int, action: str):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in ("信号正常", "已回收")
        entry["abnormal"] = target == "已回收" and entry.get("电池续航", "") == "已耗尽"
        return entry, f"{self.ENTITY}已{action}"

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing
        validation_errors = self._run_cross_validation(values)
        if validation_errors:
            return None, validation_errors

        dev_code = str(values.get("设备编号", "")).strip()
        existing = store.rows(self.MODULE)
        dup = [r for r in existing if str(r.get("设备编号", "")) == dev_code]
        if dup:
            return None, [f"设备编号「{dev_code}」已存在(记录ID:{dup[0]['id']})"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        entry["当前部署期"] = None
        entry["部署轮次"] = 0
        rows.append(entry)
        return entry, []
