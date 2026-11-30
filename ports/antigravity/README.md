# Antigravity（反重力）安装与使用

在 Antigravity 桌面版左侧 **Plugins → 研究经验库** 点开全页，可以浏览资料、搜索原文、查看证据与关系图。切回聊天后，左侧入口会保留。

## 安装

准备 Node.js 22+、Python 3.10+ 和支持 MCP Apps 的 Antigravity 桌面版。左侧入口已在 Windows 上的 Antigravity 2.36.0 实测。已有符合要求的 DSH 配套 Python 时，插件会优先复用。[Antigravity MCP Apps 文档](https://antigravity.google/docs/mcp-apps/)

1. 按[构建指南](https://github.com/w-tong2004/dsh-research-wiki/blob/main/docs/development.md#构建-codex-与-antigravity-安装目录)生成 0.11.0 安装目录，或[下载已发布的 Antigravity 0.10.0 ZIP](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.10.0/research-wiki-antigravity-0.10.0.zip)并解压。得到的 `research-wiki` 文件夹内应能直接看到 `plugin.json`、`mcp_config.json`、`server.mjs` 和 `browser.html`。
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

## 从左侧打开资料

1. 展开左侧 **Plugins**，点 **研究经验库**，再点 **资料**。
2. 选择一条来源。已发布的论文先显示证据，点 **阅读来源原文**。待提炼资料点标题即可看原文。长文用 **上一段 / 下一段** 翻阅。
3. 在顶部搜索框填入论文标题或原文中的一个短语，检查能否再次搜到同一篇。

在桌面版对话中说 **打开研究经验库**，也可以在对话旁浏览。需要添加、修改或删除来源时，在可写对话中说明具体内容和来源编号。移除库内来源后，磁盘上的原始导入文件仍可在原位置找到。

在 0.11.0 的可写对话中说“把刚才关于《论文题目》的三个要点存到这篇论文下面”，保存关联笔记。之后可从论文详情的「讨论要点」读回，也可在对话中请求读回。

## 从关系图回到原文

在 **Plugins → 研究经验库 → 关系图** 切换 2D 或 3D。选中节点后可以按一跳或两跳加载邻居。点击关系边看摘录，再点「查看这段原文」跳转到原文高亮处。

## 在任务页查看和续跑

从 **Plugins → 研究经验库** 打开面板，点右上角的 **任务** 查看共用库中待提炼和失败的数量、索引覆盖以及已完成的论文分歧扫描。点「刷新」读取最新进度。

从对话旁的研究经验库面板可以发送任务指令，也可以把选中的证据附到对话。全局页提供复制按钮，可把任务指令发到可写对话。需要启动或暂停后台任务时，可以回到 DSH 的「任务」页。

分歧扫描每次处理一篇已发布论文。`wiki_jobs.scan_next` 给出候选证据，模型逐对核对原文和实验条件后，用 `wiki_jobs.scan_commit` 提交当前版本的扫描结果。每篇完成后写入共用库，Codex 和 DSH 可以从尚未完成的论文继续。点「查看分歧记录」检查找到的候选分歧。

## 常见问题

- **左侧没有入口。** 展开 **Plugins**。如果曾手动隐藏过它，可在 **Show or Hide Plugins** 中勾选 **研究经验库**。若仍未显示，到 **Customizations → Installed** 检查对应插件是否启用，核对目录层级后完全退出并用原来的快捷方式重开。
- **升级后仍加载旧版本。** 退出桌面版后再覆盖插件文件。如果 CLI 提示文件占用，先退出桌面版和正在使用该插件的 CLI 会话，然后重试安装。
- **浏览正常，但对话工具需要审批。** 在提示中核对工具名称、参数和操作的来源，然后按需允许。[Antigravity 工具权限文档](https://antigravity.google/docs/permissions)

## 共用已有资料库

同一 Windows 账户下，Antigravity、DeepSeek Harness（DSH）与 Codex 默认共用 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。自定义库使用相同的数据库绝对路径。另一个客户端写入后，在当前资料页点 **刷新** 就能看到改动。给对话发出的资料摘录会进入当前模型的上下文。[共用数据库与路径配置](https://github.com/w-tong2004/dsh-research-wiki/blob/main/docs/shared-library.md)

需要手动选择 Python 时，设置 `DSH_RESEARCH_WIKI_PYTHON`。希望从指定目录导入 PDF、Markdown 或 TXT 时，在 MCP 服务的 `env` 中用 `RESEARCH_WIKI_IMPORT_ROOTS_JSON` 配置允许的绝对目录数组。用 `wiki_query.import_scopes` 查看目录序号，再通过 `wiki_ingest.import_file` 指定序号与相对路径。更改环境变量后，重新启动插件服务。
