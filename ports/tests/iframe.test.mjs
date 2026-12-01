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
async function clickThrough() {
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
  const searchBox = () => document.querySelector('input[aria-label="搜索经验库"]')
  try {
    await includes('示例草稿')
    expect(document.documentElement.scrollWidth<=innerWidth+1,'horizontal overflow')
    expect(document.documentElement.style.colorScheme==='dark','theme mismatch')
    const tabs=[...document.querySelectorAll('nav[aria-label="主导航"] button')].map(b=>b.textContent)
    expect(tabs.join('/')==='搜索/课题/经验','navigation')
    const input=searchBox()
    type(input,'预算')
    await new Promise(resolve=>setTimeout(resolve,30))
    input.form.querySelector('button[type=submit]').click()
    await includes('请核对原句是否直接回答了这个问题')
    await includes('仅相关候选，尚无可核对原句')
    const sourceGroups=[...document.querySelectorAll('.rw-evidence')]
    expect(sourceGroups.length===2 && sourceGroups[0].textContent.includes('Zotero 测试论文'),'rank-preserving source groups')
    const group=sourceGroups[0],more=group.querySelector('details')
    expect(!more.open && group.querySelectorAll(':scope > article').length===2,'first two original passages visible')
    more.querySelector('summary').click()
    expect(more.innerText.includes('第三处证据'),'remaining passages expand')
    await click('Zotero 测试论文')
    await includes('原文预算')
    await wait(()=>document.querySelector('mark')?.textContent==='预算','Unicode quote highlight')
    await click('关联证据')
    const scopedSearch=await wait(()=>document.querySelector('input[aria-label="在本资料内搜索"]'),'pinned source search')
    type(scopedSearch,'预算')
    await wait(()=>!scopedSearch.form.querySelector('button[type=submit]').disabled,'source query ready')
    scopedSearch.form.querySelector('button[type=submit]').click()
    await includes('仅检索当前资料')
    await includes('请核对原句是否直接回答了这个问题')
    await click('‹ 返回')
    await includes('原文预算')
    await click('关联证据')
    await click('查看引用清单')
    await wait(()=>[...document.querySelectorAll('.rw-reader-evidence .rw-row')].some(el=>el.textContent.includes('材料甲')),
      'reference list returns the paper for the revision shown in the reader')
    await click('收起引用')
    await click('关联证据')
    await click('论文脉络')
    const edgeButton=await wait(()=>document.querySelector('svg g[data-from="p0"][data-to="zotero-user-ABCD2345"]'),'arrow from cited paper into citing paper')
    expect(edgeButton.getAttribute('aria-label')==='Zotero 测试论文 引用 材料甲','citation direction')
    expect(document.documentElement.scrollWidth<=innerWidth+1,'chart overflows the host')
    const stroke=edgeButton.querySelector('.rw-lineage-hit')
    expect(stroke.getTotalLength()>10 && edgeButton.querySelector('[marker-end]'),'missing visible arrow')
    const region=document.querySelector('.rw-lineage-scroll')
    region.scrollIntoView({block:'center'})
    const midpoint=()=>stroke.getPointAtLength(stroke.getTotalLength()/2).matrixTransform(stroke.getScreenCTM())
    region.scrollLeft+=midpoint().x-region.getBoundingClientRect().left-region.clientWidth/2
    const point=midpoint(), target=document.elementFromPoint(point.x,point.y)
    expect(target?.closest('g')===edgeButton,'line cannot be selected with a pointer')
    target.dispatchEvent(new MouseEvent('click',{bubbles:true}))
    await includes('定位参考文献原文')
    await click('关闭详情')
    edgeButton.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))
    await click('定位参考文献原文')
    await wait(()=>document.querySelector('mark')?.textContent==='[1] 作者. 材料甲. 2020.','pinned bibliography highlight')
    await click('‹ 返回')
    await wait(()=>document.querySelector('button[data-paper="p0"]'),'paper card')
    document.querySelector('button[data-paper="p0"]').click()
    await click('以此论文展开脉络')
    await includes('这篇论文尚未找到可核对的库内引用。')
    await click('‹ 返回')
    await click('‹ 返回')
    await wait(()=>document.querySelector('mark')?.textContent==='预算','back to first paper')
    await click('关联证据')
    const exportSource=[...document.querySelectorAll('summary')].find(x=>x.textContent==='导出这份资料')
    exportSource.click()
    await click('Markdown')
    await includes('保存 source-fixture.md')
    await click('加入课题')
    const proj=document.querySelector('select[aria-label="选择课题"]')
    await wait(()=>proj?.options.length>1||document.querySelector('select[aria-label="选择课题"]')?.options.length>1,'projects for quote')
    const selectedProject=document.querySelector('select[aria-label="选择课题"]')
    selectedProject.value='topic';selectedProject.dispatchEvent(new Event('change',{bubbles:true}))
    const thought=document.querySelector('textarea[aria-label="个人判断"]')
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(thought,'需要复核不同任务预算')
    thought.dispatchEvent(new Event('input',{bubbles:true}))
    const relation=document.querySelector('select[aria-label="证据与判断的关系"]')
    expect([...relation.options].map(o=>o.value).join(',')==='supports,limits,contradicts','evidence roles')
    relation.value='limits';relation.dispatchEvent(new Event('change',{bubbles:true}))
    await click('保存个人判断与引文')
    await includes('已发送到当前对话')
    await click('在 Zotero 中打开')
    await includes('Zotero unavailable')
    await click('‹ 返回')
    await click('课题')
    await click('测试课题')
    await includes('材料甲')
    await click('课题论文脉络')
    await includes('引用层级 2')
    const cycle=await wait(()=>document.querySelector('g[data-from="p1"][data-to="p0"]'),'project reciprocal citations')
    expect(document.querySelector('g[data-from="p0"][data-to="p1"]'),'missing reverse edge')
    cycle.dispatchEvent(new KeyboardEvent('keydown',{key:' ',bubbles:true}))
    await includes('[1] 材料乙')
    await click('‹ 返回')
    await includes('材料甲')
    document.querySelector('input[aria-label="选择 材料甲"]').click()
    document.querySelector('input[aria-label="选择 材料乙"]').click()
    await click('比较选中资料')
    await includes('同一计算预算')
    await includes('条件不同')
    await includes('缺失')
    await click('导出 CSV')
    await includes('保存 project-comparison.csv')
    await click('‹ 返回')
    const archive=[...document.querySelectorAll('summary')].find(x=>x.textContent==='历史档案')
    archive.click()
    await includes('旧范例')
    const project=document.querySelector('input[aria-label="新课题名称"]')
    type(project,'研究经验库 fixture')
    await click('新建课题')
    await wait(()=>document.documentElement.style.colorScheme==='light','live host theme')
    await click('经验')
    await click('已核验流程')
    await includes('成功执行证据')
    const editCard=[...document.querySelectorAll('summary')].find(x=>x.textContent==='复用反馈与适用边界')
    editCard.click()
    const edge=document.querySelector('textarea[aria-label="失效条件"]')
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(edge,'换预算时失效')
    edge.dispatchEvent(new Event('input',{bubbles:true}))
    await click('更新失效条件')
    type(document.querySelector('input[aria-label="独立实验标识"]'),'standalone-evaluation')
    await click('记录本次复用失败')
    await click('停用这张卡')
    await click('确认停用这张卡')
    const cardExport=[...document.querySelectorAll('summary')].find(x=>x.textContent==='导出经验卡')
    cardExport.click()
    await click('CSV')
    await includes('保存 card-fixture.csv')
    await click('索引与维护')
    await includes('扫描件.pdf · 待 OCR 识别')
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
  const messages=new Set()
  async function finish(result) {
    await fetch('/result', { method: 'POST', body: JSON.stringify({ result, methods, peak, zoteroLaunches }) })
  }
  addEventListener('message', async ({ data: msg, source }) => {
    if (source !== iframe.contentWindow) return
    if(msg.fixtureResult==='passed' && !['limit','boundary','feedback','deactivate'].every(k=>messages.has(k))) return finish('missing explicit user operation: '+[...messages])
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
      const parsed=JSON.parse(submitted.text.slice(submitted.text.indexOf('{')))
      if(parsed.action==='ccfa_claim' && parsed.args.refs[0].relation==='limits' && parsed.args.refs[0].start===2) messages.add('limit')
      if(parsed.action==='experience_update' && parsed.args.revision==='card-v1' && parsed.args.failure_boundary==='换预算时失效') messages.add('boundary')
      if(parsed.action==='experience_feedback' && parsed.args.external_run_id==='standalone-evaluation' && parsed.args.outcome==='failure') messages.add('feedback')
      if(parsed.action==='experience_update' && parsed.args.deactivate===true && parsed.args.revision==='card-v1') messages.add('deactivate')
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

function fixture() {
  const digest='1'.repeat(64)
  const paper={kind:'paper',source_id:'zotero-user-ABCD2345',digest,title:'Zotero 测试论文'}
  const items=['材料甲','材料乙','材料丙'].map((title,i)=>({...paper,title,source_id:'p'+i}))
  const bibliography='[1] 作者. 材料甲. 2020.', content='原文预算\nReferences\n'+bibliography
  return ({action,args})=>{
    switch(action) {
      case 'task_status': return {index:{state:'done'},extractions:[],import_issues:[{id:'ocr1',name:'扫描件.pdf',status:'needs_ocr',detail:'未找到可提取文字'}]}
      case 'index_status': return {indexed_sources:1,total_sources:1}
      case 'status': return {sources:[{...paper,title:'示例草稿'}]}
      case 'search_v1': assert.equal(args.query,'预算');if(args.source_id){assert.equal(args.source_id,paper.source_id);assert.equal(args.digest,digest)}return {hits:[paper,{...paper,evidence_start:2,evidence_quote:'预算'},
        {kind:'topic',project_id:'topic',title:'候选课题'}, {...paper,evidence_start:0,evidence_quote:'原文'},
        {...paper,evidence_start:8,evidence_quote:'第三处证据'}]}
      case 'read': assert.equal(args.digest,digest);return {...paper,content,total_length:content.length,offset:0,end_offset:content.length}
      case 'paper_lineage': {
        if(args.project_id) {
          assert.equal(args.project_id,'topic')
          return {project_id:'topic',papers:items,total_citations:3,total_papers:3,
            citations:[[0,1],[1,0],[2,0]].map(([a,b])=>({source_id:items[a].source_id,target_id:items[b].source_id,
              digest,quote:'[1] '+items[b].title,start:0}))}
        }
        assert.equal(args.digest,digest)
        if(args.source_id==='p0') return {source_id:'p0',papers:[items[0]],citations:[],total_citations:0,total_papers:1}
        assert.equal(args.source_id,paper.source_id)
        return {source_id:paper.source_id,papers:[paper,items[0]],total_citations:1,total_papers:2,
          citations:[{source_id:paper.source_id,target_id:'p0',digest,quote:bibliography,start:content.indexOf(bibliography),end:content.length}]}
      }
      case 'sections': return {sections:[]}
      case 'page': return {entries:[]}
      case 'discussion_notes': return {notes:[]}
      case 'ccfa_project': return {items:[{project_id:'topic',title:'测试课题',revision:'1'}]}
      case 'project_materials': return {items}
      case 'ccfa_claim': return {items:[]}
      case 'project_compare': assert.deepEqual(args.source_ids,['p0','p1']); assert.equal(args.dimensions.length,5); return {
        condition_checks:{budget:{status:'different',missing:1},baseline:{status:'missing',missing:2}},
        rows:[{...items[0],condition:'同一计算预算',evidence:null,condition_status:{budget:'different'}}]}
      case 'archive_list': return {items:[{record_type:'exemplar',id:'ex',title:'旧范例'}],total:1}
      case 'source_export': assert.equal(args.digest,digest);return {format:'markdown',filename:'source-fixture.md',content:'原文预算'}
      case 'experience_export': return {format:'csv',filename:'card-fixture.csv',content:'验收结果'}
      case 'project_export': return {format:'csv',filename:'project-comparison.csv',content:'title,method'}
      case 'experience_list': return {items:[{exp_id:'a',uri:'wiki://skill/a',title:'已核验流程'}]}
      case 'experience_resolve': return {exp_id:'a',revision:'card-v1',steps:['执行'],result:'成功执行证据'}
      default: throw Error('Unexpected read: '+action)
    }
  }
}
async function checkIframe(t) {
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
      return res.end(page.slice(0, end) + '<script>(' + clickThrough + ')()</script>' + page.slice(end))
    }
    res.end('<!doctype html><meta charset="utf-8"><iframe sandbox="allow-scripts" style="width:340px;height:490px"></iframe><script>(' + hostScript +
      ')(' + JSON.stringify(project.version) + ')</script>')
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const browser = spawn(chrome, ['--headless', '--window-size=1000,650', '--disable-webgl', '--disable-dev-shm-usage',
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
  assert.equal(zoteroLaunches, 1)
  const expectedMethods = ['ui/initialize', 'ui/notifications/initialized', 'ui/notifications/size-changed', 'tools/call']
  expectedMethods.push('ui/message')
  for (const expected of expectedMethods) {
    assert.ok(methods.includes(expected), expected)
  }
}

const browserTest = { skip: !chrome && 'WIKI_TEST_CHROMIUM can point to a Chromium executable', timeout: 60000 }
test('narrow MCP App searches pinned originals, compares project materials and reads successful procedures', browserTest, checkIframe)
