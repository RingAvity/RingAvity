const test = require('node:test')
const assert = require('node:assert/strict')
const { mkdtempSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const http = require('node:http')
const { projectStore, stream } = require('./store.cjs')
const { executeTool } = require('./tools.cjs')

test('restore a document after reopening the project store', () => {
  const location = mkdtempSync(join(tmpdir(), 'ringavity-store-'))
  const doc = {
    id: 'local-' + crypto.randomUUID(),
    title: '我的研究',
    updated_at: 'today',
    lines: [{ content: 'hello' }],
    versions: [],
  }
  const store = projectStore(location)
  store.save(doc)
  store.close()
  const next = projectStore(location)
  assert.deepEqual(next.read(next.list()[0].id), doc)
  next.close()
})

test('chat-completions over an isolated HTTP fixture, including split SSE', async () => {
  const server = http.createServer((req, res) => {
    assert.equal(req.url, '/v1/chat/completions')
    res.writeHead(200, { 'Content-Type': 'text/event-stream' })
    res.write('data: {"choices":[{"delta":')
    res.end('{"content":"回复"}}]}\r\n\r\ndata: [DONE]\n\n')
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  try {
    let text = ''
    await stream(
      { url: 'http://127.0.0.1:' + server.address().port + '/v1', model: 'fixture' },
      '',
      [],
      (v) => (text += v),
      AbortSignal.timeout(5000),
    )
    assert.equal(text, '回复')
  } finally {
    server.close()
  }
})

test('local file tools: write, read, edit, list, and search', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'ringavity-tools-'))
  try {
    const f = join(dir, 'jsbeat1.fasta')
    const w = await executeTool('write_file', { path: f, content: '>JsBEAT1\nMADKLVH161D165\n' })
    assert.equal(w.ok, true)

    const r1 = await executeTool('read_file', { path: f })
    assert.equal(r1.ok, true)
    assert.match(r1.content, /JsBEAT1/)

    const ed = await executeTool('edit_file', { path: f, target: 'MADKLV', replacement: 'MAVKLV' })
    assert.equal(ed.ok, true)
    assert.equal(ed.replacements, 1)

    const ls = await executeTool('list_files', { path: dir })
    assert.equal(ls.ok, true)
    assert.equal(ls.entries.some((e) => e.name === 'jsbeat1.fasta'), true)

    const sr = await executeTool('search_files', { path: dir, query: 'MAVKLV' })
    assert.equal(sr.ok, true)
    assert.equal(sr.match_count, 1)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('local code and command execution (Node + Shell + Python if present)', async () => {
  const rNode = await executeTool('run_code', { language: 'node', code: 'console.log(21 * 2)' })
  assert.equal(rNode.ok, true)
  assert.equal(rNode.stdout.trim(), '42')

  const rCmd = await executeTool('run_command', { command: 'echo RINGAVITY_OK' })
  assert.equal(rCmd.ok, true)
  assert.match(rCmd.stdout, /RINGAVITY_OK/)
})

test('multi-turn SSE tool-calling loop executes local file read & code and streams final answer', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'ringavity-agent-'))
  const sample = join(dir, 'seq.txt')
  await executeTool('write_file', { path: sample, content: 'H161-D165-DFGWG\n' })

  let turn = 0
  const seenToolMsgs = []
  const server = http.createServer(async (req, res) => {
    let body = ''
    for await (const chunk of req) body += chunk
    const parsed = JSON.parse(body)
    turn++
    res.writeHead(200, { 'Content-Type': 'text/event-stream' })
    if (turn === 1) {
      assert.equal(Array.isArray(parsed.tools), true)
      const argsStr = JSON.stringify({ path: sample })
      res.write(`data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"read_file","arguments":${JSON.stringify(argsStr.slice(0, 8))}}}]}}]}\n\n`)
      res.write(`data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":${JSON.stringify(argsStr.slice(8))}}}]}}]}\n\n`)
      res.end('data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\ndata: [DONE]\n\n')
    } else if (turn === 2) {
      const tmsg = parsed.messages.find((m) => m.role === 'tool')
      assert.ok(tmsg && tmsg.content.includes('DFGWG'))
      seenToolMsgs.push(tmsg.content)
      const codeArgs = JSON.stringify({ language: 'node', code: 'console.log("MOTIF_LEN=" + "DFGWG".length)' })
      res.write(`data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c2","type":"function","function":{"name":"run_code","arguments":${JSON.stringify(codeArgs)}}}]}}]}\n\n`)
      res.end('data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\ndata: [DONE]\n\n')
    } else {
      const tmsg2 = parsed.messages.filter((m) => m.role === 'tool').pop()
      assert.ok(tmsg2 && tmsg2.content.includes('MOTIF_LEN=5'))
      res.end('data: {"choices":[{"delta":{"content":"Verified DFGWG (len=5)"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
    }
  })

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  try {
    let out = ''
    await stream(
      { url: 'http://127.0.0.1:' + server.address().port + '/v1', model: 'agent-fixture' },
      '',
      [{ role: 'user', content: 'Check motif length' }],
      (v) => (out += v),
      AbortSignal.timeout(10000),
    )
    assert.equal(turn, 3)
    assert.equal(seenToolMsgs.length, 1)
    assert.match(out, /Verified DFGWG \(len=5\)/)
  } finally {
    server.close()
    rmSync(dir, { recursive: true, force: true })
  }
})
