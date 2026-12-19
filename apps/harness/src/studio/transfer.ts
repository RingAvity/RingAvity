import { type Doc, type Line, type Revision, exportText } from './common'
import { cases } from './Trace'

export function exportProject(doc: Doc) {
  const payload = {
    format: 'RingAvity-Workspace',
    version: 1,
    title: doc.title,
    caseId: doc.caseId,
    lines: doc.lines.map(({ id, role, content }) => ({ id, role, content })),
    versions: [],
  }
  exportText(doc.title + '.ringavity.json', JSON.stringify(payload, null, 2))
}

export async function importProject(file: File): Promise<Doc> {
  if (file.size > 4 * 1024 * 1024) throw Error('> 4 MiB')
  const src = JSON.parse(await file.text())
  if (
    src.format !== 'RingAvity-Workspace' ||
    src.version !== 1 ||
    !Array.isArray(src.lines) ||
    !Array.isArray(src.versions) ||
    src.lines.length > 1000 ||
    src.versions.length > 500 ||
    typeof src.title !== 'string' ||
    !src.title.trim()
  )
    throw Error('Invalid project')
  const lines: Line[] = src.lines.map((m: Line) => {
    if (!['assistant', 'user'].includes(m.role) || typeof m.content !== 'string' || m.content.length > 200000)
      throw Error('Invalid message')
    return { id: crypto.randomUUID(), role: m.role, content: m.content }
  })
  const versions: Revision[] = src.versions.map((v: Revision, i: number) => {
    if (!v.note || !Number.isFinite(Date.parse(v.created_at))) throw Error('Invalid revision')
    const { body, case_id, angle, tilt, zoom } = v.note
    if (
      typeof body !== 'string' ||
      body.length > 48000 ||
      ![angle, tilt, zoom].every(Number.isFinite) ||
      zoom < 0.5 ||
      zoom > 2.5 ||
      (case_id !== undefined && !cases.some((c) => c.id === case_id))
    )
      throw Error('Invalid note')
    return {
      version: src.versions.length - i,
      created_at: new Date(v.created_at).toISOString(),
      note: { body, case_id, angle, tilt, zoom },
    }
  })
  return {
    id: 'local-' + crypto.randomUUID(),
    title: src.title.slice(0, 160),
    updated_at: new Date().toISOString(),
    caseId: Number.isInteger(src.caseId) && cases[src.caseId] ? src.caseId : undefined,
    lines,
    versions,
  }
}
