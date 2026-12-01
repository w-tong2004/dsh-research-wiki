# 资料库升级与恢复

Windows 三端默认从 %LOCALAPPDATA%\DeepSeekHarness\research-wiki\library.sqlite3 定位同一库。自定义安装请将 DSH 的 libraryPath 和跨端工具的 DSH_RESEARCH_WIKI_DB 指向同一绝对路径。迁移命令在新版源码或安装包的核心目录运行。

## 备份与核对

选择不存在的主库目标、备份文件，分别保留旧库、本地一致性备份和新版主库。备份目录应位于持久化本地磁盘。

```powershell
$original = Join-Path $env:LOCALAPPDATA 'DeepSeekHarness\research-wiki\library.sqlite3'
$master = Join-Path (Split-Path $original) 'library.v1.sqlite3'
$copy = Join-Path (Split-Path $original) 'backups\library-pre-v1.sqlite3'
python -m store.workspace_migrate migrate --source $original --target $master --backup $copy
python -m store.workspace_migrate verify --source $copy --target $master
```

对照报告逐表核验来源、证据、讨论、课题、审核和可恢复的旧版本。旧版已缺的历史版本单列。准入规则排除的执行记录可在受保护的旧备份中核查。旧镜像可用 `python -m store.legacy_files <目录>` 检查，附加 `--copy-edits-to <新目录>` 可保存手工改写和自行添加的页面。

## 激活

在候选主库上完成索引构建、真实查询、三端和回退演练。停止当前提炼及外部写任务，部署新版插件，然后切换。并发写入造成与备份不一致时，激活命令终止。重新取得一致副本并核对后再切换。

```powershell
python -m store.deployment activate --configured $original --target $master --backup $copy
```

旧库文件保留写屏障。新版每次请求会读取配置入口旁的激活记录。重载宿主可更新已经加载的工具和界面。capabilities 返回协议版本，status 返回实际读取的主库路径。向量索引是相邻的 .search-v1.sqlite3 文件，损坏或配置改变时可以重建。

## 回退

仅索引有问题时，有可用前代则调用 rollback_index。应用或库格式需要回退时，停止写任务，指定一个未使用的恢复文件。

```powershell
$recovery = Join-Path (Split-Path $original) 'backups\recovery-after-cutover.sqlite3'
python -m store.deployment restore --configured $original --recovery $recovery --backup $copy
```

恢复操作冻结新版写入，保留切换后新增、修改和删除，再把恢复后的状态发布到旧客户端配置的路径。保留原始备份、新版库与恢复镜像。恢复镜像旁的 `.v1-records.jsonl` 提供可用文本编辑器打开的课题资料关联、引文、历史版本和经验扩展记录。镜像已落盘而发布中断时，使用同一配置和恢复文件执行 `python -m store.deployment finish-restore --configured $original --recovery $recovery`。重新启用旧版本插件后，用原路径读回升级后保存的笔记。
