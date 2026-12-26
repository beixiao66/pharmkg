# 智能用药系统 前端

Vite + Vue 3 + Element Plus + AntV G6。侧栏五个入口；“问答服务”内用标签切换 AI 与真人医生：

| 页面 | 文件 | 要点 |
|---|---|---|
| 登录 / 注册 | `views/LoginView.vue` | 左右分栏，左栏讲清"这个系统做什么、什么时候不该用" |
| 智能问答 | `views/AskView.vue` | 问答服务的“AI 智能问答”标签；左对话 / 右证据，域外问题拒答 |
| 医生问诊 | `views/ConsultationView.vue` | 问答服务的“医生在线问诊”标签；患者发起，医生接诊后真人交流 |
| 用药查询 | `views/QueryView.vue` | 药名前缀检索、疾病查推荐药、两药相互作用 |
| 我的药箱 | `views/MedicineBoxView.vue` | 药箱管理、两两相互作用、人群与过敏禁忌、覆盖率 |
| 图谱浏览 | `views/GraphView.vue` | 实体检索、邻域子图、两点最短路径 |
| 数据看板 | `views/DataBoardView.vue` | 当前用户药箱与风险摘要 |

组件只有两个：`EvidenceGraph.vue`（G6 环形子图，问答页与图谱页共用）、`RiskCard.vue`。

## 跑起来

```powershell
$node = "C:\Users\beixiao\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
$pnpm = "C:\Users\beixiao\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs"

cd frontend
& $node $pnpm install
& $node $pnpm dev          # → http://127.0.0.1:5173
```

> 上面是本机 WorkBuddy 运行时自带的 node/pnpm 路径（PATH 里没有全局 node 时用它）。
> 有全局 npm 时 `npm install` + `npm run dev` 等价。

**后端要同时开着**（前端通过 Vite 代理把 `/api` 转到 `127.0.0.1:8000`）：

```powershell
cd backend
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

## 两个刻意的选择

1. **用代理而不是直连后端**：跨域在开发期是最常见的"页面全白、控制台报错、
   后端日志却什么都没有"的来源。代理让浏览器只看到同源请求。
2. **G6 钉 v4**（`^4.8`）：v5 的 API 完全不同（`new Graph({data, node, edge})` 那一套），
   混用会直接报错。要升 v5 得整体重写这个组件。

## 样式约定

颜色、圆角、间距全在 `src/styles/theme.css` 的 `:root` 里，**页面里不写死色值**。三条硬规则：

1. **层级靠排版，不靠装饰**：卡片无阴影、圆角 6px，标题下方一条 26×2 的短线是每页唯一的重音；
   底色是近白 `#fafaf9`，没有纹理
2. **全局只有两处装饰**：`.ph-stamp`（风险等级印章）、`.ph-pouch`（药名药袋标签）。
   想加第三处之前，先回答"这是不是在用装饰补层级"——上一版就是这么变素的
3. **"未收录"不给绿色**：中文 UI 里绿色＝安全，而"图谱没收录"和"临床上没风险"是两件事。
   一律用灰色虚线章（`.ph-stamp--muted`）

⚠️ 证据图的节点配色在 `EvidenceGraph.vue` 的 `NODE_COLOR` 里，**G6 的 canvas 吃不到 CSS 变量**。
改主色时那几处十六进制要一起改，否则图里会留一个旧色。

## 页面上的 data-test 锚点

Playwright 靠它们定位（`username` / `password` / `login` / `register` / `drug-q` /
`drug-search` / `search-hits` / `save-tags` / `tag-select` / `evidence-graph` 等），
改样式不影响验收脚本。

## ⚠️ 怎么判断"前端到底起没起"——别只用一种探测法

**踩过**：我用 `Invoke-WebRequest http://127.0.0.1:5173/` 探测，超时 → 就断言
「5173 没有服务」。**而用户的前端其实一直在跑。** 三种方法一对比，真相立刻出来：

| 探测法 | 对用户手动启的服务（沙箱外） | 对我自己启的服务（沙箱内） |
|---|---|---|
| `netstat -ano \| findstr :5173` | ✓ 看到监听 | ✓ |
| 裸 TCP（`System.Net.Sockets.TcpClient`） | ✓ 连得上 | ✓ |
| `Invoke-WebRequest` | **✗ 超时** | ✓ |

**代理已排除**：`HTTP_PROXY` 等环境变量一个都没设，.NET 默认代理也是空的。
所以不是代理问题，而是**我的 HTTP 探测到不了「沙箱外进程」提供的服务**
（TCP 握手过得去、HTTP 往返过不去）。

两条规矩从此立下：

1. **判断服务在不在，先用 `netstat` + 裸 TCP**——这两样不会骗人；HTTP 探测只作参考。
2. **两种探测法结论不一致时，就说"不确定"**，别挑一个自己喜欢的当结论。
   当时我只跑了一种探测，还把它当事实说了出去。

## 错误提示

所有接口错误都走 `src/api.js` 的 `humanizeError()`。**不要把 `detail` 直接甩给用户**：
FastAPI 的 422 里 `detail` 是**数组**（每个出错字段一条），
`JSON.stringify` 出来是一坨机器话（用户实测撞到过）。

