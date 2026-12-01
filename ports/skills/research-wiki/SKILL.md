---
name: research-wiki
description: 检索本地研究经验库，按原文核对论文，保存或取回指定论文的讨论要点，按用户要求登记、更新和删除来源。
---

使用本宿主提供的 research-wiki MCP 工具。Codex、Antigravity 和 DSH 共用同一份 SQLite 资料，因此其他客户端写入的内容也会出现在这里。用户询问库内事实时先查库，不要用模型印象补原文。

- 想看覆盖范围，用 `wiki_query` 的 `index_status`。查论文、笔记和经验用 `hybrid_search`，精确短语用 `search`。阅读具体证据时用命中结果里的 `source_id`、`digest` 和字符偏移调用 `read`。答复标明来源和原句，并保留研究条件。
- 想保存选中的文字，用 `wiki_ingest` 的 `import`，给出稳定的 `source_id`。更新原文时沿用该 ID，并用刚读到的版本核验并发修改。已配置导入目录时，先查 `wiki_query.import_scopes`，再用 `wiki_ingest.import_file` 提交目录序号与相对路径。
- 用户要求把讨论要点存到某篇论文下时，先匹配论文，重名或无法确认时请用户指定。用 `wiki_query.read` 取得论文 `source_id` 和当前 `digest`，用 `wiki_ingest.discussion_save` 提交 `paper_id`、`paper_digest` 和选定要点 `content`。分别标注有原文依据的内容、讨论判断和待核对问题。已经核对的原文注明位置。只登记用户指定的内容，失败执行轨迹留在原实验目录。修改一条已有要点时附上该笔记的 `source_id` 和当前 `expected_digest`。
- 用户要求带上某篇论文之前的讨论时，用 `wiki_query.discussion_notes` 列出该论文的笔记，再读与问题有关的几条。论文版本发生变化时先重查引用位置，按新版核对的要点另存一条。回答保留讨论判断与论文原文的出处。
- 用户想理清论文引用脉络时，用 `wiki_query.paper_lineage` 或 `paper_relations`。按基准和实验设置筛选用 `paper_matrix`，需要追踪概念到原文时用 `paths`。把文献报告的同名基准和可比条件分别说明。
- 要提炼新来源，按 `progress` 的待处理位置 `read`，把精确引文、范围和该段回执传给 `checkpoint`。覆盖全文后才 `finalize`。这些条目显示为待复核。只登记原文的请求到导入完成即可。
- 查看「任务」的跨端进度用 `wiki_query.job_status`。手动继续提炼时，用 `wiki_query.extraction_targets` 找待处理来源。重试 DSH 记录的失败项时设置 `retry: true`，按该来源已有覆盖度续跑。
- 用户要求续扫论文分歧时，用 `wiki_jobs.scan_next` 获取待处理论文、当前修订和候选证据。逐组核对是否回答同一个可检验问题，核实任务、数据、指标、基线和预算，并保留证据的限制。共享术语、不同任务的绝对分数、显著和不显著都不足以证明结果相反。只使用提供的证据，未知条件填 `unknown`。可按返回的来源、修订和证据序号回查原文。
- 核对完同一篇的全部候选后，按 `scan_commit` 参数提交对应论文的 `source_id`、`digest`、`receipt`，为每个 `pair` 填写判断理由。值得后续核对的组合附 `finding`，每篇最多三组，写明两个方向及四项可比条件。没有值得保留的分歧也要说明每组为何舍弃。只有服务返回空候选时可提交空 `reviews`。调用失败或候选已变更时重新取证，完成进度只按已提交的返回计数。
- 要删除来源，先核对准确的来源 ID 和版本，再通过 `wiki_remove` 删除用户指定的来源。如果版本有变化，先报告当前版本并核对用户指的是哪份内容。删除会同时影响三个客户端。
- `wiki_curate` 用于从已登记的执行记录提炼经验卡或根据另一次执行记录写回反馈。`wiki_ccfa` 用于更新课题、主张及写作范例。读取台账和核查稿件用 `wiki_query`。`wiki_index` 处理一批索引，完成后查看覆盖进度。

每个工具接收 `action` 与 `args`。用 `{"action":"help","args":{"action":"操作名"}}` 获取准确字段。一个示例为 `{"action":"hybrid_search","args":{"query":"智能体如何利用失败记录恢复任务？","limit":5}}`。
