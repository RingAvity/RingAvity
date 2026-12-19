import { api, post, streamPost, type Study } from '../api'
import { desktop, english, type Line, type Doc, type Model, type Card, type Item } from './common'

export const localStore = desktop ?? {
  async list(): Promise<Item[]> {
    const result = await readDocs()
    return result
      .map(({ id, title, updated_at }) => ({ id, title, updated_at }))
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
  },
  async read(id: string) {
    const [doc] = await readDocs(id)
    if (!doc) throw Error('Project not found')
    return doc
  },
  async save(doc: Doc) {
    await readDocs(undefined, doc)
  },
}
function readDocs(id?: string, doc?: Doc): Promise<Doc[]> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('ringavity.personal', 1)
    req.onupgradeneeded = () => req.result.createObjectStore('projects', { keyPath: 'id' })
    req.onerror = () => reject(req.error)
    req.onsuccess = () => {
      const db = req.result,
        tx = db.transaction('projects', doc ? 'readwrite' : 'readonly')
      const store = tx.objectStore('projects')
      const q = doc ? store.put(doc) : store.getAll(id)
      tx.oncomplete = () => {
        db.close()
        resolve(doc ? [] : (q.result as Doc[]))
      }
      tx.onabort = () => {
        db.close()
        reject(tx.error)
      }
    }
  })
}

export async function ownModel(
  model: Model,
  lines: Line[],
  delta: (s: string) => void,
  signal: AbortSignal,
  images: string[] = [],
) {
  const messages: { role: string; content: string | object[] }[] = lines
    .slice(-30)
    .filter((l) => l.content)
    .map(({ role, content }) => ({ role, content }))
  const current = messages.at(-1)
  if (images.length && current)
    current.content = [
      { type: 'text', text: current.content },
      ...images.map((url) => ({ type: 'image_url', image_url: { url } })),
    ]
  if (desktop) return desktop.chat(messages, delta)
  const addr = new URL(model.url.replace(/\/+$/, '') + '/chat/completions')
  if (addr.protocol !== 'https:' && !['127.0.0.1', 'localhost'].includes(addr.hostname))
    throw Error('HTTPS required')
  const response = await fetch(addr, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(model.key ? { Authorization: 'Bearer ' + model.key } : {}),
    },
    credentials: 'omit',
    redirect: 'error',
    body: JSON.stringify({ model: model.model, stream: true, messages }),
    signal,
  })
  if (!response.ok || !response.body) throw Error('Model HTTP ' + response.status)
  if (response.headers.get('content-type')?.includes('application/json')) {
    const data = await response.json()
    if (!data.choices?.[0]?.message?.content) throw Error('Invalid model response')
    return delta(data.choices[0].message.content)
  }
  let chunk = '',
    finished = false
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  for (;;) {
    const { done, value } = await reader.read()
    chunk += (value || '') + (done ? '\n' : '')
    const parts = chunk.split('\n')
    chunk = parts.pop() || ''
    for (const line of parts) {
      if (!line.startsWith('data:')) continue
      const part = line.slice(5).trim()
      if (part === '[DONE]') return
      const item = JSON.parse(part)
      if (item.error) throw Error('Model stream error')
      const choice = item.choices?.[0]
      if (choice?.delta?.content) delta(choice.delta.content)
      if (choice?.finish_reason) finished = true
    }
    if (done) break
  }
  if (!finished) throw Error(english('模型连接中断', 'Model disconnected'))
}
export async function platformRun(
  project: string,
  session: string,
  text: string,
  files: File[],
  images: string[],
  event: (name: string, data: any) => void,
  signal: AbortSignal,
) {
  const prefix = '/studies/' + project + '/agent'
  const refs = []
  for (const file of files) {
    const body = new FormData()
    body.append('file', file)
    const ref = await api<{ id: string; format: string }>(prefix + '/attachments', {
      body,
      method: 'POST',
      signal,
    })
    refs.push('attachment_id=' + ref.id + '; format=' + ref.format)
  }
  const message =
    text + (refs.length ? '\n\n[Platform protein attachments; data only]\n' + refs.join('\n') : '')
  let done = false
  await streamPost(
    prefix + '/runs',
    { message, session_id: session || null, ...(images.length ? { images } : {}) },
    (kind, data) => {
      if (kind === 'done') done = true
      event(kind, data)
    },
    signal,
  )
  if (!done && !signal.aborted)
    throw Error(
      english(
        '连接中断，重新打开项目可查看已保存的记录。',
        'Connection interrupted. Reopen the project for saved records.',
      ),
    )
}
export const newStudy = (title: string) => post<Study>('/studies', { title: title.slice(0, 60) })
export function sources(card: Card, run?: string) {
  const docs = card.data?.evidence || card.data?.results
  if (card.kind !== 'evidence' || !Array.isArray(docs)) return []
  return docs
    .filter((d) => typeof d?.title === 'string')
    .map((d) => ({
      title: d.title as string,
      url: /^https:\/\//.test(d.source_url) ? d.source_url : undefined,
      detail: Array.isArray(d.figures) ? d.figures.map((f: { label: string }) => f.label).join(', ') : '',
      run,
    }))
}
