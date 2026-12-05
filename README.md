# 海洋牧场监测管理平台

养殖企业登记养殖区、记录水质检测与投喂数据，追踪鱼苗投放到收获的全周期。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/FryEntryView.vue       鱼苗入场按区核销专用工作台
│   ├── src/data/modules.ts              21个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/fry_entry.py 鱼苗入场核销工作流接口（/api/fry-entry）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/fry_entry.py 入场回执/点收/核销/撤销/改配领域服务
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存/SQLite 数据仓库与示例数据
├── backend/tests/test_fry_entry.py  鱼苗入场冲突场景与不变量测试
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
| 养殖区登记 | `aquafarm` | 养殖区 | 海域编号、养殖品种、投放密度 |
| 水质检测 | `water_test` | 水质记录 | 监测点位、pH值、溶解氧 |
| 投喂记录 | `feed_log` | 投喂批次 | 饲料类型、投喂量、投喂时间 |
| 鱼苗投放 | `fry_batch` | 鱼苗批次 | 鱼苗品种、投放数量、来源苗场 |
| 鱼苗入场核销 | `fry_entry` | 苗种入场回执 | 检疫编号、养殖区、申请/点收/核销尾数、检疫撤销与改配通知 |
| 收获批次 | `harvest` | 收获批次 | 收获日期、养殖区、出塘规格 |
| 设备维护 | `equip_maint` | 养殖设备 | 设备名称、安装位置、型号 |
| 疫病防治 | `disease_ctrl` | 防治记录 | 养殖区、病症描述、用药名称 |
| 环境观测 | `env_observe` | 环境数据 | 观测日期、气温、海风等级 |
| 人员排班 | `schedule` | 值班记录 | 值班日期、值班人员、负责区域 |
| 销售合同 | `sale_contract` | 销售合同 | 合同编号、收购商、品种 |
| 船只调度 | `ship_schedule` | 作业船只 | 船名、船号、作业类型 |
| 环境评估 | `env_assess` | 评估报告 | 评估日期、评估区域、评估指标 |
| 溯源链 | `trace_link` | 溯源码 | 产品批次、溯源码、养殖区 |
| 巡塘记录 | `patrol` | 巡塘日志 | 巡塘日期、巡塘区域、异常现象 |
| 饲料采购 | `feed_purchase` | 采购记录 | 采购日期、供应商、饲料类型 |
| 质量检测 | `quality` | 质检报告 | 检测日期、检测批次、检测项目 |
| 证照管理 | `certificate` | 资质证照 | 证照名称、发证机关、有效期 |
| 亲本管理 | `parent_fish` | 亲本档案 | 亲本编号、品种、来源 |
| 成本核算 | `cost_calc` | 成本科目 | 科目名称、费用类型、金额 |
| 合规检查 | `audit_check` | 检查记录 | 检查日期、检查部门、检查内容 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 鱼苗入场按区核销（`fry_entry`）

在已有`fry_batch`检疫编号之上，新增“办理鱼苗入场 → 签发苗种入场回执 → 养殖区凭回执
与点收单登记核销”的按区闭环，并处理检疫撤销与分区改配的冲突。前端入口：左侧导航
“鱼苗入场核销”（`/fry_entry`，`FryEntryView.vue`）；后端工作流前缀
`/api/fry-entry`，同时注册为通用模块 `/api/fry_entry`（列表/登记/动作桥接）。

状态词表与需求一致：苗批入场状态 `待检 → 获准接收 / 待改配`；每张回执都带
`回执状态`（`待检 / 获准接收 / 已入场 / 待改配`）和可读的`状态说明`。

关键不变量（`app/services/fry_entry.py`）：

- 检疫可用数量按**原始苗批**计算：`仍有效尾数 = 原始尾数 − 生效中检疫撤销尾数`；
  各养殖区分配（改配在区间转移、不重复占用）合计不得超过仍有效尾数，新申请超额直接拒绝。
- 接收台可用**原申请**补交带`地点`和`点收时间`的点收单（支持离线终端流水号幂等）；
  点收累计不得超过原申请尾数。
- 养殖区凭回执 + 点收单核销才生成只追加的`入场台账`，按**原区、原点收时间**留档；
  检疫撤销后不改写、不转区；已核销份额不能重复提交。
- 点收时间早于撤销生效时刻的记录（如撤销后才上传的入口 3000 尾）按原时间放行；
  撤销区间内的等待份额禁止核销；资格已撤销的份额不能通过换区登记或改配取得新许可。
- 撤销单可`恢复核查`（结束撤销，有效尾数恢复，原份额继续）；未接收份额也可开具
  `改配通知`，接收员接手后生成接收区新申请与新回执，后续台账记在接收区与实际时间。
- `GET /api/fry-entry/zone-status?cert=&zone=北区` 返回该区申请/点收/入场/受阻/
  还可接收尾数以及“短缺由撤销恢复还是由某区改配通知接手”。

播种场景（`seed.py` 的 `fry_entry`，锚定 `fry_batch` id=4 / `FRY-HN-20260825`）：
同一批 8000 尾到港；北区申请 5000（`APP-HN-20260825-NB` / 回执
`RCP-HN-20260825-NB`），离线终端 `OFFLINE-COUNT-07` 已在 2026-12-05 09:12
于北区入口点收 3000 尾（点收单 `TALLY-HN-20260825-NB-01` 待补交），2000 尾在船；
苗场 13:40 部分撤销 2000 尾（`REV-HN-20260825-01` 生效中）；南区申请 3000
（`APP-HN-20260825-SN` / `RCP-HN-20260825-SN`）形成超配冲突。

主要接口：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/fry-entry/batches/{cert}` | 苗批全量快照（案件/申请/回执/点收/撤销/改配/台账/接收清单） |
| `GET /api/fry-entry/zone-status` | 某养殖区还可接多少、短缺由谁处理 |
| `GET /api/fry-entry/receiving-list` | 养殖区接收清单（确认结果实时投影同步） |
| `GET /api/fry-entry/availability` | 原始/撤销/有效/分配配额核算 |
| `POST /api/fry-entry/applications` | 办理入场并按检疫编号签发回执 |
| `POST /api/fry-entry/tally-slips` | 补交/上传带地点时间的点收单 |
| `POST /api/fry-entry/write-offs`（`/registrations`） | 养殖区凭回执登记核销、写入台账 |
| `POST /api/fry-entry/revocations` | 登记部分检疫撤销 |
| `POST /api/fry-entry/revocations/{code}/resume` | 撤销结束、恢复核查 |
| `POST /api/fry-entry/reallocations` | 开具改配通知 |
| `POST /api/fry-entry/reallocations/{code}/accept` | 接收员接手并签发接收区回执 |
| `GET /api/fry-entry/ledger` | 原区原时间入场留档查询 |

测试：`cd backend && .venv/bin/python -m pytest tests/ -q`
（`tests/test_fry_entry.py` 覆盖播种冲突链路、改配接手分支、配额/时序/换区拦截等 9 条场景）。
