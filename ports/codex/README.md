# 研究经验库 · Codex 本地版

在 Codex 对话中查询已有论文和经验，回到原文核对证据，或按来源 ID 添加、更新与删除资料。这个版本运行在本机，使用与 DSH、Antigravity 相同的 SQLite 文件和已有的本地检索模型。

## 打开资料库

在支持 MCP Apps 的 Codex 桌面版，可以把资料库固定到左侧导航。

1. 点击窗口最左侧的「…」（探索），找到「研究经验库」。
2. 将鼠标移到这一行，点击右侧图钉「固定到侧边栏」。Codex 会保存这项个人偏好。
3. 关闭菜单，点击左侧新增的「研究经验库」图标，即可打开资料列表。以后想移除入口，可在同一菜单点击「从侧边栏取消置顶」。

也可以在新对话中说 **打开研究经验库**。对话工具会提供可在本机单独打开的浏览链接。

打开后默认进入「资料」。待提炼资料可以直接点标题读原文。已发布资料先显示证据页，再点「阅读来源原文」。长文用「上一段」「下一段」翻阅。「关系图」显示已经提炼出的证据关联。

页面读取三个客户端共用的资料库。要添加、修改或删除资料，直接在 Codex 对话里说明要操作的内容和来源。

## 安装

解压整个 Codex 安装包。将含有 `.agents/plugins/marketplace.json` 的外层目录添加为本地插件市场，再安装 `research-wiki@research-wiki-local`。例如，在解压后的外层目录打开 PowerShell，执行：

```powershell
codex plugin marketplace add (Get-Location).Path
codex plugin add research-wiki@research-wiki-local
```

在 Codex 打开新对话，输入“用研究经验库查看索引进度，只返回资料数量”。默认需要 Node.js 22+ 和 Python 3.10+。本机已安装 DSH 配套 Python 时会优先复用。

## 共用同一个库

Windows 的默认文件为 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。两种插件使用相同的定位规则。DSH 使用自定义路径时，在两端的 MCP 配置中把 `DSH_RESEARCH_WIKI_DB` 指向同一个绝对文件。原文、索引和个人数据库均留在本机；发给当前会话的检索结果会进入该会话的模型上下文。

| 要做的事 | 工具 |
| --- | --- |
| 打开可点击的研究经验库界面 | `wiki_browse` |
| 查索引进度、检索、打开版本化原文或核对课题台账 | `wiki_query` |
| 添加资料、更新选中的来源、分段提炼 | `wiki_ingest` |
| 整理经验卡、记录后续验证 | `wiki_curate` |
| 写入课题、主张和范例 | `wiki_ccfa` |
| 构建一批本地索引 | `wiki_index` |
| 删除明确指定的来源及关联记录 | `wiki_remove` |

更新用原有的 `source_id` 和刚读到的 `expected_digest`。删除用 `source_id`、当前 `digest`。版本变化时可重新核对，其他客户端会看到已提交的改动。删除资料不会删除导入它时选择的磁盘文件。

保存选定的文字可直接导入。如需让工具读取指定文件夹的 PDF、Markdown 或 TXT，在 MCP 服务的 `env` 中用 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 配置允许的绝对目录数组。此时可用 `wiki_query.import_scopes` 查看目录序号，用 `wiki_ingest.import_file` 指定序号与相对路径。
