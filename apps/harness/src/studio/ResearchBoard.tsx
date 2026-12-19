import History from './History'
import {scientificLabel} from '../api'
import SequenceDrop from './SequenceDrop'
import {ProteinView,RouteView} from './ScientificViews'
import { useEffect, useRef, useState } from 'react'
import { useText } from '../i18n'
import Molecule from '../Molecule'
import { find, selectRecord, type Source, type RecordRef, type Board } from './research'
import { ArrowRight, Search, X } from 'lucide-react'

type Tab = Source | 'files' | 'plan'|'protein'|'docking'|'dynamics'
function section():Tab{
 const v=new URLSearchParams(location.search).get('tab')
 return ['search','pathways','files','papers','plan','docking','dynamics','protein'].includes(v||'')?v as Tab:'search'
}
export default function ResearchBoard({
  board,
  edit,
  ask,
  owner,login,open,
  locked,
  study,
  start,
  save,
}: {
  board: Board
  edit: (next: Board) => void
  ask: (s: string, subject?:RecordRef) => void
  owner?:string;login:()=>void;open:(id:string)=>void
  locked: boolean
  study?: string
  save?: () => Promise<void>
  start?: { q: string; source: Source }
}) {
  const t = useText()
  const [tab, go] = useState<Tab>(start?.source || section())
  const [q, type] = useState(start?.q || '')
  const [busy, loading] = useState(false),
    [message, notify] = useState('')
  const [hits, show] = useState<RecordRef[]>([])
  const [last, remember] = useState('')
  const [scope,group]=useState('all'),[protein,inspect]=useState<RecordRef>(),[path,viewPath]=useState('')
 const [localCount,countLocal]=useState(0),[extra,more]=useState(false)
 const enzyme=board.records.find(r=>r.kind==='enzyme')
 const route=board.records.find(r=>r.kind==='route')
 const token = useRef(0)
 const surface=useRef<HTMLDivElement>(null)
 const focusSearch=useRef<HTMLInputElement>(null)
 const savedSearch=useRef<{term:string;rows:RecordRef[];scope:string}|undefined>(undefined)
 const activeProtein=protein||enzyme
 const latestFile=board.records.filter(v=>v.kind==='file').at(-1)
 const latestPaper=board.records.filter(v=>v.kind==='paper').at(-1)
  const target = board.records.find((r) => r.kind === 'compound')
  const tabs: [Tab, string][] = [
    ['search', t('查数据库', 'Database')],
    ['pathways', t('参考路径', 'Pathways')],
    ['protein',t('三维结构','3D structure')],
    ['files', t('序列文件', 'Sequence')],
    ['papers', t('查文献', 'Literature')],
    ['plan', t('研究方案', 'Plan')],
    ['docking',t('分子对接','Docking')],
    ['dynamics',t('分子动力学','Dynamics')],
  ]
  const titles = {
    compound: t('目标', 'Target'),
    substrate: t('底物', 'Substrate'),
    route: t('路线', 'Pathway'),
    enzyme: t('酶', 'Enzyme'),
    paper: t('文献', 'Paper'),
    file: t('文件', 'File'),
  }
  async function run(source: Source, term: string,expand=false) {
    term = term.trim()
    if (term.length < 2) return
    const id = ++token.current
    loading(true);more(expand);countLocal(0);group('all');if(source==='search')inspect(undefined)
    notify('')
    show([])
    remember(term)
    try {
      const {rows,partial,localCount}=await find(source,term,expand)
      if (id !== token.current) return
      countLocal(localCount);show(rows)
      if(source==='pathways')viewPath(rows.find(r=>r.id===route?.id)?.id||rows[0]?.id||'')
      if (partial.length)
        notify(
          partial.join(' / ') +
            t(' 暂不可用，已列出可查结果。', ' temporarily unavailable. Partial results shown.'),
        )
      else if (!rows.length)
        notify(
          t('没有找到匹配记录，试试英文名称或数据库编号。', 'No matches. Try another name or identifier.'),
        )
    } catch (e) {
      if (id === token.current) notify((e as Error).message)
    } finally {
      if (id === token.current) loading(false)
    }
  }
  function switchTo(next: Tab) {
    if(tab==='search' && hits.length && next!=='search') savedSearch.current={term:last,rows:hits,scope}
    token.current++
    show([])
    notify('')
    remember('')
    loading(false)
    go(next)
    requestAnimationFrame(()=>{
      const el=surface.current
      if(!el)return
      el.scrollTop=0
      const nav=el.querySelector('nav')
      const active=nav?.querySelector<HTMLElement>('[aria-pressed="true"]')
      if(nav&&active)nav.scrollLeft=active.offsetLeft-nav.offsetLeft-(nav.clientWidth-active.offsetWidth)/2
    })
    if(!window.harness){
      const url=new URL(location.href)
      if(url.searchParams.get('tab')!==next)url.searchParams.delete('run')
      url.searchParams.set('tab',next)
      history.replaceState({},'',url)
    }
    if (next === 'pathways' && target) void run(next, target.id)
    if(next==='papers')type((enzyme?.name||target?.name||route?.name||'').slice(0,128))
    if(next==='search')type(savedSearch.current?.term||'')
  }
  function previousResults(){
    switchTo('search')
    const saved=savedSearch.current
    if(saved){show(saved.rows);remember(saved.term);group(saved.scope)}
  }
  function lookup(source:'papers'|'search',term:string){
    const value=term.trim().slice(0,source==='papers'?128:150)
    switchTo(source)
    type(value)
    if(value.length>=2)void run(source,value)
    else requestAnimationFrame(()=>focusSearch.current?.focus())
  }
  function papersFor(r?:RecordRef){
    const term=r?.kind==='enzyme' ? r.name.split(',')[0] : r?.name
    lookup('papers',term||'')
  }
  useEffect(() => {
    if (start) {
      switchTo(start.source)
      type(start.q)
      void run(start.source, start.q)
    }
  }, [start])
  function choose(entry: RecordRef) {
    const next=selectRecord(board,entry)
    if (next.records.length > 18) {
      notify(t('最多选择 18 项，请先移除一项。', 'Remove an item before adding another.'))
      return
    }
    if(entry.kind==='enzyme')inspect(entry)
    if(entry.kind==='route')viewPath(entry.id)
    edit(next)
  }
  function pinRouteEnzyme(record:RecordRef){
    const source=hits.find(r=>r.kind==='route'&&r.id===path&&r.target===target?.id)
    if(!source||locked||source.id!==record.target)return
    const withRoute=selectRecord(board,source)
    if(!withRoute.records.some(r=>r.kind==='route'&&r.id===source.id))return
    const next=selectRecord(withRoute,record)
    if(next.records.length>18){notify(t('最多选择 18 项，请先移除一项。','Remove an item before adding another.'));return}
    inspect(record)
    edit(next)
  }
  useEffect(()=>{
    if(protein?.target&&protein.target!==route?.id)inspect(undefined)
  },[route?.id,protein?.target])
  useEffect(()=>{if(tab==='pathways'&&target)void run('pathways',target.id)},[target?.id])
  const sourceLink = (r: RecordRef) =>
    r.url?.startsWith('https://') && (
      <a target="_blank" rel="noreferrer" href={r.url}>
        {t('原文', 'Source')} ↗
      </a>
    )
  return (
    <div className="research-board" ref={surface}>
      <div className="research-inner">
        <nav aria-label={t('研究步骤', 'Research steps')}>
          {tabs.map(([id, label]) => (
            <button key={id} aria-pressed={id === tab} onClick={() => switchTo(id)}>
              {label}
            </button>
          ))}
        </nav>
        {tab==='protein' && activeProtein && <div className="board-next">
          <strong>{activeProtein.name} · {activeProtein.detail?.split(' · ')[0]||activeProtein.id}</strong>
          {activeProtein.id!==enzyme?.id && <button className="solid" disabled={locked} onClick={()=>choose(activeProtein)}>{t('选用这条酶','Select enzyme')}</button>}
          <button onClick={()=>papersFor(activeProtein)}>{t('查相关文献','Find related papers')}</button>
          {activeProtein.id===enzyme?.id&&<button className="solid" onClick={()=>switchTo('plan')}>{t('进入研究方案','Open plan')} <ArrowRight/></button>}
          {activeProtein.target&&activeProtein.target===route?.id
            ?<button onClick={()=>switchTo('pathways')}>{t('返回所选反应','Back to reaction')}</button>
            :<button onClick={previousResults}>{t('返回检索','Back to results')}</button>}
        </div>}
        {tab==='files'&&latestFile&&<div className="board-next" role="status"><strong>{latestFile.name} · {latestFile.detail}</strong>
          <button onClick={()=>lookup('search','')}>{t('查找蛋白记录','Find protein records')}</button>
          <button className="solid" onClick={()=>switchTo('plan')}>{t('带入研究方案','Open in plan')} <ArrowRight/></button>
        </div>}
        {(tab==='docking'||tab==='dynamics')&&<div className="board-next">
          <strong>{enzyme?.name||target?.name||t('计算记录','Calculation history')}</strong>
          <button onClick={()=>switchTo('plan')}>{t('返回研究方案','Back to plan')}</button>
          <button onClick={()=>switchTo(tab==='docking'?'dynamics':'docking')}>{tab==='docking'?t('查看动力学记录','View dynamics'):t('查看对接记录','View docking')} <ArrowRight/></button>
        </div>}
        {tab==='docking'||tab==='dynamics'?<History key={tab} kind={tab} study={study} owner={owner} login={login} open={open}/>:<>
 {tab==='pathways'&&path&&target&&!busy&&hits.some(r=>r.id===path)&&<RouteView id={path} key={path}
   selected={route?.id===path} locked={locked} select={()=>choose(hits.find(r=>r.id===path)!)}
   enzyme={enzyme} chooseEnzyme={pinRouteEnzyme} showProtein={()=>{inspect(enzyme);switchTo('protein')}} papers={()=>papersFor(target)}/>}
 {tab==='protein'&&(activeProtein?<ProteinView goal={board.note} ask={locked?undefined:ask} owner={owner} key={activeProtein.id} item={activeProtein}/>:<button className="outline" onClick={()=>switchTo('search')}>{t('检索酶或蛋白','Find an enzyme')}</button>)}
 <div className="research-grid">
          <section className="lookup">
            {(tab === 'search' || tab === 'papers') && (
              <>
                <form
                  onSubmit={(e) => {
                    e.preventDefault()
                    void run(tab, q)
                  }}
                >
                  <Search />
                  <input
                    ref={focusSearch}
                    aria-label={
                      tab === 'search' ? t('数据库检索', 'Search database') : t('文献检索', 'Search papers')
                    }
                    value={q}
                    maxLength={tab === 'papers' ? 128 : 150}
                    placeholder={
                      tab === 'papers'
                        ? t('输入英文关键词、论文标题或 DOI', 'Keywords, paper title or DOI')
                        : t('搜化合物、酶名、基因或编号', 'Compound, enzyme, gene or accession')
                    }
                    onChange={(e) => type(e.target.value)}
                  />
                  <button className="solid" disabled={busy || q.trim().length < 2}>
                    {t('检索', 'Search')}
                  </button>
                </form>
                {!last && (
                  <div className="try">
                    {(tab === 'papers'
                      ? ['Jasminum sambac', 'floral scent', 'plant metabolomics']
                      : [t('苯甲醇', 'Benzyl alcohol'), 'JsBEAT1','Q56WD9', t('水杨酸甲酯', 'Methyl salicylate')]
                    ).map((s) => (
                      <button
                        key={s}
                        onClick={() => {
                          type(s)
                          void run(tab, s)
                        }}
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                )}
                {!last && tab === 'papers' && <p>{t('站内文献库','Library')} · PubMed · Europe PMC</p>}
              </>
            )}
            {tab === 'pathways' &&
              (target ? (
                <>
                  <h2>{scientificLabel(target.name)}</h2>
                  <p>
                    {t(
                      '以下是数据库关联路径，可能包含降解途径。请核对原始记录中的反应方向。',
                      'Associated records may include degradation pathways. Check reaction direction in the source.',
                    )}
                  </p>
                </>
              ) : (
                <>
                  <p>{t('先从数据库选择目标化合物。', 'Choose a target compound first.')}</p>
                  <button onClick={() => switchTo('search')}>{t('选择目标', 'Choose target')} →</button>
                </>
              ))}
            {busy && <p role="status">{t('正在查找…', 'Searching…')}</p>}
            {message && (
              <p role="alert">
                {message}{' '}
                {last && (tab === 'pathways' || tab === 'search' || tab === 'papers') && (
                  <button onClick={() => run(tab, last)}>{t('重试', 'Retry')}</button>
                )}
              </p>
            )}
            {tab==='search'&&hits.length>0&&<div className="filter-row">{[['all',t('全部','All')],['compound',t('化合物','Compounds')],['enzyme',t('酶','Enzymes')]].map(([k,label])=><button key={k} aria-pressed={k===scope} onClick={()=>group(k)}>{label} {hits.filter(r=>k==='all'||r.kind===k).length}</button>)}</div>}
            {tab==='papers'&&localCount>0&&<p>{t('站内命中 ','Library: ')}{localCount}{!extra&&<button onClick={()=>run('papers',last,true)}>{t('补查 PubMed 和 Europe PMC','Also search PubMed & Europe PMC')}</button>}</p>}
            {hits.filter(r=>tab!=='search'||scope==='all'||scope===r.kind).map((r) => {
              const added = board.records.some((v) => v.kind === r.kind && v.id === r.id)
              return (
                <article className={added?'record-selected':''} key={r.kind + r.id}>
                  {r.smiles && <Molecule smiles={r.smiles} label={r.name} />}
                  {tab==='search'&&<span className="record-type">{r.kind==='enzyme'?t('酶','Enzyme'):t('化合物','Compound')}</span>}<h3>{scientificLabel(r.name)}</h3>
                  {scientificLabel(r.detail)&&<p>{scientificLabel(r.detail)}</p>}
                  {r.url&&<p>{sourceLink(r)}</p>}
                  <div className="row-actions">
                    <button className="outline" disabled={locked || added} onClick={() => choose(r)}>
                      {added
                        ? t('已选', 'Selected')
                        : r.kind === 'compound'
                          ? t('设为目标', 'Set target')
                          : r.kind === 'paper'
                            ? t('引用', 'Cite')
                            : t('选用', 'Select')}
                    </button>
                    {r.kind==='enzyme'&&!added&&<button onClick={()=>{inspect(r);switchTo('protein')}}>{t('查看三维结构','View 3D')}</button>}
                    {r.kind==='route'&&<button onClick={()=>{viewPath(r.id);document.querySelector('.research-board')?.scrollTo({top:0})}}>{t('预览路径','Preview')}</button>}
                    {r.kind === 'compound' && (
                      <button disabled={locked || added} onClick={() => choose({ ...r, kind: 'substrate' })}>
                        {t('设为底物', 'Set substrate')}
                      </button>
                    )}
                  </div>
                  {added&&<div className="next-actions" role="group" aria-label={t('下一步','Next step')}>
                    {r.kind==='enzyme'&&<button className="solid" onClick={()=>{inspect(r);switchTo('protein')}}>{t('查看三维结构','View 3D')} <ArrowRight/></button>}
                    {r.kind==='compound'&&<button className="solid" onClick={()=>switchTo('pathways')}>{t('查看路径','See pathways')} <ArrowRight/></button>}
                    {r.kind==='route'&&<button className="solid" onClick={()=>lookup('search','')}>{t('查找相关酶','Find an enzyme')} <ArrowRight/></button>}
                    {r.kind==='paper'&&<button className="solid" onClick={()=>switchTo('plan')}>{t('带入研究方案','Open in plan')} <ArrowRight/></button>}
                    {r.kind!=='paper'&&<button onClick={()=>papersFor(r.kind==='route'?target:r)}>{t('查相关文献','Find related papers')}</button>}
                  </div>}
                </article>
              )
            })}
            {tab === 'files' && (
              <>
                <h2>{t('导入序列文件', 'Open a sequence file')}</h2>
                <p>
                  {t(
                    '选择单条 FASTA。仅在设备上核对文件并记录文件名、长度和内容指纹，不上传序列。',
                    'A single FASTA record. Only its name, length and checksum are referenced. The sequence stays on this device.',
                  )}
                </p>
                <SequenceDrop locked={locked} choose={choose}/>
              </>
            )}
            {tab === 'plan' && (
              <>
                {enzyme&&<ProteinView goal={board.note} ask={locked?undefined:ask} owner={owner} key={enzyme.id} item={enzyme}/>}
                <h2>{t('研究方案', 'Research plan')}</h2>
                <div className="row-actions">
                  {enzyme&&<button onClick={()=>{inspect(enzyme);switchTo('protein')}}>{t('返回三维结构','Open structure')}</button>}
                  <button onClick={()=>switchTo('files')}>{latestFile?t('查看序列文件','View sequence files'):t('添加序列文件','Add sequence file')}</button>
                  <button onClick={()=>papersFor(enzyme||target)}>{latestPaper?t('补充文献','Find more papers'):t('查相关文献','Find related papers')}</button>
                </div>
                <p>
                  {t(
                    '将已选条目和下面的研究问题交给 RingAgent，整理成有出处的方案草稿。',
                    'Review selected records and this question with RingAgent.',
                  )}
                </p>
                <textarea
                  value={board.note || ''}
                  onChange={(e) => edit({ ...board, note: e.target.value })}
                  disabled={locked}
                  maxLength={1200}
                  placeholder={t('想回答什么问题？', 'What would you like to learn?')}
                />
                <button
                  className="solid"
                  disabled={locked || !board.records.length}
                  onClick={() =>
                    ask(
                      (enzyme?.name||target?.name||route?.name||board.records[0]?.name||'RingAvity').split(/\r?\n/)[0].slice(0,28)+' · '+t('研究方案','Research plan')+'\n'+
                      t(
                        '根据研究画布中的记录，按研究目标、已有依据、仍需核对的问题整理方案，并标明出处。',
                        'Outline the research question, available evidence and open questions, citing the selected records.',
                      ) + (board.note ? '\n' + board.note : ''),
                    )
                  }
                >
                  {t('AI 辅助方案设计', 'Review with RingAgent')} <ArrowRight />
                </button>
                <div className="next-actions">
                  <button className="outline" onClick={()=>switchTo('docking')}>{t('查看对接记录','View docking')} <ArrowRight/></button>
                  <button className="outline" onClick={()=>switchTo('dynamics')}>{t('查看动力学记录','View dynamics')} <ArrowRight/></button>
                </div>

              </>
            )}
          </section>
          <section className="pinned">
            <h3>
              {t('当前研究', 'Current study')}
            </h3>
            {!board.records.length && (
              <p>
                {t(
                  '选择一条记录，切回对话时 RingAgent 就知道你指的是哪一条。',
                  'Select records here to share them with RingAgent.',
                )}
              </p>
            )}
            {board.records.map((r) => (
              <div key={r.kind + r.id} className="pin">
                <div>
                  <span>{titles[r.kind]}</span>
                  <strong>{scientificLabel(r.name)}</strong>
                  {scientificLabel(r.detail)&&<small>{scientificLabel(r.detail)}</small>}
                  {sourceLink(r)}
                  {r.kind==='compound'&&tab!=='pathways'&&<button onClick={()=>switchTo('pathways')}>{t('查看参考路径','Open pathways')} →</button>}
                  {r.kind==='route'&&tab!=='pathways'&&<button onClick={()=>switchTo('pathways')}>{t('返回路线图','Open pathway map')} →</button>}
                  {r.kind==='enzyme'&&<button onClick={()=>{inspect(r);switchTo('protein')}}>{t('查看三维结构','View 3D')}</button>}
                </div>
                <button
                  aria-label={t('移除', 'Remove') + ' ' + scientificLabel(r.name)}
                  disabled={locked}
                  onClick={() => {
                    if(r.kind==='enzyme')inspect(undefined)
                    edit(selectRecord(board, r, true))
                    if (tab === 'pathways' && r.kind === 'compound') switchTo('search')
                  }}
                >
                  <X />
                </button>
              </div>
            ))}
            {!!board.records.length && (
              <div className="row-actions">
                <button className="outline" onClick={() => switchTo('plan')}>
                  {t('整理方案', 'Outline plan')}
                </button>
                <button
                  disabled={locked}
                  onClick={() =>
                    ask(
                      t(
                        '请梳理当前研究画布中的条目，逐项说明来源和尚缺哪些信息。',
                        'Review these records and list their sources and missing information.',
                      ),
                    )
                  }
                >
                  {t('交给 RingAgent', 'Ask RingAgent')} →
                </button>
              </div>
            )}
            {save && (
              <button
                disabled={locked}
                onClick={async () => {
                  try {
                    await save()
                    notify(t('画布已保存。', 'Canvas saved.'))
                  } catch (e) {
                    notify((e as Error).message)
                  }
                }}
              >
                {t('保存到项目', 'Save to project')}
              </button>
            )}
            {study&&<button className="advanced" onClick={()=>switchTo('plan')}>{t('查看研究方案','Open plan')}</button>}
          </section>
        </div></>}
      </div>
    </div>
  )
}
