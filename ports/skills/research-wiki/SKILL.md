---
name: research-wiki
description: 检索本地研究经验库，按原文核对论文，保存或取回指定论文的讨论要点，按用户要求登记、更新和删除来源。
---

使用本宿主提供的 research-wiki MCP 工具。Codex、Antigravity 和 DSH 共用同一份 SQLite 资料，因此其他客户端写入的内容也会出现在这里。用户询问库内事实时先查库，不要用模型印象补原文。

- 想看覆盖范围，用 `wiki_query` 的 `index_status`。用 `search_v1` 查论文、笔记、课题或成功经验。需要原词精确匹配时设 `mode=exact`。阅读具体证据时用命中结果里的 `source_id`、`digest` 和字符偏移调用 `read`。答复标明来源和原句，并保留研究条件。
- 用户要梳理论文引用脉络时，用 `wiki_query.paper_lineage` 读取单篇论文（`source_id`、`digest`）或所选课题（`project_id`）。每条连线的 `source_id` 为引用方，`target_id` 为被引方。可用引用方的版本和偏移回读参考文献原文。图上箭头从被引论文指向引用它的论文。
- 用户要查看全库论文如何串联时，用 `wiki_query.library_lineage` 读取全部已发布论文和库内直接引用。核对具体连线时，同一操作传入两端的 ID 和版本（`source_id`、`digest`、`target_id`、`target_digest`），再按返回位置读参考文献。
- 想保存选中的文字，用 `wiki_ingest` 的 `import`，给出稳定的 `source_id`。更新原文时沿用该 ID，并用刚读到的版本核验并发修改。已配置导入目录时，先查 `wiki_query.import_scopes`，再用 `wiki_ingest.import_file` 提交目录序号与相对路径。
- 用户要求把讨论要点存到某篇论文下时，先匹配论文，重名或无法确认时请用户指定。用 `wiki_query.read` 取得论文 `source_id` 和当前 `digest`，用 `wiki_ingest.discussion_save` 提交 `paper_id`、`paper_digest` 和选定要点 `content`。分别标注有原文依据的内容、讨论判断和待核对问题。已经核对的原文通过 `evidence_refs` 记录论文版本、起止和原句；只改锚点要带 `expected_revision`，使用读取所得的 `note_revision`。只登记用户指定的内容，失败执行轨迹留在原实验目录。修改一条已有要点时附上该笔记的 `source_id` 和当前 `expected_digest`。
- 用户要求带上某篇论文之前的讨论时，用 `wiki_query.discussion_notes` 列出该论文的笔记，再读与问题有关的几条。论文版本发生变化时先重查引用位置，按新版核对的要点另存一条。回答保留讨论判断与论文原文的出处。
- 用 `ccfa_project` 列出课题；用 `project_materials` 读材料与课题修订号。在用户选定资料后用 `project_link` 加入该版资料，用 `project_compare` 对照同一课题所选论文的主张、条件和原句。用 `dimensions` 选任务、数据集、指标、基线和预算，对缺失或不同条件给出说明。需要 Markdown/CSV 时用 `project_export`。写作范例、别名和旧项目状态用 `archive_list` 读、用 `archive_export` 导出。
- 多端手工提炼时先用 `wiki_ingest.extraction_claim` 领取目标来源和修订；别的会话已领取时跳过。持有者约每 45 秒用 `extraction_renew` 续租，写入 `checkpoint`、`finalize` 时传 `lease_token`，最后 `extraction_finish` 交回。进度用 `wiki_query.task_status` 查看。
- 要提炼新来源，按 `progress` 的待处理位置 `read`，把精确引文、范围和该段回执传给 `checkpoint`。覆盖全文后才 `finalize`。这些条目显示为待复核。只登记原文的请求到导入完成即可。
- 查看「任务」的跨端进度用 `wiki_query.job_status`。手动继续提炼时，用 `wiki_query.extraction_targets` 找待处理来源。重试 DSH 记录的失败项时设置 `retry: true`，按该来源已有覆盖度续跑。
- 要删除来源，先核对准确的来源 ID 和版本，再通过 `wiki_remove` 删除用户指定的来源。如果版本有变化，先报告当前版本并核对用户指的是哪份内容。删除会同时影响三个客户端。
- `wiki_curate` 用于从材料中已核实的成功操作提炼经验卡或根据另一次执行记录写回反馈。`wiki_ccfa` 用于更新课题、主张及写作范例。读取台账和核查稿件用 `wiki_query`。`wiki_index` 处理一批索引，完成后查看覆盖进度。

每个工具接收 `action` 与 `args`。用 `{"action":"help","args":{"action":"操作名"}}` 获取准确字段。一个示例为 `{"action":"search_v1","args":{"query":"智能体如何选择已有经验？","limit":5}}`。

导出单份资料使用 `wiki_query.source_export`，传来源 ID 和摘要。单卡导出用 `experience_export`，传 wiki URI。保存个人假设时逐条标注引文与主张的关系 `supports`、`limits` 或 `contradicts`。调整卡片边界或停用时用 `wiki_curate.experience_update` 并附读取时的 revision。只登记库外失败复用的运行标识和简短原因，使用 `experience_feedback` 的 external_run_id，不导入失败轨迹。
