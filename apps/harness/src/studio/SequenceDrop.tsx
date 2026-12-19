import {useRef,useState} from 'react'
import {UploadCloud} from 'lucide-react'
import {useText} from '../i18n'
import {fileReference,type RecordRef} from './research'
export default function SequenceDrop({locked,choose}:{locked:boolean;choose:(r:RecordRef)=>void}){
 const t=useText(),input=useRef<HTMLInputElement>(null)
 const [drag,over]=useState(false),[busy,set]=useState(false),[error,fail]=useState('')
 const [preview,show]=useState<{ref:RecordRef,text:string}>()
 async function read(f?:File){
 if(locked||busy||!f)return
 fail('');set(true);show(undefined)
 try{
 if(!/\.(faa|fa|fasta|txt)$/i.test(f.name))throw Error(t('请选择 FASTA 或纯文本文件','Choose a FASTA or text file'))
 const ref=await fileReference(f)
 const text=(await f.text()).replace(/^>[^\r\n]+/,'').replace(/\s/g,'')
 show({ref,text:text.slice(0,64)+(text.length>64?'…':'')})
 }catch(e){fail((e as Error).message)}finally{set(false)}
 }
 return <><input hidden ref={input} type="file" accept=".faa,.fa,.fasta,.txt" onChange={e=>{void read(e.target.files?.[0]);e.target.value=''}}/>
 <button type="button" className={'sequence-drop '+(drag?'drag':'')} onClick={()=>input.current?.click()} disabled={busy||locked}
 onDragOver={e=>{e.preventDefault();over(true)}} onDragLeave={()=>over(false)} onDrop={e=>{e.preventDefault();e.stopPropagation();over(false);void read(e.dataTransfer.files[0])}}>
 <UploadCloud/><strong>{busy?t('正在读取…','Reading…'):t('拖入序列文件，或点击选择','Drop a file or browse')}</strong>
 <span>FASTA · FAA · FA · TXT　≤ 2 MiB</span></button>
 {error&&<p role="alert">{error}</p>}
 {preview&&<article><h3>{preview.ref.name} · {preview.ref.detail}</h3><code>{preview.text}</code>
 <div className="row-actions"><button disabled={locked} className="solid" onClick={()=>{choose(preview.ref);show(undefined)}}>{t('引用文件信息','Cite file details')}</button><button onClick={()=>show(undefined)}>{t('移除','Remove')}</button></div></article>}
 </>
}
