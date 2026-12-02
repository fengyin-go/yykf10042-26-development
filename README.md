# 航标巡检调度中心

接收巡检任务请求，分配可过期的航道巡检租约并核对完成回执与设备状态上报。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              20个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/fault_workflow.py  故障闭环、联单与结案接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/fault_workflow.py  缺测回执、复测轮次与端口联单
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          持久化数据仓库与示例数据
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
| 航标登记 | `beacon` | 航标 | 航标编号、航标类型、安装位置 |
| 航段划分 | `waterway` | 航段 | 航段名称、起点坐标、终点坐标 |
| 巡检路线 | `route` | 巡检路线 | 路线名称、包含航段、巡检周期 |
| 巡检排期 | `schedule` | 巡检排期 | 计划日期、巡检路线、船员班组 |
| 船员档案 | `crew` | 船员 | 船员姓名、技术等级、证书编号 |
| 巡检报告 | `inspection` | 巡检报告 | 报告日期、巡检路线、巡检结果 |
| 维修记录 | `maintenance` | 维修记录 | 维修日期、维修内容、更换部件 |
| 故障上报 | `fault` | 故障上报 | 故障时间、故障现象、影响范围 |
| 备件管理 | `sparepart` | 备件 | 备件名称、规格型号、现有数量 |
| 气象记录 | `weather` | 气象记录 | 记录日期、风速风向、浪高等级 |
| 船舶轨迹 | `vessel` | 船舶轨迹 | 船舶名称、轨迹时间、途经航段 |
| 航行通告 | `notice` | 航行通告 | 通告编号、发布单位、发布时间 |
| 灯光检测 | `light` | 灯光检测 | 检测日期、光强读数、闪烁频率 |
| 电源状态 | `power` | 电源状态 | 航标编号、电池电压、太阳能板功率 |
| 信号测试 | `signal` | 信号测试 | 测试时间、信号频率、信号强度 |
| 浮标定位 | `position` | 浮标定位 | 浮标编号、当前经度、当前纬度 |
| 塔台巡检 | `tower` | 塔台巡检 | 塔台编号、结构评估、防腐状态 |
| 电池日志 | `battery` | 电池日志 | 电池编号、安装日期、预期寿命 |
| 太阳能板 | `panel` | 太阳能板 | 板体编号、额定功率、清洁日期 |
| 通信检查 | `commcheck` | 通信检查 | 检查时间、通信设备、信号质量、数据传输率 |

## 故障闭环（缺测待核 → 复测 → 结案）

故障上报确认后，由 `app/services/fault_workflow.py` 负责缺测待核回执、复测轮次、
端口联单和结案核验；`fault_closure` 是内部台账，不出现在工作台模块列表和概览里。

- 结案只采用**本次故障关联设备**在当前轮次的有效测量；C21 的误填读数即使先更正、
  后撤回，也只作为“原误填记录”留痕，不参与结案。
- 结案结论分列 **未测 / 缺测 / 未通过 / 作废**，三者不合并成一句话；没有有效补测
  依据时返回 `ok=false` 并列出仍缺的材料。
- 维保班的开工联和交回联只能通过联单接口登记；通信检查或故障上报的普通字段更新
  不会替代这两项现场动作。首轮已报合格但交回联未到时，结案受理为“待核”，
  端口是否仍被占用可用 `/api/fault-workflow/{id}/port` 查询。
- 一个端口同一时间只接一轮。接续接入（上一轮现场交回、交回联未回传）只允许一次；
  晚到的旧轮交回联只登记，不释放后续轮次仍在占用的端口。
- 结案在 `BEGIN IMMEDIATE` 事务内校验并写入；两个入口并发提交时只受理一笔。

主要接口（均以故障ID、登记编号或回执编号定位故障）：

```text
GET  /api/fault-workflow                      故障待办列表
GET  /api/fault-workflow/{fault}              回执、轮次、测量、端口、结案分项
GET  /api/fault-workflow/{fault}/port         端口占用查询
POST /api/fault-workflow/{fault}/retest       按缺测待核回执申请下一轮
POST /api/fault-workflow/{fault}/rounds/start-slip   登记维保班开工联
POST /api/fault-workflow/{fault}/rounds/return-slip  登记维保班交回联（可签收测量）
POST /api/fault-workflow/{fault}/close        提交结案
POST /api/fault-workflow/commcheck/{id}/amend 更正通信检查读数（保留更正记录）
```

故障上报的普通动作里也提供「提交结案」，走同一套核验，并把结果镜像回故障记录。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
