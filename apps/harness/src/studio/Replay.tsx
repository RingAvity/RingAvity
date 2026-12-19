import {useState,useEffect,useMemo,useRef} from 'react'
import {useText} from '../i18n'
import Portable3D from './Portable3D'
import {binaryFrames, collectModels, type TraceFrame} from './TrajectoryIO'
import type {Structure} from '../api'
type Sample={frame:number;distance_A?:number;angle_deg?:number}
export type Series={frame_count:number;samples:Sample[]}

function Controls({n,index,set}:{n:number;index:number;set:(i:number)=>void}){
 const t=useText()
 const [playing,start]=useState(false),[fps,speed]=useState(5)
 useEffect(()=>{
  if(!playing)return
  if(index>=n-1){start(false);return}
  const timer=window.setTimeout(()=>set(index+1),1000/fps)
  return ()=>clearTimeout(timer)
 },[index,n,playing,fps,set])
 return <div className="row-actions">
 <button aria-label={t('上一帧','Previous frame')} disabled={index===0} onClick={()=>{start(false);set(index-1)}}>‹</button>
 <button className="solid" disabled={n<2} onClick={()=>{if(!playing&&index===n-1)set(0);start(!playing)}}>{playing?t('暂停','Pause'):t('播放','Play')}</button>
 <button aria-label={t('下一帧','Next frame')} disabled={index===n-1} onClick={()=>{start(false);set(index+1)}}>›</button>
 <input type="range" aria-label={t('帧位置','Frame')} min={0} max={n-1} value={index} onChange={e=>{start(false);set(Number(e.target.value))}}/>
 <span>{index+1} / {n}</span>
 <select aria-label={t('播放速度','Playback speed')} value={fps} onChange={e=>speed(Number(e.target.value))}>
 {[1,5,10,20].map(x=><option key={x} value={x}>{x} fps</option>)}</select>
 </div>
}
export function Chart({series}:{series:Series}){
 const t=useText()
 const [index,seek]=useState(0),[metric,choose]=useState<'distance_A'|'angle_deg'>('distance_A')
 const points=series.samples,n=points.length
 const path=useMemo(()=>{
  const values=points.map(x=>x[metric]).filter(Number.isFinite) as number[]
  if(!values.length)return ''
  const lo=Math.min(...values),hi=Math.max(...values)
  return points.map((p,i)=>Number.isFinite(p[metric])?[(i*600/Math.max(1,n-1)),120-108*(p[metric]!-lo)/(hi-lo||1)].join(','):'').join(' ')
 },[points,metric])
 if(!n)return null
 const curr=points[index],x=index*600/Math.max(n-1,1)
 return <section className="replay">
 <div className="history-actions"><strong>{t('逐帧测量','Frame measurements')}</strong>
 <div><button aria-pressed={metric==='distance_A'} onClick={()=>choose('distance_A')}>{t('距离','Distance')}</button>
 <button aria-pressed={metric==='angle_deg'} onClick={()=>choose('angle_deg')}>{t('角度','Angle')}</button></div></div>
 <div className="meter"><span>{t('帧','Frame')} {curr.frame}</span><span>{curr.distance_A??'—'} Å</span><span>{curr.angle_deg??'—'}°</span></div>
 <svg viewBox="0 0 600 132" className="chart" preserveAspectRatio="none" onClick={e=>{const r=e.currentTarget.getBoundingClientRect();seek(Math.min(n-1,Math.max(0,Math.round((e.clientX-r.left)*(n-1)/r.width))))}}>
 <polyline fill="none" stroke="var(--key)" points={path} strokeWidth="1.8"/>
 <line x1={x} x2={x} y1="0" y2="132" stroke="var(--ink)" strokeWidth="2"/>
 </svg>
 <Controls n={n} index={index} set={seek}/>
 </section>
}

export function Trajectory({frames=[]}:{frames?:Structure[]}){
 const t=useText()
 const [raw,load]=useState<TraceFrame[]>([]),[index,seek]=useState(0)
 const [error,fail]=useState(''),[busy,set]=useState(false)
 const token=useRef(0)
 const input=useRef<HTMLInputElement>(null)
 async function start(files?:File[]){
 const seq=++token.current;set(true);fail('');load([]);seek(0)
 try{
 if(files){
 const file=files.find(f=>/\.(pdb|ent)$/i.test(f.name))
 const binary=files.find(f=>/\.(xtc|dcd)$/i.test(f.name))
 if(!file||files.length!==(binary?2:1))throw Error('pair')
 if(file.size>32*1024**2)throw Error('size')
 const series=binary?await binaryFrames(file,binary):collectModels((await file.text()).split(/^MODEL[ \t]+[^\r\n]*/gm).slice(1))
 if(seq===token.current)load(series)
 }else{
 let bytes=0
 const data:string[]=[]
 for(const frame of frames){
 const r=await fetch('/api/v1/files/'+encodeURIComponent(frame.file_id!)+'/content',{credentials:'same-origin',cache:'no-store'})
 if(!r.ok)throw Error(t('轨迹读取失败','Unable to load trajectory'))
 const text=await r.text()
 if(seq!==token.current)return
 bytes+=text.length
 if(bytes>64000000)throw Error(t('帧数据超过浏览器预览上限','Preview size limit reached'))
 data.push(text)
 }
 load(collectModels(data))
 }
 }catch(e){
 const code=(e as Error).message
 if(seq===token.current)fail(code==='pair'?t('请同时选中轨迹和配套的 PDB 文件','Select a trajectory together with its PDB file'):code==='size'?t('超出预览范围，请选取较小的轨迹片段','Choose a smaller trajectory segment'):t('无法播放。请检查帧数、原子顺序和坐标是否完整。','Check frame count, atom order and coordinates.'))
 }finally{if(seq===token.current)set(false)}
 }
 useEffect(()=>()=>{token.current++},[])
 return <section className="replay">
 <div className="history-actions"><strong>{t('三维轨迹','3D trajectory')}</strong>
 <div>{frames.length>1&&<button disabled={busy} onClick={()=>start()}>{t('加载结果帧','Open frames')}</button>}
 <button disabled={busy} onClick={()=>input.current?.click()}>{busy?t('正在读取…','Reading…'):t('打开轨迹','Open trajectory')}</button></div>
 <input ref={input} type="file" hidden multiple accept=".pdb,.ent,.xtc,.dcd" onChange={e=>{const files=Array.from(e.target.files||[]);if(files.length)void start(files);e.target.value=''}}/>
 </div>
 {!raw.length&&!busy&&<p>{t('选择多帧 PDB，或同时选择 DCD / XTC 轨迹和原子顺序一致的 PDB。文件在本机读取。','Select a multi-model PDB or a DCD / XTC with a matching atom-order PDB. Files stay on this device.')}</p>}
 {error&&<p role="alert">{error}</p>}
 {!!raw.length&&<div className="science-view"><Portable3D frame={raw[index]} reference={raw[0]}/><Controls n={raw.length} index={index} set={seek}/></div>}
 </section>
}
