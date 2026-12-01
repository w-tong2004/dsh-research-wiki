# Antigravity（反重力）安装与使用


## 安装

准备 Node.js 22+、Python 3.10+ 和支持 MCP Apps 的 Antigravity 桌面版。左侧入口已在 Windows 上的 Antigravity 2.36.0 实测。已有符合要求的 DSH 配套 Python 时，插件会优先复用。[Antigravity MCP Apps 文档](https://antigravity.google/docs/mcp-apps/)

1. 解压 1.2.1 安装包，`research-wiki` 目录应包含 `plugin.json`、`mcp_config.json`、`server.mjs` 和 `browser.html`。
2. 退出 Antigravity。在 Windows 文件资源管理器的地址栏输入 `%USERPROFILE%\.gemini\config\plugins`，把整个 `research-wiki` 文件夹复制进去。首次安装可创建缺少的目录。升级时覆盖同名插件文件。如果曾修改 `mcp_config.json`，先记录自定义设置，覆盖后重新填入。
3. 核对最终路径是 `%USERPROFILE%\.gemini\config\plugins\research-wiki\plugin.json`。用平时的快捷方式重新打开 Antigravity。

这是当前用户的全局插件目录 `~/.gemini/config/plugins/`。只想在一个项目中使用，可把整个 `research-wiki` 文件夹放到该项目的 `.agents/plugins/`，再打开这个项目。[Antigravity 插件目录文档](https://antigravity.google/docs/plugins#manual-plugin-installation)

### 用 CLI 安装或升级

已安装 Antigravity CLI 时，也可先退出桌面版，在包含 `research-wiki` 的上一级目录运行以下命令。列表应显示 `research-wiki` 为启用状态，版本与安装包一致。随后重新打开桌面版。

```powershell
agy plugin validate ./research-wiki --strict
agy plugin install ./research-wiki
agy plugin enable research-wiki
agy plugin list --json
```

## 使用

从左侧 Plugins 打开研究经验库，或在对话中说「打开研究经验库」。搜索结果可按版本定位原文和讨论。在课题页选择资料后可对比主张、条件和证据并导出 Markdown 或 CSV。经验页展示可复用做法及其成功执行记录。写入时选择所需资料，保存由当前可写对话执行。

## 共用已有资料库

同一 Windows 账户下，Antigravity、DeepSeek Harness（DSH）与 Codex 默认共用 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。自定义库使用相同的数据库绝对路径。另一个客户端写入后，在当前资料页点 **刷新** 就能看到改动。给对话发出的资料摘录会进入当前模型的上下文。[共用数据库与路径配置](https://github.com/w-tong2004/dsh-research-wiki/blob/main/docs/shared-library.md)

需要手动选择 Python 时，设置 `DSH_RESEARCH_WIKI_PYTHON`。希望从指定目录导入 PDF、Markdown 或 TXT 时，在 MCP 服务的 `env` 中用 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 配置允许的绝对目录数组。用 `wiki_query.import_scopes` 查看目录序号，再通过 `wiki_ingest.import_file` 指定序号与相对路径。更改环境变量后，重新启动插件服务。
