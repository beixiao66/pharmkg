# 智能用药系统

> 基于 AI 与知识图谱的智能用药系统的设计与实现

用药安全领域的知识图谱问答系统：

- 以**公开中文医学知识图谱**为骨架，融合**药物相互作用数据**；
- 用**大语言模型从药品说明书抽取禁忌与特殊人群知识**，补齐公开数据缺失的部分；
- 在此之上提供**自然语言多轮问答**、**用药安全校验**与**图谱证据可视化**。

交付形态：**五个导航入口**（问答服务〔AI 智能问答 / 医生在线问诊〕/ 用药查询 / 我的药箱 / 图谱浏览 / 数据看板）+ 一套可重跑的离线数据管线（L1–L4、L8–L9）。

### 管理中心（标准版）

配置好 `.env`、PostgreSQL 和后端依赖后，在项目根目录运行：

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\create_admin.py
```

按提示设置全新用户名和密码（12–128 字符）。不提供默认密码，也不提升已有账号。重启后端，从原登录页登录管理员账号即可进入管理中心。

- **权限**：公开注册只允许普通用户和医生。管理员可查询账号、填写原因启停非管理员账号，旧令牌不会因重新启用而恢复。管理中心不展示患者聊天、健康档案或密码。全局问答索引重建仅限管理员。
- **忘记密码**：普通用户或医生在登录卡片点“忘记密码？”，填写用户名、管理员核验后线下发放的一次性找回码和新密码。管理员须先线下核验身份，再从账号管理发码；找回码只显示一次、15 分钟有效、最多校验 5 次、使用或重新发放后失效。重设密码会立即作废该账号所有旧登录令牌。服务端只存找回码 HMAC，不提供邮件/短信验证；管理员账号不支持该公开找回流程，需通过可信服务器运维渠道处理。操作原因进入审计，不要在原因中填写密码、找回码或患者隐私。
- **医生审核**：历史演示医生沿用原权限，新医生须经线下核实并在后台批准；申请人可在问诊页刷新状态。待审或驳回时无法访问问诊和推送。此流程仅供演示，并非执业认证。
- **成分与复方审核**：需在服务器上备齐原有 DDInter 八个分片和中英映射。管理员可为一个具体制剂保存草稿、逐项登记全部有效成分，提交前勾选“已核对完整说明书”；草稿和驳回记录可继续补充，批准记录使用版本号防止并发覆盖。系统不抓取链接，也不根据名称自动批准。特殊剂型仍需线下核验。审批先预检，批准持久化后再同步 Neo4j，失败在原记录重试；复方查询会对已批准成分做交叉核对，并明确这是成分间记录，不代表制剂直接研究。离线导入与验收需要先迁移 PostgreSQL，读取基线及后台批准记录；全量重建期间请暂停在线审批。
- **运营概览**：问答统计从启用后起算，分母为所选周期内有指标记录的已鉴权、通过参数校验的请求，分子为 `step=ok`；澄清、无实体、领域拒答和失败另列。耗时不含统计写入，模型调用为流水线计数，不是账单或医学准确率。仅保存结果类别、失败阶段、耗时、调用次数和时间，不保存问题、答案和用户标识。问诊与待办为当前数量。图谱直接覆盖率为有直接相互作用边的有效药品数除以有效药品总数，不等于药对覆盖率。

## 核心设计原则

| 原则 | 含义 |
|---|---|
| **可追溯** | 后端保留实际执行的 Cypher 与完整证据；普通用户页面展示判断依据图谱、风险等级、来源和匹配方式，技术细节通过接口与评测记录查阅 |
| **不臆造** | 只依据图谱查询结果作答；图谱中无记录时明确拒答，禁止事实外推 |
| **数据合法** | 只用许可清晰的公开数据源，许可证与使用范围逐一声明 |

## 系统规模

| 指标 | 数值 |
|---|---|
| 节点 / 关系 | **63,931 / 505,445**（15 类关系） |
| 药物 | **5,696**（含剂型） |
| 疾病 / 症状 | 14,911 / 17,135 |
| 食物 / 检查 / 治疗 / 科室 / 人群 / 生产商 | 4,872 / 3,351 / 598 / 54 / 5 / 17,309 |
| 药物相互作用 | **150,522** 条 `INTERACTS_WITH`（DDInter） |
| 说明书禁忌边 | 171 条 `CONTRAINDICATED_FOR`（L4 抽取入库） |

> ⚠️ **报规模必须带口径**：5,696 是"能检索到的药"，**1,803**（31.7%）才是"有相互作用数据、能做联用检查的药"。
> 两个数字混着说，等于把"我们没收录"说成"临床没风险"——这是本项目最容易被误解的一处。
>
> 人群为什么只有 5 个节点：它是**枚举**（孕妇 / 育龄女性 / 哺乳期女性 / 两类药物过敏者），不是自由实体。
> 171 条禁忌边里有 159 条指向"肝肾功能不全"这类病理状态（归在 Disease 下），所以人群禁忌的实际覆盖面比 5 这个数字大。

## 技术栈

| 层 | 选型 |
|---|---|
| 图数据库 | Neo4j 5.26（社区版） |
| 关系数据库 | PostgreSQL 16 |
| 后端 | Python 3.13 + FastAPI |
| 前端 | Vue 3 + Vite + Element Plus + AntV G6 v4（图可视化钉 v4，API 与 v5 不兼容） |
| 大模型 | 阿里云百炼（OpenAI 兼容接口），默认 `qwen-plus` |
| 容器 | Docker Compose（开发阶段只跑数据库；前端另有 Dockerfile + nginx） |

## 快速开始

### 1. 准备环境变量

```powershell
Copy-Item .env.example .env
# 打开 .env，把 changeme 换成真实密码
```

> `.env` 已被 `.gitignore` 排除，**永远不会提交**；`.env.example` 只放占位符。

### 2. 启动数据库

```powershell
docker-compose up -d
docker-compose ps          # 两个服务都应是 healthy
```

| 服务 | 地址 | 说明 |
|---|---|---|
| Neo4j Browser | <http://localhost:7474> | 浏览器打开可直接执行 Cypher |
| Neo4j Bolt | `bolt://localhost:7687` | 后端连接用 |
| PostgreSQL | `localhost:5432` | 库名与用户见 `.env` |

### 3. 启动后端

> ⚠️ **必须用 Python 3.13。** 本机 PATH 里的 `python` 是 3.9，直接用它会建出 3.9 环境——
> 而 3.9.0 自带的 OpenSSL 过旧，`pip` 连国内镜像时会报
> `SSLError(SSLEOFError(8, 'EOF occurred in violation of protocol'))`。
> 用 `py -3.13` 明确指定版本即可绕开。

```powershell
cd backend
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

> 依赖已实测可装：**Python 3.13.15** + 清华镜像（本机 pip 全局配置已指向该镜像）。

验证（两个数据库都连通时返回 `"status": "ok"`）：

```powershell
curl http://localhost:8000/health
```

接口文档：<http://localhost:8000/docs>

### 4. 启动前端

前端通过 Vite 代理把 `/api` 转到 `127.0.0.1:8000`，**后端要先起来**，否则页面能打开但所有请求都会失败（控制台看到 500/502，后端日志什么都没有）。

```powershell
cd frontend
npm install
npm run dev          # → http://127.0.0.1:5173
```

五个导航入口，其中“问答服务”用标签在 AI 与真人医生之间切换：

| 页面 | 对应模块 | 能做什么 |
|---|---|---|
| 问答服务 | AI 智能问答 | “AI 智能问答”标签；单轮提问与多轮追问，**右栏常驻判断依据**（证据图谱、风险等级、数据来源、匹配方式） |
| 问答服务 | 医生在线问诊 | “医生在线问诊”标签；普通用户发起，医生账号接诊后与患者进行真人消息交流 |
| 用药查询 | 用药查询 | 药名检索、疾病查推荐用药、两药相互作用（等级 + 数据来源） |
| 我的药箱 | 用药安全 | 药箱管理、两两相互作用、人群与过敏禁忌、覆盖率如实标注 |
| 图谱浏览 | 图谱浏览 | 实体检索、邻域子图、两点最短路径 |
| 数据看板 | 个人用药 | 当前用户药箱、相互作用风险与未收录组合提醒；可按药箱药物登记服药信息，查看今日记录数与最近记录 |

> **医生账号边界**：当前为毕业设计演示流程，注册时填写医院名称不等于执业资质认证；系统不能验证医生身份，不应作为真实医疗服务使用。

双端演示请用普通窗口与无痕窗口分别登录，避免同源标签页共享登录状态。待接诊时只展示编号，接诊医生才能查看患者姓名、主诉及消息。
问诊页通过 `/api/consultations/events` 建立 WebSocket，首帧发送 JWT，只接收状态通知；消息仍通过鉴权 HTTP 接口读写。断线自动重连，离线时每 20 秒刷新一次。通知只在单个后端进程内分发，多进程部署需共享消息通道。
未读数保存在数据库中对应的消息状态上，打开可见会话后按消息 ID 确认，不代表对方实际阅读。升级时已结束的历史问诊不计未读。

> **个人服药记录边界**：只能为当前账号药箱中的药物登记，时间必须带时区且不能晚于当前时间；保存登记时的药名快照，之后移出药箱不会抹掉历史记录。看板上的“今日已记录服药”只统计用户主动填报，不代表实际服药或依从性，也不会改变药箱风险判断。

> 视觉方向见 `frontend/src/styles/theme.css` 顶部说明：深钢蓝主色、卡片去阴影、圆角收到 6px，
> 全局只保留两处装饰——风险等级用印章、药名用药袋标签。其余页面不再加装饰。

## 接口一览

HTTP 接口在 <http://localhost:8000/docs> 可交互调试。

| 分组 | 接口 | 说明 |
|---|---|---|
| 认证 | `POST /auth/register` · `POST /auth/login` · `GET /auth/me` · `PATCH /auth/me/population-tags` | JWT + bcrypt；支持普通用户与医生账号，医生注册需填写所属医院 |
| 医生问诊 | `POST/GET /consultations` · `POST /consultations/{id}/accept` · `GET/POST /consultations/{id}/messages` · `POST /consultations/{id}/close` | 患者发起，医生接诊后双方交流；接口按账号角色与问诊参与者授权 |
| 问诊更新 | `WS /consultations/events` · `GET /consultations/{id}/messages?after=N` · `POST /consultations/{id}/read?through=N` | 实时通知、增量消息与未读状态 |
| 服药记录 | `GET/POST /medication-records` · `DELETE /medication-records/{id}` | 仅当前用户可读写；支持本地日区间筛选与分页总数；登记项必须属于本人药箱 |
| 问答 | `POST /ask` · `POST /ask/reload-index` | 六步流水线；图谱变更后重建实体链接索引 |
| 会话 | `POST/GET /conversations` · `GET/POST /conversations/{id}/messages` | L7；每轮落库 `rewritten_query / cypher / evidence` |
| 检索 | `GET /drugs/search` · `GET /query/diseases` · `GET /query/disease-drugs` · `GET /query/interaction` | 药名精确/前缀/拼音与别名检索（返回总数、是否截断和匹配依据）、疾病查药、两药相互作用 |
| 药箱 | `GET/POST /medicine-box` · `DELETE /medicine-box/{drug_id}` · `GET /medicine-box/risk` · `GET /medicine-box/population-vocabulary` | 加药时**回图核 id**，不存在就 404；风险三查 |
| 图谱 | `GET /graph/entities` · `GET /graph/subgraph` · `GET /graph/path` | 实体检索、1 跳邻域、最短路径（≤6 跳，超时与"无路径"分开报） |
| 质量 | `GET /quality/graph` | 只读端出 `data/quality/graph_quality.json`，带 `generated_at` |
| 健康 | `GET /health` | 两个库都连上才返回 ok |

药名搜索在字面精确药名未命中后，先查询 `data/curated/drug_aliases.csv` 中**已审核**的别名，
再回退到前缀和拼音。词典每行包含 `alias / target_prefix / source / review_status`；
接口只返回具体药品候选与匹配依据，由用户核对剂型后选择，不自动替用户确定药品。
当前词典是人工整理的有限示例，并非完整药品别名知识库。

## 会话与消息（L7）

按 §13.4，L7 排在 L5 前面的**唯一**理由：L5 要把每一轮的问题、改写、Cypher、回答落库
（这些是 L9 的数据来源），所以**数据表与写入接口必须先存在**。
所以这一段只做三张表 + 认证 + 会话/消息接口。**当时的边界是不做 UI、也不做药箱**——
两者后来分别在 L6 与前端阶段补齐（见上面"启动前端"一节）。

```powershell
$PY = ".\backend\.venv\Scripts\python.exe"

cd backend
& $PY -m alembic upgrade head          # 建表（含账号角色、医生资料与问诊消息）
& $PY -m alembic current               # 看当前版本
& $PY -m alembic downgrade base        # 全撤回（实测可逆）
& $PY scripts\l7_selftest.py           # 端到端自测：33 项
```

**三张表**（§6.2）：

| 表 | 作用 | 关键列 |
|---|---|---|
| `app_user` | 用户 | `username UNIQUE`、`password_hash`（bcrypt）、`population_tags TEXT[]` |
| `conversation` | 一次会话 | `user_id`、`title`（首条问题前 20 字自动生成） |
| `message` | 一轮消息 | **`rewritten_query` / `cypher` / `evidence_json`** —— L9 评测的数据来源 |

**接口**：`POST /auth/register`、`POST /auth/login`、`GET /auth/me`；
`POST /conversations`、`GET /conversations`、`GET|POST /conversations/{id}/messages`。

**几个刻意的选择**（都有理由，写进了代码注释）：

1. **不用 `passlib`**（决策 #24）：passlib 1.7.4 读 `bcrypt.__about__.__version__`，
   而 bcrypt 4.x 删了这个私有属性 → 直接抛异常。直接用 `bcrypt` 只有三行。
2. **密码先 `sha256` 预散列再交给 bcrypt**：bcrypt 只取前 **72 字节**，超出部分**静默丢弃**
   ——两个前 72 字节相同的不同密码会互相通过校验，这是真实缺陷不是洁癖。
3. **缺令牌返回 401 而不是 403**：FastAPI 的 `HTTPBearer` 默认抛 403，但"没带令牌"语义上是
   **401（未认证）**；混用会让前端"跳登录页"的逻辑失效。
4. **用户不存在与密码错返回同一句话**：分开提示等于送一个用户名探测接口。
5. **查会话一律 `WHERE id=? AND user_id=?`**，不做"先取再比 owner"；
   查不到返回 **404** 而不是 403——403 等于承认这个 id 存在。
6. **`evidence` 的 ORM 属性叫 `evidence`、列名仍叫 `evidence_json`**：代码里读自然名字，
   表结构与 §6.2 一致。
7. **`alembic.ini` 保持纯 ASCII**：Python 的 configparser 按**本地编码**读它，
   中文 Windows 上是 GBK，任何 UTF-8 中文注释都会在 alembic 启动前就 `UnicodeDecodeError`。
   说明写在 `alembic/env.py` 里（`.py` 一定按 UTF-8 读）。

> ⚠️ `.env` 需要一行 `JWT_SECRET`。留空的话注册/登录会**直接报错**（不静默用默认密钥——
> 那等于任何人都能自己签发令牌）。生成：`python -c "import secrets; print(secrets.token_hex(32))"`

## 数据准备

> ⚠️ **下面所有脚本都用项目虚拟环境的解释器跑**：
> `backend\.venv\Scripts\python.exe`。
> 直接敲 `python` 会用 PATH 里的系统 Python（本机是 3.9），依赖不在那里，
> 报 `No module named 'pydantic_settings'` —— **不是环境坏了，是解释器选错了**。
> 为省事可先设个别名：
>
> ```powershell
> $PY = ".\backend\.venv\Scripts\python.exe"
> & $PY scripts/import_opencmkg.py --stats-only
> ```

原始数据体积约 33.5 MB，**不入库**（体积大 + 部分有再分发限制）。一条命令拉取并校验：

```powershell
& .\backend\.venv\Scripts\python.exe scripts\download_data.py
```

脚本特点：断点友好（已存在的文件自动跳过）、下载后校验 SHA-256 与体积、
结果写入 `data/raw/MANIFEST.json`。

```powershell
# 下面为简洁起见，省略 ".\backend\.venv\Scripts\python.exe" 前缀
python scripts/download_data.py --list             # 只看数据源清单，不下载
python scripts/download_data.py --only ddinter     # 只下 DDInter
python scripts/download_data.py --verify-only      # 离线校验本地文件完整性
python scripts/download_data.py --check-upstream   # HEAD 比对上游，看数据是否更新过
python scripts/inspect_raw.py                      # 体检：格式、规模、数据质量
```

> 📄 **数据实际长什么样，以 [`docs/数据源实测报告.md`](docs/数据源实测报告.md) 为准。**
> 该报告由 `scripts/inspect_raw.py` 对真实文件统计生成，纠正了方案文档中多处推测性描述
> （例如 DDInter 的 CSV 其实没有机制与处理建议；OpenCMKG 的三元组文件是带引号的 CSV，
> 必须用 `csv` 模块解析，否则会静默丢掉 2,171 行）。

## 导入图谱（L1）

原始数据 → Neo4j 图谱。**写入一律用 `MERGE`，重跑不会产生重复**（L1、L2 都已验证）。

```powershell
$PY = ".\backend\.venv\Scripts\python.exe"

# L1 骨架：疾病 / 药物 / 症状 / 食物 / 科室 / 生产商 / 检查 + SameAs
& $PY scripts\import_opencmkg.py --stats-only   # 只读：图规模 + 冒烟测试
& $PY scripts\import_opencmkg.py                # 全量（约 17 秒）

# L2 相互作用：160,235 对去重后写成 150,522 条 INTERACTS_WITH 边
& $PY scripts\import_ddi.py --stats-only        # 只读：图规模 + 验收查询
& $PY scripts\import_ddi.py                     # 全量（约 9 秒）
& $PY scripts\import_ddi.py --reset             # 只清 source=ddinter 的数据，不动 L1 骨架
& $PY scripts\import_ingredients.py             # 预检药品、成分和原始 DDInter 编号
& $PY scripts\import_ingredients.py --apply     # 在 L2 导入或重建完毕后同步成分证据
& $PY scripts\evaluate_ingredients.py           # 只读验收，口径见 docs/interaction-coverage.md
```

导入后的完整规模、两个覆盖口径、验收查询见
[`docs/数据源实测报告.md`](docs/数据源实测报告.md) §7（L1）与 §8（L2）。

> ⚠️ **查图谱时一定要带 Label**：有 1,771 个名字跨多个类型（`木瓜` 既是食物又是药、
> `谷氨酰胺` 既是药又是化验项），不带 Label 的 `MATCH (n {name:...})` 会命中多个节点。

> ⚠️ **不要拿"覆盖率"一个数字说事**。L2 之后图谱里有两类药：
> `source=opencmkg`（4,301 个，有适应症等背景关系）与
> `source=ddinter`（1,387 个，**只有相互作用数据**）。
> **DDI 数据覆盖 100%，药品详情覆盖 21.4%**——两个口径必须分开陈述。

## 说明书采集（L3）

选样 → 采集 → 离线重解析，三段。产物落在 `data/collected/`：

```powershell
$PY = ".\backend\.venv\Scripts\python.exe"

& $PY scripts\select_high_risk_drugs.py        # ① 按 Major 级频次选出 40 种高危药
& $PY scripts\collect_inserts.py --login       # ② 先登录（脚本只读 cookie，不接收密码）
& $PY scripts\collect_inserts.py               #    全量采集，**30 秒/请求**
& $PY scripts\collect_inserts.py --candidates  #    补采搜索结果页，落地全部候选
& $PY scripts\reparse_inserts.py --check       # ③ 离线重解析：只报告前后差异
& $PY scripts\reparse_inserts.py               #    重写 text/*.txt 与 index.csv
```

> ⚠️ **请求间隔不要低于 30 秒**——实测 6 秒会在十几个药之后触发站点的人机验证。
>
> ⚠️ **改解析规则不要重新采集**。`raw/*.html` 是采集当时的原始页面，
> 用 `scripts\reparse_inserts.py` 从本地重放即可——重采会改变样本，
> 还可能再次触发人机验证。这条纪律让本次「三处解析缺陷修复」做到了**零次重采**。

采集与重解析共用 `scripts/insert_io.py` 里的**同一个解析器**，两处产物不会漂移。
产物结构、解析器的四处坑（换行 / 丢节 / 清单被覆写 / 表格行列）、【禁忌】信息量差异，
见 [`docs/数据源实测报告.md`](docs/数据源实测报告.md) §9。

## 说明书知识抽取与对齐（L4）

**L4 的交付物不是"一段文字"，是图谱里的边**，所以评分分**两层**
（决策 #33 / #34，见 [`docs/需求与技术方案基线.md`](docs/需求与技术方案基线.md) §2）：

| 方法 | 输入 | 输入 token | 第一层（抽取） | 第二层（边，`+⑤ LLM`） |
|---|---|---|---|---|
| **朴素基线** | 整篇说明书 | 451,484 | F1 **1.000** | F1 **0.624** |
| **消融层级 2** | 【禁忌】一节 + JSON + `generic_only` | **16,385（3.6%）** | F1 **1.000** | F1 **0.729** |
| **CAUTION_FOR 层** | 【注意事项】+【儿童用药】两节 + `level` 两档 | 108,945（24.1%） | — （无金标准） | — （**暂不入图**） |

> **两件事必须一起说。**
> ①**只报第一层会得出"基线已经做完了"的错误结论**——第一层满分、边级只有 0.624，
> 瓶颈完全在"抽出来的东西怎么进图"。
> ②**省的是 token 不是时间**：墙钟 115.7 → 115.0 秒，延迟由调用固有开销与输出长度主导。
> 把"输入降到 3.6%"说成"快 40 倍"就是假话。

`generic_only` 把 37 条假阳性边砍到 19 条，而**未过滤时两个方法第二层逐项同数**
（77 对 / `TP31 FP46 FN18`）——所以 0.624→0.729 **只能归因于这一个变量**。
标记本身**条目级 P 1.000 / R 0.889 / F1 0.941，一条都没误标**。

## 入库（L4 闭环）

`scripts/import_insert_edges.py` 把边写进 Neo4j：**说明书文本 → 禁忌原子 → 图谱节点 → 可查询的边**。

```powershell
$PY = ".\backend\.venv\Scripts\python.exe"

& $PY scripts\extract_baseline.py              # 基线抽取（存档提示词/参数/原始输出，已冻结）
& $PY scripts\score_extraction.py              # 第一层：原子级 P/R/F1
& $PY scripts\align_nodes.py --eval --llm      # 对齐器：规则 vs 规则+⑤ LLM（结果带缓存）
& $PY scripts\score_alignment.py --llm         # 第二层：端到端边级 P/R/F1

& $PY scripts\extract_sections.py --dry-run    # 消融层级 2：先看规模与成本，不调 LLM
& $PY scripts\extract_sections.py              # 按小节送 + JSON 约束 + generic_only
& $PY scripts\score_extraction.py --method section-json --items-dir data\extracted\section-json\items
& $PY scripts\score_alignment.py  --method section-json --items-dir data\extracted\section-json\items --llm

& $PY scripts\import_insert_edges.py --dry-run # 入库：先看要写什么（不写库）
& $PY scripts\import_insert_edges.py           # 写入 171 条 CONTRAINDICATED_FOR（MERGE，可重跑）
& $PY scripts\import_insert_edges.py --reset   # 回滚（只删 source=insert 的东西）

& $PY scripts\insert_io.py --selftest          # 合成用例回归（19 项，不依赖网络与已采数据）

& $PY scripts\verify_l4.py                     # ★ 一键自检：重算 + 断言 19 条数字 + 核对产物零漂移
& $PY scripts\verify_l4.py --with-graph        #   再跑一遍入库与验收查询（需 Neo4j）
```

**⚠️ 图里这批边约 33% 是假阳性**（P 0.672 / R 0.796 / F1 0.729）。它们带着
`align_level` 与 `confidence`（high 58 / medium 113）供下游按可信度过滤——
**不要把它们当 ground truth**。这句话同时写在入库脚本的输出里。

## 验收：§13.5 的两条标准都测完了

| 标准 | 规模 | 结果 |
|---|---|---|
| **完整性**（人工通读比对） | 10–20 篇 | 11 篇分层抽样金标准 → 第一层 **1.000**，边级 **0.729** |
| **忠实度**（回原文查证） | 抽 100 条 | 消融层级 2 **100.0%** ／ 朴素基线 **94.0%**（覆盖 35 个药）；CAUTION_FOR 层【注意事项】**98.9%**、【儿童用药】 **100%** |

§13.5 说忠实度是**查证题**（"原文有没有这么写"），所以它能自动查——把抽出的原子拿回
**模型当时看到的原文**里做子串匹配即可。基线那 6 条不通过的全是**改写/拼接**，最典型的一条是
`Waldenstrtim's`（原文拼错）被模型**改对**成了 `Waldenström's`：**模型比原文更"正确"，但不忠实。**

**一条命令自检**（`scripts/verify_l4.py`）：把每个已发布的数字**重算一遍并断言没动**，
再核对 `data/extracted/` 零漂移。数字改过好几次，而"文档里的数和产物里的数不一致"
是最难发现的一类错——所以把它机械化。**改文档就必须改脚本里的 `EXPECTED`，反之亦然。**

```powershell
& $PY scripts\check_fidelity.py                         # 抽 100 条
& $PY scripts\verify_l4.py                              # 11 步 + 19 条断言 + 零漂移
```

> ⚠️ **`--scope` 必须等于"模型当时看到的输入"**：按小节送的那层只看到【禁忌】一节，
> 基线看到的是整篇。拿整篇查小节产物会放过"从别的节抄来"的条目，反过来会冤枉基线。

**五条纪律**（都是为了不让数字好看而失真）：

1. **疾病侧不写同义词表**。`甲状腺机能亢进` ↔ `甲状腺功能亢进` 这类交给 ⑤ LLM，
   并把"规则能做到多少、剩下多少必须靠语义"**当作结论报出来**——写进规则就等于
   在冻结的评测集上调参。**人群**侧例外：那是我们自己定的**受控词表**，
   `妊娠期妇女` 与 `孕妇` 本就是同一个槽位（见 `align_nodes.POPULATION_ALIASES`），
   而且这个词表是**封闭**的——⑤ 撑不大它（决策 #35）。
2. **两个数字并排报**，不做"什么时候听 ⑤"的裁决规则——那种规则必然是我看着评测集写的。
   ⑤ 会**弄坏**东西（实测净 +3，但把 2 条本来对的改错），这个也要报。
3. **不改冻结的评测口径**。已定位两个需要**决策**的问题：两层切分口径不一致
   （节点金标准对 `或`/`和` 也切，5 条边结构性拿不到）、`用药` 槽位与 §5 定义冲突（2 条边）。
4. **没有金标准的节不抽**。【注意事项】+【儿童用药】→ `CAUTION_FOR` 等标注跟上再做——
   **不可评测的产出做出来只是"看起来做了"**。
5. **对齐目标必须等于图里的节点**。实测图里的病名比 `entities_dict` 多 133 个，
   拿后者当词表会在节点已存在时"新建"重复节点——**入库必然造脏数据**（决策 #35）。

数字、归因与六个结构性缺口的完整证据，见
[`docs/数据源实测报告.md`](docs/数据源实测报告.md) §10–§12。

## 目录结构

```
智能用药系统/
├── .env.example          环境变量模板（提交）
├── .env                  真实密码（不提交）
├── .gitattributes        换行符统一为 LF
├── .gitignore
├── docker-compose.yml    Neo4j + PostgreSQL
├── data/
│   ├── raw/              下载的原始数据集（不提交，由脚本重建）
│   ├── collected/        自己采集的说明书文本（提交）
│   └── processed/        药名映射表、抽取结果（提交）
├── backend/              FastAPI 后端
│   ├── requirements.txt
│   ├── alembic/          迁移（app_user / conversation / message）
│   ├── scripts/          后端侧自检：l6_selftest / l7_selftest / quality_selftest / query_selftest / bench_latency
│   └── app/
│       ├── config.py     集中读取环境变量
│       ├── main.py       应用入口 + 健康检查
│       ├── l5_service.py L5 问答流水线接线（索引做进程级单例，不复制脚本那 1,900 行）
│       ├── models.py     ORM：app_user / conversation / message / medicine_box
│       ├── population.py 产品标签 → 图节点映射（决策 #42）
│       └── routers/      ask / auth / conversations / medicine_box / quality / query / graph_browse
├── frontend/             Vue 3 + Vite（代理 /api → 127.0.0.1:8000）
│   ├── vite.config.js
│   └── src/
│       ├── App.vue       侧栏 + 五个工作区（记住上次所在页签）
│       ├── api.js        axios 实例（401 统一登出）
│       ├── labels.js     实体 / 关系 / 等级的英文 → 中文
│       ├── styles/theme.css  设计 token 与全局样式（顶部写明了取舍）
│       ├── views/        Login / Ask / Query / MedicineBox / Graph / DataBoard
│       └── components/   EvidenceGraph（G6 环形子图）/ RiskCard
├── scripts/              离线数据管线脚本（L1–L4、L8–L9）
│   ├── download_data.py            原始数据下载 + 完整性校验
│   ├── inspect_raw.py              原始数据体检（格式 / 规模 / 质量）
│   ├── opencmkg_io.py              OpenCMKG 读取层（两个解析坑 + 三处上游 bug 的修复）
│   ├── import_opencmkg.py          L1：骨架导入 Neo4j
│   ├── build_drug_name_mapping.py  第 0 步：中英药名映射（LLM 翻译 + 五级匹配）
│   ├── ddinter_io.py               DDInter 读取层（无序药对去重 + 等级冲突）
│   ├── import_ddi.py               L2：药物相互作用导入 Neo4j
│   ├── select_high_risk_drugs.py   L3①：按 Major 级频次选样
│   ├── insert_io.py                说明书读取层（块级换行 + 文档顺序全节 + 候选解析）
│   ├── collect_inserts.py          L3②：说明书采集（限速 / 登录 / 候选落地）
│   ├── reparse_inserts.py          L3②：从 raw/ 离线重解析（改规则不必重采）
│   ├── build_eval_set.py           L4：分层抽样选评测集（11 药，标好即冻结）
│   ├── extract_baseline.py         L4：朴素基线抽取（整篇输入 + 单次调用）
│   ├── score_extraction.py         L4 第一层：原子级 P/R/F1
│   ├── build_node_gold.py          L4：节点金标准（--lookup 查词表 / --verify 校验）
│   ├── align_nodes.py              L4：原子 → 图谱节点对齐器（规则四级 + ⑤ LLM 兜底）
│   ├── extract_sections.py         L4 消融层级 2：按小节送 + JSON 约束 + generic_only
│   ├── l4_pipeline.py              L4：条目 → 原子 → 节点（**评分与入库共用这一段**）
│   ├── score_alignment.py          L4 第二层：端到端 (药,节点) 边级 P/R/F1
│   ├── check_fidelity.py           L4 忠实度：抽 100 条回原文查证（§13.5）
│   ├── verify_l4.py                ★ L4 一键自检：重算 + 断言已发布数字 + 核对产物零漂移
│   ├── import_insert_edges.py      L4 入库：CONTRAINDICATED_FOR / CAUTION_FOR → Neo4j
│   ├── l5_*.py                     L5：意图 → 实体链接 → 改写 → Text2Cypher → 回答（六步各一个文件）
│   ├── check_graph_quality.py      L8：五个质量靶点扫描 → data/quality/graph_quality.json
│   ├── flag_junk_nodes.py          L8：垃圾药名**标记而非删除**（30 个，可 --unflag 回滚）
│   └── eval_report.py              L9：汇总各评测产物 → docs/评测总表.md
└── docs/                 需求与技术方案基线、数据源实测报告、图谱质量报告、
                          性能测量报告、评测总表、药名映射实验报告、论文素材
```

## 数据来源

原始数据**不入库**，靠下面的地址重新下载（这也是仓库保持轻量的原因）。

| 数据 | 用途 | 地址 | 许可证 |
|---|---|---|---|
| OpenCMKG | 图谱骨架：疾病 / 药物 / 症状 / 食物 / 科室 / 生产商 | <https://github.com/RuiqingDing/OpenCMKG> | 仅学术研究 |
| DDInter | 药物相互作用 + 严重程度（**无机制与处理建议**） | <https://ddinter.scbdd.com/download/> | CC BY-NC-SA 4.0 |
| 丁香园用药助手 | 说明书全文：禁忌、注意事项、儿童用药等 | <https://drugs.dxy.cn/> | 公开可访问的聚合平台；⚠️ **二手转录，非监管原件** |

> ⚠️ **许可证合规**：DDInter 为非商业（NC）+ 相同方式共享（SA）。本项目属学术非商业用途，但若公开分发衍生图谱须采用同协议。**DrugBank 禁止再分发，不入库。**

## 用药风险提示

智能问答、用药查询和药箱共用 `backend/app/interaction_guidance.py`。联用查询按当前图谱返回 `interaction_status`，请勿仅根据结果条数判断能否同服。

| 状态 | 含义 |
|---|---|
| `graded` | 已查到组合记录，严重程度有分级。分级不是个人用药建议。 |
| `unknown_severity` | 已查到组合记录，但没有明确的严重程度分级。 |
| `no_record` | 两种药分别有相互作用数据，但未查到这一组合的记录。 |
| `insufficient_data` | 至少一种药缺少相互作用数据，暂无法评估。 |

后两种状态都不能确认可以同服。澄清、查询失败和未识别药名不返回上述结论；空证据不显示核对通过。看板将人群和过敏禁忌单独列出，不计入高风险药对。历史回答保留原文，重新提问可查看新提示。

## 智能问答：领域边界与演示

仅支持药品信息、相互作用、适应症、疾病用药、禁忌五类咨询。混合任务整轮拒答，提示用户单独提问。医药意图明确但药名无法识别时，返回「无实体」，不把缺少数据解释成没有风险。

多轮追问在改写前检查当前意图（上一问仅用于消解指代），改写后再分类。分类输出为空、含多个类别或不符合格式时，不进入图谱检索。纯粹的「完整药名的英文名是什么」查询可依据本地中英药名表判断意图，答案仍需图谱证据。前端保留拒答记录，但不把它作为下次追问的上下文。

联用追问只使用**紧邻一轮**历史，并从当前句与紧邻上下文中按图谱索引提取经过 `Drug` 白名单核实的药名。只有恰好两种不同药物时才补全并查询；一种时追问另一种，多于两种或药名前缀有歧义时返回候选并暂停查询，不调用生成模型替用户挑药。前端把拒答、澄清、无实体等轮次作为上下文边界，并允许从澄清候选里选择两种药后重新查询。代词补全若引入上下文之外或不在当前句中的药名，会降级为澄清。

药名简称或前缀命中多个药品时，接口按原问题片段返回 `drug_groups`（每个歧义药名一组完整候选）及已精确识别的药名，前端用单选按钮分组确认后替换原片段再查询。候选保存在消息的独立 `clarification` JSONB 字段中，不写入图谱证据，刷新或重登后可继续选择；右侧依据栏在等待确认时不显示图谱或判断结论。升级数据库执行 `alembic upgrade head`。

| 演示问题 | 预期表现 |
|---|---|
| 卡维地洛和依度沙班能一起吃吗？ | 展示图谱中的相互作用等级和出处 |
| 紧接着问：给我讲个笑话吧。 | 改写前拒答，不套用旧药名 |
| 先问「类风湿关节炎可以用哪些药？」，再问「这两种药能一起吃吗？」 | 上文多种药时不擅自选两种，返回候选让用户选择；明确选定两种后再查询 |
| 先问「医生开了骨肽片和依度沙班」，再问「这两种药能一起吃吗？」 | 紧邻上文恰好两种药时确定性补全为完整问题并查询 |
| 布洛芬是什么药？顺便推荐一部电影。 | 整轮拒答，不生成 Cypher 或证据 |
| 不存在药能治什么病？ | 说明未识别出实体，不编造适应症 |
| 林丹的英文名是什么？ / 羽毛球运动员林丹拿过几次奥运冠军？ | 前者查药品英文名，后者拒答 |

本次使用 `qwen-plus` 和 [30 条固定合成题](data/eval/l5_scope.csv) 做回归。原分类器将混合任务 B05 判为药品信息，应拒判对 15/16、用药放行 14/14；调整中 P09 曾被误拒，最终词表与模型组合应拒判对 16/16、用药放行 14/14，类别一致 30/30。题集参与了调试，这不是独立泛化评测，也不衡量医学答案正确率。

在仓库根目录运行。第一条完全离线；第二条使用已配置的模型；第三条还需要本地 PostgreSQL、Neo4j 和 JWT 配置。在线调用可能产生费用。

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\run_all_selftests.py --only scope
.\backend\.venv\Scripts\python.exe backend\scripts\run_all_selftests.py --only dialogue
.\backend\.venv\Scripts\python.exe scripts\eval_l5_scope.py
.\backend\.venv\Scripts\python.exe backend\scripts\run_all_selftests.py --only ask
```

分类明细写入 `_tmp/selftests/scope-latest.csv`，查看 `expected` 与 `actual` 不同的行即可定位误判。改动仓库根目录下的 `scripts/` 后请重启后端。
前端上下文边界可用 `cd frontend; npm run test:context` 检查（只运行断言脚本，不执行打包）。

## 开发约定

分支流程（分支 → 自测 → 手测 → 合并推送）、链路清单与验收标准，见
[`docs/需求与技术方案基线.md`](docs/需求与技术方案基线.md) 第 13、14 节。

提交信息用 `feat|fix|refactor|docs(范围): 一句话`，正文写**为什么**而不是"改了什么"——
半年后回来看，需要的是当时的判断依据。

## 自检与验收

每条链路都有可重跑的自检脚本，**输出都是「通过 N/N」**，失败会指到具体项。多数需要后端在跑。

| 脚本 | 验什么 |
|---|---|
| `backend/scripts/l7_selftest.py` | 认证与会话：注册/登录/越权/刷新不丢历史（33 项） |
| `backend/scripts/l6_selftest.py` | 药箱与风险：加删药、两两分级、人群禁忌、覆盖率口径 |
| `backend/scripts/query_selftest.py` | 查询三接口：药名前缀、疾病查药、两药相互作用 |
| `backend/scripts/graph_selftest.py` | 图谱浏览：实体检索、邻域子图、最短路径（含超时分支） |
| `backend/scripts/l9_ask_selftest.py` | `/ask` 端到端：拒答、药名候选确认、单药或双药缺数据（`missing_drugs`）、证据与候选恢复 |
| `backend/scripts/dialogue_context_selftest.py` | 简称分组、上下文边界、联用风险提示与证据异常（20 项，离线） |
| `backend/scripts/consultation_selftest.py` | 医生问诊：参与者隔离、并发接诊、未读游标、实时事件与鉴权（54 项） |
| `backend/scripts/medication_selftest.py` | 个人服药记录：本人药箱校验、时间与长度校验、区间分页、跨用户隔离、历史快照（33 项） |
| `backend/scripts/quality_selftest.py` | 质量接口与看板数据（15/15） |
| `backend/scripts/bench_latency.py` | 各接口耗时 → `docs/性能测量报告.md` |
| `scripts/verify_l4.py` | L4：重算已发布的每个数字 + 断言 16 条 + 核对产物零漂移（全离线） |
| `scripts/verify_l5_questions.py` | L5 题集与金标准的一致性 |

> ⚠️ 自检脚本里没有"看起来通过"这种写法：断言失败会直接抛，**不能用 warning 代替**。
> 当初 `verify_l4.py` 就是为了防止"改了一处、报告里数字没跟着改"才写的。

## 进度

- [x] 需求与技术方案基线
- [x] 项目骨架（数据库容器化、后端可启动、健康检查通过）
- [x] 原始数据获取与校验（OpenCMKG + DDInter，33.5 MB，SHA-256 校验通过）
- [x] **数据源实测**（格式、规模、质量全部实测；纠正基线中 9 处推测性描述）
- [x] **L1 药品骨架导入**（L1 阶段 **62,479 节点 / 354,752 边**，MERGE 幂等已验证；查出并修复上游嵌套 list bug）
- [x] **第 0 步药名映射实验**（覆盖率 27.3% / 26.7%；查出编辑距离在医药场景不可靠）
- [x] **L2 药物相互作用导入**（150,522 条 `INTERACTS_WITH` 边，MERGE 幂等已验证）
- [x] **L3 说明书采集**（选样 40 种高危药 → 采到 **36 份**可追溯说明书；【禁忌】【注意事项】全完整）
- [x] **L3 产物保真修复**（**四处缺陷**：块级换行丢失 / 白名单丢 56 个小节 / 清单被续采覆写 / 表格被拍成每格一行；正文 **644 → 9,018 行**、小节 **417 → 473**，全程零重采）
- [x] **L4 抽取基线冻结**（36/36，451,484 输入 tokens / 115.7 秒 / 0 失败；**原子级 P = R = F1 = 1.000**——并用**错位对照**证明这个满分不是恒真的）
- [x] **L4 节点词表 + 对齐器 + 端到端两层评分**（决策 #33）。对齐 **规则 78.8% → 规则+⑤ LLM 86.5%**；但真正该看的是**边级**：原子级满分之下，`(药,节点)` **边级 F1 只有 0.492（+LLM 0.624）** —— **瓶颈完全在对齐，不在抽取**
- [x] **L4 消融层级 2：按小节送 + JSON 约束 + `generic_only`**（决策 #34）。第一层仍 **1.000**，**输入 token 451,484 → 16,385（3.6%）**；边级 **F1 0.624 → 0.729**，未过滤时两方法**逐项同数** ⇒ 涨幅只来自这一个变量。标记本身条目级 **P 1.000 / R 0.889**
- [x] **L4 入库闭环**（决策 #35）。171 条 `CONTRAINDICATED_FOR` 入图（+65 节点），**验收查询全过且都是 high 置信**，**幂等与回滚实测过**。过程中修掉三个**正确性**缺陷：对齐词表 ≠ 图节点集（差 133 个，会造重复节点）、⑤ 绕过受控人群词表、9 个药名命中不了（**剂型分裂**）
- [x] **L4 验收两条都测完**（决策 #36）。**完整性**：11 篇人工金标准 → 第一层 1.000 / 边级 0.729；**忠实度**：抽 100 条回原文查证，消融层级 2 **100.0%** vs 基线 **94.0%**。**修正 §13.2 的 L4 跑通标志**——原写的「华法林 → 孕妇禁用」字面无法满足（已核对 `index.csv` 40 行，**华法林不在 L3 选样名单里**），改用样本内等价查询
- [x] **L4 一键自检** `scripts/verify_l4.py`：重算每个已发布数字 + 断言 16 条 + 核对 `data/extracted/` 零漂移。全离线（⑤ 走缓存）
- [x] **L5 问答链路**（`POST /ask`：规则意图 → Text2Cypher → 多轮改写 → 回答 → 忠实度自检；
  意图 **23/23**、Text2Cypher **22/23 = 95.7%**、改写人工复核 **41/46 = 89.1%**）
- [x] **L6 用药安全校验**（药箱、两两相互作用分级、人群与过敏禁忌；查不到时如实说
  "图谱里没有这条记录"，不给绿色安全暗示）
- [x] **L7 会话管理**（三表 + JWT + 会话/消息接口；刷新与重登不丢历史已在界面上兑现）
- [x] **L8 图谱质量校验**（`scripts/check_graph_quality.py` 五个靶点 → `docs/图谱质量报告.md`
  + `GET /quality/graph` + 数据看板页。实测有用的一点：五个靶点里有一半结论与预期不同，
  人名噪声确实是 0，超长名多数是合法疫苗株名，**照删会删坏**）
- [x] **L9 测试集评测**（三项消融：纯 LLM vs 图谱增强、单轮 vs 多轮、同厂商多模型；
  19 项指标逐项标「机械 / 人工」口径，见 [`docs/评测总表.md`](docs/评测总表.md)）
- [x] **前端五个模块**（智能问答 / 医药查询 / 我的药箱 / 图谱浏览 / 数据看板，
  与 §4.1 一一对应；视觉取舍写在 `frontend/src/styles/theme.css` 顶部）
- [ ] **L4 收尾** ← 唯一未完成项。剩下的是三个待拍板的选择（不影响 L5–L9 已跑通）：
  - **① `CAUTION_FOR` 的槽位扩不扩**（→ `Population/Disease`）？【注意事项】只有 **3.4%** 的行涉及人群，**52.9%** 是疾病/状况，现在的槽位**承载不了它的主体**；"没有金标准就不可评测"那个旧理由**已被本项目自己推翻**（忠实度可自动查）。**拍板前不抽**——槽位一变要重做。详见[§14](docs/数据源实测报告.md)
  - **② 原子切分要不要改**？`、，；` 会切开括号内举例、理由从句、后果句，是剩下假阳性边的**大头**（改它＝改冻结口径，要重标金标准并重测第一层）
  - **③ `用药` 槽位 vs §5 定义**（`奥希替尼→圣约翰草` 等 2 条边）：改 §5 还是改金标准
  - 另有 ④ 两层切分口径不一致 → **5 条边结构性不可达**（第二层召回天花板 46/51）
