// Build a private, portable review copy. No config, database or API credentials included.
const fs = require('node:fs')
const path = require('node:path')
const appRoot = __dirname
const electronDir = process.argv[2] || path.dirname(require('electron'))
const build = process.argv[3] || 'preview'
if (!/^[A-Za-z0-9_-]+$/.test(build)) throw Error('Name required')
const out = path.resolve(appRoot, '../../downloads', 'RingAvity-' + build + '-win-x64')
if (fs.existsSync(out)) throw Error('Output already exists. Use a new build label.')
const web = path.resolve(appRoot, '../harness')
const webBuild = process.argv[4] || 'dist'
if (!/^dist-[a-z0-9-]+$/.test(webBuild)) throw Error('Invalid web build directory')
const dist = path.join(web, webBuild)
if (!fs.existsSync(path.join(dist, 'index.html')) || !fs.existsSync(path.join(electronDir, 'electron.exe')))
  throw Error('Build the workspace and install Electron for Windows first.')
fs.cpSync(electronDir, out, { recursive: true, filter: (src) => path.basename(src) !== 'default_app.asar' })
fs.renameSync(path.join(out, 'electron.exe'), path.join(out, 'RingAvity.exe'))
const dest = path.join(out, 'resources', 'app')
fs.mkdirSync(dest, { recursive: true })
for (const f of ['main.cjs', 'preload.cjs', 'store.cjs', 'office.cjs', 'tools.cjs', 'package.json'])
  fs.copyFileSync(path.join(appRoot, f), path.join(dest, f))
fs.cpSync(path.join(appRoot,'office-runtime'),path.join(dest,'office-runtime'),{recursive:true})
fs.cpSync(dist, path.join(dest, 'web'), { recursive: true, filter: src => !src.endsWith('.zip') })
const legal = path.join(dest, 'THIRD_PARTY')
fs.mkdirSync(legal)
for (const dep of Object.keys(require(path.join(web, 'package.json')).dependencies)) {
  const base = path.join(web, 'node_modules', dep)
  for (const name of fs
    .readdirSync(base)
    .filter((n) => /^(license|notice|third_party_notices)(\..*)?$/i.test(n))) {
    fs.cpSync(path.join(base, name), path.join(legal, dep.replace('/', '-') + '-' + name), {
      recursive: true,
    })
  }
}
console.log('Created', path.join(out, 'RingAvity.exe'))
