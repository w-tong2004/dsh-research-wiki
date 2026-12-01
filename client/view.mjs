import { createWorkbench } from './workbench.mjs'
import { createReaderViews, readerStyles } from './reader.mjs'
import { wikiStyles } from './style.mjs'
import { createLineage } from './lineage.mjs'
import { createLibraryLineage } from './library-lineage.mjs'

const sections = { search:'搜索', libraryLineage:'全库论文脉络', projects:'课题', experience:'经验' }
const dimensions = {task:'任务',dataset:'数据集',metric:'指标',baseline:'基线',budget:'预算'}
const conditionStates = {reported:'已报告',missing:'缺失',different:'条件不同',incomplete:'部分缺失'}
const relations = {supports:'支持',limits:'限制',contradicts:'冲突'}
const scopes = { all: '全部', paper: '论文', note: '笔记', experience: '经验', topic: '课题' }
const kinds = { paper:'论文', note:'笔记', chat:'对话', trajectory:'执行记录', exemplar:'范例', topic:'课题', experience:'经验' }
const states = { supported:'引文支持', unreviewed:'待复核', contradicted:'引文反驳', insufficient:'证据不足',
  proposed:'待验证', executed:'已执行', verified:'已核验', needs_review:'需要复核' }
const initial = { screen:'search', scope:'all', offset:0 }
export function routeForHit(hit) {
  if (hit.kind === 'topic') return { screen:'project', id:hit.project_id, label:hit.title }
  if (hit.kind === 'experience' && hit.uri) return { screen:'card', uri:hit.uri, label:hit.title }
  return { screen:'passage', name:hit.source_id, digest:hit.digest, label:hit.title, kind:hit.kind,
    hitStart:hit.evidence_start ?? hit.start, hitText:hit.evidence_quote ?? hit.quote ?? hit.evidence }
}

export function createWikiView(React, request, control, { browseOnly = false, stylesInHead = false, collaboration } = {}) {
  const { createElement:h, Fragment, useEffect, useRef, useState } = React
  const { useRequest, read } = createWorkbench(React, request)
  const button = (label, onClick, className = 'rw-btn', options = {}) =>
    h('button', { type:'button', className, onClick, ...options }, label)
  const badge = value => value && h('small', { className:'rw-badge' }, states[value] || value)
  const note = value => h('p', { className:'rw-meta' }, value)
  const section = (title, ...children) => h('section', { className:'rw-v1-section' }, h('h3', null, title), ...children)
  const empty = text => h('p', { className:'rw-empty' }, text)
  const list = children => h('div', { className:'rw-list' }, children)
  function row(key, type, title, detail, onClick) {
    return button(h(Fragment, null, h('small', null, type), h('span', null, h('strong',null,title),
      detail && h('small', {className:'rw-v1-detail'}, detail)), h('span', {'aria-hidden':true}, '›')),
    onClick,'rw-row rw-v1-row',{key})
  }
  function submitHandlers(onSubmit) {
    if (!browseOnly) return {onSubmit}
    // Script-only host frames disable native submit, including Enter on a text field.
    return {onSubmit,
      onClick(event) { if(event.target.closest('button[type="submit"]:enabled')) onSubmit(event) },
      onKeyDown(event) { if(event.key==='Enter' && event.target.tagName==='INPUT' && !event.nativeEvent.isComposing &&
        event.nativeEvent.keyCode!==229 && event.currentTarget.querySelector('button[type="submit"]:enabled')) onSubmit(event) },
    }
  }
  function Result({ state, children }) {
    if (state.error) return h('p', { role:'alert' }, state.error)
    if (state.pending || !state.data) return h('p', { role:'status' }, '正在读取…')
    return children(state.data)
  }
  const share = async (text, kind) => {
    const cap = collaboration?.getCapabilities?.()
    if (kind === 'message' && cap?.message) return collaboration.sendMessage(text)
    if (kind === 'context' && cap?.context) return collaboration.addContext(text)
    if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text)
    throw new Error('当前界面无法访问剪贴板。请在原文中选择并复制。')
  }
  const { Reader } = createReaderViews(React, { request:read, share, button, badge })
  const Lineage = createLineage(React, { useRequest, Result, button, openPaper:(go,paper)=>go(routeForHit(paper)) })
  const LibraryLineage = createLibraryLineage(React, {useRequest, Result, button})
  function SearchResults({ hits, go }) {
    const groups = new Map()
    for (const hit of hits) {
      const key = hit.kind==='topic' ? 'topic:'+hit.project_id : hit.kind==='experience' ? hit.uri :
        JSON.stringify([hit.source_id,hit.digest])
      if(!groups.has(key)) groups.set(key,[])
      groups.get(key).push(hit)
    }
    return h('div',null,[...groups].map(([key,rows])=>{
      const lead=rows[0], passages=rows.filter(r=>r.evidence_quote && Number.isInteger(r.evidence_start))
      const passage=(r,i)=>h('article',{key:i,className:'rw-citation'},
        h('blockquote',null,r.evidence_quote),badge(r.review_status),button((r.evidence_page_verified?'第 '+r.evidence_page+' 页 · ':'')+'定位原文',
        ()=>go(routeForHit(r)),'rw-link'))
      return h('section',{key,className:'rw-evidence'},button(lead.title||lead.source_id,()=>go(routeForHit(passages[0]||lead)),'rw-link'),
        note(kinds[lead.kind]||'资料'),passages.length ? h(Fragment,null,passages.slice(0,2).map(passage),
          passages.length>2 && h('details',null,h('summary',null,'展开其余 '+(passages.length-2)+' 段原文'),passages.slice(2).map(passage))) :
          note('仅相关候选，尚无可核对原句'))
    }))
  }
  function Archive({version,save,go}) {
    const [show,setShow]=useState(false), [kind,setKind]=useState('exemplars'), [offset,setOffset]=useState(0)
    const [format,setFormat]=useState('')
    const [project,setProject]=useState(''), [term,setTerm]=useState(''), [draft,setDraft]=useState('')
    const projects=useRequest(show&&kind==='project_state'?['ccfa_project',{}]:null,version)
    const ready=show && (kind!=='project_state'||project)
    const selection={kind,...(term?{query:term}:{}),...(kind==='project_state'&&project?{project_id:project}:{})}
    const args={...selection,offset,limit:20}
    const archive=useRequest(ready?['archive_list',args]:null,version)
    const out=useRequest(ready&&format?['archive_export',{...selection,format}]:null,version)
    return h('details',{onToggle:e=>setShow(e.currentTarget.open)},h('summary',null,'历史档案'),show && h(Fragment,null,
      h('select',{'aria-label':'档案类型',value:kind,onChange:e=>{setKind(e.target.value);setOffset(0);setFormat('')}},
        ...Object.entries({exemplars:'写作范例',aliases:'术语别名',project_state:'项目快照'}).map(([k,v])=>h('option',{key:k,value:k},v))),
      kind==='project_state'&&h(Result,{state:projects},({items=[]})=>h('select',{'aria-label':'选择历史课题',value:project,
        onChange:e=>{setProject(e.target.value);setFormat('');setOffset(0)}},h('option',{value:''},'选择历史课题'),
        items.map(p=>h('option',{key:p.project_id,value:p.project_id},p.title)))),
      h('form',{...submitHandlers(e=>{e.preventDefault();setTerm(draft.trim());setFormat('');setOffset(0)})},
        h('input',{type:'search','aria-label':'检索档案',value:draft,onChange:e=>setDraft(e.target.value)}),h('button',{type:'submit'},'检索档案')),
      ready&&h(Result,{state:archive},({items=[],next_offset})=>h(Fragment,null,items.map((v,i)=>h('details',{key:i},
        h('summary',null,v.title||v.alias||v.source_id||v.project_id||'记录 '+(i+offset+1)),h('pre',null,JSON.stringify(v,null,2)),
        v.evidence?.available && button('核对范例原文',()=>go(routeForHit(v.evidence)),'rw-link'))),
        !items.length&&note('这类档案没有记录。'),offset>0&&button('上一页档案',()=>setOffset(Math.max(0,offset-20))),
        next_offset!=null&&button('下一页档案',()=>setOffset(next_offset)))),
      ready&&button('导出档案 Markdown',()=>setFormat('markdown')),ready&&button('导出档案 CSV',()=>setFormat('csv')),
      format && h(Result,{state:out},doc=>h(Fragment,null,button('保存 '+doc.filename,()=>save(doc)),h('details',null,h('summary',null,'预览'),h('pre',null,doc.content)))) ))
  }
  function Discussions({ doc, id, go, version }) {
    const [offset, setOffset] = useState(0)
    const res = useRequest(doc.kind === 'paper' ? ['discussion_notes',{paper_id:id,offset,limit:10}] : null,version)
    if (doc.kind !== 'paper') return null
    return section('论文讨论', h(Result,{state:res}, data => h(Fragment,null,
      (data.notes || []).map(item => row(item.source_id,'笔记',item.title,item.paper_changed ? '讨论引用的论文版本已有更新' : item.preview,() => go(routeForHit(item)))),
      !data.notes?.length && note('这篇论文还没有讨论记录。'),
      offset > 0 && button('上一页讨论',()=>setOffset(Math.max(0,offset-10))),
      data.next_offset != null && button('下一页讨论',()=>setOffset(data.next_offset)))))
  }

  function References({id,digest,go}) {
    const [show,setShow] = useState(false)
    const [offset,setOffset] = useState(0)
    const data=useRequest(show?['paper_lineage',{source_id:id,digest,limit:15,offset}]:null)
    return section('论文引用',button(show?'收起引用':'查看引用清单',()=>setShow(v=>!v),'rw-link'),
      show && h(Result,{state:data},result=>{
        const papers=new Map(result.papers.map(paper=>[paper.source_id,paper]))
        function group(label,links) {
          return h('div',null,h('strong',null,label),links.length ? links.map(key=>{
            const paper=papers.get(key)
            return row(key,'论文',paper.title,null,()=>go(routeForHit(paper)))
          }):note('本页无此方向的库内引用'))
        }
        return h(Fragment,null,
          group('参考文献',result.citations.filter(e=>e.source_id===id).map(e=>e.target_id)),
          group('引用本文',result.citations.filter(e=>e.target_id===id).map(e=>e.source_id)),
          offset>0 && button('上一页引用',()=>setOffset(Math.max(0,offset-15))),
          result.next_offset!=null && button('下一页引用',()=>setOffset(result.next_offset)))
      }))
  }

  function TaskStatus({version}) {
    const data=useRequest(['task_status',{}],version)
    return section('后台作业',h(Result,{state:data},r=>h(Fragment,null,
      note('索引 · '+(r.index?.state||'空闲')),r.index?.detail&&note(r.index.detail),
      (r.import_issues||[]).map(v=>h('p',{key:v.id},v.name+' · '+(v.status==='needs_ocr'?'待 OCR 识别':v.status)+(v.detail?' · '+v.detail:''))),
      (r.extractions||[]).map(v=>h('p',{key:v.source_id+'@'+v.digest},v.source_id+' · '+v.state+(v.detail?' · '+v.detail:''))))))
  }

  function SelectedExport({action,args,save,version,label}) {
    const [format,setFormat]=useState('')
    const out=useRequest(format?[action,{...args,format}]:null,version)
    return h('details',null,h('summary',null,'导出'+label),
      button('Markdown',()=>setFormat('markdown')),button('CSV',()=>setFormat('csv')),
      format&&h(Result,{state:out},file=>h(Fragment,null,button('保存 '+file.filename,()=>save(file)),
        h('details',null,h('summary',null,'预览导出内容'),h('pre',null,file.content)))))
  }

  function AddSource({ doc, sourceId, perform, changed, excerpt }) {
    const [show,setShow] = useState(false)
    const [project,setProject] = useState('')
    const [judgment,setJudgment] = useState('')
    const [relation,setRelation] = useState('supports')
    const [busy,setBusy] = useState(false)
    const [feedback,setFeedback] = useState('')
    const projects = useRequest(show ? ['ccfa_project',{}] : null, changed)
    const selected = projects.data?.items?.find(item=>item.project_id===project)
    async function act(action,args) {
      setBusy(true)
      try { const message = await perform(action,args);setFeedback(message);setShow(false);setProject('') }
      catch(error) {setFeedback(error.message)} finally {setBusy(false)}
    }
    return h('div', {className:'rw-v1-section'},
      button('加入课题',()=>setShow(v=>!v),'rw-link'),
      show && h(Result,{state:projects},({items=[]})=>items.length ? h('div',null,
        h('select',{'aria-label':'选择课题',value:project,onChange:e=>setProject(e.target.value)},
          h('option',{value:''},'选择课题'),items.map(p=>h('option',{key:p.project_id,value:p.project_id},p.title))),
        button('保存到课题',()=>act('project_link',{project_id:project,source_id:sourceId,digest:doc.digest,revision:selected.revision}),
          'rw-btn',{disabled:busy||!selected}),
        excerpt && h(Fragment,null,h('blockquote',null,excerpt.text),
          h('textarea',{'aria-label':'个人判断',placeholder:'这段原文对你的假设有什么影响？',value:judgment,onChange:e=>setJudgment(e.target.value)}),
          h('select',{'aria-label':'证据与判断的关系',value:relation,onChange:e=>setRelation(e.target.value)},
            Object.entries(relations).map(([key,label])=>h('option',{key,value:key},label))),
          button('保存个人判断与引文',()=>act('ccfa_claim',{project_id:project,text:judgment.trim(),state:'proposed',
            refs:[{source_id:sourceId,digest:doc.digest,start:excerpt.start,end:excerpt.end,relation}],revision:selected.revision}),
            'rw-btn',{disabled:busy||!selected||!judgment.trim()||doc.snapshot==='historical'||doc.snapshot==='published'}))) : note('先在课题页建立课题。')),
      doc.kind==='trajectory' && button('从成功记录生成经验',()=>act('experience_distill',{source_id:sourceId,digest:doc.digest}),'rw-btn',{disabled:busy}),
      feedback && h('p',{role:'status'},feedback))
  }

  function SearchWithin({filter,go}) {
    const [q,setQ]=useState('')
    const run=e=>{e.preventDefault();if(q.trim())go({...initial,...filter,mode:'hybrid',query:q.trim()})}
    return h('form',{...submitHandlers(run),className:'rw-v1-form'},h('input',{type:'search',value:q,
      'aria-label':filter.topic_id?'在本课题内搜索':'在本资料内搜索',placeholder:filter.topic_id?'在本课题内搜索':'在本资料内搜索',onChange:e=>setQ(e.target.value)}),
      h('button',{type:'submit',className:'rw-btn',disabled:!q.trim()},'检索'))
  }

  function DiscussionDraft({doc,sourceId,excerpt,perform}) {
    const [draft,setDraft]=useState(''), [notice,setNotice]=useState(''), [busy,setBusy]=useState(false)
    if (doc.kind!=='paper'||['historical','published'].includes(doc.snapshot)) return null
    async function submit(e) {
      e.preventDefault()
      if(busy||!draft.trim())return
      setBusy(true)
      try {
        const refs=excerpt?[{source_id:sourceId,digest:doc.digest,start:excerpt.start,end:excerpt.end,quote:excerpt.text}]:[]
        setNotice(await perform('discussion_save',{paper_id:sourceId,paper_digest:doc.digest,content:draft.trim(),evidence_refs:refs}))
        setDraft('')
      } catch(error){setNotice(error.message)} finally {setBusy(false)}
    }
    return h('details',null,h('summary',null,'保存论文讨论'),h('form',{...submitHandlers(submit)},
      excerpt && h('blockquote',null,excerpt.text),h('textarea',{'aria-label':'论文讨论要点',placeholder:'这次讨论中要保存的判断或待验证问题',
        value:draft,maxLength:6000,onChange:e=>setDraft(e.target.value)}),
      h('button',{type:'submit',className:'rw-btn',disabled:busy||!draft.trim()},'保存讨论要点')),
      notice&&h('p',{role:'status'},notice))
  }

  function RegisterText({perform}) {
    const [title,setTitle]=useState(''), [content,setContent]=useState(''), [kind,setKind]=useState('note')
    const [notice,setNotice]=useState(''), [busy,setBusy]=useState(false)
    const submit=async e=>{
      e.preventDefault()
      if(busy||!content.trim()||!title.trim())return
      setBusy(true)
      try {
        const bytes = new TextEncoder().encode(JSON.stringify([kind,title.trim(),content]))
        const hash = await crypto.subtle.digest('SHA-256',bytes)
        const source_id = 'manual-'+Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('')
        setNotice(await perform('import',{kind,source_id,title:title.trim(),content}));setContent('')
      } catch(e){setNotice(e.message)} finally{setBusy(false)}
    }
    return h('details',null,h('summary',null,'登记资料'),h('form',{...submitHandlers(submit),className:'rw-v1-form'},
      h('input',{value:title,placeholder:'资料标题','aria-label':'资料标题',onChange:e=>setTitle(e.target.value)}),
      h('select',{value:kind,'aria-label':'资料类型',onChange:e=>setKind(e.target.value)},
        ['paper','note','chat','trajectory','exemplar'].map(k=>h('option',{key:k,value:k},kinds[k]))),
      h('textarea',{value:content,placeholder:'粘贴本次选中的原文','aria-label':'登记原文',onChange:e=>setContent(e.target.value)}),
      h('button',{type:'submit',className:'rw-btn',disabled:busy||!title.trim()||!content.trim()},'登记原文')),
      notice&&h('p',{role:'status'},notice))
  }

  function CardEdit({card,perform}) {
    const [boundary,setBoundary]=useState(card.failure_boundary||''), [run,setRun]=useState('')
    const [reason,setReason]=useState(''), [off,setOff]=useState(false), [feedback,setFeedback]=useState('')
    const submit=async(action,args)=>{try{setFeedback(await perform(action,args))}catch(e){setFeedback(e.message)}}
    const edit={exp_id:card.exp_id,revision:card.revision}
    return h('details',null,h('summary',null,'复用反馈与适用边界'),
      h('textarea',{'aria-label':'失效条件',placeholder:'记录什么情况下该做法会失效',value:boundary,onChange:e=>setBoundary(e.target.value)}),
      button('更新失效条件',()=>submit('experience_update',{...edit,failure_boundary:boundary}),'rw-btn',{disabled:!card.revision||boundary===(card.failure_boundary||'')}),
      h('input',{'aria-label':'独立实验标识',placeholder:'库外实验标识',value:run,onChange:e=>setRun(e.target.value)}),
      h('input',{'aria-label':'复用失败原因',placeholder:'复用失败原因（可选）',value:reason,onChange:e=>setReason(e.target.value)}),
      button('记录本次复用失败',()=>submit('experience_feedback',{exp_id:card.exp_id,event_id:run.trim(),external_run_id:run.trim(),
        outcome:'failure',...(reason.trim()?{reason:reason.trim()}:{})}),'rw-btn',{disabled:!run.trim()}),
      button(off?'确认停用这张卡':'停用这张卡',()=>off?submit('experience_update',{...edit,deactivate:true}):setOff(true)),
      off&&button('取消停用',()=>setOff(false)),feedback&&h('p',{role:'status'},feedback))
  }

  function Project({ route, go, version, onExport, perform }) {
    const [selected,setSelected] = useState([])
    const [compare,setCompare] = useState(null)
    const [offset,setOffset] = useState(0)
    const [axes,setAxes]=useState(Object.keys(dimensions))
    const [exportFormat,setFormat] = useState('')
    const [rebind,setRebind] = useState(null)
    const [feedback,setFeedback] = useState('')
    const project = { project_id:route.id }
    async function bind(item,revision) {
      try {setFeedback(await perform('project_link',{...project,source_id:item.source_id,digest:item.current_digest,revision}));setRebind(null)}
      catch(error){setFeedback(error.message)}
    }
    const materials = useRequest(['project_materials',project],version)
    const ledger = useRequest(['ccfa_claim',project],version)
    const comparisons = useRequest(compare ? ['project_compare',{...project,source_ids:compare,offset,limit:50,dimensions:axes}] : null,version)
    const exported = useRequest(exportFormat ? ['project_export',{...project,format:exportFormat,dimensions:axes,
      ...(selected.length ? {source_ids:selected} : {})}] : null,version)
    function choose(id) {
      setSelected(old => old.includes(id) ? old.filter(x=>x!==id) : [...old,id])
      setCompare(null); setOffset(0); setFormat('')
    }
    return h(Fragment,null,
      h(SearchWithin,{filter:{topic_id:route.id},go}),
      button('课题论文脉络',()=>go({screen:'lineage',project_id:route.id,label:'课题论文脉络',contextTitle:route.label})),
      section('课题资料', h(Result,{state:materials}, ({items=[],revision}) => h(Fragment,null,
        items.length ? list(items.map(item => h('div',{className:'rw-v1-select-row',key:item.source_id},
          h('input',{type:'checkbox','aria-label':'选择 '+item.title,checked:selected.includes(item.source_id),onChange:()=>choose(item.source_id)}),
          row(item.source_id,kinds[item.kind]||'资料',item.title,item.current_digest && item.current_digest!==item.digest ? '来源已有新版' : null,()=>go(routeForHit(item))),
          item.current_digest && item.current_digest!==item.digest && h('div',null,
            button('核对最新版本',()=>go(routeForHit({...item,digest:item.current_digest})),'rw-link'),
            rebind!==item.source_id ? button('更换课题资料版本',()=>setRebind(item.source_id),'rw-link') :
              h(Fragment,null,note('更新课题选用的资料版本。已保存的引文仍保留旧版本。'),
                button('已核对，绑定最新版',()=>bind(item,revision)),button('取消',()=>setRebind(null))))))) :
          empty('还没有选入资料。可在对话中指定要加入这个课题的论文或笔记。'),
        h('fieldset',null,h('legend',null,'对照维度'),Object.entries(dimensions).map(([key,label])=>h('label',{key},
          h('input',{type:'checkbox',checked:axes.includes(key),disabled:axes.length===1&&axes[0]===key,onChange:()=>{
            setAxes(a=>a.includes(key)?a.filter(v=>v!==key):[...a,key]);setOffset(0)
          }}),label))),
        button('比较选中资料',()=>{setCompare([...selected]);setOffset(0)},'rw-btn',{disabled:selected.length<2}),
        button('导出 Markdown',()=>setFormat('markdown')),button('导出 CSV',()=>setFormat('csv'))))),
      feedback && h('p',{role:'status'},feedback),
      exportFormat && h(Result,{state:exported}, doc => h('div', {className:'rw-export'},
        button('保存 '+doc.filename,()=>onExport(doc)), h('details',null,h('summary',null,'预览导出内容'),h('pre',null,doc.content)))),
      compare && section('证据对照', h(Result,{state:comparisons}, ({rows=[],next_offset,condition_checks={}}) => rows.length ? h(Fragment,null,Object.entries(condition_checks).map(([key,v])=>h('p',{key},dimensions[key]+' · '+(conditionStates[v.status]||v.status)+' · 缺失 '+v.missing+' 项')),rows.map((r,i)=>h('article',
        {key:i,className:'rw-evidence'},h('strong',null,r.title),h('p',null,r.claim || '未记录主张'),
        h('p',null,'实验条件 · '+(r.condition || '未记录')),r.method && note(r.method),badge(r.review_status),
        r.reviewer && note('审核人 · '+r.reviewer),r.review_reason && note('审核理由 · '+r.review_reason),
        r.interpretation && note('模型整理 · '+r.interpretation),axes.map(k=>h('p',{key:k},dimensions[k]+' · '+(r[k]||'未记录')+' · '+(conditionStates[r.condition_status?.[k]]||'缺失'))),
        r.evidence?.quote && h('blockquote',null,r.evidence.quote),r.evidence?.source_id &&
          button('核对原文',()=>go(routeForHit({...r.evidence,title:r.title})),'rw-link'))),offset>0 && button('上一页证据',()=>setOffset(Math.max(0,offset-50))),next_offset!=null && button('下一页证据',()=>setOffset(next_offset))) : empty('所选资料没有可对照的证据。'))),
      section('课题主张',h(Result,{state:ledger}, ({items=[]}) => items.length ? items.map(c=>h('article',
        {key:c.claim_id,className:'rw-evidence'},h('p',null,c.text),badge(c.effective_state),
        (c.refs || []).map((ref,i)=>button((relations[ref.relation||'supports']||'')+'证据 '+(i+1),()=>go(routeForHit(ref)),'rw-link',{key:i})))) : note('还没有登记主张。'))))
  }

  return function WikiView() {
    const [route,setRoute] = useState(initial)
    const [trail,setTrail] = useState([])
    const [query,setQuery] = useState('')
    const [scope,setScope] = useState('all')
    const [includeInactive,setIncludeInactive]=useState(false)
    const [mode,setMode] = useState('hybrid')
    const [version,setVersion] = useState(0)
    const [notice,setNotice] = useState('')
    const [title,setTitle] = useState('')
    const [prompt,setPrompt] = useState('')
    const [saving,setSaving] = useState(false)
    const input = useRef()
    const scopeOf = r => r.screen==='project' ? 'projects' : r.screen==='card' ? 'experience' : r.screen
    const active = [route,...trail.slice().reverse()].map(scopeOf).find(r=>sections[r]) || 'search'
    const go = next => { setTrail(old=>[...old,route]);setRoute(next);setNotice('') }
    function top(screen) {
      setTrail([]);setNotice('');setRoute(screen==='search' ? {...initial,query:query.trim(),scope,mode} : {screen})
    }
    const back = () => { setRoute(trail.at(-1) || initial);setTrail(t=>t.slice(0,-1));setNotice('') }
    const scopeAction = (v,m,q) => {setRoute({...route,...initial,scope:v,mode:m,query:q.trim()});setNotice('')}
    useEffect(() => {
      const shortcut = e => { if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='k') {e.preventDefault();setTrail([]);setRoute(initial);setTimeout(()=>input.current?.focus(),0)} }
      document.addEventListener('keydown',shortcut);return ()=>document.removeEventListener('keydown',shortcut)
    },[])
    useEffect(()=>{if(route.screen==='search'){setQuery(route.query||'');setScope(route.scope||'all');setMode(route.mode||'hybrid')}},[route])
    const s = route.screen
    const task = s==='projects' ? ['ccfa_project',{}] : s==='experience' ? ['experience_list',{limit:50,include_inactive:includeInactive}] :
      s==='card' ? ['experience_resolve',{uri:route.uri,level:'L2'}] : s==='progress' ? ['progress',{source_id:route.name}] :
      s==='maintenance' ? ['index_status',{}] : s==='search' ? route.query ?
      ['search_v1',{query:route.query,scope:route.scope,mode:route.mode,limit:35,source_id:route.source_id,digest:route.source_digest,topic_id:route.topic_id}] :
      ['status',{offset:route.offset||0,limit:25}] : null
    const state = useRequest(task,version)
    function fetchExport(doc) {
      const file = new Blob([doc.content],{type:doc.format==='csv' ? 'text/csv;charset=utf-8' : 'text/markdown;charset=utf-8'})
      const url = URL.createObjectURL(file), link = document.createElement('a')
      link.download = doc.filename;link.href=url;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
    }
    async function perform(action,args) {
      if (control) {
        await control(action,{args});setVersion(v=>v+1);return '已保存'
      }
      const group = action.startsWith('experience_') ? 'wiki_curate' : ['import','discussion_save'].includes(action) ? 'wiki_ingest' : 'wiki_ccfa'
      const message = '请在研究经验库中执行 '+group+'，参数为 '+JSON.stringify({action,args})
      if (collaboration?.getCapabilities?.().message) {
        await collaboration.sendMessage(message);return '已发送到当前对话。保存后可刷新查看。'
      }
      setPrompt(message);return '请复制下方操作到可写对话。'
    }
    async function createProject(event) {
      event.preventDefault()
      if(!title.trim() || saving) return
      setSaving(true)
      try {
        const project_id='project-'+Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('')
        setNotice(await perform('ccfa_project',{project_id,title:title.trim()}));setTitle('')
      } catch(error){setNotice(error.message)} finally{setSaving(false)}
    }
    const open = val => go(routeForHit(val))
    function renderData(data) {
      switch(s) {
        case 'search': {
          const items = route.query ? data.hits : data.sources
          return h(Fragment,null,route.query && data.detail && note(data.detail),
            route.query && data.coverage && note(((data.channels||[]).map(v=>({keyword:'关键词',dense:'语义',outline:'章节与原文'}[v]||v)).join(' + ')||'本地原文')+
              ' · 语义索引覆盖 '+(data.coverage.indexed_sources||0)+' / '+(data.coverage.total_sources||0)+' 份资料'),
            route.query && items?.length>0 && note('以下是相关材料。请核对原句是否直接回答了这个问题。'),
            section(route.query ? '检索结果' : '最近资料', items?.length ? route.query ? h(SearchResults,{hits:items,go}) :
              list(items.map((v,i)=>row(i,kinds[v.kind]||'资料',v.title || v.source_id,
                v.evidence_quote || v.passage || v.preview,()=>open(v)))) : empty(route.query?'没有找到匹配的资料。':'经验库中还没有资料。')),
            !route.query && route.offset>0 && button('上一页',()=>setRoute({...route,offset:Math.max(0,route.offset-25)})),
            !route.query && data.next_offset!=null && button('下一页',()=>setRoute({...route,offset:data.next_offset})))
        }
        case 'projects': return data.items?.length ? list(data.items.map(p=>row(p.project_id,'课题',p.title,
          p.public_terms?.join(' · '),()=>go({screen:'project',id:p.project_id,label:p.title})))) : empty('还没有研究课题。可在对话中创建课题并选入资料。')
        case 'experience': return data.items?.length ? list(data.items.map(c=>c.status==='inactive'?
          h('article',{key:c.exp_id,className:'rw-evidence'},h('strong',null,c.title),note('已停用'),c.failure_boundary&&note(c.failure_boundary)):
          row(c.exp_id,'做法',c.title,c.trigger,()=>go({screen:'card',uri:c.uri,label:c.title})))) : empty('还没有来自成功执行记录的经验。')
        case 'card': return h(Fragment,null,h(CardEdit,{card:data,perform}),h(SelectedExport,{action:'experience_export',args:{uri:route.uri},save:fetchExport,version,label:'经验卡'}),
          data.trigger && section('适用条件',h('p',null,data.trigger)),
          section('操作步骤',h('ol',null,(data.steps||[]).map((v,i)=>h('li',{key:i},v)))),
          section('验收方法',note(data.verification_rule||'未记录独立的验收方法')),
          section('失效条件',note(data.failure_boundary||data.hard_constraint||'未记录')),
          data.external_feedback?.length>0 && section('已登记的失败复用',data.external_feedback.map(f=>
            h('p',{key:f.event_id},f.external_run_id+(f.reason?' · '+f.reason:'')))),
          section('验证结果',h('p',null,data.result),data.source?.quote && h('blockquote',null,data.source.quote),
            data.source && button('查看成功执行记录',()=>open(data.source)),
            (data.trace||[]).map((ref,i)=>button('执行证据 '+(i+1),()=>open(ref),'rw-link',{key:i}))))
        case 'progress': return section('提炼进度',note((data.covered_chars||0)+' / '+(data.total_length||0)+' 字符'))
        case 'maintenance': return h(Fragment,null,h(TaskStatus,{version}),section('检索索引',note('已覆盖 '+(data.indexed_sources||0)+' / '+(data.total_sources||0)+' 份资料'),
          data.detail && note(data.detail)),control && ['extract','retry','index','pause'].map((op,i)=>button(
            ['继续提炼','重试失败项','构建索引','暂停作业'][i],async()=>{try{await control(op);setNotice('任务状态已更新');setVersion(v=>v+1)}
              catch(e){setNotice(e.message)}},'rw-btn',{key:op})))
      }
    }
    return h('div',{className:'rw-view rw-v1'},
      !stylesInHead && h('style',null,wikiStyles+'\n'+readerStyles),
      h('header',{className:'rw-header'},h('div',{className:'rw-brand'},h('i',{className:'rw-mark','aria-hidden':true}),h('h1',null,'研究经验库')),
        button('索引与维护',()=>go({screen:'maintenance',label:'索引与维护'}),'rw-link')),
      h('nav',{className:'rw-tabs','aria-label':'主导航'},Object.entries(sections).map(([key,name])=>
        button(name,()=>top(key),'rw-tab',{key,'aria-current':active===key?'page':undefined}))),
      h('main',{className:'rw-main'},trail.length>0 && button('‹ 返回',back,'rw-link rw-back'),
        h('div',{className:'rw-heading'},h('h2',null,route.label || sections[s] || '原文'),
          s!=='passage' && button('刷新',()=>setVersion(v=>v+1),'rw-link')),
        s==='search' && h('form',{className:'rw-search rw-v1-form',role:'search',...submitHandlers(e=>{e.preventDefault();scopeAction(scope,mode,query)})},
          h('input',{ref:input,type:'search',placeholder:'搜索论文、原文或已验证的做法','aria-label':'搜索经验库',value:query,onChange:e=>setQuery(e.target.value)}),
          h('select',{'aria-label':'检索范围',value:scope,onChange:e=>{setScope(e.target.value);scopeAction(e.target.value,mode,query)}},
            Object.entries(scopes).map(([key,value])=>h('option',{key,value:key},value))),
          h('select',{'aria-label':'匹配方式',value:mode,onChange:e=>{setMode(e.target.value);scopeAction(scope,e.target.value,query)}},
            h('option',{value:'hybrid'},'综合'),h('option',{value:'exact'},'精确短语'),h('option',{value:'keyword'},'关键词')),
          h('button',{type:'submit',className:'rw-btn'},'搜索')),
        s==='search' && (route.topic_id||route.source_id) && note(route.topic_id?'仅检索本课题选入的资料':'仅检索当前资料'),
        s==='search' && !route.query && h(RegisterText,{perform}),
        s==='experience' && h('label',null,h('input',{type:'checkbox',checked:includeInactive,onChange:e=>setIncludeInactive(e.target.checked)}),'显示已停用的卡片'),
        s==='projects' && h('form',{...submitHandlers(createProject),className:'rw-v1-form rw-search'},
          h('input',{'aria-label':'新课题名称',value:title,placeholder:'新课题名称',onChange:e=>setTitle(e.target.value)}),
          h('button',{type:'submit',className:'rw-btn',disabled:!title.trim()||saving},'新建课题')),
        s==='project' ? h(Project,{key:route.id,route,go,version,onExport:fetchExport,perform}) :
        s==='libraryLineage' ? h(LibraryLineage,{route,update:setRoute,version,openPaper:open}) :
        s==='lineage' ? h(Lineage,{key:JSON.stringify(route),route,go,version}) :
        s==='passage' ? h(Reader,{key:JSON.stringify(route),route,navigate:go,
          review:control?async args=>control('review',{args}):undefined,
          related:(doc,excerpt)=>h(Fragment,null,h(SearchWithin,{filter:{source_id:route.name,source_digest:doc.digest},go}),h(SelectedExport,{action:'source_export',args:{source_id:route.name,digest:doc.digest},save:fetchExport,version,label:'这份资料'}),doc.discussion_origin && section('讨论依据',
            doc.discussion_origin.available===false ? h(Fragment,null,note('讨论时的论文原文已不可用。'),
              button('查看论文最新版',()=>open({source_id:doc.discussion_origin.paper_id,kind:'paper'}))) :
              button('回到讨论时的论文原文',()=>open({source_id:doc.discussion_origin.paper_id,digest:doc.discussion_origin.paper_digest,kind:'paper'})),
            doc.discussion_origin.paper_changed && doc.discussion_origin.available!==false && h(Fragment,null,note('论文已有新版本，以下引文来自讨论时的版本。'),
              button('核对论文最新版',()=>open({source_id:doc.discussion_origin.paper_id,kind:'paper'}))),
            (doc.discussion_origin.evidence||[]).map((r,i)=>h('div',{key:i},h('blockquote',null,r.quote),
              doc.discussion_origin.available!==false && button((r.page ? '第 '+r.page+' 页 · ':'')+'定位引文 '+(i+1),()=>open(r),'rw-link')))),
            h(AddSource,{doc,sourceId:route.name,perform,changed:version,excerpt}),h(DiscussionDraft,{doc,sourceId:route.name,perform,excerpt}),h(Discussions,{doc,id:route.name,go,version}),doc.kind==='paper' && h(References,{id:route.name,digest:doc.digest,go})),zotero:/^zotero-user-[A-Z0-9]{8}$/.test(route.name) && collaboration?.openZotero &&
            button('在 Zotero 中打开',async()=>{try{await collaboration.openZotero(route.name)}catch(e){setNotice(e.message)}})}) :
          h(Result,{state},renderData),
        s==='projects' && h(Archive,{version,save:fetchExport,go}),notice && h('p',{role:'status'},notice),
        prompt && h('div',null,h('textarea',{'aria-label':'复制到对话',readOnly:true,value:prompt,onFocus:e=>e.target.select()}),button('关闭',()=>setPrompt('')))))
  }
}
