# testsite — 本地测试站点

这是给爬虫用的**假站点**，用来在断网环境下完整演示、精确构造边界用例。

## 怎么启动

```powershell
# 在项目根目录执行，把 testsite 变成 http://127.0.0.1:8765
.\.venv\Scripts\python.exe -m http.server 8765 --directory testsite
```

然后在 Web 界面里，种子填 `http://127.0.0.1:8765/`，即可开始抓取。

## 站点结构（每个目录测什么）

| 路径 | 内容 | 用来验证 |
|---|---|---|
| `robots.txt` | `Disallow: /admin/`、`/tmp/`，`Crawl-delay: 1` | robots 解析与遵守、限速 |
| `index.html` | 首页，含各类链接 | 种子入口、链接提取、URL 规范化 |
| `news/p1~p5.html` | 带完整 `citation_*` meta | 六字段抽取（最准的来源） |
| `news/no_meta.html` | 只有 `<h1>`，无 meta | DOM 兜底抽取 |
| `news/broken.html` | 故意不闭合的标签 | 解析容错（不崩） |
| `deep/d1~d20.html` | 一路链 20 层的深链 | 最大深度限制、DFS 深井 |
| `files/report.pdf` | 假 PDF 文件 | PDF 识别、单独登记 |
| `admin/secret.html` | robots 禁止区 | 遵守 robots（blocked 计数） |
| `tmp/tmp.html` | robots 禁止区 | 同上 |

首页里的链接还覆盖了：外站链接（测同域限制）、404（测异常处理）、
`javascript:` 伪链接、纯锚点 `#`、`rel="nofollow"`（这些都应被跳过）。

## 为什么要本地站点（而不是抓真网站）

1. **断网也能演示**：答辩教室没网也不慌；
2. **内容可控**：想测"变更检测"就改一个 HTML 的字，再抓一次；
3. **精确构造边界**：404、robots 禁止、20 层深链、畸形 HTML，真网站凑不齐；
4. **同域验证**：所有 URL 都是 `127.0.0.1`，`same_domain`、每域限速能被精确验证。
