# Research Wiki 研究经验库

在本机查询论文原文、按课题整理证据、复用经过验证的成功做法。DeepSeek Harness、Codex 和 Antigravity 使用同一份主库和核心。

| 入口 | 日常使用 |
| --- | --- |
| 搜索 | 用标题、精确原句或自然语言检索。每项标明资料类型、版本和证据位置，可打开原文或 Zotero。 |
| 课题 | 将选定的讨论和证据放入课题，对比论文的实验条件，导出带来源的 Markdown 或 CSV。 |
| 经验 | 记录整项任务的成功依据、关键步骤与适用条件，接受独立复用反馈。失败或结果不明的执行留在原实验目录。 |

论文详情保留可核对的直接引用。旧图浏览、社区、多跳召回、自动全库分歧扫描和整库 Markdown 编译均已退役。已有的人工资料和已保存的比较继续可查。

首次使用可在可写会话中导入一篇选定的论文。已有 0.x 资料库先在本地备份、迁移副本并逐项核对，再切换正式库。关键词和原文阅读可离线使用。语义搜索使用本机 BGE-M3 和重排模型。论文提炼通过所选宿主模型处理经用户授权的片段。

- [三端共享、迁移与回退](docs/shared-library.md)
- [DSH 安装与验收](docs/deepseek-harness.md)
- [Codex 安装](ports/codex/README.md)
- [Antigravity 安装](ports/antigravity/README.md)
- [构建与测试](docs/development.md)
