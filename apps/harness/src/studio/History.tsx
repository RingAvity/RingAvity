import {Trajectory,Chart,type Series} from './Replay'
import {lazy,Suspense,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api,type Structure} from '../api'
import {useText} from '../i18n'
import {Pending,Viewer} from './ScientificViews'
import {desktop} from './common'
const Dock=lazy(()=>import('../DockingViewer'))
type Run={id:string;title:string;study_id:string;created_at:string;status:string;error_code?:string}
type Kind='docking'|'dynamics'
type Pose={artifact_id:string;receptor_id:string}
type FileInfo={id:string;role:string;format:string;receptor_id?:string}
function Poses({id}:{id:string}){
 const t=useText()
 const [n,pick]=useState(0)
 const info=useQuery({queryKey:['dock-preview',id],queryFn:()=>Promise.all([
 api<Pose[]>('/runs/'+encodeURIComponent(id)+'/poses'),api<FileInfo[]>('/runs/'+encodeURIComponent(id)+'/artifacts')])})
 if(info.isPending)return <Pending/>
 if(info.isError)return <button onClick={()=>info.refetch()}>{t('重试获取姿势','Retry poses')}</button>
 const [poses,files]=info.data
 const pose=poses[n]
 const receptors=files.filter(f=>f.role==='receptor'&&f.format==='pdb')
 const rec=receptors.find(f=>!!pose?.receptor_id&&f.receptor_id===pose.receptor_id)||(receptors.length===1&&!receptors[0].receptor_id?receptors[0]:null)
 return <><div className="row-actions">{poses.map((p,i)=><button key={i} className={n===i?'selected':''} onClick={()=>pick(i)}>{t('姿势 ','Pose ')}{i+1}</button>)}</div>
 {rec&&pose?.artifact_id&&files.some(f=>f.id===pose.artifact_id&&f.role==='pose')?<Dock key={pose.artifact_id} receptorId={rec.id} poseId={pose.artifact_id}/>:<p>{t('记录没有可配对的受体和姿势坐标。','No matching receptor and pose files.')}</p>}</>
}
function Dynamics({id}:{id:string}){
 const t=useText()
 const info=useQuery({queryKey:['md-preview',id],queryFn:()=>api<{frames:Structure[];input?:Structure;summary?:Series}>('/workspace/history/dynamics/'+encodeURIComponent(id))})
 if(info.isPending)return <Pending/>
 if(info.isError)return <button onClick={()=>info.refetch()}>{t('重试载入','Retry loading')}</button>
 const {frames,input,summary}=info.data
 return <>
 <Trajectory frames={frames}/>
 {summary?.samples?.length?<Chart series={summary}/>:null}
 {input&&<><p>{t('输入结构','Input structure')} · {input.accession}</p><Viewer key={input.file_id} structure={input}/></>}
 </>
}
export default function History({kind,study,owner,login,open}:{kind:Kind;study?:string;owner?:string;login:()=>void;open:(id:string)=>void}){
 const t=useText()
 const [selected,pick]=useState(()=>new URLSearchParams(location.search).get('run')||'')
 const [search,filter]=useState('')
 const [onlyStudy,limit]=useState(!!study&&!selected)
 const list=useQuery({queryKey:['history',kind,owner],queryFn:()=>api<Run[]>('/workspace/history/'+kind),enabled:!!owner,staleTime:0,refetchInterval:q=>q.state.data?.some(r=>['queued','running'].includes(r.status))?7000:false})
 const title=kind==='docking'?t('分子对接','Docking'):t('分子动力学','Molecular dynamics')
 if(!owner)return <div className="history-empty"><h2>{title}</h2>{kind==='dynamics'&&<Trajectory/>}{!desktop&&<button className="outline" onClick={login}>{t('登录查看历史记录','Sign in to see history')}</button>}</div>
 if(list.isPending)return <Pending/>
 if(list.isError)return <button onClick={()=>list.refetch()}>{t('重试读取记录','Retry history')}</button>
 const rows=list.data.filter(r=>(!onlyStudy||r.study_id===study)&&(r.title+' '+r.id).toLowerCase().includes(search.trim().toLowerCase()))
 const current=rows.find(r=>r.id===selected)||(!selected||search?rows[0]:undefined)
 const labels:Record<string,string>={succeeded:t('已完成','Completed'),running:t('运行中','Running'),failed:t('失败','Failed'),queued:t('排队中','Queued'),awaiting_confirmation:t('待确认','Pending'),cancelled:t('已取消','Cancelled')}
 return <><div className="history-actions"><h2>{title} · {rows.length}</h2><button onClick={()=>list.refetch()}>{t('刷新','Refresh')}</button></div>
 {study&&<div className="filter-row">{[t('当前研究','This study'),t('全部记录','All records')].map((text,i)=><button key={text} aria-pressed={onlyStudy===(i===0)} onClick={()=>{
    limit(i===0);pick('');filter('')
    const url=new URL(location.href);url.searchParams.delete('run');history.replaceState({},'',url)
 }}>{text}</button>)}</div>}
 {kind==='dynamics'&&!current&&<Trajectory/>}<div className="run-grid"><div className="run-list"><input placeholder={t('按项目名或任务编号筛选','Filter by title or ID')} value={search} onChange={e=>filter(e.target.value)}/>
 {rows.map(r=><button key={r.id} aria-pressed={current?.id===r.id} onClick={()=>{pick(r.id);const u=new URL(location.href);u.searchParams.set('run',r.id);history.replaceState({},'',u)}}><strong>{r.title}</strong><span>{labels[r.status]||r.status} · {r.created_at.slice(0,16).replace('T',' ')}</span><code>{r.id}</code></button>)}</div>
 <div className="science-view">{current?<><h3>{current.title}</h3><p>{labels[current.status]||current.status} · {current.id}</p>
 {current.error_code&&<p>{current.error_code}</p>}
 <Suspense fallback={<Pending/>}>{kind==='dynamics'?<Dynamics key={current.id} id={current.id}/>:current.status==='succeeded'?<Poses key={current.id} id={current.id}/>:<p>{t('暂无已完成的坐标。','No completed coordinates.')}</p>}</Suspense>
 <button onClick={()=>open(current.study_id)}>{t('打开所属研究','Open study')} →</button></>:<p>{t('没有匹配的记录','No matching records')}</p>}</div></div></>
}
