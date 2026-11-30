# 三个客户端共用一份资料库

## 找到实际使用的数据库

DeepSeek Harness、Codex 和 Antigravity 在同一台电脑上使用同一个 SQLite 文件。Windows 默认路径为 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。资料来源、保存的原文、索引、证据和提炼进度都在这份库里。

DSH 按 `libraryPath`、`DSH_RESEARCH_WIKI_DB`、默认路径的顺序选库。如果 DSH 已设自定义路径，在 Codex 和 Antigravity 的研究经验库 MCP 服务下设置相同的 `DSH_RESEARCH_WIKI_DB`。这个值必须是数据库**文件**的绝对路径。保存配置后重新加载服务或重开客户端。

- Codex 本地插件包使用 `mcp.json`。在插件市场的解压目录中，配置位于 `plugins/research-wiki/mcp.json`。更新本地插件后使 Codex 读取更新过的配置。
- Antigravity 使用插件目录里的 `mcp_config.json`。用户级安装的默认目录为 `%USERPROFILE%\.gemini\config\plugins\research-wiki\`。

以下是 MCP 配置中 `wiki` 服务的 `env` 示例。把示例路径改成实际路径，其余服务字段沿用现有配置。

```json
{
  "DSH_RESEARCH_WIKI_DB": "D:/Research/library.sqlite3",
  "RESEARCH_WIKI_IMPORT_ROOTS_JSON": "[\"D:/Research/papers\"]"
}
```

第二行按需设置。Codex 和 Antigravity 可直接登记你选中的文字。如需通过对话导入磁盘上的 PDF、Markdown 或 TXT，先用 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 声明可以读取的目录。`wiki_query` 的 `import_scopes` 列出目录序号，`wiki_ingest` 的 `import_file` 接收目录序号和相对路径。需要指定 Python 时，可设置 `DSH_RESEARCH_WIKI_PYTHON`。

## 用独立测试库验证

准备一份独立的临时 SQLite 路径。在 DSH 的插件设置填入该路径作为 `libraryPath`，在 Codex 和 Antigravity 的插件配置里将 `DSH_RESEARCH_WIKI_DB` 指向同一文件。重新加载客户端后，再导入示例论文或创建临时笔记。

1. 在 DSH 的可写对话中说“保存一条临时测试笔记，正文是‘跨端核验第一版’，给我来源编号”。
2. 在 Codex 给出这个编号，让它读出原文，再沿用编号把正文改成“跨端核验第二版”。
3. 在 Antigravity 给出同一个编号，核对是否读到“第二版”。试验完可以在对话里明确要求删除这条临时来源。
4. 回到 DSH 或 Codex 刷新资料页，核对结果。移除库中的来源会同步反映在共用库里，导入时使用的原始文件仍留在磁盘。

用 0.11.0 验收论文讨论要点时，在 DSH 可写对话中说“把刚才关于《示例论文》的三个要点存到这篇论文下面”。到 Codex 和 Antigravity 查看同一篇论文下的「讨论要点」，或者在对话中请求读回。

资料页适合浏览与搜索，增删改在可写对话中执行。如果资料改动后页面还显示旧内容，可点击「刷新」。更新或移除时如果版本已经变化，先重新读取并核对目标。

## 备份、升级和模型数据

- **备份前退出三个客户端**，再复制数据库。如果需要在运行中备份，使用 SQLite 的 `.backup` 或 Python 的 `Connection.backup()`，这样可以包含 WAL 中已经提交的写入。
- **升级沿用原库。** DSH 在首次写入时会进行必要的 SQLite 结构迁移。已有的 0.1 版条目仍可查询，旧版缺少的覆盖率或页码验证信息会保留为未知。更换检索模型后，用 DSH 的「仅建立索引」为对应版本重建索引。
- **本地浏览与模型对话。** 资料页的浏览、原文阅读和关键词检索在本机完成。通过对话请求的摘录会进入当前模型上下文。DSH 调用模型提炼、复核或分析研究分歧时，也会把所需片段交给选用的模型。

[回到项目首页](../README.md)
