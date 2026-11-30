# 构建和测试

研究经验库由 DeepSeek Harness（DSH）插件、Codex 和 Antigravity 的客户端适配，以及三端共用的资料存储和检索模块组成。

| 位置 | 内容 |
| --- | --- |
| [`package.json`](../package.json)、[`index.mjs`](../index.mjs)、[`cordis.patch.yml`](../cordis.patch.yml) | DSH 插件清单、服务入口和补丁配置 |
| [`client/`](../client/) | DSH 侧栏界面源码，`client/index.js` 由构建脚本生成 |
| [`ports/`](../ports/) | Codex 和 Antigravity 的插件清单、MCP 服务、浏览界面与测试 |
| [`store/`](../store/)、[`worker.py`](../worker.py) | SQLite 存储、原文解析、检索和证据处理 |
| [`scripts/`](../scripts/)、[`tests/`](../tests/) | DSH 构建脚本和回归测试 |

DSH 的包入口、补丁和客户端资源由根目录的 `package.json` 声明，打包时按这些相对路径收录。两个客户端适配也从这个布局取用共用模块。

以下命令从仓库根目录运行，示例使用 PowerShell。

三个客户端共用发布版本号。当前源码构建 0.11.0。要重建已发布的历史版本，先检出相应的标签，例如 `v0.10.0`。

## 构建 DSH 安装包

使用 Node.js 24.9 或更高版本。

```powershell
npm ci
New-Item -ItemType Directory -Force dist | Out-Null
npm pack --pack-destination dist
tar -tf dist/dsh-research-wiki-0.11.0.tgz
```

`npm pack` 会先运行 `npm run build:client`，生成带 3D 渲染器的 `client/index.js` 和第三方许可清单。只开发界面时，可以单独运行这个构建命令。生成的 TGZ 可按 [DSH 使用指南](deepseek-harness.md) 安装。

## 构建 Codex 与 Antigravity 安装目录

使用 Node.js 22 或更高版本。历史版本可按当时的发布标签重建，例如 `codex-v0.2.0` 和 `antigravity-v0.2.0`。

| 客户端 | 默认输出目录 |
| --- | --- |
| Codex | `dist/local-ports/codex/` |
| Antigravity | `dist/local-ports/antigravity/` |

```powershell
npm ci
npm ci --prefix ports
node ports/build.mjs
```

输出目录必须尚未存在。再次构建可运行 `node ports/build.mjs dist/local-ports-next`。Codex 的安装目录以包含 `.agents/plugins/marketplace.json` 的目录为根，Antigravity 的安装目录为输出中的 `antigravity/research-wiki/`。[Codex 安装说明](../ports/codex/README.md) · [Antigravity 安装说明](../ports/antigravity/README.md)

## 运行测试

本地测试使用 Python 3.10 或更高版本。下列测试用临时数据库覆盖资料导入、原文检索、版本更新、后台任务和跨客户端读写。模拟模型用例可在离线环境重放。

```powershell
python -B -X utf8 -m unittest discover -s tests -p 'test_*.py'
python -B -X utf8 tests/smoke.py
node --test "tests/*.test.mjs"
npm test --prefix ports
```

运行 `ports` 测试前安装根目录和 `ports` 的构建依赖。浏览器测试会自动寻找常见位置的 Chrome、Edge 或 Chromium，也可以用 `WIKI_TEST_CHROMIUM` 指定浏览器可执行文件。找不到浏览器时会跳过资料页交互测试。

在桌面客户端做跨端验收时，将三个客户端指向同一个独立测试数据库。导入一篇示例论文，在 DSH 保存选定的讨论要点，再从 Codex 和 Antigravity 的论文详情及对话读回。使用同一条讨论重复保存，检查是否只显示一份关联笔记。[测试库和跨端验收](shared-library.md#用独立测试库验证)

### 可选的中英混合检索测试

按 [DSH 使用指南](deepseek-harness.md) 准备本地 BGE-M3 和重排模型，用装有模型依赖的同一个 Python 解释器运行。下面的命令假设该解释器可由 `python` 启动。

```powershell
$env:DSH_WIKI_TEST_EMBEDDINGS = '1'
python -B -X utf8 tests/test_discovery_model.py -v
Remove-Item Env:DSH_WIKI_TEST_EMBEDDINGS
```

测试会在临时库中建索引，核对中英文查询能否命中正确的论文，并检查长中文段落的切分和原文定位。
