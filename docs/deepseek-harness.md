# DeepSeek Harness 安装和使用

使用同一版本的 DSH TGZ 或本地解压的插件目录，保留 profile 的库路径、Python 和模型设置。已有 0.x 资料时先按[迁移和回退说明](shared-library.md)完成副本演练。

侧栏提供搜索、课题和经验。搜索精确短语，打开原句和上下文。选择两篇资料加入课题，对照任务、指标和预算，并保存自己的判断。经验页可打开有整项成功依据的做法。通过对话工具的 help 查看实际字段。capabilities、status 和 index_status 分别给出协议、主库和索引状态。

语义检索复用本地 BGE-M3 与 reranker。需要在新机器安装本地模型时，用选定的解释器执行 `python store/embedding.py --setup`。只登记、查原文或精确搜索不需要调用云端模型。
