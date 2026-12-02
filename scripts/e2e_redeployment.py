"""端到端场景验证：回收→再部署→补传中断重试→归属核实→标记正常回执→到场复核→坐标纠正。

运行：WORKBENCH_DB=/tmp/e2e_redeploy.sqlite3 .venv/bin/python -I /workspace/scripts/e2e_redeployment.py
脚本会自行拉起一个 uvicorn 进程（stdlib 实现，无需 httpx）。
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DB_PATH = os.environ.get("WORKBENCH_DB", "/tmp/e2e_redeploy.sqlite3")
# 测试进程内也会直接引用 app.services，必须在导入 app 之前固定数据库路径，
# 否则进程内服务读到默认库，与子进程服务的数据不一致。
os.environ["WORKBENCH_DB"] = DB_PATH
PORT = int(os.environ.get("E2E_PORT", "8123"))
BASE = f"http://127.0.0.1:{PORT}"
if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

env = dict(os.environ, WORKBENCH_DB=DB_PATH)
server = subprocess.Popen(
    ["/workspace/backend/.venv/bin/uvicorn", "app.main:app",
     "--host", "127.0.0.1", "--port", str(PORT)],
    cwd="/workspace/backend", env=env,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
)

FAILURES: list[str] = []


def request(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode())


for _ in range(50):
    try:
        request("GET", "/api/health")
        break
    except Exception:
        time.sleep(0.2)
else:
    print(server.stdout.read())
    sys.exit("后端未启动")


def check(name: str, cond: bool, detail: str = "") -> None:
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name} {detail}")
    if not cond:
        FAILURES.append(name)


def action(module: str, entry_id: int, act: str, context: dict | None = None):
    payload = {"action": act}
    if context:
        payload["context"] = context
    body = request("POST", f"/api/{module}/{entry_id}/actions", payload)
    print(f"  -> {module}/{entry_id} {act}: ok={body['ok']} msg={body['message']}")
    return body


def find_device(code: str) -> dict:
    query = urllib.parse.urlencode({"设备编号": code})
    items = request("GET", f"/api/tracking_device?{query}")["items"]
    return items[0]


try:
    # ── 0. 初始状态：GPS-CLA-001 第一轮部署，已有3条旧定位（L1-L3，部署期1） ──
    device = find_device("GPS-CLA-001")
    check("初始设备为已部署", device["status"] == "已部署", device["status"])
    old_locs = request("GET", "/api/location_record?" + urllib.parse.urlencode({"设备编号": "GPS-CLA-001", "size": 200}))["items"]
    check("首轮已有3条历史定位", len(old_locs) == 3, str(len(old_locs)))
    check("历史定位关联部署期1", all(r["关联部署期"] == 1 for r in old_locs))

    # ── 1. 回收设备，部署期1结束，历史轨迹仍能按原部署期查到 ──
    body = action("tracking_device", device["id"], "回收设备")
    check("回收成功", body["ok"], body["message"])
    device = find_device("GPS-CLA-001")
    check("设备状态已回收", device["status"] == "已回收")
    check("回收后当前部署期清空", device["当前部署期"] is None)
    d1 = request("GET", "/api/device_deployment/1")
    check("部署期1已结束", d1["status"] == "已结束", d1["status"])
    history = [r for r in request("GET", "/api/location_record?" + urllib.parse.urlencode({"设备编号": "GPS-CLA-001", "size": 200}))["items"]
               if r["关联部署期"] == 1]
    check("历史轨迹仍按原部署期可查", len(history) == 3)

    # ── 2. 再次确认部署，开立第2轮部署期；新一轮还没定位 ──
    body = action("tracking_device", device["id"], "确认部署")
    check("再部署成功", body["ok"], body["message"])
    device = find_device("GPS-CLA-001")
    check("再部署后状态为已部署", device["status"] == "已部署")
    check("部署轮次变为2", device["部署轮次"] == 2, str(device["部署轮次"]))
    new_dep_id = device["当前部署期"]
    check("新部署期已开立且不同于旧期", bool(new_dep_id) and new_dep_id != 1, str(new_dep_id))
    d2 = request("GET", f"/api/device_deployment/{new_dep_id}")
    check("新部署期编号为R2", d2["部署期编号"] == "DP-GPS-CLA-001-R2", d2["部署期编号"])

    # ── 3. 关键修复：没有本轮定位时，标记正常必须被拒绝（旧报文不能让新一轮变正常） ──
    body = action("tracking_device", device["id"], "标记正常")
    check("无本轮定位时标记正常被拒绝", not body["ok"], body["message"])
    device = find_device("GPS-CLA-001")
    check("设备仍是已部署，未被误判", device["status"] == "已部署", device["status"])

    # ── 4. 现场补传 L17、L18（同一分钟，各有原始报文编号），首次只收到L17响应，随后重试两条 ──
    base = {
        "设备编号": "GPS-CLA-001",
        "海拔高度": "4880m",
        "移动速度": "1.2km/h",
        "温度读数": "-6°C",
        "记录时间": "2026-11-20 09:12:00",
        "数据来源": "现场补传",
    }
    r17_first = request("POST", "/api/redeployment/locations/retransmit", {
        **base, "原始报文编号": "MSG-L17", "经纬度": "34.55°N,92.40°E",
        "定位精度": "分区级", "备注说明": "L17仅准确到一般巡护分区",
    })
    check("L17首次补传接收", r17_first["ok"], r17_first["message"])
    l17_id = r17_first["entry"]["id"]
    # L18 响应中断：发端再次递交两条（L17重复、L18首次到达）
    r17_retry = request("POST", "/api/redeployment/locations/retransmit", {
        **base, "原始报文编号": "MSG-L17", "经纬度": "34.55°N,92.40°E",
        "定位精度": "分区级",
    })
    check("L17重复递交幂等不新增", r17_retry["ok"] and r17_retry["entry"]["id"] == l17_id, r17_retry["message"])
    check("L17补传次数记为1", r17_retry["entry"]["补传次数"] == 1, str(r17_retry["entry"]["补传次数"]))
    r18 = request("POST", "/api/redeployment/locations/retransmit", {
        **base, "原始报文编号": "MSG-L18", "经纬度": "34.5531°N,92.4072°E",
        "记录时间": "2026-11-20 09:12:40",
        "定位精度": "点位级", "备注说明": "L18原始定位来源更精确，可核定具体点位",
    })
    check("L18补传接收且独立成条", r18["ok"] and r18["entry"]["id"] != l17_id, r18["message"])
    l18_id = r18["entry"]["id"]

    all_locs = request("GET", "/api/location_record?" + urllib.parse.urlencode({"设备编号": "GPS-CLA-001", "size": 200}))["items"]
    check("同设备定位总数为5（旧3+新2，重复L17只计一条）", len(all_locs) == 5, str(len(all_locs)))

    # ── 5. 归属未核清的交界定位不能让设备提前变成信号正常 ──
    body = action("tracking_device", device["id"], "标记正常")
    check("归属待核实时标记正常被拒绝", not body["ok"], body["message"])
    wb = request("GET", f"/api/redeployment/devices/{device['id']}/workbench")
    check("工作台列出2条本轮处理进度", len(wb["current_round_locations"]) == 2,
          str(len(wb["current_round_locations"])))
    check("工作台显示2条待核实归属", wb["pending_attribution_ids"] == sorted([l17_id, l18_id]),
          str(wb["pending_attribution_ids"]))
    check("进度含可补交凭据入口", all(p["可补交凭据"] for p in wb["current_round_locations"]))

    # ── 6. 两窗分别核实 L17、L18 都属于本轮 ──
    b17 = action("location_record", l17_id, "核实为本轮")
    b18 = action("location_record", l18_id, "核实为本轮")
    check("L17核实本轮成功", b17["ok"] and b17["entry"]["归属核实状态"] == "已核实-本轮")
    check("L18核实本轮成功", b18["ok"] and b18["entry"]["归属核实状态"] == "已核实-本轮")

    # ── 7. 多条合格定位时，一次标记正常只能取一条，必须明确选择 ──
    body = action("tracking_device", device["id"], "标记正常")
    check("多条合格定位未指定时拒绝标记", not body["ok"], body["message"])

    # ── 8. 值班员在位置记录详情页核对后到的采集凭据（中断后继续补交，重试幂等） ──
    detail17 = request("GET", f"/api/redeployment/locations/{l17_id}")
    check("详情页可查归属选项与证据", {"location", "deployment", "receipts"}.issubset(detail17.keys()))
    check("L17已有原始报文证据", any("原始报文" in e for e in detail17["location"]["证据列表"]))
    cred = request("POST", f"/api/redeployment/locations/{l17_id}/credential", {
        "采集凭据编号": "EVD-L17-01", "采集凭据": "现场巡护分区签到表照片",
        "定位精度": "分区级", "备注说明": "分区巡查凭据",
    })
    check("L17采集凭据补交成功", cred["ok"], cred["message"])
    cred_retry = request("POST", f"/api/redeployment/locations/{l17_id}/credential", {
        "采集凭据编号": "EVD-L17-01", "采集凭据": "现场巡护分区签到表照片",
    })
    check("凭据中断重试幂等", cred_retry["ok"] and cred_retry["message"].startswith("采集凭据「EVD-L17-01」已存在"),
          cred_retry["message"])
    detail17 = request("GET", f"/api/redeployment/locations/{l17_id}")
    check("L17留存两份有效证据（报文+凭据）", len(detail17["location"]["证据列表"]) >= 2,
          str(detail17["location"]["证据列表"]))
    cred18 = request("POST", f"/api/redeployment/locations/{l18_id}/credential", {
        "采集凭据编号": "EVD-L18-01", "采集凭据": "手持GPS打点原始文件+现场照片",
        "定位精度": "点位级",
    })
    check("L18采集凭据补交成功", cred18["ok"], cred18["message"])
    detail18 = request("GET", f"/api/redeployment/locations/{l18_id}")
    check("L18同样两份有效证据", len(detail18["location"]["证据列表"]) >= 2)
    check("L18为点位级精度", detail18["location"]["定位精度"] == "点位级")

    # ── 9. L17先完成现场核实：用L17标记正常，回执注明本轮实际采用L17 ──
    body = action("tracking_device", device["id"], "标记正常", {"location_id": l17_id, "operator": "值班员甲"})
    check("凭L17标记正常成功", body["ok"], body["message"])
    check("回执信息注明采用L17", f"L{l17_id}" in body["message"] and "MSG-L17" in body["message"], body["message"])
    device = find_device("GPS-CLA-001")
    check("设备变为信号正常", device["status"] == "信号正常", device["status"])
    receipts = request("GET", "/api/signal_receipt?size=200")["items"]
    check("生成1条信号回执", len(receipts) == 1, str(len(receipts)))
    rc1 = receipts[0]
    check("回执关联部署期2", rc1["关联部署期"] == new_dep_id)
    check("回执采用L17", rc1["关联位置记录"] == l17_id and rc1["原始报文编号"] == "MSG-L17")
    check("回执精度为分区级", rc1["定位精度"] == "分区级", rc1["定位精度"])
    rc_detail = request("GET", f"/api/redeployment/receipts/{rc1['id']}")
    check("回执详情能打开位置记录与部署期",
          rc_detail["location"]["id"] == l17_id and rc_detail["deployment"]["id"] == new_dep_id)

    # ── 10. 到场复核：分区凭据可办分区复核，不能办逐点确认 ──
    rv = action("signal_receipt", rc1["id"], "分区复核")
    check("分区级回执可办分区复核", rv["ok"], rv["message"])
    rv = action("signal_receipt", rc1["id"], "逐点确认")
    check("分区级回执不能办逐点确认", not rv["ok"], rv["message"])

    # ── 11. L18随后也核为同次部署且为点位级：凭L18增补点位回执并办理逐点确认 ──
    sys.path.insert(0, "/workspace/backend")
    from app.services.tracking_device import TrackingDeviceService

    svc = TrackingDeviceService()
    eligible = svc._eligible_locations("GPS-CLA-001", new_dep_id)
    check("本轮合格定位含L17与L18", {r["id"] for r in eligible} == {l17_id, l18_id},
          str([r["id"] for r in eligible]))

    body = action("tracking_device", device["id"], "标记正常")
    check("增补回执未指定定位时被拦截", not body["ok"], body["message"])
    body = action("tracking_device", device["id"], "标记正常", {"location_id": l17_id})
    check("L17重复出回执被拦截", not body["ok"], body["message"])
    body = action("tracking_device", device["id"], "标记正常", {"location_id": l18_id, "operator": "值班员乙"})
    check("凭L18增补回执成功", body["ok"], body["message"])
    device = find_device("GPS-CLA-001")
    check("设备保持信号正常", device["status"] == "信号正常", device["status"])
    receipts = request("GET", "/api/signal_receipt?size=200")["items"]
    check("共生成2条信号回执", len(receipts) == 2, str(len(receipts)))
    rc2 = next(r for r in receipts if r["关联位置记录"] == l18_id)
    check("第二张回执采用L18且点位级", rc2["原始报文编号"] == "MSG-L18" and rc2["定位精度"] == "点位级")
    rv = action("signal_receipt", rc2["id"], "逐点确认")
    check("点位级回执可办逐点确认", rv["ok"] and rv["entry"]["status"] == "点位复核", rv["message"])
    for lid, label in ((l17_id, "L17"), (l18_id, "L18")):
        evid = request("GET", f"/api/redeployment/locations/{lid}")["location"]["证据列表"]
        check(f"{label}位置记录留存两份有效证据",
              any("原始报文" in e for e in evid) and any("采集凭据" in e for e in evid), str(evid))

    # ── 12. 纠正L17坐标后，回原回执仍能查到当时采用的位置（快照） ──
    old_coord = rc1["坐标快照_经纬度"]
    corr = request("POST", f"/api/redeployment/locations/{l17_id}/correct-coordinate", {
        "新经纬度": "34.5600°N,92.4100°E", "纠正说明": "现场复测修正",
    })
    check("坐标纠正成功", corr["ok"], corr["message"])
    rc_detail_after = request("GET", f"/api/redeployment/receipts/{rc1['id']}")
    check("回执保留采用时坐标快照", rc_detail_after["receipt"]["坐标快照_经纬度"] == old_coord)
    check("系统识别快照与当前坐标不一致", rc_detail_after["snapshot_differs"] is True)
    check("位置记录保留更正历史", len(rc_detail_after["location"]["坐标更正记录"]) == 1)
    loc17_now = request("GET", f"/api/redeployment/locations/{l17_id}")["location"]
    check("位置记录当前坐标为新值", loc17_now["经纬度"] == "34.5600°N,92.4100°E")

    # ── 13. 上一轮定位即使设备号相同，也绝不可用于新一轮标记 ──
    r_old = request("POST", "/api/redeployment/locations/retransmit", {
        **base, "原始报文编号": "MSG-OLD-X1", "经纬度": "34.00°N,92.00°E",
        "记录时间": "2026-11-20 09:12:50", "定位精度": "点位级",
    })
    old_id = r_old["entry"]["id"]
    action("location_record", old_id, "核实为上一轮")
    eligible_after = svc._eligible_locations("GPS-CLA-001", new_dep_id)
    check("核实为上一轮的定位不进入本轮合格集", old_id not in {r["id"] for r in eligible_after})

    print()
    if FAILURES:
        print(f"❌ {len(FAILURES)} 项失败：{FAILURES}")
        sys.exit(1)
    print("✅ 全部场景验证通过")
finally:
    server.send_signal(signal.SIGINT)
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
