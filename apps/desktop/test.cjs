const test = require('node:test')
const assert = require('node:assert/strict')
const { mkdtempSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const http = require('node:http')
const { projectStore, stream } = require('./store.cjs')
const {
  TOOL_DEFINITIONS,
  executeTool,
  buildAgentSystemPrompt,
  normalizeEnzymeQuery,
  normalizeCompoundQuery,
  parseCifGeometry,
} = require('./tools.cjs')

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

test('agent system prompt includes real date/time, natural non-AI tone, scientific tools, and zero Bocha references', () => {
  const prompt = buildAgentSystemPrompt()
  assert.match(prompt, /ISO: \d{4}-\d{2}-\d{2}/)
  assert.match(prompt, /lookup_enzyme_and_structure/)
  assert.match(prompt, /lookup_pathway/)
  assert.match(prompt, /search_literature/)
  assert.match(prompt, /verify_mutation_sites/)
  assert.equal(/bocha|博查/i.test(prompt), false)

  const names = TOOL_DEFINITIONS.map((t) => t.function.name)
  for (const req of ['lookup_enzyme_and_structure', 'lookup_pathway', 'search_literature', 'verify_mutation_sites']) {
    assert.equal(names.includes(req), true, `Missing tool ${req}`)
  }
  assert.equal(names.some((n) => /bocha|web_search/i.test(n)), false)
})

test('fuzzy enzyme/compound normalization and 3D mmCIF BAHD motif + pocket parser', () => {
  assert.equal(normalizeEnzymeQuery('我想改造 GS Beat'), 'JsBEAT1')
  assert.equal(normalizeEnzymeQuery('矮牵牛 CFAT'), 'PhCFAT')
  assert.equal(normalizeCompoundQuery('水杨酸甲酯合成途径'), 'methyl salicylate')
  assert.equal(normalizeCompoundQuery('2-苯乙醇'), '2-phenylethanol')

  // Minimal synthetic 400-aa BAHD mmCIF with H161-A-V-A-D165 and D383-F-G-W386-G + nearby pocket residue C291
  const lines = [
    '_atom_site.group_PDB',
    '_atom_site.label_atom_id',
    '_atom_site.label_comp_id',
    '_atom_site.auth_asym_id',
    '_atom_site.auth_seq_id',
    '_atom_site.Cartn_x',
    '_atom_site.Cartn_y',
    '_atom_site.Cartn_z',
  ]
  const special = { 161: 'HIS', 165: 'ASP', 291: 'CYS', 383: 'ASP', 384: 'PHE', 385: 'GLY', 386: 'TRP', 387: 'GLY' }
  for (let i = 1; i <= 400; i++) {
    const comp = special[i] || 'ALA'
    const x = i === 161 ? 0 : i === 291 ? 6.5 : 40 + i * 0.2
    lines.push(`ATOM CA ${comp} A ${i} ${x.toFixed(1)} 0.0 0.0`)
  }
  const geom = parseCifGeometry(lines.join('\n'))
  assert.ok(geom)
  assert.equal(geom.length, 400)
  assert.equal(geom.anchor_pos, 161)
  assert.equal(geom.catalytic_positions.includes(161), true)
  assert.equal(geom.catalytic_positions.includes(165), true)
  assert.equal(geom.catalytic_positions.includes(386), true)
  assert.equal(geom.pocket_shell.some((p) => p.label === 'C291' && p.dist_to_catalytic_A === 6.5), true)
  assert.equal(geom.pocket_shell.some((p) => p.pos === 161), false)
})
