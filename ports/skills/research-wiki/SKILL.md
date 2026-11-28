---
name: research-wiki
description: 检索用户的本地研究经验库，按原文核对论文，或按用户要求登记、更新和删除来源，记录研究主张和 Agent 经验。
---

使用本宿主提供的 research-wiki MCP 工具。Codex、Antigravity 和 DSH 共用同一份 SQLite 资料，因此其他客户端写入的内容也会出现在这里。用户询问库内事实时先查库，不要用模型印象补原文。

- 想看覆盖范围，用 `wiki_query` 的 `index_status`。查论文、笔记和经验用 `hybrid_search`，精确短语用 `search`。阅读具体证据时用命中结果里的 `source_id`、`digest` 和字符偏移调用 `read`。答复标明来源和原句，并保留研究条件。
- 想保存选中的文字，用 `wiki_ingest` 的 `import`，给出稳定的 `source_id`。更新原文时沿用该 ID，并用刚读到的版本核验并发修改。已配置导入目录时，先查 `wiki_query.import_scopes`，再用 `wiki_ingest.import_file` 提交目录序号与相对路径。
- 要提炼新来源，按 `progress` 的待处理位置 `read`，把精确引文、范围和该段回执传给 `checkpoint`。覆盖全文后才 `finalize`。这些条目显示为待复核。只登记原文的请求到导入完成即可。
- 要删除来源，先核对准确的来源 ID 和版本，再通过 `wiki_remove` 删除用户指定的来源。如果版本有变化，先报告当前版本并核对用户指的是哪份内容。删除会同时影响三个客户端。
- `wiki_curate` 用于从已登记的执行记录提炼经验卡或根据另一次执行记录写回反馈。`wiki_ccfa` 用于更新课题、主张及写作范例。读取台账和核查稿件用 `wiki_query`。`wiki_index` 处理一批索引，完成后查看覆盖进度。

每个工具接收 `action` 与 `args`。用 `{"action":"help","args":{"action":"操作名"}}` 获取准确字段。一个示例为 `{"action":"hybrid_search","args":{"query":"智能体如何利用失败记录恢复任务？","limit":5}}`。
