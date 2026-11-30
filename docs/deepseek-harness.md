# DeepSeek Harness 使用指南

## 安装与第一次导入

需要 DeepSeek Harness Desktop `>=0.2.2-rc.5 <0.2.3`、Node.js 24.9+ 和 Python 3.10+。DSH 优先使用随应用安装的 Python，也可通过插件的 `python` 设置或 `DSH_RESEARCH_WIKI_PYTHON` 指定解释器。

1. 下载 [DSH 0.10.0 安装包](https://github.com/w-tong2004/dsh-research-wiki/releases/download/v0.10.0/dsh-research-wiki-0.10.0.tgz)。
2. 在桌面版点 **插件 → 添加插件**，选中下载的 `.tgz` 并启用。点左侧的 **研究经验库**。
3. 在可写对话里说“把当前工作区的 `notes.md` 导入研究经验库，只登记，先别提炼”。到 **研究经验库 → 资料** 打开这份笔记，或从顶部搜一句原文。

升级后继续使用已有数据库。路径、备份和跨客户端使用见 [资料库指南](shared-library.md)。

## 导入论文、批量提炼与续跑

有文本层的 PDF 优先由 PyMuPDF4LLM 转成 Markdown，并尽量保留页码、标题和表格。解析器不可用时会尝试 pypdf。扫描件需要先做 OCR。旧资料可继续使用已有文本和证据偏移。

1. 在可写对话中说“把这个文件夹里的论文全部登记进经验库，只导入原文”。相当于调用 `wiki_ingest` 的 `sync` 并设置 `register_all: true`。登记完就可以关键词搜索。
2. 打开 **研究经验库 → 任务 → 续跑待提炼资料** 生成摘要和证据。若只需给论文建语义索引，选 **仅建立索引**。
3. 可暂停，也可离开任务页。已完成的片段留在 SQLite，关闭 DSH 后可以下次续跑。失败原因会显示在任务页，可按当前版本重试。

在「资料」打开论文，可以看进度、摘要或带原句的证据。点击研究问题、方法或「关系图」可查看关联资料。任务运行需要当前可写会话，浏览与搜索可在只读环境使用。

## 用自己的问题找相关论文

打开 **找相关论文**，输入想研究的问题，例如“智能体执行失败后，怎样用历史经验选下一步动作？”系统限定论文类型，每篇显示一次，也覆盖已登记但尚未提炼的论文。点击「查看命中原文」核对上下文。

默认可查看关键词结果。要使用语义向量检索和重排，在仓库根目录或 DSH 安装包解压后的 `package` 目录执行以下命令。

```powershell
$wikiPython = Join-Path $env:USERPROFILE '.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe'
& $wikiPython store/embedding.py --setup
& $wikiPython store/embedding.py --verify
```

若 DSH 安装在自定义位置，把 `$wikiPython` 换成插件实际使用的解释器。首次安装模型需要联网，随后可离线检索。编码器与重排模型合计约 1.17 GB。仅需要编码器时可为安装命令加 `--encoder-only`。可用 `DSH_RESEARCH_WIKI_SEMANTIC_HOME` 指定模型目录。[BGE-M3 ONNX](https://huggingface.co/gpahal/bge-m3-onnx-int8/tree/2b34e84df040034d4b9eabb62383a87c18955822) · [BGE reranker ONNX](https://huggingface.co/onnx-community/bge-reranker-v2-m3-ONNX/tree/6f5ff65298512715a1e669753bc754d2bc8f367b)

模型就绪后，在 **任务 → 仅建立索引** 建立索引。大库首次构建可能耗时，可暂停和续跑，已完成的部分会先进入搜索结果。若需要检索笔记、对话和其他资料，使用顶部搜索里的「混合检索」。结果会标出实际命中的检索通道，可点开对应版本的原文。

## 核对证据与研究分歧

每条发现记录原句、来源版本和位置。新导入的 PDF 可使用解析器返回的物理页码。引文在文中出现多次时，定位需要较长摘录、确切偏移或能区分位置的页码。DSH 会对通过定位和字段检查的候选发起模型复核，核对主张、数值、比较对象和条件。

论文发布后默认检索其他论文的已复核条目。每篇最多选 12 对候选给模型比较，保存双方原句、方向和可比条件。自动发现的相反方向先记为候选，再核对任务、指标、基线和预算。可以在 **研究分歧 → 打开论文分歧扫描任务** 扫描已有论文，也可在问题页点「用模型分析分歧」。要跳过某次导入的自动核对，可传入 `analyze_on_publish: false`。

提炼、复核和分歧分析默认使用对应会话的模型。可在插件配置中为提炼和复核指定 `extractionModel` 和 `auditModel`，值为含 `provider` 与 `model` 的对象。复核未单独指定时沿用提炼路由。

## 从关系图回到原文

从左侧 **研究经验库 → 关系图** 进入全局图。展开社区或双击节点，可以按需加载邻近的研究问题、方法和论文。论文、研究问题和方法的详情提供局部图，可在 1 跳和 2 跳之间切换。

点击带证据的连线，证据面板会显示这条关系的依据。点摘录的原文入口可查看对应版本。引用、共引、概念归属和对照记录有分别标注的关系类型。

## 工具与进阶工作流

对话里可以直接描述要做的事。每个工具都可用 `{"action":"help"}` 查看参数。

| 工具 | 常用操作 |
| --- | --- |
| `wiki_query` | 混合检索 `hybrid_search`、原文 `read`、章节 `sections`、多跳证据 `paths`、进度和经验卡 |
| `wiki_ingest` | 导入 `import`、目录同步 `sync`、分段处理 `process`、经验整理 `experience_distill` |
| `wiki_curate` | 概念聚类 `ontology_rebuild`、别名与复核、经验反馈、导出 Wiki `compile_wiki`、巡检 `wiki_lint` |
| `wiki_ccfa` | 课题与主张台账、引文和数值检查、写作范例、公开检索词、竞品快照、实验协议与写作材料 |
| `wiki_jobs` | 启动、查看和暂停提炼、索引及分歧扫描 |

- **概念与 Wiki。** 对 `problem` 或 `method` 运行 `ontology_rebuild`。可用 `python -m store.ontology --setup` 安装 Leiden 社区分析的可选依赖。「关系图」的社区视图可查看概念关联和证据路径。需要本地 Markdown 镜像时，用 `compile_wiki` 在数据库旁生成 `wiki/`，再用 `wiki_lint` 检查过期内容或证据状态。
- **课题与审计。** 在「课题与审计」台账登记主张和证据。用 `ccfa_audit` 核对引用键、已登记来源和明确的计算，或用 `ccfa_packet` 将材料导出到指定的新 JSON 文件。审核结果仍需回到原文核对。
- **经验复用。** 把选中的执行记录作为 `trajectory` 登记，再提炼触发条件、步骤和出处。在「范例与 Agent 经验」查看卡片。后续反馈需要另一次执行的证据，重复事件不会重复计分。可选 Mnemon 连接支持逐级查看标题、做法和原文。需要关闭时设置 `mnemonBridge: false`。

### 同步与来源版本

普通目录同步默认每页 40 个文件，使用 `next_cursor` 继续。可以识别的改名或相同文件会沿用来源编号。文件信息不足或启用 `verify: true` 时核验文件字节。普通导入和同步默认最多处理三个片段，剩余资料可在任务页续跑。

来源更新后重新分段。提炼完成前，旧发布结论与原文仍可回看，并标为「待更新」。移除库里的来源会撤下相关提炼，后续目录同步跳过该来源。可以显式重新导入来恢复。

[回到项目首页](../README.md)
