# 研究经验库 · Research Wiki

**把论文证据和做过的研究经验存进一份本地库，换一个 AI 客户端也能接着用。** DeepSeek Harness、Codex 和 Antigravity 都可以从侧栏浏览资料，也可以在对话中让 Agent 调用经验库。

## 它能帮你做什么

- **提炼论文分歧。** 从已入库的论文里找出对同一问题可能有不同结论的研究。并排查看双方原文、数据集、指标、基线和实验预算，判断它们是在可比条件下得出了相反结果，还是结论各有适用条件。每条摘录都能回到对应的原文核对。
- **跨 Harness 调用研究经验。** 把选中的笔记、实验记录或 AI 问答存下来，也可以从执行记录提炼经验卡，留下试过的方法、适用条件和踩过的坑。三个客户端使用同一个本地库时，一端写入的经验，换到另一端后也可以在对话中检索和引用。

例如，你在 DeepSeek Harness 里核对了一组论文的分歧，也保存了自己的复现记录。换到 Codex 或 Antigravity 设计下一轮实验时，可以问「先查研究经验库。这些论文在哪些实验条件下结论不同？我上次复现时遇到了什么问题？」Agent 可以从同一份库里找出原文证据和旧记录，帮助你决定接下来要验证什么。

## 下载和安装

| 客户端 | 安装包 | 安装后从哪打开 |
| --- | --- | --- |
| DeepSeek Harness（DSH） | [0.10.0 · TGZ](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.10.0/dsh-research-wiki-0.10.0.tgz) | 左侧 **研究经验库** |
| Codex | [0.10.0 · ZIP](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.10.0/research-wiki-codex-0.10.0.zip) | 左侧 **…（探索）→ 研究经验库 → 图钉**，固定后可直接打开 |
| Antigravity（反重力） | [0.10.0 · ZIP](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.10.0/research-wiki-antigravity-0.10.0.zip) | 左侧 **Plugins → 研究经验库** |

三个客户端统一使用版本号 **0.10.0**。按正在使用的客户端选一个安装包。[本次发布](https://github.com/w-tong2004/dsh-research-wiki/releases/tag/v0.10.0) · [历史发布](https://github.com/w-tong2004/dsh-research-wiki/releases)

### DeepSeek Harness

需要 DeepSeek Harness Desktop `>=0.2.2-rc.5 <0.2.3`、Node.js 24.9+ 和 Python 3.10+。在 DSH 中点 **插件 → 添加插件**，选择下载的 `.tgz` 并启用，然后点左侧 **研究经验库**。有现成的资料可以直接搜索。也可以在可写对话中导入一份 Markdown，再到「资料」里核对。

[DSH 安装、论文导入、批量提炼和语义检索](https://github.com/w-tong2004/dsh-research-wiki/blob/v0.10.0/docs/deepseek-harness.md)

### Codex

需要 Node.js 22+、Python 3.10+、支持本地插件的 Codex CLI，以及支持 MCP Apps 的 Codex 桌面版。解压 ZIP，在含有 `.agents/plugins/marketplace.json` 的外层目录打开 PowerShell。

```powershell
codex plugin marketplace add (Get-Location).Path
codex plugin add research-wiki@research-wiki-local
```

在桌面版左侧点 **…（探索）**，找到「研究经验库」，悬停后点右侧图钉。也可以在新对话中说“打开研究经验库”。

[Codex 安装、升级、侧栏固定和工具说明](https://github.com/w-tong2004/dsh-research-wiki/blob/v0.10.0/ports/codex/README.md)

### Antigravity（反重力）

需要 Node.js 22+ 和 Python 3.10+。左侧入口已在 Windows 上的 Antigravity 桌面版 2.36.0 实测。

1. 解压 ZIP，得到一个含有 `plugin.json`、`mcp_config.json`、`server.mjs` 和 `browser.html` 的 `research-wiki` 文件夹。
2. 退出 Antigravity。把整个文件夹放到 `%USERPROFILE%\.gemini\config\plugins\`。从旧版升级时覆盖同名插件文件。
3. 用平时的快捷方式重开 Antigravity，展开左侧 **Plugins**，点击 **研究经验库**。

[Antigravity 项目内安装、CLI 安装和侧栏排查](https://github.com/w-tong2004/dsh-research-wiki/blob/v0.10.0/ports/antigravity/README.md)

## 使用研究工作台

- **浏览和筛选。** 从「资料」按类型或处理状态筛选。宽屏可边浏览列表边看详情，窄屏自动改用单栏。按 **Ctrl+K** 或 **⌘K** 打开检索面板，在关键词、找相关论文和混合检索间切换。
- **连读原文。** 点「阅读来源原文」，滚动时按需加载相邻段落。章节目录可以直接跳到原文，证据摘录可高亮对应位置。
- **打开 Zotero 条目。** 带 Zotero 条目标识的论文可从搜索结果或详情点击「在 Zotero 中打开」，定位到本机 Zotero 条目。
- **核对分歧。** 从「研究分歧」查看双方证据和实验条件矩阵。多来源对照支持按方法和复核状态筛选。
- **探索关系图。** 在「关系图 → 全库概览」切换 2D 或 3D。3D 可拖动旋转、缩放，并按一跳或两跳展开领域、社区及邻居。点击关系边看摘录，再点「查看这段原文」打开对应版本并高亮。论文、研究问题和方法详情也有 1–2 跳局部图。设备无法启动 WebGL 时会返回 2D。
- **看任务进度。** 「任务」显示待提炼资料、失败记录、索引和分歧扫描进度。支持对话联动的面板可直接发送任务指令，其他面板提供复制按钮。DSH 还可在这里启动或暂停后台任务。
- **保存和更新经验。** 在任一客户端的可写对话里说“把我选中的这段笔记登记到研究经验库，给我来源编号”。之后用同一个编号更新，或删除明确指定的资料。

## 共用资料库与隐私

在同一 Windows 账户下，三个客户端默认使用 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。已经在用 DSH 资料库时，按默认配置安装就能继续使用。若 DSH 配了自定义 `libraryPath`，把 Codex 和 Antigravity 的 `DSH_RESEARCH_WIKI_DB` 设为同一个文件的绝对路径。

安装包只包含插件代码、界面和文档。资料、索引和提炼进度保存在本机。浏览资料、读原文和关键词搜索可以本地完成。发到对话里的摘录，以及交给模型提炼或复核的内容，会进入所选模型的上下文。

[共享路径、迁移备份、文件导入与跨端核验](https://github.com/w-tong2004/dsh-research-wiki/blob/v0.10.0/docs/shared-library.md)

## 源码与开发

| 目录 | 内容 |
| --- | --- |
| `client/` | DeepSeek Harness 侧栏界面 |
| `store/` | 共用的资料存储、检索、索引和证据处理 |
| `ports/` | Codex、Antigravity 的 MCP 服务与资料浏览界面 |
| `docs/` | 用户指南和开发说明 |

DSH 从仓库根目录的 `package.json` 与 `index.mjs` 加载插件。构建安装包、运行测试或修改客户端界面时，请先看开发与构建指南。[开发与构建指南](https://github.com/w-tong2004/dsh-research-wiki/blob/v0.10.0/docs/development.md)

反馈问题时可以提供客户端版本、插件版本、操作步骤和脱敏后的报错。[GitHub Issues](https://github.com/w-tong2004/dsh-research-wiki/issues)
