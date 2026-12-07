import {lazy,Suspense,useEffect,useRef,useState,type ReactNode} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Command} from 'cmdk';
import {readPreference,writePreference} from './preferences';
import WorkspaceStart from './WorkspaceStart';
import PageBoundary from './PageBoundary';
import ResearchHeadline from './ResearchHeadline';
import EmailLogin from './EmailLogin';
import GuestCatalog,{readGuestTarget,clearGuestTarget} from './GuestCatalog';
import StudyBar from './StudyBar';
import SupportAssistant from './SupportAssistant';
import {api,post,setCSRF,APIError,type Compound,type Study,type Job,type ResearchContext} from './api';
import {Work,useWork,type Workspace,type Config} from './WorkbenchContext';
import {Pathways,EnzymePage,DesignPage,DockingPage,Records,RunPage} from './ResearchPages';
import {Language,useText,statusText,type Lang} from './i18n';
import {AppIcon,type IconName} from './AppIcon';
const Molecule=lazy(()=>import('./Molecule'));
const RingAgent=lazy(()=>import('./RingAgent'));
type User={id:string;name:string;identifier:string;csrf_token:string};
function Heading({title,detail,children}:{eyebrow:string;title:string;detail?:string;children?:ReactNode}){return <div className="heading"><div><h1>{title.replace(/[。.]$/,'')}</h1>{detail&&<p>{detail}</p>}</div><div className="heading-actions">{children}</div></div>;}
function Empty({title,detail,action}:{title:string;detail?:string;action?:ReactNode}){return <div className="empty-state"><span className="empty-orbit" aria-hidden="true"/><h3>{title}</h3>{detail&&<p>{detail}</p>}{action}</div>;}
function Button({children,icon,onClick,disabled,primary=false,type='button'}:{children:ReactNode;icon?:IconName;onClick?:()=>void;disabled?:boolean;primary?:boolean;type?:'button'|'submit'}){return <button type={type} className={primary?'button primary':'button'} onClick={onClick} disabled={disabled}>{icon&&<AppIcon name={icon}/>}<span>{children}</span></button>;}
function Badge({status}:{status:string}){const t=useText(),txt=statusText[status];return <span className={'badge status-'+status}>{txt?t(...txt):status}</span>;}
function Link({href,children}:{href?:string;children:ReactNode}){return href?<a href={href} target="_blank" rel="noopener noreferrer" className="source-link">{children}<AppIcon name="external" size={13}/></a>:<span>{children}</span>;}
function Loading(){const t=useText();return <div className="loading-line" role="status"><AppIcon name="loading"/>{t('正在载入','Loading')}</div>;}
function Failure({error}:{error:unknown}){return error?<p className="error-message" role="alert">{error instanceof Error?error.message:String(error)}</p>:null;}

function Home(){
 const t=useText(),w=useWork(),[q,setQ]=useState(''),[query,setQuery]=useState(''),[busy,setBusy]=useState(false);const qc=useQueryClient();
 const search=useQuery({queryKey:['compound-search',query],queryFn:()=>api<Compound[]>('/compounds/search?q='+encodeURIComponent(query)),enabled:!!query});
 const records=useQuery({queryKey:['records'],queryFn:()=>api<{studies:Study[];jobs:Job[]}>('/records')});
 async function choose(c:Compound){setBusy(true);try{const study=await post<Study>('/studies',{compound_id:c.id,plant_context:'Viridiplantae'});qc.invalidateQueries({queryKey:['records']});w.go('/research/'+study.id+'/pathways');}catch(e){w.notify((e as Error).message);}finally{setBusy(false);}}
 return <><div className="home-intro"><div className="intro-copy"><ResearchHeadline/><p>{t('连接反应路径、蛋白结构与分子对接','Connect pathways, protein structures and molecular docking')}</p><form className="target-search" onSubmit={e=>{e.preventDefault();setQuery(q.trim());}}><AppIcon name="search" size={21}/><input aria-label={t('目标分子','Target molecule')} placeholder={t('名称、PubChem CID、KEGG ID 或 SMILES','Name, PubChem CID, KEGG ID or SMILES')} value={q} onChange={e=>setQ(e.target.value)}/><button disabled={!q.trim()} aria-label={t('检索分子','Search molecule')}><AppIcon name="next" size={22}/></button></form><div className="quick-targets"><span>{t('试试','Try')}</span>{[['苯甲醇','Benzyl alcohol'],['水杨酸甲酯','Methyl salicylate'],['异丁香酚','Isoeugenol']].map(([zh,en])=><button key={en} onClick={()=>{setQ(t(zh,en));setQuery(en);}}>{t(zh,en)}</button>)}</div></div><div className="home-molecule">{w.study?.compound||w.study?.target?<><Suspense fallback={<Loading/>}><Molecule smiles={(w.study.compound||w.study.target)?.smiles}/></Suspense><strong>{w.study.title}</strong></>:<div className="molecular-empty"><img className="target-molecule-image" src="/target-molecule.png" alt={t('苯甲醇球棍结构','Benzyl alcohol ball-and-stick structure')} width="2000" height="1780"/><span>{t('输入分子，展开研究','Enter a molecule, begin a study')}</span></div>}</div></div>
 {query&&<section className="panel search-results"><div className="panel-heading"><h2>{t('化合物匹配','Compound matches')}</h2><span>{query}</span></div><Failure error={search.error}/>{search.isFetching?<Loading/>:search.data?.length?<div className="compound-grid">{search.data.map(c=><button className="compound-result" key={c.id} disabled={busy} onClick={()=>choose(c)}><Suspense fallback={<div className="skeleton molecule"/>}><Molecule smiles={c.smiles} label={c.name}/></Suspense><strong>{c.name}</strong><span>{c.formula} <code>{c.id}</code></span><span className="result-action">{t('研究此分子','Research molecule')}<AppIcon name="next" size={15}/></span></button>)}</div>:<Empty title={t('没有找到匹配分子','No matching compound')} detail={t('换一个名称或化合物标识。','Try another name or compound identifier.')}/>}</section>}
 <section className="recent-section"><div className="section-heading"><h2>{t('近期研究','Recent research')}</h2><button className="text-button" onClick={()=>w.go('/records')}>{t('查看全部','View all')}<AppIcon name="next" size={16}/></button></div>{records.data?.studies.length?<div className="table-wrap"><table><thead><tr><th>{t('研究目标','Target')}</th><th>{t('范围','Context')}</th><th>{t('更新','Updated')}</th><th>{t('当前步骤','Stage')}</th><th/></tr></thead><tbody>{records.data.studies.slice(0,5).map(s=><tr key={s.id}><td><strong>{s.title}</strong><code>{s.target_compound_id}</code></td><td>{t('植物范围','Plant context')}</td><td>{(s.updated_at||s.created_at||'').slice(0,10)}</td><td><Badge status={s.status||'draft'}/></td><td><button className="text-button" onClick={()=>w.go('/research/'+s.id+'/pathways')}>{t('打开','Open')}<AppIcon name="chevron" size={16}/></button></td></tr>)}</tbody></table></div>:<Empty title={t('开始第一项研究','Start your first study')} detail={t('在上方检索目标分子，保存路径、结构与计算。','Search a target above to connect pathways, structures and runs.')}/>}</section></>;
}


function QRCode(){
 const t=useText(),qc=useQueryClient();
 const qr=useQuery({queryKey:['auth-qr'],queryFn:()=>api<{qr_image:string;expires_in:number;status:string}>('/auth/qr'),staleTime:0});
 const status=useQuery({queryKey:['auth-status'],queryFn:({signal})=>api<{status:string}>('/auth/status',{signal}),enabled:!!qr.data,refetchInterval:q=>['success','expired'].includes(q.state.data?.status||'')?false:2000});
 useEffect(()=>{if(status.data?.status==='success'){qc.invalidateQueries({queryKey:['me']});}},[status.data?.status,qc]);
 return <div className="qr-login">{qr.isFetching?<Loading/>:qr.data?.qr_image?<><img src={qr.data.qr_image} alt={t('认证二维码','Authentication QR code')}/><p>{status.data?.status==='scanned'?t('已扫码，请在移动端确认','Scanned. Confirm sign-in.'):status.data?.status==='expired'?t('二维码已过期','QR code expired'):t('扫码完成登录','Scan QR code to sign in')}</p></>:null}<Failure error={qr.error||status.error}/><Button icon="reset" onClick={()=>{qc.removeQueries({queryKey:['auth-status']});qr.refetch();}}>{t('刷新二维码','Refresh QR code')}</Button></div>;
}

function Shell(){
 const qc=useQueryClient();const [lang,setLang]=useState<Lang>(readPreference('ringavity.language')==='en'?'en':'zh'),[theme,setTheme]=useState(readPreference('ringavity.theme')==='dark'?'dark':'light'),[path,setPath]=useState(location.pathname),[cmd,setCmd]=useState(false),[toast,setToast]=useState(''),[saving,setSaving]=useState(false);
 const me=useQuery({queryKey:['me'],queryFn:()=>api<User>('/auth/me'),retry:false}),config=useQuery({queryKey:['config'],queryFn:()=>api<Config>('/config')});
 const authenticated=!!me.data&&!(me.error instanceof APIError&&me.error.code==='AUTH_REQUIRED');
 const runId=path.match(/^\/runs\/([^/]+)/)?.[1],run=useQuery({queryKey:['job',runId],queryFn:()=>api<Job>('/jobs/'+runId),enabled:!!runId&&authenticated});
 const genericStage=path.match(/^\/(agent|pathways|enzyme|design|docking)\/?$/)?.[1];
 const studyId=path.match(/^\/research\/([^/]+)/)?.[1]||run.data?.study_id,stage=path.split('/')[3]||'home';
 const records=useQuery({queryKey:['records'],queryFn:()=>api<{studies:Study[];jobs:Job[]}>('/records'),enabled:authenticated});
 const study=useQuery({queryKey:['study',studyId],queryFn:()=>api<Study>('/studies/'+studyId),enabled:!!studyId&&authenticated});
 const routes=useQuery({queryKey:['pathways',studyId],queryFn:()=>api<{routes:import('./api').Route[];status:string}>('/studies/'+studyId+'/pathways'),enabled:!!studyId&&authenticated});
 const context=useQuery({queryKey:['research-context',studyId],queryFn:()=>api<ResearchContext>('/studies/'+studyId+'/context'),enabled:!!studyId&&authenticated});
 const contextRef=useRef<ResearchContext|undefined>(context.data),queue=useRef<Promise<unknown>>(Promise.resolve());contextRef.current=context.data;
 useEffect(()=>{setCSRF(me.data?.csrf_token||'');},[me.data]);
 useEffect(()=>{const update=()=>setPath(location.pathname);addEventListener('popstate',update);return()=>removeEventListener('popstate',update);},[]);
 useEffect(()=>{const expired=()=>{setCSRF('');qc.invalidateQueries({queryKey:['me']});};addEventListener('ringavity:auth-expired',expired);return()=>removeEventListener('ringavity:auth-expired',expired);},[qc]);
 useEffect(()=>{document.documentElement.dataset.theme=theme;document.documentElement.lang=lang==='zh'?'zh-CN':'en';writePreference('ringavity.theme',theme);writePreference('ringavity.language',lang);},[theme,lang]);
 useEffect(()=>{if(study.data&&me.data)writePreference('ringavity.lastStudy.'+me.data.id,study.data.id);},[study.data?.id,me.data?.id]);
 const remembered=me.data?readPreference('ringavity.lastStudy.'+me.data.id):'';
 const availableStudy=studyId||records.data?.studies.find(value=>value.id===remembered)?.id||records.data?.studies[0]?.id;
 useEffect(()=>{if(genericStage&&availableStudy){const destination='/research/'+availableStudy+'/'+genericStage;history.replaceState({},'',destination);setPath(destination);}},[genericStage,availableStudy]);
 useEffect(()=>{const key=(event:KeyboardEvent)=>{if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();setCmd(value=>!value);}if(event.key==='Escape')setCmd(false);};addEventListener('keydown',key);return()=>removeEventListener('keydown',key);},[]);
 // Route immediately. Native view-transition snapshots can block clicks while a
 // large WebGL canvas is captured; CSS entrance transitions remain independent.
 function go(destination:string){if(destination===path){setCmd(false);return;}history.pushState({},'',destination);setPath(destination);setCmd(false);window.scrollTo(0,0);}
 function notify(message:string){setToast(message);setTimeout(()=>setToast(''),5500);}
 async function refreshContext(){await queue.current.catch(()=>{});await qc.invalidateQueries({queryKey:['research-context',studyId]});await qc.invalidateQueries({queryKey:['records']});return qc.getQueryData<ResearchContext>(['research-context',studyId]);}
 function updateContext(changes:Partial<ResearchContext>):Promise<ResearchContext>{
  const identifier=studyId;
  const task=queue.current.catch(()=>{}).then(async()=>{if(!identifier)throw new Error('Select a research study');setSaving(true);
   try{const current=qc.getQueryData<ResearchContext>(['research-context',identifier])||await api<ResearchContext>('/studies/'+identifier+'/context');
    const value=await api<ResearchContext>('/studies/'+identifier+'/context',{method:'PATCH',body:JSON.stringify({expected_revision:current.revision,...changes})});
    qc.setQueryData(['research-context',identifier],value);contextRef.current=value;qc.invalidateQueries({queryKey:['records']});return value;
   }catch(error){if(error instanceof APIError&&error.code==='CONTEXT_CONFLICT')await qc.invalidateQueries({queryKey:['research-context',identifier]});throw error;}finally{setSaving(false);}
  });queue.current=task;return task;
 }
 const localT=(zh:string,en:string)=>lang==='zh'?zh:en;
 const nav:[string,string,string,IconName][]=[['agent','RingAgent','RingAgent','command'],['pathways','路径','Pathways','path'],['enzyme','结构','Structure','protein'],['design','变体','Variants','protein'],['docking','对接','Docking','dock'],['records','记录','Records','records']];
 const current=path==='/records'?'records':genericStage||stage;
 const dest=(value:string)=>value==='records'?'/records':availableStudy?'/research/'+availableStudy+'/'+value:'/'+value;
 const selectedRoute=routes.data?.routes.find(value=>value.id===context.data?.selected_route_id),selectedStep=selectedRoute?.steps.find(value=>value.reaction_id===context.data?.terminal_reaction_id);
 const workspace:Workspace={study:study.data,context:context.data,route:selectedRoute,step:selectedStep,enzyme:context.data?.enzyme||undefined,structure:context.data?.structure||undefined,config:config.data,saving,updateContext,refreshContext,go,notify};
 async function logout(){try{await post('/auth/logout',{});}catch{}setCSRF('');qc.clear();location.assign('/');}
 const controls=<><button className="icon-button" aria-label={localT('切换语言','Switch language')} onClick={()=>setLang(value=>value==='zh'?'en':'zh')}><AppIcon name="language"/><span>{lang==='zh'?'EN':'中'}</span></button><button className="icon-button" aria-label={localT('切换深色模式','Toggle dark mode')} onClick={()=>setTheme(value=>value==='light'?'dark':'light')}><AppIcon name={theme==='light'?'moon':'sun'}/></button></>;
 const guestContinuation=useRef(false);
 useEffect(()=>{if(!authenticated||path!=='/login'||!me.data||guestContinuation.current)return;
  guestContinuation.current=true;const target=readGuestTarget();clearGuestTarget();setCSRF(me.data.csrf_token);
  if(!target){go('/');guestContinuation.current=false;return;}
  void post<Study>('/studies',{compound_id:target,plant_context:'Viridiplantae'}).then(study=>{void qc.invalidateQueries({queryKey:['records']});go('/research/'+study.id+'/docking');}).catch(e=>{go('/');notify(e instanceof Error?e.message:String(e));}).finally(()=>{guestContinuation.current=false;});
 },[authenticated,path,me.data]);
 return <Language.Provider value={lang}><Work.Provider value={workspace}>{!authenticated&&path!=='/login'?<GuestCatalog controls={controls} planB={false} onLogin={()=>go('/login')}/>:!authenticated?<div className="auth-page"><header className="auth-header"><a className="brand" href="/">Ringavity<span>{localT('植物芳香族合成研究','Plant aromatic biosynthesis')}</span></a><div className="top-tools">{controls}</div></header><main className="auth-main"><div className="auth-art"><img className="target-molecule-image" src="/target-molecule.png" alt={localT('苯甲醇球棍结构','Benzyl alcohol ball-and-stick structure')} width="2000" height="1780"/><h2>{localT('输入分子，展开研究','Enter a molecule, begin a study')}</h2></div><section className="auth-card glass"><ResearchHeadline/><p>{localT('在一个工作台中连接反应路径、蛋白结构与分子对接','Connect pathways, protein structures and molecular docking in one workspace')}</p>{me.isLoading?<Loading/>:me.error&&(!(me.error instanceof APIError)||me.error.code!=='AUTH_REQUIRED')&&!(me.error instanceof APIError&&['401','UNAUTHENTICATED','AUTHENTICATION_REQUIRED'].includes(me.error.code))?<><Failure error={me.error}/><Button icon="reset" onClick={()=>me.refetch()}>{localT('重新连接','Reconnect')}</Button></>:<><EmailLogin qr={<QRCode/>} onSuccess={()=>qc.invalidateQueries({queryKey:['me']})}/><div className="email-login-entry"><Button icon="back" onClick={()=>go('/')}>{localT('返回检索','Back to search')}</Button></div></>}</section></main><footer className="auth-footer"><a href="mailto:contact@ringavity.org">contact@ringavity.org</a></footer></div>:<div className="app-layout"><aside className="rail"><button className="monogram" onClick={()=>go('/')} aria-label="Ringavity">R</button><nav>{nav.map(([id,zh,en,icon])=><button key={id} className={'rail-item '+(current===id?'active':'')} aria-label={localT(zh,en)} title={localT(zh,en)} onClick={()=>go(dest(id))}><AppIcon name={icon} size={20}/><span className="nav-label-full">{localT(zh,en)}</span><span className="nav-label-mobile">{localT(id==='agent'?'Agent':zh,id==='agent'?'Agent':id==='pathways'?'Paths':id==='enzyme'?'Protein':en)}</span></button>)}</nav></aside><div className="main-layout"><header className="topbar glass"><button className="brand" onClick={()=>go('/')}>Ringavity<span>{localT('植物芳香族合成研究','Plant aromatic biosynthesis')}</span></button>{studyId&&<StudyBar/>}<div className="top-tools"><button className="command-trigger" onClick={()=>setCmd(true)}><AppIcon name="search"/><span>{localT('快速切换','Quick switch')}</span><kbd>⌘ K</kbd></button>{controls}<div className="user-chip"><span>{me.data?.name}</span></div><button className="icon-button" onClick={logout} aria-label={localT('退出登录','Sign out')}><AppIcon name="logout"/></button></div></header><main className="page-content" key={path}><PageBoundary key={path}><Failure error={study.error||context.error}/>{genericStage==='agent'?<Suspense fallback={<Loading/>}><RingAgent/></Suspense>:genericStage?<WorkspaceStart stage={genericStage} title={nav.find(value=>value[0]===genericStage)?.[lang==='zh'?1:2]||'Ringavity'}/>:studyId&&(context.isLoading||study.isLoading)?<Loading/>:path==='/records'?<Records/>:path.startsWith('/runs/')?<RunPage id={path.split('/')[2]}/>:stage==='pathways'?<Pathways routes={routes.data?.routes||[]} loading={routes.isLoading} error={routes.error}/>:stage==='agent'?<Suspense fallback={<Loading/>}><RingAgent/></Suspense>:stage==='enzyme'?<EnzymePage/>:stage==='design'?<DesignPage/>:stage==='docking'?<DockingPage/>:path==='/agent'?<><Heading eyebrow="" title="RingAgent" detail={localT('选择已有研究，或检索目标分子开展研究','Open a study or search a target molecule to begin')}/><Home/></>:<Home/>}</PageBoundary></main><footer className="app-footer"><a href="mailto:contact@ringavity.org">contact@ringavity.org</a></footer></div></div>}{authenticated&&<SupportAssistant path={path}/>}{cmd&&<Command.Dialog open={cmd} onOpenChange={setCmd} label={localT('快速切换工作区','Switch workspace')} className="command-dialog glass"><Command.Input placeholder={localT('前往工作区…','Go to workspace…')}/><Command.List><Command.Empty>{localT('没有匹配项目','No matching item')}</Command.Empty><Command.Item onSelect={()=>go('/')}><AppIcon name="search"/>{localT('检索目标分子','Search a target')}</Command.Item>{nav.map(([id,zh,en,icon])=><Command.Item key={id} onSelect={()=>go(dest(id))}><AppIcon name={icon}/>{localT(zh,en)}</Command.Item>)}</Command.List></Command.Dialog>}{toast&&<div className="toast glass" role="status">{toast}<button onClick={()=>setToast('')} aria-label={localT('关闭','Dismiss')}><AppIcon name="close" size={16}/></button></div>}</Work.Provider></Language.Provider>;
}
export default function App(){return <Shell/>;}
