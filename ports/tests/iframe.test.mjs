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
  const click = async label => (await wait(() => {
    const buttons=[...document.querySelectorAll('button')].filter(b=>!b.disabled && b.getClientRects().length)
    return buttons.find(b=>b.innerText===label) || buttons.find(b=>b.innerText.includes(label))
  }, label)).click()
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
    expect(tabs.join('/')==='搜索/全库论文脉络/课题/经验','navigation')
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

// Exercise the entire graph, including a disconnected three-paper chain and two isolates.
async function clickThroughLibrary() {
  async function wait(find, label) {
    for (let i=0;i<240;i++) {
      const result=find()
      if(result) return result
      await new Promise(resolve=>setTimeout(resolve,25))
    }
    throw Error('Timed out: '+label+' ('+document.body.innerText.slice(-350)+')')
  }
  const expect=(ok,reason)=>{if(!ok) throw Error(reason)}
  const button=(scope,text)=>[...scope.querySelectorAll('button')].find(el=>el.getClientRects().length && el.textContent.includes(text))
  const click=async(scope,text)=>(await wait(()=>button(scope,text),text)).click()
  const findPaper=async title=>{
    const input=await wait(()=>document.querySelector('input[aria-label="在图中查找论文"]'),'graph search')
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,title)
    input.dispatchEvent(new Event('input',{bubbles:true}))
    await click(document,title)
    return wait(()=>[...document.querySelectorAll('aside[aria-label="所选论文"]')].find(el=>el.textContent.includes(title)),title+' selected')
  }
  const byId=id=>'[data-paper="'+id+'"]'
  try {
    const nav=await wait(()=>document.querySelector('nav[aria-label="主导航"]'),'main navigation')
    await click(nav,'全库论文脉络')
    const svg=await wait(()=>document.querySelector('svg[aria-label="全库论文引用图"]'),'whole-library graph')
    expect(svg.querySelectorAll('[data-paper]').length===302,'the full library must include the two disconnected papers')
    expect(svg.querySelectorAll('[data-from][data-to]').length===1190,'truncated or duplicated citations')
    const fill=selector=>getComputedStyle(svg.querySelector(selector)).fill
    expect(fill('.rw-timeline-title')!==fill('.rw-timeline-card') && fill('.rw-timeline-year')!==fill('.rw-timeline-axis-bg'),
      'timeline titles or years are drawn in their background color')
    const allLines=document.querySelector('.rw-timeline-all input')
    const visibleEdges=()=>[...svg.querySelectorAll('[data-from]')].filter(el=>getComputedStyle(el).display!=='none').length
    const initialEdges=visibleEdges()
    expect(!allLines.checked && initialEdges>0 && initialEdges<1190,'initial timeline should expose representative citations')
    allLines.click()
    await wait(()=>visibleEdges()===1190,'all edges can be disclosed')
    allLines.click()
    await wait(()=>visibleEdges()===initialEdges,'restored selected overview citations')
    const bands=new Map()
    const position=id=>new DOMPoint(0,0).matrixTransform(svg.querySelector(byId(id)).getCTM())
    for (const node of svg.querySelectorAll('[data-paper]')) {
      const i=Number(node.dataset.paper.slice(1))
      const year=i<297 ? [2019,2020,2025,2026][i%4] : [2024,2024,2021,2016,null][i-297]
      const band=String(year??'unknown')
      expect(node.dataset.year===band,'paper placed in wrong year: '+node.dataset.paper)
      if (!bands.has(band)) bands.set(band,[])
      bands.get(band).push(position(node.dataset.paper).x)
    }
    const years=[...bands.keys()].filter(k=>k!=='unknown').sort()
    for (let i=0;i<years.length;i++) {
      const label=svg.querySelector('[data-year-group="'+years[i]+'"]')
      expect(label?.textContent.includes(years[i]),'missing year label '+years[i])
      if (i>0) expect(Math.max(...bands.get(years[i-1])) < Math.min(...bands.get(years[i])),'overlapping timeline columns '+years[i])
    }
    const undated=svg.querySelector('[data-year-group="unknown"]')
    expect(undated && /年份|待核|未定|待定/.test(undated.textContent),'unverified dates need their own labeled group')
    expect(bands.get('unknown').every(x=>x<Math.min(...bands.get(years[0])) || x>Math.max(...bands.get(years.at(-1)))),
      'undated paper silently merged into the chronology')
    const monthXs=new Map()
    for(const node of svg.querySelectorAll('[data-paper][data-year="2025"]')){
      const i=Number(node.dataset.paper.slice(1)), month=[1,6,null][Math.floor(i/4)%3]
      expect(node.dataset.month===String(month??'unknown'),'incorrect month assigned to '+node.dataset.paper)
      const key=month??'unknown'
      if(!monthXs.has(key)) monthXs.set(key,[])
      monthXs.get(key).push(position(node.dataset.paper).x)
    }
    expect(Math.max(...monthXs.get(1))<Math.min(...monthXs.get(6)),'January/June positions overlap')
    for(const suffix of ['01','06','unknown']) expect(svg.querySelector('[data-month-group="2025-'+suffix+'"]'),
      'missing month label '+suffix)
    expect(monthXs.get('unknown').every(x=>x<Math.min(...monthXs.get(1)) || x>Math.max(...monthXs.get(6))),
      'month-unknown paper assigned a position within a dated month interval')
    const scale=()=>svg.querySelector(':scope > g').getAttribute('transform')
    const initial=scale()
    await click(document,'放大')
    await wait(()=>scale()!==initial,'zoom changed the visible region')
    await click(document,'全图')
    await wait(()=>{
      const canvas=svg.getBoundingClientRect()
      return [...svg.querySelectorAll('[data-paper]')].every(n=>{
        const p=new DOMPoint(0,0).matrixTransform(n.getScreenCTM())
        return p.x>=canvas.left-1 && p.x<=canvas.right+1 && p.y>=canvas.top-1 && p.y<=canvas.bottom+1
      })
    },'all papers fit in the full graph view')
    const whole=scale()
    const bounds=svg.getBoundingClientRect()
    const wheel={bubbles:true,cancelable:true,deltaY:-150,clientX:bounds.left+bounds.width/2,clientY:bounds.top+bounds.height/2}
    expect(svg.dispatchEvent(new WheelEvent('wheel',wheel)),'ordinary page scrolling was intercepted')
    expect(!svg.dispatchEvent(new WheelEvent('wheel',{...wheel,ctrlKey:true})),'modified wheel did not zoom the graph')
    await wait(()=>scale()!==whole,'modified wheel changed the visible region')
    await click(document,'全图')
    await wait(()=>scale()===whole,'whole graph framing restored')
    svg.querySelector('[data-year-group="2025"]').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))
    const yearPanel=await wait(()=>{
      const p=document.querySelector('aside[aria-label="论文导航"]')
      return p?.querySelector('h3')?.textContent.includes('2025') && p
    },'open the year from its axis label')
    expect(yearPanel.querySelectorAll('li button').length===bands.get('2025').length,'year detail missing papers')
    const jump=document.querySelector('select[aria-label="定位年份"]')
    jump.value='unknown';jump.dispatchEvent(new Event('change',{bubbles:true}))
    await wait(()=>document.querySelector('aside[aria-label="论文导航"]')?.textContent.includes('独立论文乙'),'jump to an undated paper')
    await findPaper('独立论文甲')
    expect(svg.querySelectorAll('[data-from="g300"],[data-to="g300"]').length===0,'isolate gained an edge')
    const source=await findPaper('链条中游论文')
    expect(source.textContent.includes('链条上游论文') && source.textContent.includes('链条下游论文'),'both citation directions in paper details')
    await click(source,'链条下游论文')
    await wait(()=>document.querySelector('aside[aria-label="所选论文"]')?.textContent.includes('打开论文原文') &&
      document.querySelector('aside[aria-label="所选论文"]')?.textContent.includes('链条中游论文') &&
      !document.querySelector('aside[aria-label="所选论文"]')?.textContent.includes('链条上游论文'),'followed adjacent paper')
    const edge=svg.querySelector('[data-from="g298"][data-to="g299"]')
    expect(edge && !svg.querySelector('[data-from="g299"][data-to="g298"]'),'bibliographic arrow runs from cited to citing')
    expect(position('g298').x>position('g299').x,'a citation against the displayed year order must retain its original direction')
    expect(svg.querySelector(byId('g301')),'second isolated paper selectable')
    const stroke=edge.querySelector('.rw-atlas-hit')
    svg.scrollIntoView({block:'center'})
    const hit=await wait(()=>{
      for(const fraction of [.5,.3,.7,.4,.6,.2,.8]){
        const point=stroke.getPointAtLength(stroke.getTotalLength()*fraction).matrixTransform(stroke.getScreenCTM())
        const el=document.elementFromPoint(point.x,point.y)
        if(el?.closest('[data-from]')===edge) return el
      }
    },'citation line could not be hit with a pointer')
    hit.dispatchEvent(new MouseEvent('click',{bubbles:true}))
    const evidence=await wait(()=>document.querySelector('aside[aria-label="引用依据"] blockquote'),'selected edge evidence')
    expect(evidence.textContent==='[1] 作者. 链条中游论文. 2024.','edge returned wrong citation')
    expect(document.documentElement.scrollWidth<=innerWidth+1,'whole-library graph overflows its host')
    await click(evidence.closest('aside'),'定位参考文献原文')
    await wait(()=>document.querySelector('mark')?.textContent==='[1] 作者. 链条中游论文. 2024.','original citation at pinned code-point offset')
    await click(document,'‹ 返回')
    await wait(()=>document.querySelector('aside[aria-label="引用依据"] blockquote')?.textContent==='[1] 作者. 链条中游论文. 2024.','return to selected graph edge')
    const sameYear=await findPaper('链条上游论文')
    await click(sameYear,'查看引用依据')
    const sameYearQuote='[1] 作者. 链条上游论文. 2024.'
    await wait(()=>document.querySelector('aside[aria-label="引用依据"] blockquote')?.textContent===sameYearQuote,'same-year citation evidence')
    await click(document.querySelector('aside[aria-label="引用依据"]'),'定位参考文献原文')
    await wait(()=>document.querySelector('mark')?.textContent===sameYearQuote,'same-year original at pinned offset')
    parent.postMessage({fixtureResult:'passed'},'*')
  } catch(e) { parent.postMessage({fixtureResult:e.message},'*') }
}

// The host proxies tools/call and deliberately never exposes its origin to the app.
function hostScript(expectedVersion, graphOnly) {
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
    if(!graphOnly && msg.fixtureResult==='passed' && !['limit','boundary','feedback','deactivate'].every(k=>messages.has(k))) return finish('missing explicit user operation: '+[...messages])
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
function graphFixture() {
  const names=['链条上游论文','链条中游论文','链条下游论文','独立论文甲','独立论文乙']
  const papers=Array.from({length:302},(_,i)=>({
    source_id:'g'+i,digest:(i+1).toString(16).padStart(64,'0'),kind:'paper',
    title:i<297?'示例研究 '+i:names[i-297],
    year:i<297?[2019,2020,2025,2026][i%4]:[2024,2024,2021,2016,null][i-297],year_basis:i===301?null:'paper',
    month:i<297 && i%4===2?[1,6,null][Math.floor(i/4)%3]:null,
  }))
  const citations=[]
  for(let i=0;i<297;i++) for(const delta of [1,3,23,53]){
    citations.push({source_id:papers[i].source_id,target_id:papers[(i+delta)%297].source_id})
  }
  citations.push({source_id:'g298',target_id:'g297'},{source_id:'g299',target_id:'g298'})
  const prefix='🙂 正文\n参考文献\n', start=Array.from(prefix).length
  const quotes={g298:'[1] 作者. 链条上游论文. 2024.',g299:'[1] 作者. 链条中游论文. 2024.'}
  const fallback=fixture()
  return request=>{
    const {action,args}=request
    if (action==='library_lineage') {
      if(!args || !Object.keys(args).length) return {papers,citations,total_papers:302,total_citations:1190}
      const i=Number(args.source_id.slice(1)), quote=quotes[args.source_id]
      assert.ok(quote,'unknown fixture edge')
      assert.deepEqual(args,{source_id:'g'+i,target_id:'g'+(i-1),digest:papers[i].digest,target_digest:papers[i-1].digest})
      const end=start+Array.from(quote).length
      return {citation:{...args,reference:1,start,end,page:3,quote,truncated:false}}
    }
    if(action==='read') {
      const i=Number(args.source_id.slice(1)),quote=quotes[args.source_id]
      assert.ok(quote)
      assert.equal(args.digest,papers[i].digest)
      const content=prefix+quote, end=Array.from(content).length
      return {...papers[i],content,total_length:end,offset:0,end_offset:end}
    }
    return fallback(request)
  }
}

async function checkIframe(t, {graphOnly=false,width=340}={}) {
  const page = await buildBrowserHtml()
  const profile = await mkdtemp(join(tmpdir(), 'research-wiki-iframe-'))
  let scanRemaining = 2
  const query = graphOnly ? graphFixture() : fixture(() => scanRemaining)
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
      const exercise = graphOnly ? clickThroughLibrary : clickThrough
      return res.end(page.slice(0, end) + '<script>(' + exercise + ')()</script>' + page.slice(end))
    }
    res.end('<!doctype html><meta charset="utf-8"><iframe sandbox="allow-scripts" style="width:'+width+'px;height:600px"></iframe><script>(' + hostScript +
      ')(' + JSON.stringify(project.version) + ',' + graphOnly + ')</script>')
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const browser = spawn(chrome, ['--headless', '--window-size='+Math.max(1000,width+40)+',700', '--disable-webgl', '--disable-dev-shm-usage',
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
  assert.equal(zoteroLaunches, graphOnly ? 0 : 1)
  const expectedMethods = ['ui/initialize', 'ui/notifications/initialized', 'ui/notifications/size-changed', 'tools/call']
  if (!graphOnly) expectedMethods.push('ui/message')
  for (const expected of expectedMethods) {
    assert.ok(methods.includes(expected), expected)
  }
}

const browserTest = { skip: !chrome && 'WIKI_TEST_CHROMIUM can point to a Chromium executable', timeout: 60000 }
test('narrow MCP App searches pinned originals, compares project materials and reads successful procedures', browserTest, checkIframe)
for (const width of [340,1160]) {
  test(`the ${width}px whole-library timeline orders years, keeps isolates and opens original references across and within years`,
    browserTest, t=>checkIframe(t,{graphOnly:true,width}))
}
