# 野生动物追踪与研究系统

生态学家、野外考察队员和数据分析师共同追踪野生动物活动轨迹，记录行为观测数据，分析种群迁徙规律后按研究周期汇总报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/RedeploymentWorkbench.vue 重部署信号核验专项工作台
│   ├── src/data/modules.ts              20个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/redeployment.py 回收再部署/补传/凭据/回执专项接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 物种登记 | `species_register` | 物种档案 | 物种名称、保护等级、分布区域 |
| 追踪设备 | `tracking_device` | 设备档案 | 设备编号、设备类型、佩戴对象 |
| 设备部署期 | `device_deployment` | 部署期记录 | 部署期编号、设备编号、部署轮次 |
| 位置记录 | `location_record` | 位置数据 | 设备编号、原始报文编号、关联部署期、归属核实状态、定位精度 |
| 信号回执 | `signal_receipt` | 信号回执 | 回执编号、部署期编号、采用定位、定位精度、坐标快照 |
| 行为观测 | `behavior_observe` | 观测记录 | 观测对象、行为类型、起止时间 |
| 栖息地调查 | `habitat_survey` | 调查数据 | 调查区域、植被类型、水源距离 |
| 种群普查 | `population_census` | 普查记录 | 普查区域、目标物种、调查方法 |
| 迁徙路线 | `migration_track` | 迁徙路径 | 追踪个体、起点区域、途经区域 |
| 救护记录 | `rescue_record` | 救护档案 | 救护对象、发现地点、伤病情況 |
| 遗传样本 | `genetic_sample` | 样本档案 | 样本编号、来源个体、样本类型 |
| 巡护记录 | `patrol_record` | 巡护日志 | 巡护路线、巡护人员、发现情况 |
| 影像档案 | `photo_archive` | 影像记录 | 拍摄对象、拍摄地点、影像类型 |
| 研究成果 | `research_output` | 研究产出 | 成果标题、研究主题、作者团队 |
| 威胁评估 | `threat_assessment` | 评估报告 | 评估对象、威胁类别、威胁程度 |
| 装备管理 | `equipment_mgmt` | 装备档案 | 装备名称、装备类型、购入日期 |
| 公众宣教 | `public_education` | 宣教资料 | 资料名称、宣教主题、目标受众 |
| 合作项目 | `cooperation_project` | 项目档案 | 项目名称、合作机构、项目周期 |
| 数据分析 | `data_analysis` | 分析记录 | 分析主题、数据来源、分析方法 |
| 年度总结 | `annual_summary` | 总结报告 | 报告年份、覆盖物种、主要发现 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 回收再部署的信号核验（防误判）

设备按设备编号管理，但**信号校验不再只按设备编号**：

1. 每次「确认部署」自动开立一条 `device_deployment` 部署期（回收即结束，再部署开新一轮）。
2. 位置记录带 `原始报文编号`、`关联部署期`、`归属核实状态`、`定位精度`：
   - 现场补传报文按「设备编号+原始报文编号」幂等去重，响应中断后重试不产生重复定位，
     同一分钟不同报文（如 L17、L18）各自独立成条；
   - 两轮部署交界的补传先进入「待核实归属」，核实为本轮/上一轮后才挂到对应部署期，
     归属未核清不能让设备标记为信号正常。
3. 「标记正常」只能采用**当前部署期内、归属本轮、非异常且带证据**的一条定位，并生成
   `signal_receipt` 回执，固化部署期、采用的位置记录/报文与**采用时坐标快照**。
   上一轮留存定位无法让新一轮提前变正常；历史轨迹仍可按原部署期查询。
4. 采集凭据可在补传中断后继续补交（幂等），与原始报文共同构成两份有效证据。
5. 回执按精度办理到场复核：分区级只能办分区复核，逐点确认必须用点位级回执；
   事后纠正位置坐标不影响回执保存的历史快照。

专项操作集中在前端「重部署信号核验」工作台（`/redeployment`）与后端
`/api/redeployment/*` 接口；端到端场景脚本见 `scripts/e2e_redeployment.py`。
