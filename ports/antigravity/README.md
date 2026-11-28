# 研究经验库 · Antigravity 本地版

在支持 MCP Apps 的 Antigravity 桌面版中，展开左侧 **Plugins**，点击 **研究经验库** 即可打开全页。点资料标题阅读原文或证据，使用搜索框查找资料，切换「关系图」查看已提炼的关联。对话中说「打开研究经验库」也可在对话旁浏览。命令行用户可通过原有工具查询资料。[Antigravity 全页与对话面板](https://antigravity.google/docs/mcp-apps/)

## 本地安装

1. 解压完整安装包。打开解压出的插件目录，确认能看到 `plugin.json`、`mcp_config.json`、`server.mjs` 和 `browser.html`。运行环境需要 Node.js 22+ 和 Python 3.10+。本机已有 DSH 配套 Python 时可直接复用。
2. 只在一个项目试用时，把整个插件目录放入该项目的 `.agents/plugins/research-wiki/`。若希望在所有项目中使用，可放到 `~/.gemini/config/plugins/research-wiki/`。
3. 打开项目，在 **Customizations → Installed** 中查看「研究经验库」。若从旧版升级后左侧尚未出现入口，在该插件的 **MCP → ⋮ → Restart** 重新加载服务。首次调用若出现 MCP 审批，核对工具名称和参数后按需允许。

已装 Antigravity CLI 的用户也可以从解压目录的上一级执行以下命令。

```powershell
agy plugin validate ./research-wiki --strict
agy plugin install ./research-wiki
agy plugin list --json
```

## 与 Codex、DSH 共用一个库

默认直接连接 DSH 和 Codex 研究经验库共用的 SQLite 文件。在 Windows 上通常是 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。三个客户端对同一条来源的新增、修改和删除会写入同一个文件，已打开的页面刷新后可见。DSH 优先采用插件配置的 `libraryPath`，其次采用 `DSH_RESEARCH_WIKI_DB`。若 DSH 使用自定义文件，请把 Antigravity 与 Codex 的 MCP 环境变量 `DSH_RESEARCH_WIKI_DB` 设为 DSH 实际使用的绝对路径。

需要显式选择 Python 时，设置 `DSH_RESEARCH_WIKI_PYTHON`。从文件导入资料前，在 `env` 中把 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 设为允许导入的目录列表，例如 `"[\"D:/papers\"]"`。调用文件导入时，第一个目录对应 `scope: 1`。更改配置后，重新加载插件的 MCP 服务再测试。

## 试一试

- “在经验库中查找关于失败恢复的研究，给我两条原文和各自的来源。”
- “打开上条命中的证据，核对原文上下文和实验条件。”
- “把以下选中的笔记登记为一个新来源，给我来源编号。”后续可用同一编号更新正文。
- “删除我刚创建的这条测试笔记。”插件会按来源编号和当前版本核对目标，原始导入文件仍在原位置。

本地搜索在你的电脑上运行。返回给对话的摘录会进入当前 Antigravity 模型的上下文。可在 Antigravity 的工具权限里按需管理读取和写入操作。[插件安装说明](https://antigravity.google/docs/plugins) · [MCP 权限](https://antigravity.google/docs/permissions)
