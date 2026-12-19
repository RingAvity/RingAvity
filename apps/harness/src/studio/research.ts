import { api, type ResearchContext } from '../api'
import { desktop } from './common'
export type Kind = 'compound' | 'substrate' | 'route' | 'enzyme' | 'paper' | 'file'
export type RecordRef = {
  kind: Kind
  id: string
  name: string
  url?: string
  detail?: string
  smiles?: string
  target?: string
}
export type Board = { records: RecordRef[]; revision?: number; version?: number; note?: string }
export type Source = 'search' | 'pathways' | 'papers'
export const emptyBoard: Board = { records: [] }
export function selectRecord(board: Board, item: RecordRef, remove = false): Board {
  const multi = ['paper', 'file'].includes(item.kind)
  let records = board.records.filter((r) => r.kind !== item.kind || (multi && r.id !== item.id))
  if (
    item.kind === 'compound' &&
    (remove || !board.records.some((r) => r.kind === 'compound' && r.id === item.id))
  ) {
    records = records.filter((r) => !['route', 'substrate'].includes(r.kind)&&!(r.kind==='enzyme'&&r.target))
  }
  if (item.kind === 'route' && !records.some((r) => r.kind === 'compound' && r.id === item.target))
    return board
  if (item.kind==='route') records=records.filter(r=>r.kind!=='enzyme'||!r.target||(!remove&&r.target===item.id))
  if (!remove) records.push(item)
  return { ...board, records }
}
export function projection(context: ResearchContext): Board {
  const records: RecordRef[] = []
  const c = context.target_compound
  if (c?.id) records.push({ kind: 'compound', id: c.id, name: c.name, smiles: c.smiles, url: c.source_url })
  if (c?.id && context.selected_route_id)
    records.push({
      kind: 'route',
      id: context.selected_route_id,
      name: context.selected_route_id,
      target: c.id,
    })
  for (const id of context.substrate_ids || []) records.push({ kind: 'substrate', name: id, id })
  const enz = context.enzyme
  if (enz?.id)
    records.push({ kind: 'enzyme', id: enz.id, name: enz.name, detail: enz.accession, url: enz.source_url })
  return { revision: context.revision, records }
}
export function contextForChat(board: Board) {
  return board.records
    .slice(0, 18)
    .map(({ kind, id, name, detail }) => ({
      kind,
      id: id.slice(0, 180),
      name: (name + (detail ? ' · ' + detail : '')).slice(0, 450),
    }))
}
export async function reference(kind:'route'|'alpha'|'papers'|'route-enzymes',q:string,expand=false) {
 if(desktop)return desktop.reference(kind,q,expand)
 return api<any>('/workspace/'+kind+'?q='+encodeURIComponent(q)+(expand?'&expand=true':''))
}
export async function find(source: Source, q: string,expand=false): Promise<{ rows: RecordRef[]; partial: string[];localCount:number }> {
  const raw = source==='papers'?await reference('papers',q,expand):desktop
    ? await desktop.lookup(source, q)
    : await api<any>(
        '/workspace/' +
          'catalog' +
          '?q=' +
          encodeURIComponent(q) +
          (source === 'pathways' ? '&routes=true' : ''),
      )
  const rows: RecordRef[] = []
  for (const r of raw.compounds || [])
    rows.push({
      kind: 'compound',
      id: r.id,
      name: r.name,
      detail: r.formula,
      url: r.source_url,
      smiles: r.smiles,
    })
  for (const r of raw.enzymes || [])
    rows.push({
      kind: 'enzyme',
      id: r.id || r.accession,
      name: r.name,
      detail: [r.accession, r.organism].filter(Boolean).join(' · '),
      url: r.source_url,
    })
  for (const r of raw.routes || [])
    rows.push({
      kind: 'route',
      id: r.id,
      name: r.title,
      detail: [r.species, r.source].filter(Boolean).join(' · '),
      target: q,
      url: r.source_url,
    })
  for (const r of raw.items || [])
    rows.push({
      kind: 'paper',
      id: r.id,
      name: r.title,
      detail: [r.preprint ? '预印本 / Preprint' : '', r.year, r.journal, r.providers?.join(' / '), r.figures?.join(' · '), r.doi]
        .filter(Boolean)
        .join(' · '),
      url: r.url,
    })
  return { rows, partial: raw.unavailable || [],localCount:raw.local_count||0 }
}
export async function fileReference(file: File): Promise<RecordRef> {
  if (file.size > 2 * 1024 * 1024 || !file.size) throw Error('1 byte – 2 MiB')
  const src = await file.text()
  const lines = src.trim().split(/\r?\n/)
  if (lines.slice(1).some((l) => l.trimStart().startsWith('>')))
    throw Error('仅支持单条记录 / One entry per file')
  const seq = (lines[0]?.startsWith('>') ? lines.slice(1) : lines).join('').replace(/\s/g, '').toUpperCase()
  if (!/^[A-Z]+\*?$/.test(seq)) throw Error('文件格式错误 / Invalid sequence file')
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(seq))
  return {
    kind: 'file',
    name: file.name,
    id: 'sha256:' + Array.from(new Uint8Array(digest), (x) => x.toString(16).padStart(2, '0')).join(''),
    detail: String(seq.replace(/\*$/, '').length) + ' aa',
  }
}

export function queryIntent(text: string): { q: string; source: Source } | undefined {
  const term = text.trim()
  if (term.length > 150 || /[\n@<>]/.test(term)) return
  const paper = term.match(
    /^(?:请|帮我|请帮我)?(?:搜一下|搜|搜索|查找|查一下|查|找|检索|找一下)(?:几篇|一下|有关|关于|一些|下)*\s*(.+?)(?:的|相关的|相关)?(?:文献|论文|文章)[?.。？!！]*$/i,
  )
  const explicit = term.match(
    /^(?:\/(papers|search)|查文献|查库|找论文|search papers for|find papers on|search for)\s*[:：]?\s*(.+?)$/i,
  )
  const q = (paper?.[1] || explicit?.[2] || '').trim()
  if (!q || q.length < 2 || q.length > 128 || /^[A-Za-z]{35,}$/.test(q)) return
  return { q, source: paper || /papers|文献|论文/i.test(term) ? 'papers' : 'search' }
}
