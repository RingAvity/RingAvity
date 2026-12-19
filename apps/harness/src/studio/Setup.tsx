import {useState,useRef} from 'react'
import {Check, Copy, Download} from 'lucide-react'
import {useText} from '../i18n'
import nodeUrl from './ringavity_node.py?url&no-inline'
import './welcome.css'

export const nodeScript=nodeUrl
export function nodeInstruction(t: ReturnType<typeof useText>, remote=false) {
 const link=new URL(nodeUrl,'https://ringavity.org').href
 return remote
   ? t(`请先问我 SSH 主机名，用 ${link} 在服务器启动 RingAvity 节点，转发到本机 8792 端口，告诉我在哪查看配对码。`,
       `Ask for my SSH host, start ${link} there, forward port 8792 to this computer and show me where to find my pairing key.`)
   : t(`请用 ${link} 在这台电脑启动 RingAvity 节点，检查连接并告诉我在哪查看配对码。`,
       `Start ${link} on this computer, check the connection and show me where to find my pairing key.`)
}
export function CopyInstruction({text}:{text:string}){
 const t=useText()
 const [status,set]=useState<'ready'|'ok'|'manual'>('ready')
 const instruction=useRef<HTMLParagraphElement>(null)
 async function copy(){
   try{
     await navigator.clipboard.writeText(text)
     set('ok')
     window.setTimeout(()=>set('ready'),1800)
   }catch{
     const selection=window.getSelection()
     if(instruction.current)selection?.selectAllChildren(instruction.current)
     set('manual')
   }
 }
 return <>
   <p className="copy-line" ref={instruction}>{text}</p>
   <button type="button" className="solid" onClick={copy} aria-live="polite">
    {status==='ok'?<Check/>:<Copy/>}
    {status==='ok'?t('已复制','Copied'):status==='manual'?t('已选中，请复制','Selected. Copy the text.'):t('复制指令','Copy instruction')}
   </button>
 </>
}
export function Setup({node=false}:{node?:boolean}){
 const t=useText()
 const address=node?nodeUrl:'/assets/RingAvity-Tools-v1.zip'
 const text=node?nodeInstruction(t):t('阅读 https://ringavity.org/skill.md，帮我接入 RingAvity。','Read https://ringavity.org/skill.md and connect RingAvity.')
 return <div className="connect-options">
  <section className="connect-panel assisted">
   <h2>{t('交给 AI 助手','Ask your assistant')}</h2>
   <p>{t('把这句话发给 Cursor、Claude Code 或 Codex。','Paste this into Cursor, Claude Code or Codex.')}</p>
   <CopyInstruction text={text}/>
  </section>
  <section className="connect-panel">
   <h2>{t('自行安装','Install it yourself')}</h2>
   <p>{node?t('将连接器放到计算机上，在工作台中完成配对。','Run the connector and pair it in the workspace.'):t('下载一个压缩包，按包内说明选择需要的工具。','Download the bundle and follow the included guide.')}</p>
   <div className="bundle-list">{node?'ringavity_node.py':t('8 个技能 · MCP 服务 · 安装说明','8 skills · MCP server · Setup guide')}</div>
   <a className="outline" href={address} download={node?'ringavity_node.py':'RingAvity-Tools-v1.zip'}><Download/>{node?t('下载连接器','Download connector'):t('下载整合包','Download bundle')}</a>
  </section>
 </div>
}
