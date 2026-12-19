const { DatabaseSync } = require('node:sqlite')
const { join } = require('node:path')
const { TOOL_DEFINITIONS, executeTool, buildAgentSystemPrompt } = require('./tools.cjs')

const MAX_AGENT_ROUNDS = 16

function projectStore(folder) {
  const db = new DatabaseSync(join(folder, 'harness.sqlite'))
  db.exec(
    'PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY,title TEXT NOT NULL, updated_at TEXT NOT NULL,payload TEXT NOT NULL); CREATE TABLE IF NOT EXISTS profile(id INTEGER PRIMARY KEY, url TEXT,model TEXT,secret BLOB)',
  )
  return {
    list() {
      return db.prepare('SELECT id,title,updated_at FROM projects ORDER BY updated_at DESC').all()
    },
    read(id) {
      const row = db.prepare('SELECT payload FROM projects WHERE id=?').get(id)
      if (!row) throw Error('Project missing')
      return JSON.parse(row.payload)
    },
    save(doc) {
      if (!/^local-[a-f0-9-]{36}$/.test(doc.id) || !Array.isArray(doc.lines) || !Array.isArray(doc.versions))
        throw Error('Invalid document')
      db.prepare('INSERT OR REPLACE INTO projects VALUES (?,?,?,?)').run(
        doc.id,
        doc.title,
        doc.updated_at,
        JSON.stringify(doc),
      )
    },
    profile() {
      return db.prepare('SELECT url, model, secret FROM profile WHERE id=1').get()
    },
    configure(url, model, secret) {
      db.prepare('INSERT OR REPLACE INTO profile VALUES(1,?,?,?)').run(url, model, secret)
    },
    close() {
      db.close()
    },
  }
}

function prepareMessages(rawMessages) {
  const list = Array.isArray(rawMessages) ? rawMessages.map((m) => ({ ...m })) : []
  const sysNote = buildAgentSystemPrompt()
  if (list.length > 0 && list[0]?.role === 'system' && typeof list[0].content === 'string') {
    list[0] = { ...list[0], content: list[0].content + '\n\n' + sysNote }
    return list
  }
  return [{ role: 'system', content: sysNote }, ...list]
}

async function runSingleCompletion(model, secret, conversation, receive, signal, withTools) {
  const payload = {
    model: model.model,
    stream: true,
    messages: conversation,
    ...(withTools ? { tools: TOOL_DEFINITIONS, tool_choice: 'auto' } : {}),
  }
  const r = await fetch(model.url.replace(/\/+$/, '') + '/chat/completions', {
    method: 'POST',
    redirect: 'error',
    headers: { 'Content-Type': 'application/json', ...(secret ? { Authorization: 'Bearer ' + secret } : {}) },
    body: JSON.stringify(payload),
    signal,
  })
  if (!r.ok) {
    const err = Error('Model HTTP ' + r.status)
    err.status = r.status
    throw err
  }
  if (r.headers.get('content-type')?.includes('application/json')) {
    const msg = (await r.json()).choices?.[0]?.message || {}
    const content = typeof msg.content === 'string' ? msg.content : ''
    const toolCalls = Array.isArray(msg.tool_calls) ? msg.tool_calls : []
    if (!content && toolCalls.length === 0) throw Error('Missing content')
    if (content) receive(content)
    return { content, toolCalls }
  }

  let text = ''
  let content = ''
  let finished = false
  const tcMap = new Map()

  for await (const block of r.body.pipeThrough(new TextDecoderStream())) {
    text += block
    const lines = text.split('\n')
    text = lines.pop()
    for (const line of lines) {
      if (!line.startsWith('data:')) continue
      const item = line.slice(5).trim()
      if (item === '[DONE]') {
        finished = true
        break
      }
      if (!item) continue
      const choice = JSON.parse(item).choices?.[0]
      if (!choice) continue
      const delta = choice.delta || {}
      if (typeof delta.content === 'string' && delta.content.length > 0) {
        content += delta.content
        receive(delta.content)
      }
      if (Array.isArray(delta.tool_calls)) {
        for (const part of delta.tool_calls) {
          const idx = typeof part.index === 'number' ? part.index : tcMap.size
          const cur = tcMap.get(idx) || {
            id: part.id || `call_${idx}_${Date.now()}`,
            type: 'function',
            function: { name: '', arguments: '' },
          }
          if (part.id) cur.id = part.id
          if (part.function?.name) cur.function.name += part.function.name
          if (part.function?.arguments) cur.function.arguments += part.function.arguments
          tcMap.set(idx, cur)
        }
      }
      if (choice.finish_reason) finished = true
    }
    if (finished && text.trim() === '') break
  }
  if (!finished && text.trim() !== 'data: [DONE]' && tcMap.size === 0) throw Error('Model stream interrupted')
  const toolCalls = [...tcMap.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v)
  return { content, toolCalls }
}

function summarizeToolTrace(name, rawArgs, result) {
  let detail = ''
  try {
    const a = typeof rawArgs === 'string' ? JSON.parse(rawArgs || '{}') : rawArgs || {}
    if (a.path) detail = a.path
    else if (a.compound) detail = String(a.compound).slice(0, 48)
    else if (a.accession) detail = `${a.accession}${Array.isArray(a.mutations) ? ' [' + a.mutations.slice(0, 4).join(', ') + ']' : ''}`
    else if (a.language) detail = a.language
    else if (a.command) detail = String(a.command).slice(0, 60)
    else if (a.query) detail = String(a.query).slice(0, 48)
  } catch {}
  const status = result?.ok ? 'ok' : `error: ${result?.error || 'exit ' + result?.exit_code}`
  return `\n> \`${name}\`${detail ? ` (${detail})` : ''} — ${status}\n`
}

async function stream(model, secret, messages, receive, signal, opts = {}) {
  if (!model) throw Error('Choose a model')
  const enableTools = opts.tools !== false
  const conversation = enableTools ? prepareMessages(messages) : [...messages]
  let allowTools = enableTools

  for (let round = 0; round < MAX_AGENT_ROUNDS; round++) {
    if (signal?.aborted) throw Error('Aborted')
    let turn
    try {
      turn = await runSingleCompletion(model, secret, conversation, receive, signal, allowTools)
    } catch (err) {
      if (allowTools && (err?.status === 400 || err?.status === 422 || err?.status === 501)) {
        allowTools = false
        turn = await runSingleCompletion(model, secret, messages, receive, signal, false)
      } else {
        throw err
      }
    }

    if (!turn.toolCalls || turn.toolCalls.length === 0) return

    conversation.push({
      role: 'assistant',
      content: turn.content || null,
      tool_calls: turn.toolCalls,
    })

    for (const tc of turn.toolCalls) {
      if (signal?.aborted) throw Error('Aborted')
      const fnName = tc.function?.name || ''
      const fnArgs = tc.function?.arguments || '{}'
      const result = await executeTool(fnName, fnArgs, { signal })
      receive(summarizeToolTrace(fnName, fnArgs, result))
      conversation.push({
        role: 'tool',
        tool_call_id: tc.id,
        name: fnName,
        content: JSON.stringify(result),
      })
    }
  }
}

module.exports = { projectStore, stream }
