import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import project from '../../package.json' with { type: 'json' }
import { buildBrowserHtml } from '../browser/build.mjs'

const chrome = [process.env.WIKI_TEST_CHROMIUM,
  process.env.ProgramFiles && join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
  process.env['ProgramFiles(x86)'] && join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe'),
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/chromium', '/usr/bin/google-chrome',
].find(path => path && existsSync(path))

// Runs inside an opaque-origin, script-only iframe, just like an MCP App view.
async function clickThrough(withoutWebGL) {
  const wait = async (predicate, label) => {
    for (let i = 0; i < 240; i++) {
      const value = predicate()
      if (value) return value
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    throw new Error('Timed out: ' + label + ' (' + document.body.innerText.slice(-300) + ')')
  }
  const includes = fragment => wait(() => document.body.innerText.includes(fragment), fragment)
  const click = async label => (await wait(() => [...document.querySelectorAll('button')]
    .find(b => !b.disabled && b.getClientRects().length && b.innerText.includes(label)), label)).click()
  const expect = (condition, message) => { if (!condition) throw new Error(message) }
  const type = (input, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }
  const finder = () => document.querySelector('input[aria-label="搜索图中节点"]')
  const searchBox = () => document.querySelector('input[aria-label="搜索经验库"]')
  const searchMode = name => [...document.querySelectorAll('[aria-label="检索方式"] button')].find(button => button.innerText === name)
  const mode = name => [...document.querySelectorAll('[aria-label="全库概览图模式"] button')].find(button => button.innerText === name)
  const three = () => document.querySelector('[data-renderer="3d"] canvas')
  const relation = id => document.querySelector('[data-graph-edge="' + id + '"]')
  const inspector = () => document.querySelector('[aria-label="关系证据"]')
  const zoteroButtons = () => [...document.querySelectorAll('button')]
    .filter(button => button.innerText === '在 Zotero 中打开')
  const selectNode = async name => {
    type(finder(), name)
    const match = await wait(() => [...document.querySelectorAll('[aria-label="图内节点搜索结果"] button')]
      .find(button => button.innerText === name), name)
    match.click()
  }
  try {
    await includes('示例草稿')
    if (withoutWebGL) {
      await click('关系图')
      await wait(() => mode('3D'), '3D option before WebGL check')
      mode('3D').click()
      await includes('当前环境无法使用 3D 图，已切换到 2D。')
      expect(mode('3D').disabled, '3D still enabled without WebGL')
      expect(mode('2D').getAttribute('aria-pressed') === 'true' && !three(), '2D fallback did not take effect')
      expect(document.querySelector('.rw-network canvas'), '2D canvas missing after 3D fallback')
      await selectNode('合成研究领域')
      await click('展开子社区')
      await wait(() => relation('relation-domain'), 'community expansion after WebGL fallback')
      parent.postMessage({ fixtureResult: 'passed' }, '*')
      return
    }
    expect(!document.documentElement.scrollWidth || document.documentElement.scrollWidth <= innerWidth + 1, 'horizontal overflow')
    expect(document.documentElement.style.colorScheme === 'dark', 'host theme ignored')
    expect(document.documentElement.style.getPropertyValue('--color-text-primary') === '#ddeeff', 'host token ignored')
    const focusSearch = searchBox().focus
    let requestedFocus = false
    searchBox().focus = () => { requestedFocus = true }
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true }))
    searchBox().focus = focusSearch
    expect(requestedFocus, 'Ctrl+K targets the single search input')
    expect(!document.querySelector('[aria-label="统一检索"]'), 'shortcut opened a duplicate search')
    await wait(() => document.querySelector('.rw-header-task')?.getAttribute('aria-label') === '任务，1 项失败',
      'failed count in the header')
    expect(!document.querySelector('button[aria-label="研究课题"]').getClientRects().length, 'secondary navigation is open by default')
    await click('示例草稿')
    await includes('第一段原文')
    await click('关联证据')
    await includes('草稿讨论摘要')
    await click('草稿讨论要点')
    await includes('草稿讨论要点正文')
    await click('‹ 返回')
    await includes('第一段原文')
    await click('下一段')
    await includes('最后一段原文')
    await click('上一段')
    await includes('第一段原文')
    await click('来源目录')
    await includes('检查章节')
    await click('资料')
    await includes('已发布论文')
    await click('已发布论文')
    await includes('发布摘要')
    await includes('已发布论文讨论摘要')
    await includes('论文已更新，引用的是旧版本')
    await click('已发布论文讨论要点')
    await includes('已发布论文讨论要点正文')
    await click('‹ 返回')
    await includes('发布摘要')
    expect(!zoteroButtons().length, 'unlinked source exposes Zotero launch')
    const localGraph = await wait(() => document.querySelector('.rw-graph-local > summary'), 'local graph on source detail')
    localGraph.click()
    await wait(() => document.querySelector('[data-graph-edge="relation-11"]'), 'one-hop relation')
    expect(!document.querySelector('[data-graph-edge="relation-12"]'), 'two-hop relation shown at one hop')
    await click('两跳')
    await wait(() => document.querySelector('[data-graph-edge="relation-12"]'), 'two-hop relation')
    expect(document.documentElement.scrollWidth <= innerWidth + 1, 'local graph caused horizontal overflow')
    document.querySelector('[data-graph-edge="relation-12"]').click()
    await wait(() => inspector()?.innerText.includes('待重新核对的引文'), 'stale quote in inspector')
    expect(![...inspector().querySelectorAll('button')].some(button => !button.disabled && button.innerText.includes('查看这段原文')),
      'stale quote opened an unverified text position')
    await click('返回节点详情')
    document.querySelector('[data-graph-edge="relation-11"]').click()
    await wait(() => inspector()?.innerText.includes('旧版原文'), 'archived quotation in inspector')
    await click('查看这段原文')
    await wait(() => document.querySelector('mark')?.textContent === '旧版原文', 'highlighted archived graph quotation')
    await click('关联证据')
    const readerGraph = await wait(() => document.querySelector('.rw-reader-evidence .rw-graph-local > summary'), 'local graph in reader sidebar')
    readerGraph.click()
    await wait(() => document.querySelector('.rw-reader-evidence [data-graph-edge="relation-11"]'), 'relation in reader sidebar')
    await click('‹ 返回')
    await click('阅读已发布原文')
    await includes('旧版原文')
    await click('阅读最新原文')
    await includes('修订版正文')
    const input = searchBox()
    type(input, '关键词')
    await wait(() => !input.form.querySelector('button').disabled, 'search enabled')
    input.form.querySelector('button').click()
    await includes('原文命中')
    await click('草稿命中')
    await wait(() => document.querySelector('mark')?.textContent === '关键词', 'highlighted keyword')
    await click('‹ 返回')
    await click('混合检索')
    await includes('没有找到匹配证据')
    searchMode('关键词').click()
    const zoteroSearch = searchBox()
    type(zoteroSearch, 'Zotero 测试')
    await wait(() => !zoteroSearch.form.querySelector('button').disabled, 'Zotero search enabled')
    zoteroSearch.form.querySelector('button').click()
    await includes('Zotero 测试论文')
    await includes('无匹配 Zotero 编号')
    expect(zoteroButtons().length === 1, 'Zotero action should appear only for the exact personal record')
    zoteroButtons()[0].click()
    await includes('无法打开 Zotero，可复制链接后使用。')
    await wait(() => [...document.querySelectorAll('button')].find(button => button.innerText === '复制 Zotero 链接'),
      'copy fallback after the Zotero launch failure')
    const discoveryInput = searchBox()
    type(discoveryInput, '研究检索')
    await wait(() => !discoveryInput.form.querySelector('button').disabled, 'discovery enabled')
    discoveryInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true }))
    await new Promise(resolve => setTimeout(resolve, 40))
    expect(document.body.innerText.includes('Zotero 测试论文'), 'composing Enter submitted early')
    discoveryInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    await includes('草稿命中')
    searchMode('语义找论文').click()
    await includes('当前未找到匹配论文')
    await click('关系图')
    await wait(finder, 'global graph search')
    expect(mode('2D').getAttribute('aria-pressed') === 'true', 'overview did not start in 2D')
    const graphOptions = document.querySelector('.rw-network-options')
    expect(graphOptions && !graphOptions.open, 'advanced graph options should start collapsed')
    expect(!document.querySelector('[aria-label="邻域范围"]'), 'hop selectors appeared before selecting a node')
    graphOptions.querySelector('summary').click()
    expect(document.querySelector('[aria-label="搜索全库关系"]').getClientRects().length > 0, 'advanced graph search is unreachable')
    graphOptions.querySelector('summary').click()
    expect(!relation('relation-domain'), 'community was loaded before expansion')
    mode('3D').click()
    const canvas = await wait(three, 'initialized 3D canvas')
    const gl = canvas.getContext('webgl2')
    expect(gl && !gl.isContextLost(), '3D did not initialize a real WebGL context')
    await selectNode('合成研究领域')
    await click('展开子社区')
    await wait(() => relation('relation-domain'), 'expanded subcommunity relation')
    parent.postMessage({ fixtureWideCanvas: true }, '*')
    await wait(() => innerWidth >= 900 && canvas.getBoundingClientRect().width > 460, 'wide canvas for projected edge selection')
    canvas.scrollIntoView({ block: 'center' })
    document.querySelector('[aria-label="适应画布"]').click()
    const stage = canvas.closest('[data-renderer="3d"]')
    const scene = canvas.parentElement
    let attempts = 0
    const clickCascade = await wait(() => {
      const labels = [...stage.querySelectorAll('.rw-network-three-label')]
      const root = labels.find(label => label.textContent === '合成研究领域')?.getBoundingClientRect()
      const child = labels.find(label => label.textContent === '合成子社区')?.getBoundingClientRect()
      if (++attempts % 24 === 0) document.querySelector('[aria-label="向右旋转"]').click()
      if (!root || !child || Math.hypot(root.x - child.x, root.y - child.y) < 32) return
      // With only one link visible, its midpoint is between the two projected endpoint labels.
      const position = { clientX: (root.x + child.x) / 2 - 8, clientY: (root.y + child.y) / 2 + 8,
        bubbles: true, pointerType: 'mouse', button: 0 }
      scene.dispatchEvent(new PointerEvent('pointermove', position))
      if (!scene.querySelector('.float-tooltip-kap')?.textContent.includes('上层概念')) return
      return position
    }, 'ray-picked hierarchy edge in the 3D canvas')
    scene.dispatchEvent(new PointerEvent('pointerdown', clickCascade))
    scene.dispatchEvent(new PointerEvent('pointerup', clickCascade))
    await wait(() => inspector()?.innerText.includes('上层概念'), '3D canvas selected the original edge')
    await click('返回节点详情')
    await selectNode('合成子社区')
    await click('展开相邻关系')
    await wait(() => relation('relation-member'), 'expanded community concept')
    await selectNode('合成方法')
    await click('展开相邻关系')
    await wait(() => relation('relation-11'), 'one-hop paper relation')
    expect(!document.body.innerText.includes('两跳研究空白'), 'two-hop neighbor present before expansion')
    await click('两跳')
    await click('展开相邻关系')
    await includes('两跳研究空白')
    expect(canvas === three(), 'graph expansion recreated the WebGL canvas')
    expect(document.documentElement.scrollWidth <= innerWidth + 1, 'global graph caused horizontal overflow')
    relation('relation-11').click()
    await wait(() => inspector()?.innerText.includes('旧版原文'), '3D graph opened versioned evidence')
    mode('2D').click()
    await wait(() => !three(), 'returned to 2D')
    expect(inspector()?.innerText.includes('旧版原文'), 'switch to 2D lost selected relation evidence')
    mode('3D').click()
    await wait(three, 'reopened 3D canvas')
    expect(inspector()?.innerText.includes('旧版原文'), 'switch to 3D lost selected relation evidence')
    await click('查看这段原文')
    await wait(() => document.querySelector('mark')?.textContent === '旧版原文', 'highlighted evidence from the 3D overview')
    await click('更多')
    await click('研究课题')
    await includes('浏览器测试课题')
    await click('浏览器测试课题')
    await includes('课题中还没有主张')
    await click('范例与 Agent 经验')
    await includes('还没有经验卡')
    await click('查看写作范例')
    await includes('尚未收录写作范例')
    await click('研究分歧')
    await includes('这条记录已经移除')
    await click('重试')
    await includes('还没有分歧记录')
    await click('打开论文分歧扫描任务')
    await includes('待提炼 3 份，其中失败 1 份。')
    await includes('已完成 2 / 3 份资料 · 4 个索引块')
    await includes('已扫描 1 / 3 篇已发布论文。')
    expect(document.querySelector('.rw-header-task[aria-current="page"]'), 'tasks button not active')
    expect(!document.body.innerText.includes('逐篇保存扫描进度'), 'closed prompt visible')
    const scanPrompt = [...document.querySelectorAll('summary')].find(summary => summary.innerText === '继续扫描的对话指令')
    scanPrompt.click()
    await includes('逐篇保存扫描进度')
    await click('发送到对话执行')
    await wait(() => document.documentElement.style.colorScheme === 'light', 'live host theme update')
    await click('刷新')
    await includes('已扫描 2 / 3 篇已发布论文。')
    await click('查看分歧记录')
    await includes('还没有分歧记录')
    parent.postMessage({ fixtureResult: 'passed' }, '*')
  } catch (e) { parent.postMessage({ fixtureResult: e.message }, '*') }
}

// The host proxies tools/call and deliberately never exposes its origin to the app.
function hostScript(expectedVersion) {
  const iframe = document.querySelector('iframe')
  const methods = []
  let inFlight = 0
  let peak = 0
  let zoteroLaunches = 0
  async function finish(result) {
    await fetch('/result', { method: 'POST', body: JSON.stringify({ result, methods, peak, zoteroLaunches }) })
  }
  addEventListener('message', async ({ data: msg, source }) => {
    if (msg.fixtureWideCanvas === true && source === iframe.contentWindow) {
      iframe.style.width = '930px'
      return
    }
    if (source !== iframe.contentWindow) return
    if (msg.fixtureResult) return finish(msg.fixtureResult)
    if (!msg.method) return
    methods.push(msg.method)
    const reply = result => source.postMessage({ jsonrpc: '2.0', id: msg.id, result }, '*')
    if (msg.method === 'ui/initialize') {
      if (msg.params.appInfo.version !== expectedVersion) return finish('unexpected app version')
      return reply({
      protocolVersion: '2026-01-26', hostInfo: { name: 'test-host', version: '1' },
      hostCapabilities: { serverTools: {}, message: { text: {} } },
      hostContext: { theme: 'dark', displayMode: 'inline', styles: { variables: { '--color-text-primary': '#ddeeff' } } },
      })
    }
    if (msg.method === 'ui/message') {
      const submitted = msg.params?.content?.[0]
      if (msg.params?.role !== 'user' || submitted?.type !== 'text' || !submitted.text.includes('研究经验库')) {
        return finish('invalid user message')
      }
      await fetch('/advance', { method: 'POST' })
      source.postMessage({ jsonrpc: '2.0', method: 'ui/notifications/host-context-changed',
        params: { theme: 'light', styles: { variables: { '--color-text-primary': null } } } }, '*')
      return reply({})
    }
    if (msg.method === 'tools/call') {
      if (!methods.includes('ui/notifications/initialized')) return finish('tool before initialization')
      if (msg.params.name === 'wiki_open_zotero') {
        const args = msg.params.arguments
        if (Object.keys(args).length !== 1 || args.source_id !== 'zotero-user-ABCD2345') {
          return finish('Zotero tool did not receive the exact selected source ID')
        }
        ++zoteroLaunches
        return reply({ isError: true, content: [{ type:'text', text:'Zotero unavailable in test host' }] })
      }
      if (msg.params.name !== 'wiki_query') return finish('unexpected non-reading tool')
      inFlight++
      peak = Math.max(peak, inFlight)
      try {
        const response = await fetch('/tool', { method: 'POST', body: JSON.stringify(msg.params.arguments) })
        return reply(await response.json())
      } finally {
        inFlight--
      }
    }
  })
  iframe.src = '/view'
}

function fixture(getScanRemaining) {
  const sources = [
    { source_id: 'draft', title: '示例草稿', kind: 'paper', status: 'pending', digest: '2'.repeat(64), entry_count: 0 },
    { source_id: 'ready', title: '已发布论文', kind: 'paper', status: 'pending', digest: '3'.repeat(64), published_digest: '1'.repeat(64), pending_update: true, entry_count: 0 },
  ]
  const discussions = {
    draft: { source_id: 'draft-discussion', digest: '4'.repeat(64), title: '草稿讨论要点', preview: '草稿讨论摘要' },
    ready: { source_id: 'ready-discussion', digest: '5'.repeat(64), title: '已发布论文讨论要点', preview: '已发布论文讨论摘要', paper_changed: true },
  }
  const full = '第一段原文' + '换行正文。\n'.repeat(1600) + '关键词' + '最后一段原文'
  const sourceNode = { id: 'source:ready', type: 'source', label: sources[1].title, source_id: 'ready', digest: sources[1].published_digest, paper_count: 1 }
  const methodNode = { id: 'method:fixture', type: 'method', label: '合成方法', paper_count: 1 }
  const problemNode = { id: 'problem:fixture', type: 'problem', label: '合成问题', paper_count: 1 }
  const domainNode = { id: 'domain:fixture', type: 'domain', layer: 'domain', label_type: 'problem', label: '合成研究领域', paper_count: 1, expandable: true }
  const communityNode = { id: 'community:fixture', type: 'community', layer: 'community', label_type: 'problem', label: '合成子社区', paper_count: 1,
    hierarchy_parent_ids: [domainNode.id], expandable: true }
  const gapNode = { id: 'gap:fixture', type: 'gap', label: '两跳研究空白', paper_count: 1 }
  const directRelation = { id: 'relation-11', source: sourceNode.id, target: methodNode.id, type: 'uses', directed: true, support_count: 1 }
  const secondRelation = { id: 'relation-12', source: methodNode.id, target: problemNode.id, type: 'related', directed: false, support_count: 1 }
  const domainRelation = { id: 'relation-domain', source: communityNode.id, target: domainNode.id, type: 'subtopic_of', directed: true, support_count: 1 }
  const memberRelation = { id: 'relation-member', source: methodNode.id, target: communityNode.id, type: 'member_of', directed: true, support_count: 1 }
  const gapRelation = { id: 'relation-gap', source: sourceNode.id, target: gapNode.id, type: 'identifies_gap', directed: true, support_count: 1 }
  let firstDifferences = true
  return ({ action, args }) => {
    switch (action) {
      case 'status': return { sources, counts: { ready: 0, pending: 2 } }
      case 'job_status': return { pending: 3, failed: 1, index: { indexed_sources: 2, total_sources: 3, indexed_passages: 4 },
        disagreement_scan: { total: 3, remaining: getScanRemaining() } }
      case 'page':
        assert.equal(args.include_entries, true)
        return { title: '已发布论文', pending_update: true, summary: '发布摘要', entry_count: 0, entries: [], related_pages: [],
          ...(args.name === 'ready' && { discussions: [discussions.ready] }) }
      case 'discussion_notes': return { notes: discussions[args.paper_id] ? [discussions[args.paper_id]] : [], next_offset: null }
      case 'read': {
        const discussion = Object.values(discussions).find(item => item.source_id === args.source_id)
        const draft = args.source_id === 'draft'
        const obsolete = !draft && args.digest === sources[1].published_digest
        const original = discussion ? discussion.title + '正文' : draft ? full : obsolete ? '旧版原文' : '修订版正文'
        const offset = args.offset || 0, content = original.slice(offset, offset + args.limit), end = offset + content.length
        return { content, offset, end_offset: end, total_length: original.length, next_offset: end < original.length ? end : null,
          digest: args.digest || sources[1].digest, kind: discussion ? 'note' : 'paper', snapshot: obsolete ? 'published' : 'current' }
      }
      case 'sections': return { sections: [{ title: '检查章节', ordinal: 0, start: 0 }] }
      case 'search':
        if (args.query === 'Zotero 测试') return { entries: [], summaries: [], raw_hits: [], title_hits: [
          { ...sources[0], source_id: 'zotero-user-ABCD2345', title: 'Zotero 测试论文' },
          { ...sources[0], source_id: 'zotero-user-ABCD!345', title: '无匹配 Zotero 编号' },
        ] }
        return { entries: [], summaries: [], raw_hits: [{ ...sources[0], title: '草稿命中', passage: '关键词', match_offset: full.indexOf('关键词') }] }
      case 'hybrid_search': return { channels: ['keyword'], hits: [] }
      case 'discover': return { papers: [] }
      case 'graph': return { nodes: [], edges: [] }
      case 'graph_hierarchy': return { overview: true, hierarchical: true, nodes: [domainNode], edges: [],
        source_count: 1, total_sources: 1, visible_source_count: 0, total_nodes: 1, next_offset: null, truncated: false }
      case 'graph_neighbors': {
        if (args.node_id === domainNode.id) {
          assert.equal(args.depth, 1)
          return { root_id: domainNode.id, depth: 1, nodes: [domainNode, communityNode], edges: [domainRelation],
            total_neighbors: 1, next_offset: null, truncated: false }
        }
        if (args.node_id === communityNode.id) {
          assert.equal(args.depth, 1)
          return { root_id: communityNode.id, depth: 1, nodes: [communityNode, methodNode], edges: [memberRelation],
            total_neighbors: 1, next_offset: null, truncated: false }
        }
        if (args.node_id === methodNode.id) {
          assert.ok([1, 2].includes(args.depth))
          const nodes = [methodNode, sourceNode, communityNode]
          const edges = [directRelation, memberRelation]
          if (args.depth === 2) { nodes.push(gapNode); edges.push(gapRelation) }
          return { root_id: methodNode.id, depth: args.depth, nodes, edges,
            total_neighbors: nodes.length - 1, next_offset: null, truncated: false }
        }
        assert.equal(args.node_id ?? args.name, args.node_id ? sourceNode.id : sourceNode.source_id)
        assert.ok([1, 2].includes(args.depth))
        const nodes = [sourceNode, methodNode]
        const edges = [directRelation]
        if (args.depth === 2) { nodes.push(problemNode); edges.push(secondRelation) }
        return { root_id: sourceNode.id, nodes, edges, total_neighbors: nodes.length - 1, next_offset: null, truncated: false }
      }
      case 'graph_edge_evidence':
        if (args.edge_id === domainRelation.id) return { edge: domainRelation, total: 0, next_offset: null, items: [] }
        if (args.edge_id === secondRelation.id) return { edge: secondRelation, total: 1, next_offset: null, items: [{
          source_id: sourceNode.source_id, digest: sourceNode.digest, title: sourceNode.label, evidence: '待重新核对的引文',
          evidence_start: 0, evidence_end: 7, evidence_state: 'stale', issue: 'entry_changed',
        }] }
        assert.equal(args.edge_id, directRelation.id)
        return { edge: directRelation, total: 1, next_offset: null, items: [{
          source_id: sourceNode.source_id, digest: sourceNode.digest, title: sourceNode.label, evidence: '旧版原文',
          evidence_start: 0, evidence_end: 4, evidence_state: 'archived',
        }] }
      case 'ccfa_project': return { items: [{ project_id: 'p', title: '浏览器测试课题', public_terms: [] }] }
      case 'ccfa_claim': case 'experience_list': case 'ccfa_exemplar': return { items: [] }
      case 'list_disagreements':
        if (firstDifferences) { firstDifferences = false; return null }
        return { disagreements: [] }
      default: throw new Error('Unexpected action: ' + action)
    }
  }
}

async function checkIframe(t, withoutWebGL = false) {
  const page = await buildBrowserHtml()
  const profile = await mkdtemp(join(tmpdir(), 'research-wiki-iframe-'))
  let scanRemaining = 2
  const query = fixture(() => scanRemaining)
  const finished = Promise.withResolvers()
  const server = createServer(async (req, res) => {
    const chunks = []
    for await (const chunk of req) chunks.push(chunk)
    const json = () => JSON.parse(Buffer.concat(chunks).toString())
    if (req.url === '/tool') {
      try { return res.end(JSON.stringify({ content: [{ type: 'text', text: JSON.stringify(query(json())) }] })) }
      catch (e) { return res.end(JSON.stringify({ isError: true, content: [{ type: 'text', text: e.message }] })) }
    }
    if (req.url === '/advance') { scanRemaining = 1; return res.end('ok') }
    if (req.url === '/result') { finished.resolve(json()); return res.end('ok') }
    res.setHeader('Content-Type', 'text/html; charset=utf-8')
    if (req.url === '/view') {
      res.setHeader('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
      const end = page.lastIndexOf('</body>')
      return res.end(page.slice(0, end) + '<script>(' + clickThrough + ')(' + withoutWebGL + ')</script>' + page.slice(end))
    }
    res.end('<!doctype html><meta charset="utf-8"><iframe sandbox="allow-scripts" style="width:340px;height:490px"></iframe><script>(' + hostScript +
      ')(' + JSON.stringify(project.version) + ')</script>')
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const graphics = withoutWebGL ? ['--disable-webgl'] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']
  const browser = spawn(chrome, ['--headless', '--window-size=1000,650', ...graphics, '--disable-dev-shm-usage',
    '--no-first-run', '--no-default-browser-check', '--user-data-dir=' + profile,
    'http://127.0.0.1:' + server.address().port], { windowsHide: true, stdio: 'ignore' })
  browser.once('error', error => finished.reject(error))
  const exited = once(browser, 'exit')
  t.after(async () => {
    browser.kill()
    await exited
    server.closeAllConnections()
    server.close()
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 160 })
  })
  const timeout = setTimeout(() => finished.reject(new Error('No browser result')), 40000)
  t.after(() => clearTimeout(timeout))
  const { result, methods, peak, zoteroLaunches } = await finished.promise
  assert.equal(result, 'passed')
  assert.ok(peak <= 3, `host had ${peak} simultaneous reads`)
  assert.equal(zoteroLaunches, withoutWebGL ? 0 : 1)
  const expectedMethods = ['ui/initialize', 'ui/notifications/initialized', 'ui/notifications/size-changed', 'tools/call']
  if (!withoutWebGL) expectedMethods.push('ui/message')
  for (const expected of expectedMethods) {
    assert.ok(methods.includes(expected), expected)
  }
}

const browserTest = { skip: !chrome && 'WIKI_TEST_CHROMIUM can point to a Chromium executable', timeout: 60000 }
test('interactive wiki expands the 3D overview and opens versioned originals through MCP Apps', browserTest, async t => {
  await checkIframe(t)
})

test('overview keeps community expansion available when WebGL is unavailable', browserTest, async t => {
  await checkIframe(t, true)
})
