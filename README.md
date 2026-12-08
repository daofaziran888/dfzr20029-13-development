# 网络舆情智能预警平台

采集多源舆情数据，用本地文本分类模型判断情感倾向与预警等级，低置信度转人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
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
| 信息源管理 | `source` | 信息源 | 源名称、源类型、URL |
| 采集任务 | `crawl` | 采集任务 | 任务名称、信息源、关键词 |
| 舆情收录 | `inbox` | 舆情条目 | 标题、来源、URL |
| 情感模型 | `model` | 模型版本 | 模型名称、算法类型、训练样本数 |
| 情感分析 | `predict` | 分析结果 | 舆情编号、预测情感、置信度 |
| 预警规则 | `rule` | 预警规则 | 规则名称、触发条件、预警等级 |
| 预警事件 | `alert` | 预警事件 | 事件编号、舆情编号、预警等级 |
| 专题追踪 | `topic` | 专题 | 专题名称、关键词组合、创建日期 |
| 人工研判 | `review` | 研判记录 | 舆情编号、研判人、研判意见 |
| 复核任务 | `task` | 复核单 | 任务编号、舆情编号、复核原因 |
| 标签字典 | `label` | 标签 | 标签名称、标签类别、判定说明 |
| 关键词库 | `keyword` | 关键词 | 关键词、词性、权重 |
| 舆情报告 | `report` | 舆情报告 | 报告名称、报告周期、统计范围 |
| 趋势分析 | `trend` | 趋势数据 | 分析日期、话题名称、热度值 |
| 标注反馈 | `feedback` | 标注记录 | 舆情编号、原始预测、人工标注 |
| 模型重训 | `retrain` | 训练记录 | 训练编号、训练样本、训练日期 |
| 敏感词管理 | `sensitive` | 敏感词 | 敏感词、级别、启用日期 |
| 竞品分析 | `compete` | 竞品档案 | 竞品名称、监测关键词、最新动态 |
| 信源核验 | `verify` | 核验记录 | 信息源编号、核验日期、核验方式 |
| 监控面板 | `dashboard` | 统计指标 | 统计日期、指标名称、指标值 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 信息源管理 · 断网离线回看与领取回执

`source` 模块在通用工作台之上增加了“离线回看 / 返访清单 / 领取签收 / 更正回执”能力，
核心不变量是：**本地缓存只用于回看，永远不是重新签收或批准的凭据；办理资格只以服务端
持久化的领取记录和回执为准。**

- 前端 `src/offline/read-cache.ts` 按“模块 + 归一化筛选”保存每次成功列表读取的快照
  （含读取时点、原筛选描述、当时行数据），并同步到页面上的「返访列表」。断网后：
  已读过的筛选命中最近快照并保留原编号与读取时点；从未读过的筛选显示无快照空态，
  不跨筛选借用；失败后不做任何定时自动重发，只在 `online` 事件或点击「重新联网核对」
  时重试一次。
- 值班员身份在来源页头部切换（默认 `甲`，可选 `乙` 等名册，持久化在 localStorage），
  仅作为请求中的 `operator/operator_id`；浏览不产生领取记录。
- 离线期间点击领取/原核对/退回只会进入 `src/offline/session.ts` 的离线队列，
  不会在本地改写状态；重联网后按序提交，服务端的冲突、撤回、领取人校验结果写回回执。
- 后端领域逻辑在 `app/services/source.py`，专用路由在 `app/routers/source_revisit.py`
  （先于通用 `/{module}/{entry_id}` 路由注册）：
  - `GET  /api/source/officers` 值班员名册
  - `GET  /api/source/revisit` 重联网核对汇总：各来源核对状态、可执行动作、警示、最新回执
  - `GET  /api/source/{id}/history` 领取记录 / 更正材料版本 / 回执流水
  - `POST /api/source/{id}/claim` 领取（body 可带 `operator`、`operator_id`、`base_revision`）
  - `POST /api/source/{id}/claim/complete` 原领取人凭领取时旧材料完成一次原核对
  - `POST /api/source/{id}/claim/release` 退回原领取，等待更正后接手
  - `POST /api/source/{id}/correct` 登记更正与可核新材料（`as_new_entry=true` 可另立新来源入口）
  - 通用 `POST /api/source/{id}/actions` 也接受 `领取/认领/签收/退回领取/完成原核对`
    等别名与 `operator` 字段；`撤回记录` 会使未终结的领取失效并追加回执。
- 关键页面钩子：`[data-testid="offline-banner"]`（`data-mode=cached|preview|miss`）、
  `officer-switch`、`revisit-panel`、`revisit-read-list`、`source-entry-{id}`、
  `original-claim-entry[data-source-id]`、`new-source-entry[data-source-id]`、
  `receipt-list` / `receipt-item-{receipt_id}`、`history-drawer`，以及行内
  `action-{id}-领取|完成原核对|退回领取|历史回执`。
- 领域规则与叙事场景由 `backend/tests/test_source_revisit.py` 覆盖
  （甲领取、乙冲突、旧材料原核对不覆盖 v2 新材料、退回后乙领取新入口、
  撤回后拒绝再签收并以回执指引有效动作等）。

## 工作台使用

分类器在本机用带标签的反馈样本构建 TF-IDF 向量，按余弦相似度寻找邻近样本。样本不足或类别分数接近时转人工复核，复核记录会进入后续预测。无需模型密钥。
