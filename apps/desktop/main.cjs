const { app, nativeImage, protocol, net, ipcMain, BrowserWindow, safeStorage, shell, dialog } = require('electron')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { projectStore, stream } = require('./store.cjs')
const { executeTool } = require('./tools.cjs')
const fs = require('node:fs')
const isolated = process.argv.includes('--studio-test')
if (isolated) app.setPath('userData', fs.mkdtempSync(path.join(app.getPath('temp'), 'ringavity-e2e-')))
else app.setPath('userData', path.join(app.getPath('appData'), 'RingAvity Harness'))
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'ringavity',
    privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true },
  },
])
let win, view, store, abort, icon
const origin = 'ringavity://app'
function createWindow(preview = false) {
  const w = new BrowserWindow({
    title: 'RingAvity',
    icon,
    width: preview ? 880 : 1280,
    height: preview ? 740 : 850,
    minWidth: 560,
    minHeight: 480,
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      backgroundThrottling: !isolated,
    },
  })
  w.webContents.setWindowOpenHandler(({ url }) => {
    if (!isolated && (url.startsWith('https://') || url==='mailto:contact@ringavity.org')) void shell.openExternal(url)
    return { action: 'deny' }
  })
  w.webContents.on('will-navigate', (e, url) => {
    if (!url.startsWith(origin + '/')) e.preventDefault()
  })
  w.once('ready-to-show', () => {
    if (!isolated) w.show()
  })
  return w
}
function handle(event, handler) {
  ipcMain.handle(event, (e, ...args) => {
    if (e.sender !== win?.webContents) throw Error('Invalid sender')
    return handler(...args)
  })
}
function register() {
  const office = require('./office.cjs')
  handle('office:read', (name, bytes) => office('read', name, bytes))
  handle('agent:tool', (name, args) => executeTool(name, args, { signal: abort?.signal }))
  handle('office:write', async (kind, text, title) => {
    if (!['docx', 'xlsx'].includes(kind)) throw Error('Unsupported format')
    const filename =
      String(title)
        .replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_')
        .slice(0, 90) || 'RingAvity'
    const { canceled, filePath } = await dialog.showSaveDialog(win, {
      defaultPath: path.join(app.getPath('documents'), filename + '.' + kind),
      filters: [{ name: kind === 'docx' ? 'Word' : 'Excel', extensions: [kind] }],
    })
    if (canceled || !filePath) return false
    if (path.extname(filePath).toLowerCase() !== '.' + kind) throw Error('Incorrect extension')
    const bytes = await office('write', kind, text)
    await fs.promises.writeFile(filePath, bytes, { flag: 'wx' })
    return true
  })
  handle('reference:read', async(kind,q,expand)=>{
    if(!['alpha','route','papers','route-enzymes'].includes(kind)|| typeof q!=='string'||q.length>(kind==='route-enzymes'?184:180)||q.length<2)throw Error('Invalid query')
    const url=new URL('/api/v1/workspace/'+kind,'https://ringavity.org')
    url.searchParams.set('q',q)
    if(kind==='papers'&&expand)url.searchParams.set('expand','true')
    for(const host of ['https://ringavity.org']){
      try{
        const res=await net.fetch(host+url.pathname+url.search,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(34000)})
        if(!res.ok)continue
        const payload=await res.json()
        if('data' in payload)return payload.data
      }catch{}
    }
    throw Error('无法连接 RingAvity 资源服务 / Reference service unavailable')
  })
  handle('catalog:public', async (kind, q) => {
    if (
      !['search', 'pathways', 'papers'].includes(kind) ||
      typeof q !== 'string' ||
      q.length < 2 ||
      q.length > 150
    )
      throw Error('Invalid search')
    const papers = kind === 'papers'
    const url = new URL(
      papers
        ? 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
        : 'https://ringavity.org/api/v1/public/' + kind,
    )
    if (papers) url.search = new URLSearchParams({ query: q, format: 'json', pageSize: '10' }).toString()
    else url.searchParams.set(kind === 'search' ? 'q' : 'compound_id', q)
    const response = await net.fetch(url.href, {
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(18000),
    })
    if (!response.ok) throw Error('Search HTTP ' + response.status)
    const value = await response.json()
    if (!papers) return value.data
    return {
      items: value.resultList.result
        .filter((x) => x.title && x.id)
        .map((x) => ({
          id: x.pmid
            ? 'PMID:' + x.pmid
            : x.doi
              ? 'DOI:' + x.doi.toLowerCase()
              : 'EPMC:' + x.source + '/' + x.id,
          title: x.title,
          journal: x.journalTitle,
          year: x.pubYear,
          doi: x.doi,
          providers: ['Europe PMC'],
          preprint: x.source === 'PPR',
          url: x.pmid
            ? 'https://pubmed.ncbi.nlm.nih.gov/' + x.pmid + '/'
            : 'https://europepmc.org/article/' + x.source + '/' + x.id,
        })),
    }
  })
  handle('project:list', () => store.list())
  handle('project:read', (id) => store.read(id))
  handle('project:save', (doc) => store.save(doc))
  handle('model:profile', () => {
    const p = store.profile()
    return { url: p?.url || '', model: p?.model || '', key: '' }
  })
  handle('model:configure', (p) => {
    const addr = new URL(p.url)
    if (
      !['http:', 'https:'].includes(addr.protocol) ||
      addr.username ||
      addr.password ||
      addr.search ||
      addr.hash ||
      !p.model?.trim()
    )
      throw Error('Invalid provider')
    if (p.key && addr.protocol !== 'https:' && !['127.0.0.1', 'localhost', '[::1]'].includes(addr.hostname))
      throw Error('HTTPS required for a remote API key')
    const prev = store.profile()
    if (
      p.key &&
      (!safeStorage.isEncryptionAvailable() ||
        (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text'))
    )
      throw Error('System keychain unavailable')
    const secret = p.key ? safeStorage.encryptString(p.key) : prev?.url === p.url ? prev.secret : null
    store.configure(p.url, p.model.trim(), secret)
    return true
  })
  handle('model:chat', async (messages) => {
    if (abort) throw Error('Busy')
    const p = store.profile()
    abort = new AbortController()
    try {
      await stream(
        p,
        p?.secret ? safeStorage.decryptString(Buffer.from(p.secret)) : '',
        messages,
        (text) => {
          if (win && !win.isDestroyed()) win.webContents.send('model:delta', text)
        },
        AbortSignal.any([abort.signal, AbortSignal.timeout(300000)]),
      )
    } finally {
      abort = null
    }
  })
  ipcMain.on('model:stop', (e) => {
    if (e.sender === win?.webContents) abort?.abort()
  })
  handle('view:open', async (i, v) => {
    if (![0, 1, 2].includes(i)) throw Error('No asset')
    if (!view || view.isDestroyed()) view = createWindow(true)
    await view.loadURL(origin + '/preview.html?i=' + i + '&v=' + encodeURIComponent(JSON.stringify(v)))
    if (!isolated) {
      view.show()
      view.focus()
    }
  })
  ipcMain.on('view:cite', (e, i, v) => {
    if (e.sender !== view?.webContents || !win || win.isDestroyed()) return
    win.webContents.send('view:selection', i, v)
    if (!isolated) win.focus()
  })
}
app.whenReady().then(async () => {
  const root = fs.existsSync(path.join(__dirname, 'web', 'index.html'))
    ? path.join(__dirname, 'web')
    : path.resolve(__dirname, '../harness/dist')
  const flower = nativeImage.createFromPath(path.join(root, 'assets', 'ringavity-flower.png'))
  if (!flower.isEmpty()) {
    icon = flower.crop({x:299,y:291,width:656,height:656}).resize({width:256,height:256,quality:'best'})
    if (process.platform==='darwin') app.dock.setIcon(icon)
  }
  protocol.handle('ringavity', async (req) => {
    const u = new URL(req.url)
    const name = u.pathname === '/preview.html' ? 'index.html' : u.pathname.slice(1)
    if (
      u.host !== 'app' ||
      !/^((assets\/)?[\w.-]+\.(?:js|css|woff2?|ttf|png|gif|svg|py|wasm)|index\.html)$/.test(name)
    )
      return new Response('', { status: 404 })
    const response = await net.fetch(pathToFileURL(path.join(root, name)).href)
    const headers = new Headers(response.headers)
    headers.set(
      'Content-Security-Policy',
      "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; font-src 'self' data:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' https: http://localhost:* http://127.0.0.1:*; object-src 'none'; base-uri 'none'",
    )
    return new Response(response.body, { headers, status: response.status })
  })
  store = projectStore(app.getPath('userData'))
  register()
  win = createWindow()
  win.on('closed', () => {
    abort?.abort()
    if (view && !view.isDestroyed()) view.close()
    app.quit()
  })
  await win.loadURL(origin + '/index.html')
  if(isolated && process.argv.includes('--verify-release')){
    try{
      for(let i=0;i<80;i++){
        if(await win.webContents.executeJavaScript("Boolean(document.querySelector('.workspace-modes button'))"))break
        await new Promise(r=>setTimeout(r,100))
      }
      const ok=await win.webContents.executeJavaScript(`(async()=>{
        document.querySelectorAll('.workspace-modes button')[1].click()
        await new Promise(r=>setTimeout(r,450))
        const word=await window.harness.readOffice('sample.docx',new Uint8Array([1,2])).catch(()=>null)
        const mark=document.querySelector('.identity img')
        await mark.decode()
        return !word && !!mark.naturalWidth && !!document.querySelector('.research-board')?.clientWidth && !!window.harness
      })()`)
      const office=require('./office.cjs')
      const sample=await office('write','docx','RingAvity check')
      const doc=await office('read','sample.docx',sample)
      if(!ok||!icon ||icon.isEmpty()||!doc.text.includes('RingAvity check'))throw Error('Self-test failed')
      console.log('RINGAVITY_APP_OK')
      app.exit(0)
    }catch(e){console.error(e.message);app.exit(1)}
  }
})
app.on('will-quit', () => store?.close())
app.on('window-all-closed', () => app.quit())
