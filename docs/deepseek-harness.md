# DeepSeek Harness 安装和使用

使用同一版本的 DSH TGZ 或本地解压的插件目录，保留 profile 的库路径、Python 和模型设置。已有 0.x 资料时先按[迁移和回退说明](shared-library.md)完成副本演练。

从侧栏打开「研究经验库」，顶部可以切换搜索、全库论文脉络、课题和经验。搜索精确短语，打开原句和上下文。选择两篇资料加入课题，对照任务、指标和预算，并保存自己的判断。经验页可打开有整项成功依据的做法。通过对话工具的 help 查看实际字段。capabilities、status 和 index_status 分别给出协议、主库和索引状态。

在原文工具栏点「论文脉络」，或在课题页点「课题论文脉络」。从被引论文沿箭头可找到引用它的论文，点连线能核对引用方的参考文献和具体版本。三端使用相同的图和只读 `wiki_query / paper_lineage` 操作，参数选择 `source_id`（可附 `digest`）或 `project_id`，`offset` 与 `limit` 按连线分页。工具返回的 `source_id` 是引用方，`target_id` 是被引方。

在顶部导航点「全库论文脉络」可以打开整库视图。只读操作 `wiki_query / library_lineage` 返回当前全部已发布论文及其库内直接引用。查看一条连线的依据时，传入引用方的 `source_id`、`digest` 和被引方的 `target_id`、`target_digest`，即可取得引用方原文里的位置。

语义检索复用本地 BGE-M3 与 reranker。需要在新机器安装本地模型时，用选定的解释器执行 `python store/embedding.py --setup`。只登记、查原文或精确搜索不需要调用云端模型。
