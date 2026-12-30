# AI 客服工作台（ai-support-workbench）

> **个人项目声明**：本项目为 2026 届应届生独立开发的个人学习/求职作品，未上线生产环境，
> 没有真实客户。仓库内所有公司、人员、会话、工单与看板数字均为**虚构示例数据**，
> 不代表任何业务指标。演示鉴权、单机 SQLite 等设计是为零依赖可运行做的取舍，局限性见文末。

一个多租户 AI 客服工作台：会话与聊天、AI 回复（知识库引用）、人工转接队列、工单状态机、
知识库 BM25 检索、满意度评分、数据看板与审计日志。后端默认只用 Python 标准库，
前端为原生 HTML/CSS/JS，**零依赖、离线可完整运行**；配置环境变量后可接入 DeepSeek 生成真实回复。

## 功能列表

- **多租户隔离**：`tenant_id` 贯穿全部业务表与查询；跨租户访问统一返回 404（不泄露资源存在性），有专项测试。
- **RBAC 权限**：`admin / agent / viewer` 三角色显式权限矩阵，每个服务方法声明所需权限；审计日志仅 admin 可查。
- **会话与消息**：新建会话、客户/客服/AI/系统四类消息、状态过滤（open / ai_handling / human_queue / human_handling / resolved）。
- **AI 回复生成**：先用自建 BM25 从本租户知识库检索 Top-3，再生成带 `[1][2]` 引用的回复并落库；
  无命中时明确说明无法确认并建议转人工，不编造。DeepSeek 接入与离线 mock 双模式，调用失败自动降级 mock。
- **人工转接**：AI → 人工队列（`handoff`）→ 客服接入（`claim`，记录接入人）→ 解决，非法流转被拒绝。
- **工单状态机**：`open → in_progress → waiting_customer → resolved → closed`，支持 resolved 重开，
  终态 closed 不可再流转；优先级 low/normal/high/urgent，可关联会话（跨租户关联被拒）。
- **知识库检索**：自建 BM25（Okapi）实现，中英混合分词（英文词元 + 中文单字/双字组），
  标题加权，返回分数、摘要与引用标识。
- **满意度评分**：1–5 星评分与改评（upsert），非法分数被校验拒绝。
- **数据看板**：会话量、解决率、转人工率、平均首响时长、平均满意度及分布、状态分布、
  每日会话量、未关闭工单数——全部由示例数据实时聚合计算。
- **审计日志**：关键写操作（创建、AI 回复、转接、接入、解决、评分、工单流转、知识入库）逐条落库可查。
- **前端多视图**：会话聊天 / 工单 / 知识库 / 数据看板 / 审计日志五视图，
  顶部可切换租户与角色直观演示隔离与权限（viewer 写操作会被后端 403 拒绝并提示）。

## 架构

```mermaid
flowchart LR
    subgraph FE["前端（原生 HTML/CSS/JS，无构建）"]
        UI["五视图 SPA<br/>租户/角色切换"]
    end
    subgraph BE["后端（Python 标准库）"]
        HTTP["app/server.py<br/>http.server 路由"]
        SVC["app/service.py<br/>业务规则：隔离/RBAC/状态机/看板/审计"]
        BM25["app/bm25.py<br/>自建 BM25 检索"]
        AI["app/ai_client.py<br/>DeepSeek / 离线 mock"]
        DB[("SQLite<br/>app/db.py")]
    end
    UI -->|"REST + X-Tenant-Id/X-User-Id/X-Role"| HTTP
    HTTP --> SVC
    SVC --> BM25
    SVC --> AI
    SVC --> DB
    AI -.->|"有 DEEPSEEK_API_KEY 时<br/>OpenAI 兼容 /chat/completions"| DS["DeepSeek API"]
```

分层要点：业务规则全部在 `app/service.py`，HTTP 层只做路由与错误映射；
可选的 FastAPI 入口（`app/fastapi_app.py`）复用同一服务核心，证明核心逻辑与框架解耦。

```text
ai-support-workbench/
├── run.py                  # 零依赖启动入口
├── app/
│   ├── service.py          # 业务核心：多租户/RBAC/状态机/看板/审计
│   ├── server.py           # http.server REST 路由 + 静态文件
│   ├── fastapi_app.py      # 可选 FastAPI 前端（共享 service）
│   ├── ai_client.py        # DeepSeek 客户端 + 离线 mock + 失败降级
│   ├── bm25.py             # 自建 BM25 与中英分词
│   ├── rbac.py             # 角色与权限矩阵
│   ├── db.py               # SQLite 表结构（tenant_id 隔离列 + 索引）
│   ├── seed.py             # 虚构示例数据（2 租户/5 用户/知识库/会话/工单）
│   └── errors.py           # 类型化错误 → HTTP 状态码
├── static/                 # index.html / styles.css / app.js
├── tests/                  # 40 个 unittest（标准库，离线）
├── Dockerfile / .github/workflows/ci.yml / LICENSE
└── .env.example            # 环境变量模板（不含任何真实密钥）
```

## 快速开始（零依赖）

需要 Python 3.10+，无需 `pip install`：

```bash
python3 run.py                 # 打开 http://127.0.0.1:8000
python3 run.py --port 9000 --db /tmp/demo.db
python3 run.py --db :memory:   # 临时演示，退出即清空
```

首次启动自动写入虚构示例数据（示例电商 / 示例教育两个租户）。
在页面顶部切换租户与角色，即可看到数据隔离与权限差异。

Docker（可选）：

```bash
docker build -t ai-support-workbench .
docker run -p 8000:8000 ai-support-workbench
```

可选 FastAPI 模式（非必需）：

```bash
pip install -r requirements-optional.txt
uvicorn app.fastapi_app:app --port 8000
```

## DeepSeek 接入说明

密钥**只**从环境变量读取，绝不写进代码、README、日志或示例文件：

```bash
export DEEPSEEK_API_KEY="你的密钥"      # 不设置则自动使用离线 mock
export DEEPSEEK_MODEL="deepseek-flash"  # 可选，默认值即 deepseek-flash
# export DEEPSEEK_BASE_URL="https://api.deepseek.com"  # 可选
python3 run.py
```

- 调用 OpenAI 兼容接口 `POST {base_url}/chat/completions`（标准库 `urllib`，非流式，temperature 0.3）。
- 提示词要求模型只依据检索引用回答并标注编号；无引用时不编造、建议转人工。
- 网络失败/超时/空回复时自动降级为离线 mock（消息 provider 标记 `mock-fallback`），客服流程不中断。
- `GET /api/health` 可查看当前 provider 与模型（不返回任何密钥信息）。

## 权限矩阵

| 权限 | admin | agent | viewer |
|---|---|---|---|
| conversation:read / ticket:read / kb:read / dashboard:read | ✓ | ✓ | ✓ |
| conversation:write（消息/转接/接入/解决/评分） | ✓ | ✓ | — |
| ticket:write / kb:write | ✓ | ✓ | — |
| ai:generate | ✓ | ✓ | — |
| audit:read | ✓ | — | — |

演示鉴权：请求头 `X-Tenant-Id` / `X-User-Id` / `X-Role` 必须与种子用户完全匹配
（角色冒充、跨租户用户均返回 401）。这只是演示机制，生产环境应换为会话/JWT + 密码哈希。

## API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查与当前 AI provider |
| GET | `/api/demo/users` | 演示用租户/角色列表（驱动前端切换器） |
| GET/POST | `/api/conversations` | 会话列表（可 `?status=` 过滤）/ 新建 |
| GET | `/api/conversations/{id}` | 会话详情（含消息与评分） |
| POST | `/api/conversations/{id}/messages` | 发送消息（customer/agent） |
| POST | `/api/conversations/{id}/ai-reply` | AI 生成回复（BM25 引用 + DeepSeek/mock） |
| POST | `/api/conversations/{id}/handoff` | 转入人工队列 |
| POST | `/api/conversations/{id}/claim` | 客服接入 |
| POST | `/api/conversations/{id}/resolve` | 标记解决 |
| POST | `/api/conversations/{id}/rating` | 满意度评分 1–5 |
| GET/POST | `/api/tickets` | 工单列表 / 新建 |
| GET | `/api/tickets/{id}` | 工单详情（含允许的下一步流转） |
| POST | `/api/tickets/{id}/transition` | 工单状态流转（状态机校验） |
| GET/POST | `/api/kb` | 知识库列表 / 新增文章 |
| GET | `/api/kb/search?q=...&top_k=3` | BM25 检索（分数/摘要/引用） |
| GET | `/api/dashboard` | 看板聚合指标（本租户） |
| GET | `/api/audit?limit=100` | 审计日志（仅 admin） |

错误统一返回 JSON：`{"error": "...", "code": "forbidden|not_found|validation_error|invalid_transition|unauthorized"}`，
对应 HTTP 403/404/400/409/401。

## 测试与评测结果

```bash
python3 -m unittest discover -s tests -v
```

实际运行结果（本地 Python 3.12，离线 mock）：**40 个测试全部通过**（`Ran 40 tests ... OK`），覆盖：

- 多租户隔离：跨租户读/写/评分/转接/AI 回复/工单关联均被拒，知识检索不串租户；
- RBAC：viewer 只读、agent 无审计权限、角色冒充与跨租户身份 401；
- 工单状态机：完整生命周期、非法流转、终态、重开清理解除时间；
- 会话流程：转人工→接入、重复转接拒绝、已解决会话拒绝消息/AI、评分校验；
- BM25 检索与引用字段、mock 回复引用/无命中转人工、AI 回复落库；
- DeepSeek 客户端：用伪造 transport 验证请求形状（URL/模型/鉴权头存在性/引用注入）与失败降级，
  环境变量有/无 Key 的客户端选择——测试不发出真实网络请求；
- 看板聚合数值（解决率/转人工率/满意度/首响时长/每日量）与租户作用域、审计动作完整性；
- HTTP 端到端：真实 socket 上跑通建会话→客户消息→AI 回复→转人工→看板，
  并验证 401/403/404 与静态首页。

检索小评测（种子知识库 6 篇，人工拟 6 条问法，本地实测）：Top-1 命中 6/6，
如「退款多久到账」→《退款到账时间说明》（BM25 13.06）、「发票抬头写错」→《发票开具与修改》（19.55）。
样本很小，仅说明检索链路可用，不构成效果指标。

示例看板（种子数据聚合，虚构）：会话 4、解决率 50%、转人工率 50%、
平均满意度 4.5（2 条评分）、平均首响 60 秒、未关闭工单 3、知识库 6 篇。

## 局限性

- 演示鉴权为请求头匹配种子用户，无密码/会话/CSRF 防护，不可直接上生产。
- 单机 SQLite + 进程内锁，未做连接池、分页优化与水平扩展；BM25 每次检索在内存重建索引，
  适合小知识库，大规模应换向量检索/搜索引擎。
- AI 回复为非流式单轮生成，未做多轮上下文压缩、敏感词过滤与回复质检。
- 前端为演示级原生 JS，无路由与状态管理框架；客户侧为模拟消息，无真实渠道（微信/网页挂件）接入。
- 审计与看板为同步聚合，未做异步事件流与数据仓库。

## 许可证

MIT，见 [LICENSE](LICENSE)。
