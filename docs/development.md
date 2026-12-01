# 从同一提交构建三个客户端

核心存储在 store/library.py、store/revisions.py 和 store/workspace.py。store/grounding.py 核验原文，store/trajectory.py 核验执行结果。统一搜索入口是 store/search_v1.py，独立索引的构建和发布在 store/search_index.py。宿主共用 capabilities.mjs 与 client/view.mjs，后端请求通过 worker.py 进入。

```powershell
npm ci
npm ci --prefix ports
npm run release -- dist/release-1.0.0
```

指定一个新的输出目录。构建器生成 DSH 的 tgz、另两端的 zip 和 SHA-256 校验清单，并逐字节核对三份共享核心。Codex 从包含 .agents/plugins/marketplace.json 的外层目录安装。Antigravity 使用压缩包中的 research-wiki 作为插件根。

## 双重验证

```powershell
python -B -X utf8 -m unittest discover -s tests -p 'test_*.py'
python -B -X utf8 tests/smoke.py
node --test tests/*.test.mjs ports/tests/*.test.mjs
```

有本地 BGE 运行时的环境设置 DSH_WIKI_TEST_EMBEDDINGS=1，执行真实中英检索和分段测试。浏览器用例覆盖窄屏真实 Chromium。报告应记录可选 Mnemon SDK 的实际测试状态。

第一轮核对用例、来源版本、审核、成功准入和真实资料迁移。第二轮从安装包重新解出程序，在独立目录跑正常入口、跨端读写、后台中断和回退。检索独立验收使用固定语料和事先标注的原文位置，按主题分开开发题与封存题，记录前五条证据命中、救回、退化、冷启动和热查询延迟。真实评测题和库内容留在本机。
