# Codex 安装与使用


## 安装

准备支持本地插件的 Codex CLI、支持 MCP Apps 的 Codex 桌面版、Node.js 22+ 和 Python 3.10+。如果已有符合要求的 DSH 配套 Python，插件会优先复用。

1. 将 1.0.0 的 Codex 包完整解压至固定目录，保留外层的 `.agents/plugins/marketplace.json` 和 `plugins/research-wiki/`。
2. 在含有 `.agents` 的外层目录打开 PowerShell，运行下面两行。
3. 重新打开 Codex 桌面版，从左侧固定入口。

```powershell
codex plugin marketplace add (Get-Location).Path
codex plugin add research-wiki@research-wiki-local
```

**从旧版升级。** 如果把新版解压到另一个目录，先执行 `codex plugin marketplace remove research-wiki-local`，然后在新的外层目录运行上面两行。这个命令移除 Codex 对旧安装目录的引用，已有资料继续保存在共用 SQLite 文件中。

## 固定到左侧并打开资料

1. 点击 Codex 窗口最左侧的 **…（探索）**，找到 **研究经验库**。
2. 将鼠标移到该行，点右侧图钉 **固定到侧边栏**。
3. 打开研究经验库后，在「搜索」查资料并按指定版本打开原文。通过「课题」选择两篇资料比较主张、实验条件和原句，或导出 Markdown、CSV。「经验」可打开已验证做法及成功记录。
4. 阅读论文时可查看讨论记录。面板发起的保存操作通过可写对话确认，也可以复制操作到对话。

## 共用已有资料库

同一 Windows 账户下，Codex、DeepSeek Harness（DSH）与 Antigravity 默认共用 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。如果 DSH 设了自定义路径，让 Codex 的 MCP 服务使用同一个绝对文件路径。给对话发出的资料摘录会进入当前模型的上下文。[共用数据库与路径配置](https://github.com/w-tong2004/dsh-research-wiki/blob/main/docs/shared-library.md)

## 常见问题

- **终端找不到 `codex plugin`。** 检查 `codex --version` 和 `codex plugin --help`，确认终端使用支持插件命令的 Codex CLI。
- **安装命令找不到本地插件市场。** 运行 `Test-Path .agents/plugins/marketplace.json`。返回 `False` 时，回到含 `.agents` 的解压外层目录再执行命令。
- **探索菜单里没有插件。** 确认安装命令成功后重新打开桌面版，并检查桌面版是否支持 MCP Apps。也可先在新对话里说 **打开研究经验库**，检查工具能否打开本机浏览链接。
- **页面打开了，但缺少已有资料。** 检查当前账户以及 MCP 服务的数据库路径。若另两端刚写入资料，先点资料页中的 **刷新**。

## 对话工具

| 要做的事 | 工具 |
| --- | --- |
| 打开可点击的研究经验库界面 | `wiki_browse` |
| 查看任务进度和待提炼资料、检索原文或核对课题台账 | `wiki_query` |
| 添加资料、更新选中的来源、分段提炼 | `wiki_ingest` |
| 整理经验卡、记录后续验证 | `wiki_curate` |
| 写入课题、主张和范例 | `wiki_ccfa` |
| 构建一批本地索引 | `wiki_index` |
| 移除明确指定的来源及关联记录 | `wiki_remove` |

更新使用原有 `source_id` 和刚读到的 `expected_digest`。删除使用 `source_id` 和当前 `digest`。若版本变化，请重新读取并确认。移除库内来源后，磁盘上的原始导入文件仍可在原位置找到。

保存选定文字可直接导入。希望从指定文件夹导入 PDF、Markdown 或 TXT 时，在 MCP 服务的 `env` 中用 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 配置允许的绝对目录数组。再通过 `wiki_query.import_scopes` 查看目录序号，用 `wiki_ingest.import_file` 指定序号与相对路径。
