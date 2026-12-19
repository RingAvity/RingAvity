import {lazy,Suspense,useState,useRef,useEffect} from 'react'
import {ChevronLeft,ChevronRight,Search} from 'lucide-react'
import {useQuery} from '@tanstack/react-query'
import {useText} from '../i18n'
import {scientificLabel,type Route,type Structure} from '../api'
import {reference,find,type RecordRef} from './research'
import {parse,type Site} from './Portable3D'
import {LoaderCircle} from 'lucide-react'
import './views.css'

export const Viewer=lazy(()=>import('../StructureViewer'))
const Flow=lazy(()=>import('../PathwayGraph'))
export function Pending(){
 const t=useText()
 return <div role="status" className="view-state"><LoaderCircle/>{t('加载中…','Loading…')}</div>
}
export async function coordinates(q:string){
 const data=await reference('alpha',q)
 if(!data)return null
 let text:string
 if(data.file_id){
    const r=await fetch('/api/v1/files/'+encodeURIComponent(data.file_id)+'/content',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(25000)})
    if(!r.ok)throw Error('file unavailable')
    text=await r.text()
 }else if(data.gzip){
   const b=Uint8Array.from(atob(data.gzip),c=>c.charCodeAt(0))
   text=await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).text()
 }else{
   const url=new URL(data.cifUrl)
   if(url.origin!=='https://alphafold.ebi.ac.uk'||!url.pathname.startsWith('/files/AF-'+(data.accession||q)+'-'))throw Error('Invalid coordinate source')
   const res=await fetch(url.href,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(20000)})
   if(!res.ok)throw Error('Unavailable')
   text=await res.text()
 }
 if(!data.file_id&&!data.model.startsWith('AF-'+(data.accession||q)+'-'))throw Error('Unexpected model')
 const sites:Site[]=[]
 const points=parse(text,sites)
 if(points.length<2||sites.length!==points.length)throw Error('Missing coordinates')
 return {...data,text,sites,points}
}
const label=(v:Site)=>v.chain+' · '+v.code+' '+v.number+v.insertion
function SiteBar({sites,picked,choose}:{sites:Site[];picked?:number;choose:(i:number)=>void}){
 const t=useText()
 const [search,find]=useState('')
 const strip=useRef<HTMLDivElement>(null)
 useEffect(()=>{
   const row=strip.current
   const active=row?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')
   if(row&&active&&row.scrollWidth>row.clientWidth)
     row.scrollLeft=active.offsetLeft-row.offsetLeft-(row.clientWidth-active.offsetWidth)/2
 },[picked,search])
 const current=picked===undefined?undefined:sites[picked]
 const q=search.trim().toUpperCase().replace(/[\s·:]/g,'')
 const matches=sites.flatMap((v,i)=>{
  const n=String(v.number)+v.insertion
  return !q||[n,v.chain+n,v.code+n,v.chain+v.code+n,v.code].some(s=>s.toUpperCase()===q)?[i]:[]
 })
 const at=picked===undefined?-1:matches.indexOf(picked)
 const start=Math.max(0,Math.min(at-3,matches.length-7))
 const shown=matches.slice(start,start+7)
 const select=(i:number)=>{choose(i);find('')}
 return <section className="residue-browser">
  <div className="residue-head">
   <strong aria-live="polite">{current?label(current):t('浏览位点','Explore residues')}</strong>
   <label><Search size={16}/><input type="search" aria-label={t('查找位点','Find residue')} placeholder={t('编号、链或残基名','Number, chain + ID or name')} value={search} onChange={e=>find(e.target.value)}
     onKeyDown={e=>{if(e.key==='Enter'&&matches.length===1){e.preventDefault();select(matches[0])}else if(e.key==='Escape')find('')}}/></label>
  </div>
  {shown.length?<div className="residue-strip">
    <button aria-label={t('上一位点','Previous residue')} disabled={at<=0} onClick={()=>choose(matches[at-1])}><ChevronLeft size={16}/></button>
    <div ref={strip}>{shown.map(i=><button key={i} aria-label={label(sites[i])} aria-pressed={picked===i} onClick={()=>select(i)}>
      <span>{sites[i].code}</span><span>{sites[i].chain}:{sites[i].number}{sites[i].insertion}</span>
    </button>)}</div>
    <button aria-label={t('下一位点','Next residue')} disabled={at>=matches.length-1} onClick={()=>choose(matches[at+1])}><ChevronRight size={16}/></button>
  </div>:<p role="status">{t('未找到匹配位点','No matching residue')}</p>}
 </section>
}
export function ProteinView({item,owner,ask,goal}:{item:RecordRef;owner?:string;ask?:(s:string,subject:RecordRef)=>void;goal?:string}){
 const t=useText()
 const id=(item.detail?.split(' · ')[0]||item.id.replace(/^(uniprot|ncbi)_/i,'')).trim().toUpperCase()
 const valid=/^[A-Z0-9_]{5,14}(?:[.-]\d{1,3})?$/.test(id)
 const info=useQuery({queryKey:['live-structure',owner||'public',id],queryFn:()=>coordinates(id),enabled:valid,staleTime:0,gcTime:0})
 const [picked,pick]=useState<number>()
 if(!valid)return <p>{t('缺少蛋白编号','No protein accession')}</p>
 if(info.isPending)return <Pending/>
 if(info.isError)return <p role="alert">{id} · {t('结构服务暂不可用','Structure service unavailable')} <button onClick={()=>info.refetch()}>{t('重试','Retry')}</button></p>
 if(!info.data)return <div className="missing-model"><strong>{item.name}</strong>
 <p>{id} · {t('未找到精确匹配的三维结构','No exact structure match')}</p>
 {item.url?.startsWith('https://')&&<a href={item.url} target="_blank" rel="noreferrer">{t('查看数据库记录','Open database record')} ↗</a>}
 <button onClick={()=>info.refetch()}>{t('重新查询','Check again')}</button></div>
 const d=info.data
 const sites=d.sites as Site[],site=picked===undefined?undefined:sites[picked]
 const structure:Structure={id:d.model,accession:d.model,provider:d.provider||'alphafold_db',format:d.format||'cif',use_scope:'structural_view',residue_mapping:{}}
 sites.forEach((s,i)=>{(structure.residue_mapping![s.chain]??=[]).push({position_uniprot:i+1,auth_seq_id:s.number,insertion_code:s.insertion,chain_id:s.chain})})
 return <div className="science-view">
  <Suspense fallback={<Pending/>}><Viewer key={id} structure={structure} coordinates={d.text} pickIndex={pick} marked={picked} chain={site?.chain} residue={picked===undefined?undefined:picked+1} onResidueSelect={r=>pick(r.position-1)}/></Suspense>
  <div className="structure-tools">
   {d.url?<a href={d.url} target="_blank" rel="noreferrer">{t('查看原始记录','Source record')} ↗</a>:<span>{t('我的结构记录','My structure')}</span>}
   <button disabled={info.isFetching} onClick={()=>info.refetch()}>{info.isFetching?t('查询中','Checking'):t('重新查询','Refresh')}</button>
   {ask&&<button className="solid" onClick={()=>ask([
     id+' · '+t('改造方案探索','Redesign options'),
     t('当前对象：','Current protein: ')+item.name+' · '+d.model,
     site?t('画布选中的位点：','Selected residue: ')+label(site):'',
     goal?.trim()?t('研究目标：','Research goal: ')+goal.trim():'',
     d.url||item.url||'',
     t('请结合当前研究中的目标、路径和文献，对比可考虑的改造方向。列出每个方向的依据、局限和待验证的问题，附上原始出处。请将结构观察与实验结果分开；如果目标不明确，先问我最想改善什么。',
       'Compare possible redesign directions against the study goal, pathway and papers. For each direction, give the rationale, limitations and open questions with primary sources. Distinguish structural observations from experimental results. If the goal is unclear, first ask what I want to improve.')
   ].filter(Boolean).join('\n'),item)}>{t('用 RingAgent 探索改造方案','Explore redesign options with RingAgent')} →</button>}
  </div>
  <SiteBar key={d.model} sites={sites} picked={picked} choose={pick}/>
 </div>
}
export function LookupCase({name,accession}:{name:string;accession:string}){
 const t=useText()
 const info=useQuery({queryKey:['case-accession',accession],queryFn:async()=>{
   const result=await find('search',name)
   return result.rows.find(r=>r.kind==='enzyme'&&r.detail?.split(' · ')[0]===accession)||null
 },gcTime:0,staleTime:0})
 if(info.isPending)return <Pending/>
 if(info.isError)return <button onClick={()=>info.refetch()}>{t('重试查询','Retry')}</button>
 if(!info.data)return <p>{name} · {accession} · {t('暂无精确匹配的蛋白记录','No exact protein record')}</p>
 return <ProteinView key={info.data.id} item={info.data}/>
}
type EnzymeCard={id:string;accession:string;name:string;organism:string;source_url:string}
type ReactionMatches={
 route_id:string;reaction_id:string
 groups:{source:'plant_index'|'reviewed'|'pathway';ec:string;records:EnzymeCard[];unavailable?:boolean}[]
}
type RouteProps={
 id:string;selected:boolean;locked:boolean;select:()=>void;papers:()=>void
 enzyme?:RecordRef;chooseEnzyme:(enzyme:RecordRef)=>void;showProtein:()=>void
}
function ReactionPanel({route,index,change,close,enzyme,chooseEnzyme,showProtein,locked}:RouteProps & {
 route:Route;index:number;change:(i:number)=>void;close:()=>void
}){
 const t=useText(),step=route.steps[index]
 const results=useQuery<ReactionMatches>({
   queryKey:['route-enzymes',route.id,index,step.reaction_id],
   queryFn:async()=>{
     const reply:ReactionMatches=await reference('route-enzymes',index+':'+route.id)
     if(reply.route_id!==route.id||reply.reaction_id!==step.reaction_id)throw Error('Pathway changed')
     return reply
   },staleTime:q=>q.state.data?.groups.some(g=>g.unavailable)?0:600000,retry:1,
 })
 const eq=step.equation||[step.substrates,step.products].map(v=>v.map(c=>c.name).join(' + ')).filter(Boolean).join(' → ')
 return <aside className="reaction-panel" aria-label={t('按反应选酶','Choose an enzyme')}>
   <div className="reaction-heading"><strong>{t('按反应选酶','Choose an enzyme')}</strong>
    <button onClick={close}>{t('收起','Close')}</button></div>
   <label>{t('当前反应','Reaction')}
    <select value={index} onChange={e=>change(Number(e.target.value))}>
     {route.steps.map((s,i)=><option key={i} value={i}>{t('第 '+(i+1)+' 步','Step '+(i+1))}{s.ec?.length?' · EC '+s.ec: ' · '+scientificLabel(s.equation||s.reaction_id)}</option>)}
    </select>
   </label>
   {eq&&<p>{scientificLabel(eq)}</p>}
   {results.isPending?<Pending/>:results.isError?<p role="alert">{t('候选酶加载失败。','Could not load enzymes.')}<button onClick={()=>results.refetch()}>{t('重试','Retry')}</button></p>:
    <div className="enzyme-groups" key={index}>
     {!results.data.groups.length&&<p>{t('这一步没有关联蛋白或完整 EC 编号，可切换反应。','No protein links or complete EC numbers. Choose another reaction.')}</p>}
     {results.data.groups.map(group=><section key={group.ec||'direct'}>
       <strong>{group.ec?'EC '+group.ec:t('路径直接关联','Pathway reference')}</strong>
       {group.ec&&<p>{group.source==='plant_index'?t('同 EC 候选 · 植物','EC matches · Plants'):t('同 EC 候选 · UniProt 已审阅','EC matches · Reviewed by UniProt')}</p>}
       {group.unavailable?<p role="alert">{t('此组暂时不可用','Group unavailable')} <button disabled={results.isFetching} onClick={()=>results.refetch()}>{t('重试','Retry')}</button></p>
        :!group.records.length&&<p>{t('未查到匹配的记录','No matching records')}</p>}
       {group.records.map(v=>{
         const evidence=step.reaction_id+(group.ec?' · EC '+group.ec:' · PMN')
         const detail=[v.accession,v.organism,evidence].filter(Boolean).join(' · ')
         const active=enzyme?.target===route.id&&enzyme.id===v.id&&enzyme.detail===detail
         return <article key={v.id} className={active?'enzyme-choice chosen':'enzyme-choice'}>
          <strong>{v.name}</strong>
          <p>{v.organism}</p>
          <div><a href={v.source_url} target="_blank" rel="noreferrer">{v.accession} ↗</a>
            {active?<button className="solid" onClick={showProtein}>{t('查看三维结构','View 3D')}</button>
             :<button className="outline" disabled={locked} onClick={()=>chooseEnzyme({kind:'enzyme',id:v.id,target:route.id,name:v.name,url:v.source_url,detail})}>{t('选用','Select')}</button>}
          </div>
         </article>
       })}
     </section>)}
    </div>}
 </aside>
}
export function RouteView(props:RouteProps){
 const {id,selected,locked,select,papers,enzyme}=props
 const t=useText()
 const [detail,set]=useState('')
 const [choice,focus]=useState<number>()
 const [visible,show]=useState(selected)
 const panel=useRef<HTMLDivElement>(null)
 const result=useQuery<Route & {count?:number}>({queryKey:['public-pathway',id],queryFn:()=>reference('route',id),staleTime:600000})
 if(result.isPending)return <Pending/>
 if(result.isError)return <p role="alert">{t('路径暂时无法读取。','Pathway unavailable.')}<button onClick={()=>result.refetch()}>{t('重试','Retry')}</button></p>
 const route=result.data
 if(!route.steps?.length)return <p>{t('只有路径目录记录，没有反应明细。','No reaction details recorded.')}</p>
 const pinned=route.steps.findIndex(s=>enzyme?.target===id&&enzyme.detail?.split(' · ').includes(s.reaction_id))
 const index=choice!==undefined&&route.steps[choice]?choice:Math.max(0,pinned)
 function reveal(i:number){
   set('');focus(i);show(true)
   if(window.matchMedia('(max-width:900px)').matches)requestAnimationFrame(()=>panel.current?.scrollIntoView({block:'nearest'}))
 }
 return <div className="science-view">
 <div className="board-next"><strong>{scientificLabel(route.title)}</strong>
   {!selected&&<button disabled={locked} className="outline" onClick={()=>{select();reveal(index)}}>{t('选用此路径','Select pathway')}</button>}
   {!visible&&<button className="solid" onClick={()=>reveal(index)}>{t('从路径选酶','Choose enzyme')}</button>}
   <button onClick={papers}>{t('查目标相关文献','Find target papers')}</button>
 </div>
 <div className={visible?'route-with-picker':''}>
  <div style={{minWidth:0}}>
   <Suspense fallback={<Pending/>}><Flow key={route.id} route={route} selectedReaction={visible?route.steps[index].reaction_id:undefined}
    onCompound={c=>set(scientificLabel(c.name)+' · '+scientificLabel(c.id))}
    onStep={s=>reveal(route.steps.findIndex(v=>v.reaction_id===s.reaction_id))}/></Suspense>
   <p aria-live="polite">{detail||t('点选反应查看候选酶，点选化合物查看编号。','Choose a reaction to see enzymes, or a compound to see its ID.')}</p>
  </div>
  {visible&&<div ref={panel}><ReactionPanel {...props} route={route} index={index} change={reveal} close={()=>show(false)}/></div>}
 </div>
 {(route.count||0)>route.steps.length&&<p>{t('预览前 12 步，共 ','Showing 12 of ')}{route.count}</p>}
 {route.steps.some(s=>!s.substrates.length||!s.products.length)&&<p>{t('部分反应缺少参与物数据，仅显示已收录的关系。','Some participants are unavailable. Only recorded edges are shown.')}</p>}
 </div>
}
