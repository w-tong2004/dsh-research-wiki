# 研究经验库 · DeepSeek Harness、Codex 与 Antigravity

把论文、笔记和选中的 AI 问答保存在本机。用自己的话找相关论文，查看结论对应的原句和实验条件，或把验证过的做法保存成经验卡。同一台电脑上的三个客户端可以共用已有资料库，都能在可写会话中添加、修改和删除来源。

| 你使用的客户端 | 打开后能做什么 | 下载安装包 |
| --- | --- | --- |
| DeepSeek Harness（DSH） | 从侧栏「研究经验库」浏览资料、核对证据，在「任务」里批量提炼或建立索引 | [DSH 0.6.0 · TGZ](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.6.0/dsh-research-wiki-0.6.0.tgz) |
| Codex | 将「研究经验库」固定在左侧导航，一键浏览资料、搜索原文和查看关系图 | [Codex 0.2.0 · ZIP](https://github.com/w-tong2004/dsh-research-wiki/releases/download/codex-v0.2.0/research-wiki-codex-0.2.0.zip) |
| Antigravity（反重力） | 点左侧 **Plugins → 研究经验库** 浏览资料、搜索原文和查看关系图；在对话中添加、修改或删除资料 | [Antigravity 0.2.0 · ZIP](https://github.com/w-tong2004/dsh-research-wiki/releases/download/antigravity-v0.2.0/research-wiki-antigravity-0.2.0.zip) |

## 安装和第一次使用

### DeepSeek Harness

**环境要求。** DSH 插件 0.6.0 需要 DeepSeek Harness Desktop `>=0.2.2-rc.5 <0.2.3`、Node.js 24.9+ 和 Python 3.10+。

1. 从 [GitHub Releases](https://github.com/w-tong2004/dsh-research-wiki/releases/tag/v0.6.0) 下载 `dsh-research-wiki-0.6.0.tgz`。
2. 在 DeepSeek Harness Desktop 中打开 **插件 → 添加插件**，选择本地安装包并启用。左侧导航会出现 **研究经验库**。
3. 用一个小文件试跑。在可写的聊天会话中说“把当前工作区的 `notes.md` 导入研究经验库，只登记，先别提炼”。打开 **研究经验库 → 资料**，试着搜索文件里的一个短语。
4. 需要生成摘要和证据时，在 **研究经验库 → 任务** 选择 **续跑待提炼资料**。处理完成后点击资料标题，就能看摘要和对应的原句。

**导入 PDF。** 有文本层的 PDF 优先使用 PyMuPDF4LLM 生成 Markdown，保留物理页码、可识别的标题和表格。解析器不可用时会尝试 pypdf。图片扫描件须先做 OCR。旧资料沿用已经保存的文本和证据偏移，可以在来源页打开目录。

插件优先选用 DSH 配套的 Python。要指定其他解释器，可设置插件配置项 `python` 或环境变量 `DSH_RESEARCH_WIKI_PYTHON`。下文安装本地模型的 PowerShell 命令在仓库根目录或 DSH 安装包解压后的 `package` 目录运行。

### Codex

准备 Node.js 22+、Python 3.10+ 和支持本地插件的 Codex CLI。已安装 DSH 配套 Python 时，插件会优先使用它。解压 Codex ZIP，在包含 `.agents/plugins/marketplace.json` 的外层目录打开 PowerShell，执行以下命令。

```powershell
codex plugin marketplace add (Get-Location).Path
codex plugin add research-wiki@research-wiki-local
```

**固定到左侧导航。** 在支持 MCP Apps 的 Codex 桌面版，点最左侧的「…」（探索），将鼠标移到「研究经验库」一行，点右侧图钉「固定到侧边栏」。以后点击左侧的「研究经验库」图标就能直接打开。

也可以在新对话中说 **打开研究经验库**。待提炼资料点标题即可读原文，已发布资料先显示证据，再点「阅读来源原文」。对话工具还会提供本机浏览链接。添加、修改或删除资料时，在对话里说明要操作的内容和来源。[Codex 使用说明](ports/codex/README.md)

### Antigravity（反重力）

**安装或升级到 0.2.0（Windows）。** 准备 Node.js 22+ 和 Python 3.10+。左侧入口已在 Antigravity 桌面版 2.36.0 实测。

1. 下载并解压 [Antigravity 0.2.0 安装包](https://github.com/w-tong2004/dsh-research-wiki/releases/download/antigravity-v0.2.0/research-wiki-antigravity-0.2.0.zip)，得到 `research-wiki` 文件夹。里面应能直接看到 `plugin.json`、`mcp_config.json`、`server.mjs` 和 `browser.html`。
2. 退出 Antigravity。在文件资源管理器的地址栏输入 `%USERPROFILE%\.gemini\config\plugins`，把整个 `research-wiki` 文件夹复制进去。首次安装时可创建缺少的目录。从 0.1.0 升级时覆盖同名插件文件即可。完成后的清单路径应为 `%USERPROFILE%\.gemini\config\plugins\research-wiki\plugin.json`。
3. 用平时的桌面快捷方式重新启动 Antigravity。展开左侧 **Plugins**，点击 **研究经验库**。它会在主窗口打开，在资料页和聊天之间切换时，左侧入口会保留。

**打开资料和原文。** 点 **资料**，选择一条来源。已发布的论文会先显示证据，点 **阅读来源原文**，再用 **上一段 / 下一段** 翻读。也可以在顶部搜索框输入标题或原文短语。要添加、修改或删除资料，在可写对话中说明要操作的内容。默认沿用同一 Windows 账户下 DSH 和 Codex 使用的本地库，升级无需搬动数据库。

**用命令行安装。** 如果已经装了 Antigravity CLI，也可在解压后包含 `research-wiki` 文件夹的上一级目录运行以下命令，完成后重新启动桌面版。

```powershell
agy plugin validate ./research-wiki --strict
agy plugin install ./research-wiki
agy plugin enable research-wiki
agy plugin list --json
```

**左侧没看到入口时。** 先展开 **Plugins**。如果曾隐藏过入口，打开该分组的 **Show or Hide Plugins** 菜单，勾选 **研究经验库**。若仍未出现，在 **Customizations → Installed** 查看插件是否已启用，核对上面的目录层级后，完全退出并用平时的快捷方式重开。[项目内安装与自定义数据库路径](ports/antigravity/README.md)

## 三个客户端共用已有资料库

在同一台 Windows 电脑、同一用户账户下，默认数据库文件是 `%LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3`。按默认配置安装后即可使用其中的已有资料。如果 DSH 已设置 `libraryPath`，请把 Codex 与 Antigravity 的 MCP 服务环境变量 `DSH_RESEARCH_WIKI_DB` 都设为这个文件的绝对路径，再重新加载服务。DSH 优先采用 `libraryPath`，其次采用 `DSH_RESEARCH_WIKI_DB`。

**用一条临时笔记验证共享。** 在三个客户端各开一个可写会话。

1. 在 DSH 里说：“保存一条临时测试笔记，正文是‘跨端核验第一版’，只登记原文，给我一个新的来源编号。”
2. 把编号给 Codex：“读出这个来源的原文，把正文改成‘跨端核验第二版’，沿用这个编号。”
3. 把同一个编号给 Antigravity：“读出这个来源现在的原文。”看到“第二版”后，再让它删除这条测试笔记。
4. 回到 DSH 刷新资料列表，或在 Codex 用编号再查一次，即可核对删除结果。这次删除会同时反映在三个客户端，原始导入文件保留在磁盘上。

## 数据与模型

- **本地保存。** 三个安装包均不含个人数据库、论文、笔记或模型权重。导入的原文、提炼结果和进度保存在本机 SQLite 中。在 Codex 或 Antigravity 中请求的摘录会进入当前模型的对话上下文。
- **模型调用。** 登记、浏览原文和关键词检索可直接使用。需要本地语义检索与重排时，再按下方步骤安装模型。DSH 的自动提炼、复核和分歧分析会调用模型。选用云端模型时，参与处理的片段会发给该模型提供方。
- **DSH 指定模型。** 提炼和复核默认使用会话所选模型。也可以在插件配置里设置 `extractionModel`，填入 `provider` 和 `model`。分歧分析使用会话模型。

## 在 Harness 主窗口浏览

在左侧导航选择 **研究经验库**。资料页列出本地论文、问答和笔记。点击资料标题可查看摘要、提炼进度或带原句的证据。点击研究问题或方法可以继续浏览相关资料。顶部搜索同时查找提炼结果和本地原文。

切换到 **研究分歧** 可核对不同来源的比较依据和复核状态。**关系图** 默认汇总来源、问题与方法之间的联系，可查看每条连线对应的证据，或切换至完整证据图。界面读取与聊天工具相同的 SQLite 库。

### 批量处理已导入的资料

1. 在聊天里说“把这个文件夹全部登记进经验库，只导入不提炼”。`sync` 工具的 `register_all: true` 会扫描整份目录并汇报数量和失败原因。登记后的原文即可关键词检索。
2. 打开侧栏 **研究经验库 → 任务**。选择 **续跑待提炼资料** 可以提炼资料。选择 **仅建立索引** 可以用本地语义模型为论文建立索引。
3. 可随时暂停。已完成片段保存在 SQLite，打开侧栏以外的面板时仍会运行。关闭宿主会停止任务，下次打开后可继续。失败原因会显示在任务页，可单独重试当前版本的失败项。

任务控制使用当前打开的可写会话。浏览与搜索可在只读环境使用。切换成只读或原会话释放后，后台任务会在后续操作时停止。

### 用自己的话找相关论文

打开 **找相关论文**，写下你想研究的问题，例如“机器人做错一步以后，能从以前的错误里找到补救办法吗？”。也可以在聊天里说“在我已导入的论文里，按这个想法找相关工作”。每篇论文显示一次，并给出匹配的标题或原文片段。点击“查看命中原文”可以核对出处。结果覆盖库里已标为论文的资料，包括待提炼的论文。

**第一步，安装本地模型。** BGE-M3 的 INT8 编码器一次生成 1,024 维向量和词项权重。独立的 BGE reranker 会对最多 20 个候选重排。两套权重及分词器合计约 1.17 GB，安装程序会核对固定修订版的 SHA-256。首次安装需要联网，此后可离线检索。

```powershell
$wikiPython = Join-Path $env:USERPROFILE '.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe'
& $wikiPython store/embedding.py --setup
& $wikiPython store/embedding.py --verify
```

仅需编码器时可加 `--encoder-only`。可用环境变量 `DSH_RESEARCH_WIKI_SEMANTIC_HOME` 单独指定模型目录。权重来源为 [BGE-M3 ONNX](https://huggingface.co/gpahal/bge-m3-onnx-int8/tree/2b34e84df040034d4b9eabb62383a87c18955822) 和 [BGE reranker ONNX](https://huggingface.co/onnx-community/bge-reranker-v2-m3-ONNX/tree/6f5ff65298512715a1e669753bc754d2bc8f367b)。

**第二步，建立索引。** 在侧栏「任务」选择「仅建立索引」。每批独立保存，暂停后可以续跑。旧版语义索引无需删除，新模型会按来源版本重新建立索引。建库期间可以查询已完成的部分，结果里会显示覆盖进度。大库首次建索引可能需要数小时。

**第三步，回到原文。**「找相关论文」限定论文类型。顶部搜索结果中的「混合检索」还会搜索笔记、对话、轨迹和范例。检索分别考虑文档摘要、证据卡和章节片段，再按各路排名融合词项、向量和图谱候选。检索结果会列出实际命中的通道。模型或向量索引缺失时仍可查看关键词结果。点击命中可打开对应版本的原文，重排得分只表示相关性。

## DSH 对话示例

| 想做的事 | 可以对 Harness 说 |
| --- | --- |
| 初次导入 | “同步这个文件夹里的论文，继续处理所有待提炼来源，直到读完。按问题、方法、研究空白和结果整理，保留原文证据。” |
| 续读 | “上次读到哪了？从保存的位置接着读完这篇论文。” |
| 保存问答 | “把我选中的这段问答存为 chat-retrieval-01。分清我的实测结果和 AI 提的猜想，以后更正时更新同一个编号。” |
| 看 Wiki 和图 | “打开「失败后检索」的方法页，列出用过它的研究问题和证据，把关系图导出到工作区的 research-graph.html。” |
| 合并标签 | “这两种叫法在我的库里指同一种方法，把「失败后检索」设为「失败触发检索」的别名。” |
| 比较论文 | “分析讨论这个问题的论文，有哪些结果值得对照？列出两边的原话、实验条件和还需要核对的地方。” |
| 查原文 | “在已保存的原文中搜索这个短语，包括还没提炼完的论文。” |
| 增减资料 | “同步上次的目录，只处理有变化的资料。”或“从经验库移除来源编号 chat-retrieval-01。” |

## 本地库如何更新

DSH 升级后沿用原库，首次写入时把 SQLite 结构迁移到 v2。语义索引由索引任务单独建立。大库首次迁移可能耗时。SQLite 使用 WAL 时，运行中备份请使用 SQLite 的 `.backup` 或 Python 的 `Connection.backup()`，它们会包含尚在 WAL 中的已提交内容。

- **导入与去重。** 目录同步每页默认扫描 40 个文件。用返回的 `next_cursor` 翻页，翻页期间新出现且排在游标之前的文件在下轮扫描发现。可识别的改名和逐字节相同的副本沿用同一来源。文件信息无法可靠判断或指定 `verify: true` 时，会核验文件字节。已完成且内容未变的来源跳过模型提炼。
- **中断与续读。** 每段独立保存进度。只有通过引文定位与字段检查的候选才送去模型复核。无候选段记录覆盖情况，未通过检查或复核的候选可在分段进度里看原因。默认一次导入或同步最多处理三个片段，剩余资料可用任务页续跑。`extract: false` 只登记原文。
- **版本与移除。** 文件内容更新后按新版本重新分段。新版尚在提炼时，Wiki 保留旧版结论、原句及“待更新”标记。全部片段完成后统一切换。移走原文件后仍可查已保存的来源。明确移除来源会撤下该来源的提炼，并让目录同步跳过已移除的路径。要恢复可以显式重新导入文件。
- **旧库升级。** 0.1 的已发布条目可继续查询，历史条目显示为未复核。旧版没有记录的分片覆盖率和 PDF 页码验证信息会保留为未知。

## 如何判断两篇论文是否有分歧

每条发现保存原句、来源版本和原文位置。新导入的 PDF 使用解析器返回的物理页码。重复出现的引文需要能唯一定位的较长摘录、明确偏移或能消除歧义的页码。自动提炼会另发一次模型请求，复核主张、数值、比较对象和条件。从 Harness 发起的复核保留模型身份。

论文经普通导入、续读或批量任务发布后，会默认检索库中其他论文的已复核条目。按问题、方法、主张和原文词语排序，每篇最多取 12 对候选交给当前会话模型复核。即使标签写法不同也可匹配。模型只比较同一可检验问题，保存双方原句、方向及可比条件。经聊天导入或续读时，可设置 `analyze_on_publish: false` 跳过本次自动核对。

在 **研究分歧 → 打开论文分歧扫描任务** 可按篇扫描已有论文。任务可暂停，已扫描的论文版本会保留进度。若模型调用中断，已经发布的论文仍可检索，未核对完成的论文可以续跑。也可在问题页点击 **用模型分析分歧** 指定问题。自动发现的相反方向只保存为待复核候选，要升级为“可比且方向相反”，需逐项对照数据或任务、指标、基线、预算。来源改版、移除或证据复核被推翻后，相关分歧会显示为需要重新检查。

## 从源码构建 Codex 和 Antigravity 版

在仓库根目录运行以下命令。要重建已发布的安装包内容，先检出对应的 Git 标签，Codex 版为 `codex-v0.2.0`，Antigravity 版为 `antigravity-v0.2.0`。日常开发可使用主分支。

```powershell
npm ci --prefix ports
npm test --prefix ports
node ports/build.mjs
```

主分支构建会生成 `dist/local-ports/codex/` 和 `dist/local-ports/antigravity/` 两个可直接安装的目录。构建目标须是尚未创建的目录。如果已构建过，可改用新路径，例如 `node ports/build.mjs dist/local-ports-next`。

## DSH 工具与验证

DSH 默认注册五个工具。每个工具可用 `{"action":"help"}` 查看完整参数。聊天中直接描述要做的事即可。

| 工具 | 常用操作 |
| --- | --- |
| `wiki_query` | 混合检索 `hybrid_search`、章节 `sections`、多跳证据 `paths`、原文 `read`、进度和经验卡 |
| `wiki_ingest` | 导入 `import`、目录同步 `sync`、分段处理 `process`、从选定记录蒸馏经验 `experience_distill` |
| `wiki_curate` | 概念聚类 `ontology_rebuild`、别名与复核、经验反馈、生成 Markdown 镜像 `compile_wiki`、巡检 `wiki_lint` |
| `wiki_ccfa` | 课题与主张台账、引文与数值检查、写作范例、公开查询词、竞品快照、实验协议矩阵与写作材料 |
| `wiki_jobs` | 启动、查看和暂停提炼、索引或分歧扫描 |

例如，在会话中用中文说“帮我用混合检索找与失败后恢复有关的证据，再打开排名第一条的原文”。对应检索调用如下。

```json
{"action":"hybrid_search","args":{"query":"智能体执行失败后，怎样根据反馈重新选择动作？","limit":6}}
```

### 概念、引用与 Wiki

先分别对 `problem` 和 `method` 运行 `ontology_rebuild`。在插件目录运行下方命令安装可选的社区分析依赖。已安装 igraph 时使用 Leiden，返回值给出实际算法和社区数。社区表示概念相关。合并同义词需要单独的等价判定，错误别名可撤销。新提炼按当前片段检索词表，对审阅模型返回的对齐结果仅采纳已通过证据复核条目中的标签。社区可在侧栏「关系图 → 研究问题社区」或「方法社区」打开，点击成员能查看对应的证据路径。PPR 多跳检索给出实际连接路径，读者可回看两篇资料因哪个概念、共引或引文发生联系。

    & $wikiPython -m store.ontology --setup

`compile_wiki` 默认在数据库旁的 `wiki/` 写入带双向链接的 Markdown。再次编译会更新生成内容并识别手工修改的页面。`wiki_lint` 检查过期或缺少支持的证据与页面状态。镜像内容和数据库同样属于本地资料。

### 课题与审计、Agent 经验

- 在可写会话中建立课题并记录主张和证据。侧栏「课题与审计」能按项目打开台账。`ccfa_sync` 接受显式提供的 CCFA 文档内容。写作材料可用 `ccfa_packet` 导出至指定的新 JSON 文件。
- 对草稿运行 `ccfa_audit` 可核对引用键、已登记的来源和明确给出的计算。相对增幅和百分点差使用不同公式。自动检查仍需要作者核读原文。
- `ccfa_novelty` 由课题预先登记的公开词生成外部检索用词。`ccfa_monitor` 对照显式提供的竞品证据保留快照。插件本身不向外部数据库发出查询。
- 把选定的执行记录作为 `trajectory` 导入，然后生成成功做法或失败教训。经验卡保留触发条件、步骤及原始记录位置。后续反馈需给出另一次执行的证据，重复事件不会重复计分。侧栏「范例与 Agent 经验」可以打开卡片和写作范例。
- 可选 Mnemon 连接使用已安装的扩展 SDK，按 L0 标题、L1 做法、L2 原文逐级打开卡片。在插件配置中可设 `mnemonBridge: false` 关闭。旧工作流可设 `legacyTools: true` 恢复旧工具名称，需直接读写检查点时另设 `manualTools: true`。

### 提炼与本地进程

`extractionModel` 和 `auditModel` 都可配置为含 `provider`、`model` 的对象。审阅默认沿用提炼路由。DSH 收到带结果 schema 的工具声明，也兼容提供方直接返回 JSON 的情形。两个有候选的相邻片段可合并复核，各段单独验证和保存，引用必须落在本段原文内。一个计算与写入进程复用模型，两个轻量读取进程服务翻页和查原文。取消请求会在可中断的位置退出，已开始的原生推理可能需要先完成。

在插件源码目录执行以下命令。测试使用临时库，端到端用例用可控模型重放中断续读和跨论文比较。

```powershell
python -B -X utf8 -m unittest discover -s tests -p 'test_*.py'
python -B -X utf8 tests/smoke.py
node --test "tests/*.test.mjs"
```

准备好本地语义模型后，可在 PowerShell 中运行中英混合检索测试。它会创建独立的临时论文库。

```powershell
$env:DSH_WIKI_TEST_EMBEDDINGS = '1'
python -B -X utf8 tests/test_discovery_model.py -v
```
