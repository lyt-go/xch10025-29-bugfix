"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 附加上下文，例如标记正常时指定本次实际采用的位置记录ID、操作人
    context: dict[str, Any] = Field(default_factory=dict)


class RetransmitPayload(BaseModel):
    """现场补传定位报文（可在响应中断后重复递交，按原始报文编号幂等去重）。"""
    设备编号: str
    原始报文编号: str
    经纬度: str
    海拔高度: str = ""
    移动速度: str = "0km/h"
    温度读数: str = ""
    记录时间: str = ""
    数据来源: str = "现场补传"
    定位精度: str = "分区级"
    备注说明: str = ""


class CredentialPayload(BaseModel):
    """位置记录的现场采集凭据（补交采集凭据，中断重试同样幂等）。"""
    采集凭据编号: str
    采集凭据: str
    定位精度: str | None = None
    备注说明: str | None = None


class CoordinateCorrectionPayload(BaseModel):
    """纠正某条位置记录的坐标，回执保存的采用坐标快照不受影响。"""
    新经纬度: str
    纠正说明: str = ""
