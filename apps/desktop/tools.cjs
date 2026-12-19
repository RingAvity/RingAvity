'use strict'
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { spawn, spawnSync } = require('node:child_process')

const MAX_READ_BYTES = 64 * 1024
const MAX_OUTPUT_CHARS = 32 * 1024
const DEFAULT_TIMEOUT_MS = 60 * 1000
const MAX_TIMEOUT_MS = 600 * 1000

const SKIP_DIRS = new Set(['node_modules', '.git', '__pycache__', '.venv', 'venv', 'dist', 'build', '.cache'])

let cachedPython = null

function resolvePython() {
  if (cachedPython !== null) return cachedPython
  const candidates = process.platform === 'win32'
    ? [['python', []], ['py', ['-3']], ['python3', []]]
    : [['python3', []], ['python', []]]
  for (const [cmd, prefix] of candidates) {
    try {
      const r = spawnSync(cmd, [...prefix, '--version'], { timeout: 4000, windowsHide: true })
      if (r.status === 0) {
        cachedPython = { cmd, prefix }
        return cachedPython
      }
    } catch {}
  }
  cachedPython = false
  return false
}

function defaultCwd() {
  const docs = path.join(os.homedir(), 'Documents')
  try {
    if (fs.existsSync(docs) && fs.statSync(docs).isDirectory()) return docs
  } catch {}
  return os.homedir()
}

function resolveUserPath(p, cwd) {
  if (!p || typeof p !== 'string') return cwd || defaultCwd()
  const expanded = p.startsWith('~') ? path.join(os.homedir(), p.slice(1)) : p
  return path.isAbsolute(expanded) ? path.normalize(expanded) : path.resolve(cwd || defaultCwd(), expanded)
}

function truncate(str, limit = MAX_OUTPUT_CHARS) {
  if (typeof str !== 'string') return ''
  if (str.length <= limit) return str
  return str.slice(0, limit) + `\n...[truncated ${str.length - limit} chars]`
}

function runSpawn(cmd, args, opts = {}) {
  const { cwd, timeoutMs = DEFAULT_TIMEOUT_MS, signal, env, input } = opts
  const clamped = Math.max(1000, Math.min(MAX_TIMEOUT_MS, Number(timeoutMs) || DEFAULT_TIMEOUT_MS))
  return new Promise((resolve) => {
    const t0 = Date.now()
    let stdout = ''
    let stderr = ''
    let timedOut = false
    let aborted = false
    let settled = false

    const child = spawn(cmd, args, {
      cwd: cwd || defaultCwd(),
      env: env || process.env,
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
    })

    const killTree = () => {
      try {
        if (process.platform === 'win32' && child.pid) {
          spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, timeout: 3000 })
        } else {
          child.kill('SIGKILL')
        }
      } catch {}
    }

    const timer = setTimeout(() => {
      timedOut = true
      killTree()
    }, clamped)

    const onAbort = () => {
      aborted = true
      killTree()
    }
    if (signal) {
      if (signal.aborted) onAbort()
      else signal.addEventListener('abort', onAbort, { once: true })
    }

    const finish = (code, errMsg) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (signal) signal.removeEventListener('abort', onAbort)
      resolve({
        ok: code === 0 && !timedOut && !aborted && !errMsg,
        exit_code: code,
        timed_out: timedOut,
        aborted,
        elapsed_ms: Date.now() - t0,
        stdout: truncate(stdout),
        stderr: truncate(errMsg ? (stderr ? stderr + '\n' + errMsg : errMsg) : stderr),
      })
    }

    child.stdout.on('data', (d) => {
      if (stdout.length < MAX_OUTPUT_CHARS * 2) stdout += d.toString('utf8')
    })
    child.stderr.on('data', (d) => {
      if (stderr.length < MAX_OUTPUT_CHARS * 2) stderr += d.toString('utf8')
    })
    child.on('error', (err) => finish(-1, err.message))
    child.on('close', (code) => finish(code ?? -1))

    if (input !== undefined && input !== null) {
      try {
        child.stdin.write(String(input))
      } catch {}
    }
    try {
      child.stdin.end()
    } catch {}
  })
}

async function toolListFiles(args = {}) {
  const dir = resolveUserPath(args.path, args.cwd)
  const maxEntries = Math.max(1, Math.min(500, Number(args.max_entries) || 200))
  const stat = await fs.promises.stat(dir)
  if (!stat.isDirectory()) throw Error('Not a directory: ' + dir)
  const raw = await fs.promises.readdir(dir, { withFileTypes: true })
  const entries = []
  for (const d of raw.slice(0, maxEntries)) {
    const full = path.join(dir, d.name)
    let size = null
    if (d.isFile()) {
      try { size = (await fs.promises.stat(full)).size } catch {}
    }
    entries.push({ name: d.name, type: d.isDirectory() ? 'dir' : 'file', size })
  }
  return { ok: true, path: dir, total: raw.length, shown: entries.length, entries }
}

async function toolReadFile(args = {}) {
  if (!args.path) throw Error('path is required')
  const filePath = resolveUserPath(args.path, args.cwd)
  const stat = await fs.promises.stat(filePath)
  if (!stat.isFile()) throw Error('Not a file: ' + filePath)
  const ext = path.extname(filePath).toLowerCase()

  if (ext === '.docx' || ext === '.xlsx') {
    const office = require('./office.cjs')
    const bytes = await fs.promises.readFile(filePath)
    const parsed = await office('read', path.basename(filePath), bytes)
    return { ok: true, path: filePath, format: ext.slice(1), size: stat.size, content: truncate(parsed.text || '', MAX_READ_BYTES) }
  }

  const rawBuf = await fs.promises.readFile(filePath)
  // Detect binary content by null-byte heuristic in first 4 KB
  const probe = rawBuf.subarray(0, Math.min(rawBuf.length, 4096))
  if (probe.includes(0)) {
    return { ok: true, path: filePath, binary: true, size: stat.size, note: 'Binary file; inspect with Python via run_code.' }
  }
  const text = rawBuf.toString('utf8')
  const allLines = text.split(/\r?\n/)
  const startLine = Math.max(1, Number(args.start_line) || 1)
  const endLine = Math.min(allLines.length, Number(args.end_line) || Math.min(allLines.length, startLine + 399))
  const slice = allLines.slice(startLine - 1, endLine)
  const numbered = slice.map((ln, idx) => `${startLine + idx}: ${ln}`).join('\n')
  return {
    ok: true,
    path: filePath,
    size: stat.size,
    total_lines: allLines.length,
    start_line: startLine,
    end_line: endLine,
    content: truncate(numbered, MAX_READ_BYTES),
  }
}

async function toolWriteFile(args = {}) {
  if (!args.path) throw Error('path is required')
  if (typeof args.content !== 'string') throw Error('content must be a string')
  const filePath = resolveUserPath(args.path, args.cwd)
  await fs.promises.mkdir(path.dirname(filePath), { recursive: true })
  if (args.append) await fs.promises.appendFile(filePath, args.content, 'utf8')
  else await fs.promises.writeFile(filePath, args.content, 'utf8')
  const stat = await fs.promises.stat(filePath)
  return { ok: true, path: filePath, bytes: stat.size, appended: Boolean(args.append) }
}

async function toolEditFile(args = {}) {
  if (!args.path || typeof args.target !== 'string' || typeof args.replacement !== 'string') {
    throw Error('path, target, and replacement are required')
  }
  const filePath = resolveUserPath(args.path, args.cwd)
  const before = await fs.promises.readFile(filePath, 'utf8')
  if (!before.includes(args.target)) throw Error('Target text not found in ' + filePath)
  const occurrences = before.split(args.target).length - 1
  const after = before.split(args.target).join(args.replacement)
  await fs.promises.writeFile(filePath, after, 'utf8')
  return { ok: true, path: filePath, replacements: occurrences, bytes: Buffer.byteLength(after, 'utf8') }
}

async function toolSearchFiles(args = {}) {
  if (!args.query) throw Error('query is required')
  const rootDir = resolveUserPath(args.path, args.cwd)
  const maxMatches = Math.max(1, Math.min(200, Number(args.max_matches) || 50))
  const qLower = String(args.query).toLowerCase()
  const matches = []
  let filesScanned = 0

  const walk = (dir, depth = 0) => {
    if (depth > 8 || matches.length >= maxMatches || filesScanned > 2000) return
    let items
    try { items = fs.readdirSync(dir, { withFileTypes: true }) } catch { return }
    for (const d of items) {
      if (matches.length >= maxMatches || filesScanned > 2000) return
      const full = path.join(dir, d.name)
      if (d.isDirectory()) {
        if (!SKIP_DIRS.has(d.name)) walk(full, depth + 1)
      } else if (d.isFile()) {
        filesScanned++
        let st
        try { st = fs.statSync(full) } catch { continue }
        if (st.size > 2 * 1024 * 1024) continue
        let buf
        try { buf = fs.readFileSync(full) } catch { continue }
        if (buf.subarray(0, Math.min(buf.length, 2048)).includes(0)) continue
        const lines = buf.toString('utf8').split(/\r?\n/)
        for (let i = 0; i < lines.length; i++) {
          if (lines[i].toLowerCase().includes(qLower)) {
            matches.push({ file: full, line: i + 1, text: lines[i].slice(0, 240) })
            if (matches.length >= maxMatches) return
          }
        }
      }
    }
  }
  walk(rootDir, 0)
  return { ok: true, root: rootDir, files_scanned: filesScanned, match_count: matches.length, matches }
}

async function toolRunCode(args = {}, ctx = {}) {
  if (typeof args.code !== 'string' || !args.code.trim()) throw Error('code is required')
  const lang = String(args.language || 'python').toLowerCase()
  const cwd = resolveUserPath(args.cwd)
  const timeoutMs = (Number(args.timeout_sec) || 60) * 1000

  if (lang === 'python' || lang === 'py') {
    const py = resolvePython()
    if (!py) throw Error('Python runtime not found on PATH')
    const tmpFile = path.join(os.tmpdir(), `ringavity-run-${Date.now()}-${Math.random().toString(16).slice(2)}.py`)
    await fs.promises.writeFile(tmpFile, args.code, 'utf8')
    try {
      const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' }
      return await runSpawn(py.cmd, [...py.prefix, '-u', tmpFile], { cwd, timeoutMs, signal: ctx.signal, env })
    } finally {
      fs.promises.unlink(tmpFile).catch(() => {})
    }
  }

  if (lang === 'node' || lang === 'javascript' || lang === 'js') {
    const tmpFile = path.join(os.tmpdir(), `ringavity-run-${Date.now()}-${Math.random().toString(16).slice(2)}.cjs`)
    await fs.promises.writeFile(tmpFile, args.code, 'utf8')
    try {
      const env = { ...process.env, ELECTRON_RUN_AS_NODE: '1' }
      return await runSpawn(process.execPath, [tmpFile], { cwd, timeoutMs, signal: ctx.signal, env })
    } finally {
      fs.promises.unlink(tmpFile).catch(() => {})
    }
  }

  if (lang === 'shell' || lang === 'bash' || lang === 'sh' || lang === 'powershell' || lang === 'ps1') {
    if (process.platform === 'win32') {
      return runSpawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', args.code], { cwd, timeoutMs, signal: ctx.signal })
    }
    return runSpawn('/bin/sh', ['-c', args.code], { cwd, timeoutMs, signal: ctx.signal })
  }

  throw Error('Unsupported language: ' + lang + ' (supported: python, node, shell)')
}

async function toolRunCommand(args = {}, ctx = {}) {
  if (typeof args.command !== 'string' || !args.command.trim()) throw Error('command is required')
  const cwd = resolveUserPath(args.cwd)
  const timeoutMs = (Number(args.timeout_sec) || 60) * 1000
  if (process.platform === 'win32') {
    return runSpawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', args.command], { cwd, timeoutMs, signal: ctx.signal })
  }
  return runSpawn('/bin/sh', ['-c', args.command], { cwd, timeoutMs, signal: ctx.signal })
}

const TOOL_DEFINITIONS = [
  {
    type: 'function',
    function: {
      name: 'list_files',
      description: 'List files and subdirectories at a local filesystem path.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Directory path (defaults to user Documents folder).' },
          max_entries: { type: 'integer', description: 'Maximum entries to return (default 200).' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'read_file',
      description: 'Read any local file (FASTA, PDB, CIF, CSV, JSON, scripts, logs, Markdown, and Office .docx/.xlsx files).',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Absolute or relative file path.' },
          start_line: { type: 'integer', description: '1-based start line for text files.' },
          end_line: { type: 'integer', description: '1-based end line (inclusive).' },
        },
        required: ['path'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'write_file',
      description: 'Create or overwrite (or append to) a local file, automatically creating parent directories.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Target file path.' },
          content: { type: 'string', description: 'UTF-8 file content.' },
          append: { type: 'boolean', description: 'If true, append instead of overwriting.' },
        },
        required: ['path', 'content'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'edit_file',
      description: 'Replace an exact text block in an existing local file.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Target file path.' },
          target: { type: 'string', description: 'Exact existing text to replace.' },
          replacement: { type: 'string', description: 'Replacement text.' },
        },
        required: ['path', 'target', 'replacement'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'search_files',
      description: 'Recursively search text/code/data files in a local directory for a query string.',
      parameters: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'Root directory to search.' },
          query: { type: 'string', description: 'Case-insensitive text to search for.' },
          max_matches: { type: 'integer', description: 'Maximum matches to return (default 50).' },
        },
        required: ['query'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_code',
      description: 'Execute local Python, Node.js, or Shell code and return stdout, stderr, and exit code.',
      parameters: {
        type: 'object',
        properties: {
          language: { type: 'string', enum: ['python', 'node', 'shell'], description: 'Runtime language.' },
          code: { type: 'string', description: 'Source code to execute.' },
          cwd: { type: 'string', description: 'Working directory (optional).' },
          timeout_sec: { type: 'integer', description: 'Timeout in seconds (default 60, max 600).' },
        },
        required: ['language', 'code'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_command',
      description: 'Execute a local shell/CLI command and return stdout, stderr, and exit code.',
      parameters: {
        type: 'object',
        properties: {
          command: { type: 'string', description: 'Command string to execute.' },
          cwd: { type: 'string', description: 'Working directory (optional).' },
          timeout_sec: { type: 'integer', description: 'Timeout in seconds (default 60, max 600).' },
        },
        required: ['command'],
      },
    },
  },
]

const HANDLERS = {
  list_files: toolListFiles,
  read_file: toolReadFile,
  write_file: toolWriteFile,
  edit_file: toolEditFile,
  search_files: toolSearchFiles,
  run_code: toolRunCode,
  run_command: toolRunCommand,
}

async function executeTool(name, rawArgs, ctx = {}) {
  const fn = HANDLERS[name]
  if (!fn) return { ok: false, error: 'Unknown tool: ' + name }
  let args = rawArgs
  if (typeof rawArgs === 'string') {
    try { args = rawArgs.trim() ? JSON.parse(rawArgs) : {} } catch (e) {
      return { ok: false, error: 'Invalid JSON arguments: ' + e.message }
    }
  }
  try {
    return await fn(args || {}, ctx)
  } catch (err) {
    return { ok: false, error: err?.message || String(err) }
  }
}

function buildAgentSystemPrompt() {
  const py = resolvePython()
  return (
    `You are operating inside the RingAvity Local Desktop Harness (OS: ${process.platform}, default directory: ${defaultCwd()}, ` +
    `Python: ${py ? py.cmd : 'unavailable'}, Node.js: bundled). ` +
    'You have direct local filesystem tools (list_files, read_file, write_file, edit_file, search_files) and local code/command execution tools (run_code, run_command). ' +
    'Use these tools proactively whenever the user asks to inspect files, analyze sequences/structures/CSVs/trajectories, run Python scripts, plot figures, or execute local commands.'
  )
}

module.exports = {
  TOOL_DEFINITIONS,
  executeTool,
  buildAgentSystemPrompt,
}
