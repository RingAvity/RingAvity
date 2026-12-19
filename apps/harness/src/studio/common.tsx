import { useText } from '../i18n'
import type { View } from './Trace'
export type Line = { summary?:string; id: string; role: 'assistant' | 'user'; content: string; run_id?: string }
export type Note = View & { case_id?: string; body: string }
export type Revision = { version: number; created_at: string; note?: Note }
export type Doc = {
  id: string
  title: string
  updated_at: string
  lines: Line[]
  versions: Revision[]
  anonymous?:boolean
  board?: import("./research").Board
  caseId?: number
}
export type Item = Pick<Doc, 'id' | 'title' | 'updated_at'> & { threads?: number }
export type Proof = { title: string; url?: string; detail?: string; run?: string }
export type Model = { url: string; model: string; key: string }
export type NodeState = {
  host: string
  image: string | null
  mode: string
  paused: boolean
  job?: {
    id: string
    kind: string
    status: string
    error?: string
    elapsed_ms?: number
    result?: Record<string, any>
  }
}
export type Snapshot = {
  board?:import('./research').Board
  title: string
  id: string
  sessions: Item[]
  thread?: { runs?:{id:string;reasoning_summary?:string}[]; id: string; messages: Line[]; cards: { run_id: string; card: Card }[] }
  revisions: Revision[]
  note?: Note
}
export type Card = { kind: string; data?: Record<string, any>; links?: { label: string; path: string }[] }
export type Skill = 'sources' | 'view' | 'brief' | 'node'
declare global {
  interface Window {
    harness?: {
      readOffice: (name:string,data:Uint8Array)=>Promise<{text:string;truncated:boolean}>
      writeOffice: (kind:string,text:string,title:string)=>Promise<boolean>
      reference:(kind:'route'|'alpha'|'papers'|'route-enzymes',q:string,expand?:boolean)=>Promise<any>
      lookup: (kind: import("./research").Source, query:string)=>Promise<any>
      list: () => Promise<Item[]>
      read: (id: string) => Promise<Doc>
      save: (doc: Doc) => Promise<void>
      preview: (index: number, view: View) => Promise<void>
      cite: (index: number, view: View) => void
      onCite: (cb: (index: number, view: View) => void) => () => void
      configure: (model: Model) => Promise<boolean>
      profile: () => Promise<Model>
      chat: (messages: {role:string;content:string|object[]}[], delta: (s: string) => void) => Promise<void>
      stop: () => void
    }
  }
}
export const desktop = window.harness
export const asset = (name: string) => (desktop ? './' + name : '/' + name)
export const caseUrl = (index: number) => (desktop ? '#case/' + index : '/workspace?case=' + index)
export function Flower({thinking=false}:{thinking?:boolean}) {
 return <span aria-hidden="true" className={'flower'+(thinking?' thinking':'')}>
   <picture>
    {thinking&&<source media="(prefers-reduced-motion: no-preference)" srcSet="/assets/ringavity-thinking.gif"/>}
    <img alt="" width="32" height="32" src="/assets/ringavity-flower.png"/>
   </picture>
 </span>
}
export function Brand() {
  const t = useText()
  return (
    <a className="identity" href={desktop ? '#' : '/'} aria-label={t('RingAvity 首页', 'RingAvity home')}>
      <Flower/>RingAvity
    </a>
  )
}
export const english = (zh: string, en: string) => (document.documentElement.lang === 'en' ? en : zh)
export const nodeTask = async (url: string, key: string, action: string) => {
  const addr = new URL(url)
  if (
    addr.protocol !== 'https:' &&
    !(addr.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(addr.hostname))
  )
    throw Error(english('请使用 HTTPS 或本机隧道', 'Use HTTPS or a loopback tunnel'))
  const r = await fetch(new URL('/v1/' + action, addr), {
    method: action === 'status' ? 'GET' : 'POST',
    headers: { Authorization: 'Bearer ' + key },
    redirect: 'error',
    credentials: 'omit',
    signal: AbortSignal.timeout(7500),
  })
  if (!r.ok) throw Error(english('节点拒绝请求：', 'Node rejected request: ') + r.status)
  return (await r.json()) as NodeState
}
export function exportText(name: string, text: string) {
  const a = document.createElement('a')
  const link = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  a.href = link
  a.download = name.replace(/[\\/:*?"<>|]/g, '_')
  a.click()
  setTimeout(() => URL.revokeObjectURL(link), 2000)
}
