// Isolated worker: never expand a ZIP to disk or execute macros, formulas or links.
const { Worker, isMainThread, parentPort, workerData } = require('node:worker_threads')
const path = require('node:path')
const lib = (name) => require(path.join(__dirname, 'office-runtime', 'node_modules', name))
const MB = 1024 ** 2
const clean = (s) => String(s).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '')
function entries(bytes, visit) {
  return new Promise((resolve, reject) => {
    lib('yauzl').fromBuffer(
      bytes,
      { lazyEntries: true, validateEntrySizes: true, strictFileNames: true },
      (err, zip) => {
        if (err) return reject(err)
        let total = 0,
          count = 0
        const seen = new Set()
        function fail(e) {
          zip.close()
          reject(e)
        }
        zip.on('error', fail)
        zip.on('end', resolve)
        zip.on('entry', (entry) => {
          const name = entry.fileName
          total += entry.uncompressedSize
          if (
            ++count > 1800 ||
            total > 64 * MB ||
            entry.uncompressedSize > 22 * MB ||
            entry.isEncrypted() ||
            ((entry.externalFileAttributes >>> 16) & 0xf000) === 0xa000 ||
            seen.has(name) ||
            name.length > 512
          )
            return fail(Error('Archive limit, invalid path or encrypted entry'))
          seen.add(name)
          const read = () =>
            new Promise((yes, no) =>
              zip.openReadStream(entry, (err, stream) => {
                if (err) return no(err)
                let chunks = [],
                  n = 0
                stream.on('error', no)
                stream.on('data', (part) => {
                  if ((n += part.length) > entry.uncompressedSize) stream.destroy(Error('Invalid entry'))
                  else chunks.push(part)
                })
                stream.on('end', () => yes(Buffer.concat(chunks)))
              }),
            )
          Promise.resolve(visit(name, entry.uncompressedSize, read)).then(() => zip.readEntry(), fail)
        })
        zip.readEntry()
      },
    )
  })
}
function paragraphs(xml, ns) {
  if (/<!DOCTYPE|<!ENTITY/i.test(xml)) throw Error('Unsupported XML')
  const out = []
  let line = ''
  function walk(e, depth = 0) {
    if (depth > 96) throw Error('Invalid document nesting')
    if (e.name === ns + ':t') line += (e.elements || []).map((x) => x.text || '').join('')
    else if (e.name === ns + ':tab') line += '\t'
    else if (e.name === ns + ':br') line += '\n'
    else for (const child of e.elements || []) walk(child, depth + 1)
    if (e.name === ns + ':p') {
      if (line.trim()) out.push(clean(line))
      line = ''
    }
  }
  walk(lib('xml-js').xml2js(xml, { compact: false, ignoreComment: true }))
  return out.join('\n')
}
async function readDoc(name, bytes, nested = false) {
  const kind = path.extname(name).toLowerCase()
  if (!bytes.length || bytes.length > 20 * MB) throw Error('File size limit: 20 MiB')
  const chunks = []
  let remaining = nested ? 12000 : 120000,
    truncated = false
  const add = (s) => {
    if (s.length > remaining) truncated = true
    if (remaining > 0) chunks.push(s.slice(0, remaining))
    remaining = Math.max(0, remaining - s.length)
  }
  if (['.xlsx', '.xls'].includes(kind)) {
    if (kind === '.xlsx')
      await entries(bytes, async (n, size, read) => {
        if (n.endsWith('.xml') && /<!DOCTYPE|<!ENTITY/i.test((await read()).toString()))
          throw Error('Unsupported XML')
      })
    const X = lib('xlsx'),
      book = X.read(bytes, {
        type: 'buffer',
        sheetRows: 1001,
        cellFormula: false,
        cellHTML: false,
        bookVBA: false,
      })
    for (const n of book.SheetNames.slice(0, 30)) {
      const sheet = book.Sheets[n]
      if (!sheet?.['!ref']) continue
      const range = X.utils.decode_range(sheet['!ref'])
      if (sheet['!fullref'] || range.e.c > 99 || range.e.r > 999 || book.SheetNames.length > 30)
        truncated = true
      range.e.c = Math.min(99, range.e.c)
      range.e.r = Math.min(999, range.e.r)
      const rows = X.utils.sheet_to_json(sheet, { header: 1, range, raw: false, blankrows: false })
      add('[' + n + ']\n' + rows.map((r) => r.join('\t')).join('\n'))
    }
  } else if (['.zip', '.pptx', '.docx'].includes(kind)) {
    const slides = []
    await entries(bytes, async (n, size, read) => {
      if (n.endsWith('/') || !remaining) return
      if (kind === '.docx' && /^word\/(document|footnotes|endnotes|header\d+|footer\d+)\.xml$/.test(n))
        add(paragraphs((await read()).toString(), 'w'))
      if (kind === '.pptx' && /^ppt\/slides\/slide\d+\.xml$/.test(n)) {
        slides.push([Number(n.match(/(\d+)\.xml$/)[1]), paragraphs((await read()).toString(), 'a')])
      }
      if (kind === '.zip') {
        add(n + ' (' + size + ' B)')
        if (size < MB && /\.(md|txt|csv|json|tsv)$/i.test(n))
          add(clean((await read()).toString()).slice(0, 12000))
        else if (!nested && size < 4 * MB && /\.(pptx|docx|xlsx)$/i.test(n)) {
          const child = await readDoc(n, await read(), true)
          add(child.text)
          truncated ||= child.truncated
        }
      }
    })
    for (const [i, text] of slides.sort((a, b) => a[0] - b[0])) add('[Slide ' + i + ']\n' + text)
  } else throw Error('Unsupported file')
  const text = chunks.join('\n').trim()
  if (!text) throw Error('No extractable text')
  return { text, truncated: truncated || remaining === 0 }
}
async function make(kind, text) {
  if (typeof text !== 'string' || !text.trim() || text.length > 150000) throw Error('Invalid document length')
  const lines = clean(text).split(/\r?\n/)
  if (kind === 'docx') {
    const { Document, Paragraph, TextRun, Packer, HeadingLevel } = lib('docx')
    const children = lines.map((s) => {
      const h = s.match(/^(#{1,3})\s+/)
      return new Paragraph({
        heading: h ? HeadingLevel['HEADING_' + h[1].length] : undefined,
        children: s
          .replace(/^#{1,3}\s+/, '')
          .split('**')
          .map((t, i) => new TextRun({ text: t, bold: !!(i % 2) })),
      })
    })
    return Packer.toBuffer(new Document({ sections: [{ children }] }))
  }
  if (kind === 'xlsx') {
    const X = lib('xlsx'),
      book = X.utils.book_new()
    const rows = lines
      .filter((s) => !/^\s*\|[\s|:-]+\|\s*$/.test(s))
      .map((s) =>
        s.trim().startsWith('|')
          ? s
              .trim()
              .replace(/^\||\|$/g, '')
              .split('|')
              .map((v) => v.trim())
          : s.split('\t'),
      )
    if (rows.some((row) => row.length > 512 || row.some((cell) => cell.length > 32767)))
      throw Error('Cell length or column limit')
    X.utils.book_append_sheet(book, X.utils.aoa_to_sheet(rows), 'Research')
    return X.write(book, { type: 'buffer', bookType: 'xlsx' })
  }
  throw Error('Unsupported format')
}
if (!isMainThread) {
  const { op, name, data } = workerData
  const task = op === 'read' ? readDoc(name, Buffer.from(data)) : make(name, data)
  task.then(
    (result) => parentPort.postMessage({ result }),
    () => parentPort.postMessage({ error: '无法读取或生成文件，请检查格式、加密状态和大小。' }),
  )
} else
  module.exports = function office(op, name, data) {
    if (
      !['read', 'write'].includes(op) ||
      typeof name !== 'string' ||
      name.length > 512 ||
      (op === 'read' && (!(data instanceof Uint8Array) || data.length > 20 * MB))
    )
      return Promise.reject(Error('Invalid document'))
    return new Promise((resolve, reject) => {
      const worker = new Worker(__filename, {
        workerData: { op, name, data },
        resourceLimits: { maxOldGenerationSizeMb: 192, stackSizeMb: 4 },
      })
      const deadline = setTimeout(() => {
        worker.terminate()
        reject(Error('Document time limit exceeded'))
      }, 16000)
      worker.once('error', reject)
      worker.once('exit', () => {
        clearTimeout(deadline)
        reject(Error('File worker stopped'))
      })
      worker.once('message', (m) => {
        clearTimeout(deadline)
        worker.terminate()
        if (m.error) reject(Error(m.error))
        else resolve(m.result)
      })
    })
  }
