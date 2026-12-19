import {useState,useEffect,useRef} from 'react'
import {useText} from '../i18n'
type P=number[]
export function hasGL(){
 try{const gl=document.createElement('canvas').getContext('webgl2');if(!gl)return false
 gl.getExtension('WEBGL_lose_context')?.loseContext();return true}catch{return false}
}
export type Site={chain:string;number:number;code:string;insertion:string}
export function parse(raw:string,sites?:Site[]){
 const out:P[]=[],cols:string[]=[]
 for(const line of raw.split(/\r?\n/)){
 if(line.startsWith('_atom_site.'))cols.push(line.trim().split('.')[1])
 if(line.startsWith('ENDMDL'))break
 if(!line.startsWith('ATOM '))continue
 if(cols.length){
 const pieces=line.trim().split(/\s+/)
 if(pieces[cols.indexOf('label_atom_id')]!=='CA')continue
 const tag=(k:string)=>pieces[cols.indexOf(k)]
 sites?.push({chain:tag('auth_asym_id')||tag('label_asym_id'),number:Number(tag('auth_seq_id')||tag('label_seq_id')),code:tag('label_comp_id'),insertion:(tag('pdbx_PDB_ins_code')||'').replace(/[.?]/g,'')})
 out.push(['Cartn_x','Cartn_y','Cartn_z'].map(k=>Number(pieces[cols.indexOf(k)])))
 }else if(line.slice(12,16).trim()==='CA'){
 sites?.push({chain:line[21].trim(),number:Number(line.slice(22,26)),code:line.slice(17,20).trim(),insertion:line[26]?.trim()||''})
 out.push([30,38,46].map(i=>Number(line.slice(i,i+8))))}
 }
 return out.filter(p=>p.every(Number.isFinite)).slice(0,12000)
}
async function read(url:string){
 const res=await fetch(url,{credentials:'same-origin'})
 if(!res.ok)throw Error()
 return res.text()
}
export default function Portable3D({raw,url,pose,pick,marked,frame,reference}:{raw?:string;url?:string;pose?:string;pick?:(index:number)=>void;marked?:number;frame?:P[];reference?:P[]}){
 const dots=useRef<P[]>([]),down=useRef([0,0])
 const ref=useRef<HTMLCanvasElement>(null),last=useRef([0,0]),t=useText()
 const [error,fail]=useState(false),[ready,loaded]=useState(false)
 const [view,change]=useState([0,0,1]),[points,update]=useState<P[][]>([[],[]])
 useEffect(()=>{
 let old=false
 async function setup(){
 const chain=frame??parse(raw||await read(url!))
 if(chain.length<2)throw Error()
 const ligand:P[]=[]
 if(pose){
 const file=(await read(pose)).split(/\r?\n/)
 const count=parseInt(file[3]?.slice(0,3))
 for(const row of file.slice(4,4+count))ligand.push([0,10,20].map(k=>Number(row.slice(k,k+10))))
 if(!ligand.length||ligand.some(p=>!p.every(Number.isFinite)))throw Error()
 }
 if(!old){update([chain,ligand]);loaded(true)}
 }
 void setup().catch(()=>{if(!old)fail(true)})
 return ()=>{old=true}
 },[url,raw,pose,frame])
 useEffect(()=>{
 const el=ref.current!
 const [chain,lig]=points
 if(!chain.length)return
 function draw(){
 const w=el.width=el.clientWidth*2,h=el.height=el.clientHeight*2,c=el.getContext('2d')!
 const [a,b,z]=view
 const anchor=reference||chain
 const center=[0,1,2].map(i=>anchor.reduce((s,p)=>s+p[i],0)/anchor.length)
 const radius=anchor.reduce((r,p)=>Math.max(r,Math.hypot(...p.map((v,i)=>v-center[i]))),1)
 const s=Math.min(w,h)*.45*z/radius
 const project=(p:P)=>{
 const [x,y,d]=p.map((v,i)=>v-center[i]),r=d*Math.cos(a)-x*Math.sin(a)
 return [w/2+s*(x*Math.cos(a)+d*Math.sin(a)),h/2+s*(y*Math.cos(b)-r*Math.sin(b)),(r*Math.cos(b)+y*Math.sin(b))/radius]
 }
 const xy=chain.map(project);dots.current=xy
 c.lineCap='round'
 for(const [i,d] of xy.map((p,i)=>[i,p[2]]).sort((a,b)=>a[1]-b[1])){
 if(!i||Math.hypot(...chain[i].map((v,k)=>v-chain[i-1][k]))>4.6)continue
 c.lineWidth=Math.max(3,s*1.65)
 c.strokeStyle='hsl('+(190-i/chain.length*145)+' 62% '+(40+d*15)+'%)'
 c.beginPath();c.moveTo(xy[i-1][0],xy[i-1][1]);c.lineTo(xy[i][0],xy[i][1]);c.stroke()
 }
 if(marked!==undefined&&xy[marked]){const [u,v]=xy[marked];c.beginPath();c.arc(u,v,16,0,Math.PI*2);c.strokeStyle='#242424';c.lineWidth=3;c.fillStyle='#ffd254';c.fill();c.stroke()}
 for(const [x,y] of lig.map(project)){c.fillStyle='#da5434';c.beginPath();c.arc(x,y,s*.62,0,Math.PI*2);c.fill()}
 }
 const ro=new ResizeObserver(draw)
 ro.observe(el);draw()
 return ()=>ro.disconnect()
 },[view,points,marked,reference])
 return <div className="protein-viewer"><div className="molstar-canvas">
 <canvas ref={ref} style={{width:'100%',height:'100%',touchAction:'none',cursor:'grab'}}
 onPointerDown={e=>{down.current=last.current=[e.clientX,e.clientY];e.currentTarget.setPointerCapture(e.pointerId)}}
 onPointerUp={e=>{if(!pick||Math.hypot(e.clientX-down.current[0],e.clientY-down.current[1])>4)return;const box=e.currentTarget.getBoundingClientRect();let best=26,idx=-1;dots.current.forEach(([x,y],i)=>{const d=Math.hypot(x-2*(e.clientX-box.left),y-2*(e.clientY-box.top));if(d<best){best=d;idx=i}});if(idx>=0)pick(idx)}}
 onPointerMove={e=>{if(!e.currentTarget.hasPointerCapture(e.pointerId))return
 const dx=e.clientX-last.current[0],dy=e.clientY-last.current[1];last.current=[e.clientX,e.clientY]
 change(([a,b,z])=>[a+dx*.012,b+dy*.012,z])}}/></div>
 {!ready&&<div className="viewer-message">{error?t('坐标无法读取','Coordinates unavailable'):t('加载中…','Loading…')}</div>}
 <div className="viewer-bottom"><span>Cα · {t('拖动旋转','Drag to rotate')}</span>
 <button onClick={()=>change(([a,b,z])=>[a,b,Math.max(z*.8,.4)])}>−</button>
 <button onClick={()=>change([0,0,1])}>{t('居中','Reset')}</button>
 <button onClick={()=>change(([a,b,z])=>[a,b,Math.min(z*1.25,5)])}>+</button></div></div>
}
