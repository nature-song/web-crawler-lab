# AGENTS.md — 接手必读

> 这份文件会被自动加载。读完它再动手；细节与决策记录见 `docs/06-交接说明.md`。

## 0. 一句话

《网络系统实践》课程作业：**站点更新监测助手**——自己写的爬虫引擎 + 变更检测 + Web 工作台。
不是通用爬虫平台，定位是"固定盯几个站，告诉我什么变了"。

**当前进度**：M1（能采能看）+ M2（运行记录、新增判定、变更检测、版本历史、检索筛选）已完成；
`refactor/v2` 分支已把 Web 界面重做为 iOS 浅色观感的**多页真路由**（工作台 `/`、数据 `/data`、看板 `/dashboard`、运行记录 `/runs`、设置 `/settings`）。
167 个测试全绿，ruff 零告警，最新提交以 `git log -1` 为准。本地测试站点 `testsite/` 已就位。
**课程硬性要求以根目录教学大纲 `.doc` 为准**；本文件其余“约束/不要做”是工程约定，不是大纲规定。

## 1. 现在能做什么（用户视角）

- 填种子地址 → 开始 → 实时日志/统计 → 结果表
- 三种策略：BFS / DFS / best（best 有打分：文章类 URL 优先、越深扣分）
- 遵守 robots、按域限速、URL 规范化去重、PDF 单独登记
- 六字段抽取（标题/作者/摘要/关键词/时间/URL）+ 正文指纹
- 每次运行写 `runs`；页面分 **new / changed / unchanged** 三种结果
- 五个页面：`/` 工作台（采集/实时日志/进度）、`/data` 数据（检索筛选/抽屉版本历史/按筛选导出）、`/dashboard` 看板（SVG 图表）、`/runs` 运行记录、`/settings` 默认参数持久化
- 新/变徽标；AI 接口配置（设置页：协议 OpenAI 兼容 / Anthropic Messages + Base URL + Key + 模型，Key 不回显；兼容环境变量 `DEEPSEEK_API_KEY`）+ 数据页「AI 总结新增/变更」按内容指纹缓存摘要与分类
- 运行日志支持按级别/关键词筛选（关键事件/全部/仅警告错误）
- 导出 CSV（UTF-8-BOM，支持按当前筛选带参数）；命令行入口可脱离浏览器跑

## 2. 环境与命令

- Windows + **Python 3.14**，虚拟环境 `.venv`（**不要用系统 Python 3.9**）
- 依赖：`requests`、`beautifulsoup4`、`lxml`、`pytest`、`flask`。**新增依赖先问用户**。

```powershell
.\.venv\Scripts\python.exe -m pytest -q                                   # 必须全绿
.\.venv\Scripts\python.exe -m ruff check crawler ui web tests run.py run_web.py
.\.venv\Scripts\python.exe run_web.py            # 浏览器 http://127.0.0.1:5000
.\.venv\Scripts\python.exe run.py                # 桌面版（备用）
.\.venv\Scripts\python.exe -m crawler.cli --seed https://www.python.org/ --max 5
```

## 3. 代码地图

| 路径 | 职责 | 关键点 |
|---|---|---|
| `crawler/models.py` | Task / Page / FetchResult / Stats | 谁都可以 import，它不 import 别人 |
| `crawler/config.py` | `CrawlConfig` + `validate()` | 间隔 0.05~10、并发 1~16 |
| `crawler/url_utils.py` | 规范化、同域/后缀过滤 | 8 条规则，返回 `(bool, 原因)` |
| `crawler/frontier.py` | 三种策略 + 去重 | deque / heapq |
| `crawler/fetcher.py` | HTTP、重试、编码、类型判定 | **不抛异常**，返回 `FetchResult` |
| `crawler/robots.py` | 自研解析（`*` `$`、Crawl-delay） | 用 `netloc`（含端口）拼地址 |
| `crawler/ratelimit.py` | 按域限速 | 锁内预约时间片、锁外 sleep |
| `crawler/parser.py` | 六字段 + 正文指纹 + 链接 | 去 script/style 后取前 2 万字 SHA-1 |
| `crawler/scoring.py` | best 策略打分 | 文章类 +1.5，每层 −0.5 |
| `crawler/ai.py` | AI 客户端（OpenAI 兼容 / Anthropic Messages） | 摘要+分类提示词，异常统一转 `AiError` |
| `crawler/storage.py` | SQLite：pages/runs/page_versions/log + AI 摘要 | **单写者**、批量提交、迁移先加列 |
| `crawler/engine.py` | 调度主循环 | 调度线程写库/入队，worker 只做 IO+解析 |
| `crawler/cli.py` | 命令行入口 | 演示兜底 |
| `testsite/` | 本地测试站点（静态 HTML） | 断网演示、robots/PDF/深链/兜底边界用例 |
| `web/server.py` | Flask 页面路由 + API + SSE + `CrawlService` + 设置读写 | 5 个页面路由、`/api/dashboard`、`/api/settings` |
| `web/templates/` | Jinja2 模板（`base.html` + 5 个页面） | 多页真路由，无前端框架/无构建链 |
| `web/static/` | `style.css` 设计系统 + `common.js` + 每页一个 JS | iOS 浅色卡片风，纯 SVG 图表 |
| `ui/` | Tkinter 桌面版（备用） | 与 web 共用同一个引擎 |

**事件协议**（引擎→界面，`queue.Queue`）：`log` / `page` / `stats` / `state` / `done`。

## 4. 数据模型（改库前必读）

- `pages`：一个 URL 一行"当前状态"，含 `content_hash`、`version`、`change_count`、`first_seen`、`last_seen`、`run_id`
- `page_versions`：每次内容变化追加一行（page_id + version + hash + 标题 + 时间）
- `runs`：每次采集的统计（new=`fetched`、`changed`、`unchanged`、`failed`、`dup`、`pdf`、耗时）
- `crawl_log`：只记 start / finish / fetch_error

**语义**：`save_page()` 返回 `new` / `changed` / `unchanged`；`db.dup` 是"队列里去重"，不是"库里已存在"。

## 5. 架构约束（破坏了就会烂）

1. `web/`、`ui/` 里**不许写网络请求和数据库 SQL**，只能调 `CrawlService` / `Storage`
2. `crawler/` 里**不许 import flask / tkinter**
3. 网络异常必须转成 `FetchResult(kind="error")`，不许往上层抛
4. 需要外部资源（网络、时间、文件）的地方要能注入假实现，否则测试没法离线跑
5. **改表结构必须写迁移**（`_migrate()` 里加列），并补"老库升级"测试；索引要在加列之后建
6. 新功能必须带测试；提交前 `pytest` + `ruff` 双绿

## 6. 已踩过的坑（别踩回去）

| 坑 | 教训 |
|---|---|
| `run_id` 索引建在加列之前 | 老库启动直接崩；迁移一律"先加列、后建索引" |
| robots 用 `hostname` 拼地址 | 丢掉端口，本地 8765 站点会去请求 80 |
| 空 HTML 仍走 `_store_page` | `page` 为 None → AttributeError 中断整轮；已有跳过分支 |
| best 策略从不传 `priority` | 三种策略退化成 FIFO；现在由 `scoring.task_priority` 提供 |
| 表格加载时 `reverse()` | 最新数据沉底；接口已是 id 倒序，直接按序渲染 |
| 运行结束刷新后统计归零 | 现在读 `summary.last_run` 回填 |

## 7. 已知未做 / 局限（诚实清单）

- 表头排序、分页、Excel 导出（需要 `openpyxl`，先问用户）
- 定时任务、变更主动通知（M4）
- AI：摘要+分类已可用（数据页按钮，同步最多 20 条/次、单页失败不影响其他页）；尚未做变更前后 diff 的 AI 解读、每日监测简报、失败降级为抽取式摘要，也没有 AI 配置的远程验证缓存
- 设置页只持久化默认采集参数，尚不支持 UI 修改 UA/数据库位置
- 看板已有站点分布/每日新增变更/完整率/最近变更；缺成功率图、策略对比实验模式
- SSE 单队列：多个浏览器标签会互相抢事件，队列无上限
- 时间字段启发式偏宽：页面里第一个 `<time>` 可能不是发布时间
- `max_pages` 是软上限（在飞任务计入后仍可能多 1 条）
- 不支持 JS 渲染、登录态、反反爬（写进报告局限性）

## 8. 下一步（先和用户确认顺序）

用户倾向"AI+"，但尚未确认最终顺序。建议 **A → B → C**：

### A. AI 摘要 + 分类（已落地 MVP，可继续增强）

- `crawler/ai.py` 已实现：支持 OpenAI 兼容（DeepSeek / OpenRouter / one-api / new-api 等）与 Anthropic Messages 两种协议；Base URL 自动拼接端点；Key 保存在本机 `data/settings.json`（gitignored，API 不回显明文），也兼容环境变量 `DEEPSEEK_API_KEY`。
- 数据页「AI 总结新增/变更」调用 `/api/ai/summarize`（一次最多 20 条，按 `content_hash` 缓存，摘要过期自动重算）；设置页有「测试连接」。
- 后续可做：变更前后 diff 的 AI 解读、每日监测简报、无 Key/失败时抽取式降级。

### B. 看板（P1，1~2 天）

站点分布、每日新增/变更、字段完整率、成功率；纯 SVG 手绘，不引 CDN。

### C. M2 收尾（P2，半天）

表头排序、Excel 导出（`openpyxl`）。

### D. 定时 + 提醒（P3，2 天）

系统计划任务或 APScheduler；变更时写通知表/桌面提示。

## 9. 验收流程（每次改动都做）

1. `pytest -q` 全绿、`ruff` 零错误
2. 真跑一次（界面或命令行），不能只看代码
3. 需要截图时：
   ```powershell
   .\.venv\Scripts\python.exe run_web.py --no-browser
   & "$env:ProgramFiles\...\msedge.exe" --headless=new --disable-gpu `
     --window-size=1460,1050 --screenshot=docs/web-preview.png http://127.0.0.1:5000
   ```
4. 文档三处同步：`README.md` 状态表、`AGENTS.md`（本文件）进度、`docs/03` 差距清单

## 10. 不要做的事

- 不要编造访谈记录或实验数据（报告里有【】占位等本人填）
- 不要用 `git push --force`；不要删 `requirements.txt`
- 不要引入 Scrapy 或其他爬虫框架（课程明确考手写队列/去重/限速）
- 不要把 `data/crawl.db`、`logs/`、`.venv` 提交进仓库
- 不要在高并发/高速档下抓陌生站点后还说"没事"——robots 与限速是产品的一部分
