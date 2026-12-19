// Resolve a pinned package closure from installed packages; copy runtime + notices, never user data.
const fs = require('node:fs'),
  path = require('node:path')
const roots = [
  path.join(__dirname, 'node_modules'),
  ...process.argv.slice(2),
  path.resolve(process.execPath, '../../node_modules'),
]
const dest = path.join(__dirname, 'office-runtime', 'node_modules')
const seen = new Map()
function locate(name, from) {
  const paths = []
  for (let p = from; p && p !== path.dirname(p); p = path.dirname(p)) paths.push(path.join(p, 'node_modules'))
  for (const base of [...paths, ...roots]) {
    const dir = path.join(base, name)
    if (fs.existsSync(path.join(dir, 'package.json'))) return fs.realpathSync(dir)
  }
  throw Error('Missing dependency ' + name)
}
function stage(name, from, parent, expect) {
  const src = locate(name, from),
    meta = require(path.join(src, 'package.json'))
  if (expect && expect !== meta.version) throw Error(name + ' version ' + meta.version)
  let dst = path.join(dest, name)
  if (seen.get(dst) === src) return
  if (seen.has(dst)) dst = path.join(parent, 'node_modules', name)
  if (seen.get(dst) === src) return
  if (seen.has(dst)) throw Error('Dependency conflict: ' + name)
  seen.set(dst, src)
  fs.cpSync(src, dst, {
    recursive: true,
    filter: (f) =>
      !['node_modules', 'test', 'tests', '.git', 'examples', '.env', 'fixtures', 'coverage'].includes(
        path.basename(f),
      ) && !f.endsWith('.map'),
  })
  for (const dep of Object.keys(meta.dependencies || {})) stage(dep, src, dst)
}
for (const [name, version] of Object.entries(require('./package.json').officeRuntime))
  stage(name, null, dest, version)
console.log('Office runtime packages:', seen.size)
