# DeepSeek Harness 安装和使用

使用同一版本的 DSH TGZ 或本地解压的插件目录，保留 profile 的库路径、Python 和模型设置。已有 0.x 资料时先按[迁移和回退说明](shared-library.md)完成副本演练。

从侧栏打开「研究经验库」，顶部可以切换搜索、全库论文脉络、课题和经验。搜索精确短语，打开原句和上下文。选择两篇资料加入课题，对照任务、指标和预算，并保存自己的判断。经验页可打开有整项成功依据的做法。通过对话工具的 help 查看实际字段。capabilities、status 和 index_status 分别给出协议、主库和索引状态。

在原文工具栏点「论文脉络」，或在课题页点「课题论文脉络」。从被引论文沿箭头可找到引用它的论文，点连线能核对引用方的参考文献和具体版本。三端使用相同的图和只读 `wiki_query / paper_lineage` 操作，参数选择 `source_id`（可附 `digest`）或 `project_id`，`offset` 与 `limit` 按连线分页。工具返回的 `source_id` 是引用方，`target_id` 是被引方。

在顶部导航点「全库论文脉络」可以打开从早到晚排列的整库时间线。横向按年份分栏，密集年份按月展开。箭头始终从被引论文指向引用它的论文，论文日期由书目或版本记录确定。只读操作 `wiki_query / library_lineage` 返回当前全部已发布论文、日期依据及库内直接引用。查看一条连线的依据时，传入引用方的 `source_id`、`digest` 和被引方的 `target_id`、`target_digest`，即可取得引用方原文里的位置。

arXiv 编号提供预印本首次提交的年月。对于个人 Zotero 库的论文，插件按条目 ID 和题名核对记录，检查该论文登记的预印本链接、会议论文集和书目日期。论文集只能确认年份时，月份留空。选中论文可查看日期依据。插件以只读方式打开本机 Zotero 库，主文件被占用时可读同目录的备份。若使用自定义 Zotero 数据目录，可将 `DSH_RESEARCH_WIKI_ZOTERO_DB` 指向其 `zotero.sqlite` 文件。

语义检索复用本地 BGE-M3 与 reranker。需要在新机器安装本地模型时，用选定的解释器执行 `python store/embedding.py --setup`。只登记、查原文或精确搜索不需要调用云端模型。
