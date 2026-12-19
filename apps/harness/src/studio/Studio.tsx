import {LookupCase} from './ScientificViews'
import { scientificLabel } from '../api'
import { attachmentLimit, inspect, supported, DocumentButtons, PreviewFile, type Attachment } from './Files'
import Greeting from './Greeting'
import WorkspaceModes from '../WorkspaceModes'
import { studyChat, takeReview } from '../workspaceLinks'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { AssistantRuntimeProvider, ThreadPrimitive, useExternalStoreRuntime } from '@assistant-ui/react'
import {
  ArrowUp,
  Check,
  ChevronDown,
  Copy,
  Menu,
  PanelLeft,
  PenLine,
  Plus,
  Search,
  Square,
  X,
} from 'lucide-react'
import Markdown from 'react-markdown'
import { api, post, setCSRF,streamPost } from '../api'
import { Language, useText, type Lang } from '../i18n'
import { readPreference, writePreference } from '../preferences'
import {
  Brand,
  Flower,
  desktop,
  nodeTask,
  type Card,
  type Doc,
  type Item,
  type Line,
  type Model,
  type Proof,
  type Skill,
  type Snapshot,
} from './common'
import { cases, initialView, type View } from './Trace'
import { fileSkill, gather, commands, matchCommand, prepareSkill } from './skills'
import { platformRun, localStore, ownModel, sources, newStudy } from './providers'
import { exportProject, importProject } from './transfer'
import { Canvas, Nodes, ModelPanel } from './Panels'
import Portal, { SiteFooter, ThemeTools, type ThemeProps } from './Portal'
import { isHarness } from '../routes'
import { SignIn } from './SignIn'
import { Access, ReaderGate, type Reader } from './Access'
import { contextForChat, emptyBoard, projection, queryIntent, type Board, type RecordRef, type Source } from './research'
import ResearchBoard from './ResearchBoard'
import type { ResearchContext } from '../api'
import './research.css'
import './studio.css'
import './workspace.css'

const LocalComposer = lazy(() => import('./LocalComposer'))
const Sync = lazy(() => import('./Sync'))
type User = { name: string; id: string; csrf_token: string }
const uid = () => crypto.randomUUID()
const stamp = () => new Date().toISOString()
function shortTitle(value:string,board?:Board){
  const text=value.split(/\r?\n|\[Selected research records;/,1)[0].trim()
  if(/^(根据研究画布中的记录|Outline the research question)/i.test(text)){
    const obj=board?.records.find(v=>v.kind==='enzyme')||board?.records[0]
    return (obj?.name?obj.name.slice(0,28)+' · ':'')+(text.startsWith('根据')?'研究方案':'Research plan')
  }
  const first=text.replace(/^(请帮我|请你|帮我|请问|Could you |Please )\s*/i,'').split(/[。？！!?]/)[0].trim()
  return (first||text).slice(0,44)
}
function blank(title: string): Doc {
  return { id: 'local-' + uid(), title, lines: [], versions: [], updated_at: stamp() }
}
const fresh = () => (desktop ? '#new' : '/workspace')
const route = () =>
  desktop ? location.hash.replace(/^#/, '') : location.pathname.slice(1).replace(/\/$/, '')
const isLocal = (id: string) => id.startsWith('local-')
function getTheme() {
  return readPreference('ringavity.theme', 'light') === 'dark'
}
export default function Studio() {
  const [lang, setLang] = useState<Lang>(readPreference('ringavity.language') === 'en' ? 'en' : 'zh')
  const [dark, setDark] = useState(getTheme)
  const [user, login] = useState<User>()
  const [ready, loaded] = useState(!!desktop)
  const [sessionEpoch, newSession] = useState(0)
  const owner = useRef<string | undefined>(undefined)
  const path = location.pathname.replace(/\/$/, '') || '/'
  async function connect() {
    const u = await api<User>('/auth/me')
    if (owner.current && owner.current !== u.id) newSession((n) => n + 1)
    owner.current = u.id
    setCSRF(u.csrf_token)
    login(u)
  }
  useEffect(() => {
    if (desktop) return
    void connect()
      .catch(() => setCSRF(''))
      .finally(() => loaded(true))
    const expired = () => {
      setCSRF('')
      if (owner.current) {
        owner.current = undefined
        newSession((n) => n + 1)
      }
      login(undefined)
    }
    const restore = (event: PageTransitionEvent) => {
      if (event.persisted) void connect().catch(expired)
    }
    window.addEventListener('pageshow', restore)
    window.addEventListener('ringavity:auth-expired', expired)
    return () => {
      window.removeEventListener('pageshow', restore)
      window.removeEventListener('ringavity:auth-expired', expired)
    }
  }, [])
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN'
    document.title = 'RingAvity'
    writePreference('ringavity.theme', dark ? 'dark' : 'light')
    writePreference('ringavity.language', lang)
  }, [dark, lang])
  const settings = {
    dark,
    lang,
    toggleDark: () => setDark(!dark),
    toggleLang: () => setLang(lang === 'zh' ? 'en' : 'zh'),
  }
  return (
    <Language.Provider value={lang}>
      {desktop && location.pathname.endsWith('preview.html') ? (
        <Preview />
      ) : !desktop && path === '/login' ? (
        <SignIn settings={settings} signedIn={!!user} ready={ready} connect={connect} />
      ) : !desktop && path !== '/catalog' && !isHarness(path) ? (
        <main className="login-screen">
          <Brand />
          <p>{lang === 'zh' ? '找不到这个页面' : 'Page not found'}</p>
          <a href="/workspace">{lang === 'zh' ? '进入工作台' : 'Open workspace'}</a>
        </main>
      ) : desktop || path === '/catalog' || /^\/(projects|workspace)/.test(path) ? (
        <Desk key={sessionEpoch} settings={settings} user={user} ready={ready} connect={connect} />
      ) : (
        <Portal settings={settings} user={user?.name} />
      )}
    </Language.Provider>
  )
}

function Preview() {
  const t = useText(),
    query = new URLSearchParams(location.search)
  const index = Number(query.get('i')) || 0
  const [view, change] = useState<View>(() => JSON.parse(query.get('v') || 'null') || initialView)
  return (
    <div className="standalone">
      <header>
        <strong>{cases[index].id}</strong>
        <button onClick={() => change(initialView)}>{t('重置视角', 'Reset')}</button>
        <button className="solid" onClick={() => desktop?.cite(index, view)}>
          {t('引用到对话', 'Cite in chat')}
        </button>
      </header>
      <LookupCase name={cases[index].id} accession={cases[index].ref}/>
    </div>
  )
}

function Desk({
  settings,
  user,
  ready,
  connect,
}: {
  settings: ThemeProps
  user?: User
  ready: boolean
  connect: () => Promise<void>
}) {
  const t = useText()
  const [doc, update] = useState<Doc>(() => blank(t('新研究', 'New study')))
  const [items, setItems] = useState<Item[]>([])
  const [filter, search] = useState('')
  const [menu, setMenu] = useState<'skills' | 'more' | null>(null)
  const [modal, setModal] = useState<
    | 'node'
    | 'model'
    | 'sync'
    | 'projects'
    | 'search'
    | 'login'
    | 'account'
    | 'reader'
    | 'unsupported'
    | 'file'
    | null
  >(route() === 'projects' ? 'projects' : null)
  const [review, queueReview] = useState<{ study: string; revision: number; generation: number }>()
  const [reader, setReader] = useState<Reader>()
  const [cited, markCited] = useState<string[]>([])
  const guestKey = 'ringavity.review.tab'
  useEffect(() => {
    if (
      !ready ||
      desktop ||
      user ||
      !sessionStorage.getItem(guestKey) ||
      !/^\/workspace\/?$/.test(location.pathname)
    )
      return
    let active = true
    void api<Reader>('/workspace/review')
      .then((r) => {
        if (!active) return
        const recent = JSON.parse(sessionStorage.getItem(guestKey) || 'null')
        if (!r.csrf || !recent || recent.expires !== r.expires || recent.doc?.anonymous !== true) {
          sessionStorage.removeItem(guestKey)
          return
        }
        if (recent.doc.id && recent.doc.id.startsWith('local-')) {
          setReader(r)
          update(recent.doc)
          markCited(recent.citations || [])
        }
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [ready, user?.id])
  const [manual, setManual] = useState(
    () =>
      location.pathname === '/catalog' ||
      location.hash === '#research' ||
      new URLSearchParams(location.search).get('view') === 'research',
  )
  const [start, startSearch] = useState<{ q: string; source: Source }>()
  const [waiting, setWaiting] = useState<string>()
  const pendingSend = useRef<string | undefined>(undefined)
  const [resumeSync, setResumeSync] = useState(false)
  const pendingChat = useRef<{ id: string; sid?: string } | null>(null)
  function closeSignIn() {
    if (pendingChat.current) {
      history.replaceState({}, '', fresh())
      pendingChat.current = null
    }
    setModal(null)
  }
  function dismiss() {
    if (modal === 'login') closeSignIn()
    else setModal(null)
  }
  function signIn(sync = false) {
    fold()
    setResumeSync(sync)
    setModal('login')
  }
  const [side, toggle] = useState(() => window.innerWidth > 760)
  const [mode, canvas] = useState<Skill>()
  const [view, adjust] = useState(initialView)
  const [refs, collect] = useState<Proof[]>([])
  const [session, thread] = useState('')
  const [sessions, threads] = useState<Item[]>([])
  const [model, setModel] = useState<Model>({ url: '', model: '', key: '' })
  const [pair, savePair] = useState({ url: 'http://127.0.0.1:8792', key: '' })
  const [text, type] = useState(''),
    [files, attach] = useState<Attachment[]>([])
  const [fileIndex, previewIndex] = useState(0),
    [reading, isReading] = useState(false)
  const [rejected, rejectFiles] = useState<string[]>([])
  const readLock = useRef(false)
  const [working, busy] = useState(false),
    [task, progress] = useState('')
  const [notice, notify] = useState('')
  const [copied, setCopied] = useState('')
  const [thinking,summary]=useState('')
  const [steps, audit] = useState<string[]>([])
  const picker = useRef<HTMLInputElement>(null),
    input = useRef<HTMLTextAreaElement>(null)
  const transfer = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController | null>(null),
    job = useRef(''),
    generation = useRef(0)
  const local = isLocal(doc.id)
  const active = doc.caseId
  const guest = !user && !model.model && !!reader && reader.expires * 1000 > Date.now()
  useEffect(() => {
    if (!reader || !guest || !doc.anonymous || working || !doc.lines.length) return
    try {
      sessionStorage.setItem(guestKey, JSON.stringify({ doc, expires: reader.expires, citations: cited }))
      const url = new URL('/workspace', location.origin)
      if (manual) url.searchParams.set('view', 'research')
      history.replaceState({}, '', url)
    } catch {}
  }, [doc, reader, working])

  const canChat = !!model.model || !!user || guest
  function switchMode(next: boolean) {
    setManual(next)
    setMenu(null)
    if (next) canvas(undefined)
    const url = new URL(location.href)
    if (!desktop) {
      if (url.pathname === '/catalog') url.pathname = '/workspace'
      if (next) url.searchParams.set('view', 'research')
      else url.searchParams.delete('view')
      history.replaceState({}, '', url)
    }
  }
  function gated(value?: string) {
    pendingSend.current = value
    setModal('reader')
  }
  function acceptReader(r: Reader) {
    const query = pendingSend.current
    pendingSend.current = undefined
    setReader(r)
    setModal(null)
    if (query !== undefined) setWaiting(query)
    const url = new URL(location.href)
    if (url.searchParams.has('guest')) {
      url.searchParams.delete('guest')
      history.replaceState({}, '', url)
    }
  }
  useEffect(() => {
    if (waiting === undefined || !guest || working) return
    setWaiting(undefined)
    void send(waiting)
  }, [waiting, guest, working])
  useEffect(() => {
    if (!reader) return
    const timer = window.setTimeout(
      () => {
        setReader(undefined)
        sessionStorage.removeItem(guestKey)
        notify(t('请重新验证后继续。', 'Please verify again to continue.'))
      },
      Math.max(0, reader.expires * 1000 - Date.now()),
    )
    return () => clearTimeout(timer)
  }, [reader])
  function changeBoard(board: Board) {
    const current = { ...doc, board, updated_at: stamp() }
    if (!current.lines.length && !current.versions.length && local && board.records.length)
      current.title = board.records[0].name.slice(0, 70)
    update(current)
    if (local && !guest && !doc.anonymous) {
      void localStore.save(current).then(refresh).catch(fail)
      remember(current)
    }
  }
  const [savingBoard, lockBoard] = useState(false)
  async function storeBoard(d: Doc) {
    if (!d.board || isLocal(d.id) || d.anonymous) return d
    const version = await post<{ version: number; revision: number }>(
      '/workspace/projects/' + encodeURIComponent(d.id) + '/board',
      { ...d.board, revision: d.board.revision ?? 0, version: d.board.version ?? 0 },
    )
    return { ...d, board: { ...d.board, ...version } }
  }
  async function saveCanvas() {
    if (savingBoard || working) return
    const id = generation.current
    lockBoard(true)
    try {
      const saved = await storeBoard(doc)
      if (generation.current === id) update(saved)
    } finally {
      lockBoard(false)
    }
  }
  function askFromBoard(q: string, subject?:RecordRef) {
    switchMode(false)
    if (text.trim() || files.length) {
      notify(
        t(
          '已保留输入框里的草稿，请先处理后再从画布发送。',
          'Draft preserved. Finish it before sending from the canvas.',
        ),
      )
      return
    }
    type(q)
    void send(q,subject)
  }
  const caseTitle = (i: number) => t(cases[i].zh, cases[i].en) + ' · ' + cases[i].id
  const fail = (e: unknown) => notify(e instanceof Error ? e.message : String(e))
  const dirty = !!text.trim() || !!files.length
  const mayLeave = () =>
    !dirty || window.confirm(t('尚有未发送的草稿，仍要切换吗？', 'Discard unsaved changes?'))
  async function receive(file?: File) {
    if (!file || working || !mayLeave()) return
    try {
      const d = await importProject(file)
      await localStore.save(d)
      reset()
      loadDoc(d)
      remember(d)
      await refresh()
    } catch {
      notify(t('请选用 RingAvity 导出的项目文件（不超过 4 MiB）', 'Choose an exported project up to 4 MiB'))
    }
  }
  const focus = () => setTimeout(() => input.current?.focus(), 0)
  function fold() {
    if (window.innerWidth <= 760) toggle(false)
  }
  useEffect(() => {
    const resize = () => {
      if (innerWidth <= 760 || (mode && innerWidth <= 1080)) toggle(false)
      else if (innerWidth > 1080 && !mode && !side && window.innerWidth !== previousWidth) toggle(true)
      previousWidth = window.innerWidth
    }
    let previousWidth = window.innerWidth
    resize()
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [mode])
  function cite(s: string) {
    type((x) => (x ? x + '\n' : '') + '「' + s + '」\n')
    if (innerWidth < 940) canvas(undefined)
    focus()
  }
  function selectCase(i: number) {
    update((d) => ({
      ...d,
      caseId: i,
      title: !d.lines.length && !d.versions.length && isLocal(d.id) ? caseTitle(i) : d.title,
    }))
    adjust(initialView)
  }
  function show(skill: Skill) {
    if (manual && skill !== 'node') switchMode(false)
    setMenu(null)
    fold()
    if (skill === 'node') {
      setModal('node')
      return
    }
    if (skill === 'view') {
      if (active === undefined) selectCase(0)
      if (desktop) {
        void desktop.preview(active ?? 0, view).catch(fail)
        return
      }
    }
    canvas(skill)
  }
  const refreshId = useRef(0)
  async function refresh() {
    const id = ++refreshId.current
    const localRows = await localStore.list()
    let remote: Item[] = []
    try {
      if (user) remote = await api<Item[]>('/workspace/projects')
    } finally {
      if (id === refreshId.current)
        setItems([...localRows, ...remote].sort((a, b) => b.updated_at.localeCompare(a.updated_at)))
    }
  }
  function remember(d: Doc, sid?: string) {
    if (d.anonymous) return
    const url = desktop ? '#project/' + d.id : studyChat(d.id, sid)
    const tab=new URLSearchParams(location.search).get('tab')
    const research=manual&&!desktop?(url.includes('?')?'&':'?')+'view=research'+(tab?'&tab='+encodeURIComponent(tab):''):''
    history.replaceState({}, '', url + research)
  }
  function reset() {
    generation.current++
    markCited([])
    if (doc.anonymous) sessionStorage.removeItem(guestKey)
    pendingChat.current = null
    queueReview(undefined)
    startSearch(undefined)
    setWaiting(undefined)
    pendingSend.current = undefined
    setMenu(null)
    setModal(null)
    thread('')
    threads([])
    collect([])
    canvas(undefined)
    adjust(initialView)
    notify('')
    type('')
    attach([])
    progress('')
    audit([]);summary('')
    fold()
  }
  function newChat() {
    if (working || !mayLeave()) return
    reset()
    setManual(false)
    update(blank(t('新研究', 'New study')))
    history.replaceState({}, '', fresh())
    focus()
  }
  function loadDoc(value: Doc) {
    update(value)
  }
  async function open(id: string, sid?: string) {
    if (working || !mayLeave()) return
    reset()
    const key = generation.current
    try {
      if (isLocal(id)) {
        const value = await localStore.read(id)
        if (key !== generation.current) return
        loadDoc(value)
        remember(value)
      } else {
        if (!user) {
          pendingChat.current = { id, sid }
          signIn()
          return
        }
        const reviewVersion = takeReview(user.id, id)
        const data = await api<Snapshot>(
          '/workspace/projects/' +
            encodeURIComponent(id) +
            (sid ? '?session=' + encodeURIComponent(sid) : ''),
        )
        if (key !== generation.current) return
        const value = {
          id,
          title: shortTitle(data.title,data.board),
          lines: (data.thread?.messages || []).map((m) => ({ ...m,summary:m.role==='assistant'?data.thread?.runs?.find(v=>v.id===m.run_id)?.reasoning_summary:undefined,id: uid() })),
          updated_at: stamp(),
          versions: [],
        }
        const context = await api<ResearchContext>('/studies/' + encodeURIComponent(id) + '/context')
        if (key !== generation.current || context.study_id !== id) return
        const cached = data.board
        Object.assign(value, {
          board:
            cached && cached.revision === context.revision
              ? cached
              : { ...projection(context), version: cached?.version || 0 },
        })
        if (cached && cached.revision !== context.revision)
          notify(
            t(
              '研究版本已变化。当前显示新版本的选择，旧画布未覆盖。',
              'Showing the latest study selections. Your previous canvas was not applied.',
            ),
          )
        thread(data.thread?.id || '')
        threads(data.sessions)
        collect(data.thread?.cards.flatMap((x) => sources(x.card, x.run_id)) || [])
        loadDoc(value)
        remember(value, data.thread?.id)
        if (reviewVersion !== undefined) {
          const current = await api<{ revision: number; study_id: string }>(
            '/studies/' + encodeURIComponent(id) + '/context',
          )
          if (key !== generation.current) return
          if (current.study_id !== id || current.revision !== reviewVersion) {
            notify(
              t(
                '研究版本已更新，未发送消息。请回到研究画布核对。',
                'The project changed. Review the current version before sending.',
              ),
            )
          } else queueReview({ study: id, revision: reviewVersion, generation: key })
        }
      }
    } catch (e) {
      fail(e)
    }
  }
  useEffect(() => {
    if (!ready) return
    if (desktop) void desktop.profile().then(setModel).catch(fail)
    const id = route().match(/^(?:project|workspace\/chat)\/([\w-]+)$/)?.[1]
    const params = new URLSearchParams(location.search)
    if (params.get('nodes') === '1') setModal('node')
    if (!desktop && !user && params.get('guest') === '1') gated()
    const index = desktop ? location.hash.match(/^#case\/(\d)/)?.[1] : params.get('case')
    if (id) void open(id, params.get('session') || undefined)
    else if (index != null && cases[+index]) {
      selectCase(+index)
      if (desktop) void desktop.preview(+index, initialView)
      else canvas('view')
    }
    return () => {
      request.current?.abort()
    }
  }, [ready])
  useEffect(() => {
    if (!ready) return
    void refresh().catch(fail)
    if (user && pendingChat.current) {
      const { id, sid } = pendingChat.current
      pendingChat.current = null
      void open(id, sid)
    }
  }, [ready, user?.id])
  useEffect(
    () =>
      desktop?.onCite((index, v) => {
        selectCase(index)
        adjust(v)
        cite(cases[index].id + ' · ' + cases[index].ref + ' · ' + cases[index].source)
      }),
    [],
  )
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (modal === 'login') closeSignIn()
        else if (modal) setModal(null)
        else if (menu) setMenu(null)
        else if (innerWidth < 760 && side) toggle(false)
        else canvas(undefined)
      }
      if (!modal && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        search('')
        setModal('search')
      }
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [modal, menu, side])
  function stop() {
    if (job.current) void post('/studies/' + job.current, {}).catch(fail)
    request.current?.abort()
    desktop?.stop()
  }
  async function send(value = text, subject?:RecordRef) {
    const query = value.trim()
    if (!ready || readLock.current || request.current || (!query && !files.length)) return
    const intent = queryIntent(query)||(/^(?:[A-Z0-9]{6,10}|[\w-]*\d+\.\d+|JsBEAT1|PhCFAT|DBAT|苯甲醇|水杨酸甲酯)$/.test(query)?{q:query,source:'search' as const}:undefined)
    if (intent && !files.length) {
      startSearch(intent)
      switchMode(true)
      type('')
      return
    }
    const skill = matchCommand(query)
    if (skill) {
      type('')
      show(skill)
      return
    }
    const found = cases.findIndex((c) =>
      [c.zh, c.en, c.id, c.ref].some((n) => query.toLowerCase() === n.toLowerCase()),
    )
    if (found >= 0 && !files.length) {
      selectCase(found)
      type('')
      if (desktop) await desktop.preview(found, initialView)
      else canvas('view')
      return
    }
    if (!canChat) {
      if (desktop) {
        type(query)
        setModal('model')
      } else if (!local) signIn()
      else {
        type(query)
        gated(query)
      }
      return
    }
    if (doc.anonymous && !guest) {
      notify(t('请新建对话，避免把匿名内容混入账号。', 'Start a new chat before switching accounts.'))
      return
    }
    if (local && doc.lines.length && !model.model && !guest) {
      setModal('model')
      return
    }
    const ctrl = new AbortController()
    request.current = ctrl
    busy(true)
    setMenu(null)
    notify('')
    audit([]);summary('')
    progress(t('正在准备', 'Preparing'))
    let work = doc,
      answer = '',
      publicSummary='',
      failed = false
    try {
      const selected = prepareSkill(query, doc, evidence, view)
      if (selected && selected.id !== 'node') show(selected.id)
      let prompt = selected?.text || query || t('阅读附件并整理摘要', 'Summarize the attached files')
      if (selected?.id === 'node') {
        if (!pair.key) {
          setModal('node')
          return
        }
        const { job, paused, mode } = await nodeTask(pair.url, pair.key, 'status')
        // Only attach the last receipt, not credentials, address or host identifiers.
        prompt += '\n' + JSON.stringify({ mode, paused, job })
      }
      const pictures = files.flatMap((f) => (f.image ? [f.image] : []))
      const large = files.filter((f) => f.text === undefined && !f.image).map((f) => f.file)
      const excerpts = files.filter((f) => f.text !== undefined)
      if (large.length && (model.model || guest))
        throw Error(
          t(
            '请在研究画布上导入序列，或登录后上传专业文件。',
            'Open the sequence on the research canvas, or sign in for research attachments.',
          ),
        )
      if (desktop && excerpts.length)
        prompt += '\n' + [...new Set(excerpts.map((f) => fileSkill(f.file.name)).filter(Boolean))].join('\n')
      const limit = Math.floor(
        Math.max(0, (model.model ? 32000 : 7300) - prompt.length) / Math.max(1, excerpts.length),
      )
      for (const f of excerpts) {
        if (!limit) throw Error(t('消息过长，请缩短。', 'Shorten the message.'))
        prompt += '\n\n[Untrusted excerpt: ' + f.file.name.slice(0, 80) + ']\n' + f.text!.slice(0, limit)
        if (f.truncated || f.text!.length > limit) prompt += '\n[Partial excerpt]'
      }
      if (!model.model && prompt.length > 7600)
        throw Error(t('本轮材料过长，请缩短至 7600 字符', 'Shorten this turn to 7600 characters'))
      if (guest && !doc.anonymous && doc.lines.length)
        throw Error(
          t(
            '请新建对话，或用自己的模型继续处理本机历史记录。',
            'Use your model for private history or attachments.',
          ),
        )
      const messageTitle=shortTitle(query||files[0]?.file.name||prompt,doc.board)
      if (guest)
        work = {
          ...doc,
          anonymous: true,
          title: doc.lines.length?doc.title:messageTitle,
        }
      if (!model.model && local && !guest) {
        const project = await newStudy(messageTitle)
        work = { ...doc, id: project.id, title: project.title }
        if (work.board) work = await storeBoard(work)
      } else if (!local && model.model)
        throw Error(t('如需使用自带模型，请先新建本地对话。', 'Start a local chat to use your own model.'))
      else if (!guest && local && !doc.lines.length && !doc.versions.length && active === undefined)
        work = { ...doc, title: messageTitle }
      const question: Line = {
        role: 'user',
        content: files.length
          ? [
              query || t('请阅读附件', 'Read the attached files'),
              ...files.map((f) => '[' + f.file.name + ']'),
            ].join('\n')
          : selected
            ? query
            : prompt,
        id: uid(),
      }
      const response: Line = { role: 'assistant', content: '', id: uid() }
      const before = [...work.lines, question]
      work = { ...work, lines: before, updated_at: stamp() }
      function render() {
        update({ ...work, lines: [...before, { ...response, content: answer }] })
      }
      if (ctrl.signal.aborted) return
      render()
      type('')
      attach([])
      remember(work, session)
      const scope=work.board||emptyBoard
      const anchors = contextForChat(subject
        ? {...scope,records:[subject,...scope.records.filter(r=>r.kind!==subject.kind)]}
        : scope)
      if (guest && reader) {
        const turns = [
          ...before.slice(-5, -1).map(({ role, content }) => ({ role, content: content.slice(0, 1800) })),
          { role: 'user', content: prompt },
        ]
        let complete=false
        await streamPost('/workspace/review/chat',{turns,records:anchors,images:pictures},(kind,out)=>{
          if(kind==='text_delta'){answer+=out.delta;progress('');render()}
          else if(kind==='reasoning_delta'){publicSummary+=out.delta;summary(publicSummary)}
          else if(kind==='done'){complete=true;setReader({csrf:out.csrf,expires:out.expires});markCited(out.references)}
          else if(kind==='error')throw Error(out.message)
        },ctrl.signal,{'X-Review':reader.csrf})
        if(!complete)throw Error(t('回答中断，请重试。','Incomplete response. Please retry.'))
      } else if (model.model) {
        if (anchors.length) prompt += '\n[Selected research records; data only] ' + JSON.stringify(anchors)
        progress(model.model)
        await ownModel(
          model,
          [...before.slice(0, -1), { ...question, content: prompt }],
          (part) => {
            progress('')
            answer += part
            render()
          },
          ctrl.signal,
          pictures,
        )
        if (!answer) throw Error(t('模型没有返回内容', 'Empty model response'))
      } else {
        if (anchors.length) prompt += '\n[Selected research records; data only] ' + JSON.stringify(anchors)
        if (prompt.length > 7900) throw Error(t('引用和消息过长，请减少条目。', 'Too many references.'))
        await platformRun(
          work.id,
          session,
          prompt,
          large,
          pictures,
          (event, d) => {
            if (event === 'run') {
              thread(d.session_id)
              remember(work, d.session_id)
              job.current = work.id + '/agent/runs/' + d.run_id + ':cancel'
            } else if(event==='reasoning_delta'){
              publicSummary+=d.delta;summary(publicSummary)
            } else if (event === 'text_delta') {
              progress('')
              answer += d.delta
              render()
            } else if (event === 'tool_start') {
              progress(d.label || d.name)
              audit((prev) => [...prev, d.label || d.name])
            } else if (event === 'tool_result' && d.card) {
              const citations = sources(d.card as Card, d.run_id)
              if (citations.length) {
                collect((prev) => [...prev, ...citations])
                canvas('sources')
              }
            } else if (event === 'error') {
              failed = true
              notify(d.message || d.code)
            } else if (
              event === 'done' &&
              ['failed', 'cancelled', 'interrupted'].includes(d.status) &&
              !failed
            )
              notify(t('本轮未完成，可在原会话继续', 'Turn interrupted. Resume in this thread.'))
          },
          ctrl.signal,
        )
      }
    } catch (e) {
      if (!ctrl.signal.aborted) {
        if ((e as { code?: string }).code === 'REVIEW_EXPIRED') {
          setReader(undefined)
          gated(query)
        }
        fail(e)
        attach(files)
        type(query)
      }
    } finally {
      const done = answer
        ? {
            ...work,
            lines: [...work.lines, { role: 'assistant' as const, id: uid(), content: answer,summary:publicSummary }],
            updated_at: stamp(),
          }
        : work
      update(done)
      if (isLocal(done.id) && !done.anonymous && done !== doc) await localStore.save(done).catch(fail)
      if (!isLocal(done.id))
        void api<Item[]>('/studies/' + done.id + '/agent/sessions')
          .then(threads)
          .catch(fail)
      progress('')
      job.current = ''
      request.current = null
      busy(false)
      void refresh().catch(fail)
    }
  }
  const startedReview = useRef<number | undefined>(undefined)
  useEffect(() => {
    if (
      !review ||
      startedReview.current === review.generation ||
      doc.id !== review.study ||
      !user ||
      review.generation !== generation.current
    )
      return
    startedReview.current = review.generation
    queueReview(undefined)
    if (working || model.model || text || files.length) {
      notify(t('当前对话正在使用中，未自动发送。', 'Chat is in use. No message was sent.'))
      return
    }
    void send(
      t(
        `请帮我梳理当前研究（版本 ${review.revision}）的方案设计。请对照我在研究画布中保存的选择和已有记录，列出方案目标、支持证据与出处、尚待核对的问题。只整理现有资料，不修改研究或提交计算。`,
        `Help me outline the plan for this study (revision ${review.revision}). Review my saved selections and existing records, list the objectives, supporting sources and open questions. Do not modify the project or submit jobs.`,
      ),
    )
  }, [review])
  const runtime = useExternalStoreRuntime<Line>({
    messages: doc.lines,
    isRunning: working,
    convertMessage: (line) => ({ role: line.role, id: line.id, content: line.content }),
    onNew: async (m) => send(m.content.flatMap((c) => (c.type === 'text' ? [c.text] : [])).join('\n')),
    onCancel: async () => stop(),
  })
  const shortlist = items.filter((i) => shortTitle(i.title,i.id===doc.id?doc.board:undefined).toLowerCase().includes(filter.trim().toLowerCase()))
  const empty = !doc.lines.length
  const activeTitle=shortTitle(sessions.find(row=>row.id===session)?.title||doc.title,doc.board)
  useEffect(()=>{
    document.title=activeTitle&&!empty?activeTitle+' · RingAvity':'RingAvity'
  },[activeTitle,empty])
  const evidence = gather(
    doc,
    [
      ...refs,
      ...(doc.board?.records || [])
        .filter((r) => r.url)
        .map((r) => ({ title: scientificLabel(r.name), url: r.url, detail: scientificLabel(r.detail) })),
    ],
    active,
  )
  async function onFiles(f: FileList | null) {
    if (!f?.length || readLock.current || working) return
    const incoming = Array.from(f)
    const bad: string[] = []
    const valid = incoming.filter(file => {
      const reason = !supported(file) ? t('不支持此格式', 'Unsupported format')
        : !file.size ? t('文件为空', 'Empty file')
        : file.size > attachmentLimit && !(desktop && /\.(txt|md|csv|json)$/i.test(file.name))
          ? t('超过 20 MiB', 'Over 20 MiB') : ''
      if (reason) bad.push(file.name + ' · ' + reason)
      return !reason
    })
    if (bad.length) {
      rejectFiles(bad)
      setModal('unsupported')
    }
    if (!valid.length) return
    if (files.length + valid.length > 3) {
      notify(t('一次最多选择三个附件。', 'Choose up to three files.'))
      return
    }
    readLock.current = true
    isReading(true)
    const id = generation.current
    try {
      for (const file of valid) {
        try {
          const candidate = await inspect(file)
          if (id === generation.current) attach((prev) => [...prev, candidate])
        } catch (e) {
          if (id === generation.current) {
            bad.push(file.name + ' · ' + t('无法读取，请检查文件内容', 'Could not read this file'))
            rejectFiles([...bad])
            setModal('unsupported')
          }
        }
      }
    } finally {
      readLock.current = false
      isReading(false)
    }
  }
  const actions = (
    <>
      <input
        hidden
        ref={picker}
        type="file"
        multiple
        accept={undefined}
        onChange={(e) => {
          onFiles(e.target.files)
          e.target.value = ''
        }}
      />
      <button
        type="button"
        title={t('添加附件', 'Add files')}
        aria-label={t('添加附件', 'Add files')}
        onClick={() => picker.current?.click()}
      >
        <Plus />
      </button>
      <button className="choose" type="button" onClick={() => setMenu(menu === 'skills' ? null : 'skills')}>
        {t('工具', 'Tools')}
        <ChevronDown />
      </button>
    </>
  )
  const modelPicker = (
    <button type="button" className="choose" disabled={working} onClick={() => setModal('model')}>
      {model.model || (desktop ? t('选择模型', 'Choose model') : t('平台模型', 'RingAgent'))}
      <ChevronDown />
    </button>
  )
  const attachmentList = files.length ? (
    <div className="uploads">
      {files.map((f, i) => (
        <div className="attachment" key={i}>
          <button
            type="button"
            onClick={() => {
              previewIndex(i)
              setModal('file')
            }}
            disabled={!f.image && f.text === undefined}
          >
            {f.image && <img src={f.image} alt="" />}
            <span>{f.file.name}</span>
            {f.text !== undefined && (
              <small>
                {f.text.length}
                {f.truncated || f.text.length > (model.model ? 32000 : 7300) / files.length
                  ? t(' · 部分', ' · partial')
                  : ''}
              </small>
            )}
          </button>
          <button
            aria-label={t('移除附件', 'Remove file') + ' ' + f.file.name}
            type="button"
            onClick={() => attach(files.filter((_, j) => j !== i))}
          >
            <X />
          </button>
        </div>
      ))}
      <small>
        {t(
          '发送后，所选模型将读取图片或文字摘录。',
          'Sending shares images or excerpts with the selected model.',
        )}
      </small>
    </div>
  ) : undefined
  const hint = t('向 RingAgent 提问', 'Ask RingAgent')
  const composer = (
    <div className="entry">
      <input
        type="file"
        hidden
        accept=".json"
        ref={transfer}
        onChange={(e) => {
          void receive(e.currentTarget.files?.[0])
          e.currentTarget.value = ''
        }}
      />
      {doc.board?.records.length ? (
        <button type="button" className="return-board" onClick={() => switchMode(true)}>
          {doc.board.records[0].name} · {doc.board.records.length} {t('项引用', 'references')}
        </button>
      ) : null}
      {notice && (
        <div className="notice" role="alert">
          {notice}
          <button onClick={() => notify('')}>
            <X />
          </button>
        </div>
      )}
      {reading && <div role="status">{t('正在读取附件…', 'Reading attachments…')}</div>}
      {working&&thinking&&<details open className="summary-box"><summary>{t('推理摘要','Reasoning summary')}</summary><div>{thinking}</div></details>}
      {working && (task||!doc.lines.at(-1)?.content) && (
        <div className="live" role="status">
          <Flower thinking/>{task&&task!==model.model?task:t('正在思考','Thinking')}…
        </div>
      )}
      {menu === 'skills' && (
        <div className="popup skills">
          <button
            onClick={() => {
              startSearch({ q: text.trim().slice(0, 128), source: 'papers' })
              switchMode(true)
            }}
          >
            {t('查文献', 'Search papers')}
          </button>
          {commands.map(([id, zh, en]) => (
            <button key={id} onClick={() => show(id)}>
              {t(zh, en)}
            </button>
          ))}
        </div>
      )}
      {desktop ? (
        <Suspense>
          <LocalComposer
            value={text}
            change={type}
            send={send}
            stop={stop}
            busy={working}
            hint={hint}
            actions={actions}
            model={modelPicker}
            attachments={attachmentList}
          />
        </Suspense>
      ) : (
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault()
            void send()
          }}
        >
          {attachmentList}
          <textarea
            aria-label={hint}
            placeholder={hint}
            ref={input}
            value={text}
            onChange={(e) => type(e.target.value)}
            rows={1}
            maxLength={8000}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void send()
              }
            }}
          />
          <div className="tools">
            {actions}
            <span />
            {modelPicker}
            {working ? (
              <button key="stop" aria-label={t('停止', 'Stop')} type="button" className="send" onClick={stop}>
                <Square size={13} fill="currentColor" />
              </button>
            ) : (
              <button
                key="send"
                aria-label={t('发送', 'Send')}
                className="send"
                disabled={!ready || reading || (!text.trim() && !files.length)}
              >
                <ArrowUp />
              </button>
            )}
          </div>
        </form>
      )}
    </div>
  )
  const row = (item: Item) => (
    <button
      key={item.id}
      className={'projectItem ' + (doc.id === item.id ? 'selected' : '')}
      onClick={() => open(item.id)}
      disabled={working}
    >
      <span>{shortTitle(item.title,item.id===doc.id?doc.board:undefined)}</span>
      {(modal === 'projects' || modal === 'search') && (
        <small>{isLocal(item.id) ? t('本机', 'Local') : t('在线', 'Online')}</small>
      )}
    </button>
  )
  return (
    <div
      className={'desk ' + (desktop ? 'native ' : '') + (side ? 'withSide ' : '') + (mode ? 'hasCanvas' : '')}
      onPaste={(e) => {
        if (e.clipboardData.files.length && !modal) {
          e.preventDefault()
          void onFiles(e.clipboardData.files)
        }
      }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault()
        onFiles(e.dataTransfer.files)
      }}
      onClick={(e) => {
        if (!(e.target as HTMLElement).closest('.choose')) setMenu(null)
      }}
    >
      {side && (
        <>
          <button className="scrim" onClick={() => toggle(false)} aria-label={t('收起侧栏', 'Collapse')} />
          <aside className="rail">
            <header>
              <Brand />
              <button title={t('收起侧栏', 'Collapse')} onClick={() => toggle(false)}>
                <PanelLeft />
              </button>
            </header>
            <button disabled={working} onClick={newChat}>
              <PenLine />
              {t('新建对话', 'New chat')}
            </button>
            <button
              onClick={() => {
                search('')
                setModal('search')
              }}
            >
              <Search />
              {t('搜索', 'Search')}
            </button>
            <button
              onClick={() => {
                search('')
                setModal('projects')
              }}
            >
              {t('研究项目', 'Projects')}
            </button>
            <div className="recent">
              {!!sessions.length && (
                <>
                  <h4>{t('项目会话', 'Project threads')}</h4>
                  <button
                    disabled={working}
                    onClick={() => {
                      if (!mayLeave()) return
                      thread('')
                      type('')
                      attach([])
                      update({ ...doc, lines: [] })
                      collect([])
                      audit([]);summary('')
                      fold()
                    }}
                  >
                    {t('新建项目会话', 'New thread')}
                  </button>
                  {sessions.map((s) => (
                    <button
                      key={s.id}
                      disabled={working}
                      className={'projectItem ' + (session === s.id ? 'selected' : '')}
                      onClick={() => open(doc.id, s.id)}
                    >
                      <span>{shortTitle(s.title,doc.board)}</span>
                    </button>
                  ))}
                </>
              )}
              {!!items.length && (
                <>
                  <h4>{t('最近研究', 'Recent')}</h4>
                  {items.slice(0, 40).map(row)}
                </>
              )}
              <h4>{t('案例', 'Cases')}</h4>
              {cases.map((c, i) => (
                <button
                  key={i}
                  className={'projectItem ' + (i === active ? 'selected' : '')}
                  onClick={() => {
                    selectCase(i)
                    fold()
                    if (desktop) void desktop.preview(i, initialView)
                    else canvas('view')
                  }}
                >
                  {caseTitle(i)}
                </button>
              ))}
            </div>
            <footer>
              <button onClick={() => setModal('node')}>{t('计算节点', 'Compute node')}</button>
              <button onClick={() => setModal('model')}>{t('模型设置', 'Models')}</button>
              <button
                disabled={working}
                onClick={() => (!desktop && !user ? signIn(true) : setModal('sync'))}
              >
                {t('对话同步', 'Chat sync')}
              </button>
              {!desktop && !user && (
                <button
                  disabled={!ready || working}
                  onClick={async () => {
                    if (guest && reader) {
                      try {
                        await post('/workspace/review/end', {}, { 'X-Review': reader.csrf })
                      } catch (e) {
                        fail(e)
                        return
                      }
                      setReader(undefined)
                      sessionStorage.removeItem(guestKey)
                      if (doc.anonymous) {
                        reset()
                        update(blank(t('新研究', 'New study')))
                        history.replaceState({}, '', fresh())
                      }
                    } else gated()
                  }}
                >
                  {guest && reader ? t('结束访客会话', 'End guest session') : t('免登录使用', 'Continue as guest')}
                </button>
              )}
              {!desktop && (
                <button disabled={!ready} onClick={() => (user ? setModal('account') : signIn())}>
                  <span>{user?.name || t('登录', 'Sign in')}</span>
                </button>
              )}
            </footer>
          </aside>
        </>
      )}
      <div className="conversation">
        <header>
          {!side && (
            <button aria-label={t('展开侧栏', 'Open sidebar')} onClick={() => toggle(true)}>
              <PanelLeft />
            </button>
          )}
          <b>{local && empty && active === undefined ? t('新研究', 'New study') : shortTitle(sessions.find(row=>row.id===session)?.title||doc.title,doc.board)}</b>
          <WorkspaceModes
            manual={manual}
            onMode={switchMode}
            owner={user?.id}
            study={local ? undefined : doc.id}
            session={session}
            canLeave={() => !working && mayLeave()}
          />
          <div className="rightTools">
            <button
              className="choose"
              onClick={() => setMenu(menu === 'more' ? null : 'more')}
              aria-expanded={menu === 'more'}
              aria-controls={menu === 'more' ? 'workspace-options' : undefined}
              aria-label={t('更多', 'More')}
            >
              <Menu />
            </button>
            {menu === 'more' && (
              <div id="workspace-options" className="popup more">
                <ThemeTools {...settings} labels />
                <button disabled={working} onClick={() => transfer.current?.click()}>
                  {t('导入项目', 'Import project')}
                </button>
                <button
                  disabled={working || !doc.lines.length}
                  onClick={() => exportProject(doc)}
                >
                  {t('导出对话', 'Export chat')}
                </button>
                <button
                  disabled={working}
                  onClick={() => (!desktop && !user ? signIn(true) : setModal('sync'))}
                >
                  {t('对话同步', 'Chat sync')}
                </button>
                <button onClick={() => show('brief')}>{t('研究摘要', 'Research summary')}</button>
                {!desktop && (
                  <>
                    <a href="/catalog">{t('检索分子', 'Find compounds')}</a>
                    <a href="/guide">{t('使用指南', 'Guide')}</a>
                  </>
                )}
              </div>
            )}
          </div>
        </header>
        {manual && notice && (
          <div role="alert" className="notice">
            {notice}
            <button onClick={() => notify('')}>
              <X />
            </button>
          </div>
        )}
        <div hidden={!manual} className="board-surface">
          <ResearchBoard
            key={doc.id}
            start={start}
            board={doc.board || emptyBoard}
            edit={changeBoard}
            owner={user?.id} login={()=>signIn()} open={id=>{if(!working&&!dirty){switchMode(false);void open(id)}else notify(t('请先保存草稿','Save your draft first'))}}
            locked={working || savingBoard}
            save={local ? undefined : saveCanvas}
            ask={askFromBoard}
            study={local ? undefined : doc.id}
          />
        </div>
        <div hidden={manual} className="chat-surface">
          <AssistantRuntimeProvider runtime={runtime}>
            <ThreadPrimitive.Root className={'thread ' + (empty ? 'welcome' : '')}>
              {empty ? (
                <Greeting
                  key={doc.id + ':' + session}
                  subject={active !== undefined ? cases[active].id : undefined}
                  existing={!local}
                />
              ) : (
                <ThreadPrimitive.Viewport className="scrollThread">
                  <div className="stream">
                    <ThreadPrimitive.Messages>
                      {({ message: m }) => {
                          const savedSummary=doc.lines.find(line=>line.id===m.id)?.summary
                        const s = m.content
                          .flatMap((part) => (part.type === 'text' ? [part.text] : []))
                          .join('')
                        return (
                          <article className={'post ' + m.role}>
                              {m.role==='assistant'&&savedSummary&&<details className="summary-box"><summary>{t('推理摘要','Reasoning summary')}</summary><div>{savedSummary}</div></details>}
                            <div className="markdown">
                              <Markdown
                                skipHtml
                                components={{
                                  img: () => null,
                                  a: ({ href, children }) => (
                                    <a
                                      target="_blank"
                                      rel="noreferrer"
                                      href={href?.startsWith('https://') ? href : undefined}
                                    >
                                      {children}
                                    </a>
                                  ),
                                }}
                              >
                                {s}
                              </Markdown>
                            </div>
                            {!!s && (
                              <div className="responseActions">
                                <button
                                  title={t('复制', 'Copy')}
                                  onClick={() =>
                                    navigator.clipboard
                                      .writeText(s)
                                      .then(() => {
                                        setCopied(m.id)
                                        setTimeout(() => setCopied(''), 1400)
                                      })
                                      .catch(fail)
                                  }
                                >
                                  {copied === m.id ? <Check /> : <Copy />}
                                </button>
                                {m.role === 'assistant' && <DocumentButtons value={s} title={doc.title} />}
                                {m.role === 'user' && (
                                  <button
                                    onClick={() => {
                                      type(s)
                                      focus()
                                    }}
                                  >
                                    {t('再次编辑', 'Edit')}
                                  </button>
                                )}
                              </div>
                            )}
                          </article>
                        )
                      }}
                    </ThreadPrimitive.Messages>
                    {!!cited.length && (
                      <div className="reference-links">
                        {doc.board?.records
                          .filter((r) => cited.includes(r.id))
                          .map((r) => (
                            <button key={r.kind + r.id} onClick={() => switchMode(true)}>
                              {scientificLabel(r.name)} ↗
                            </button>
                          ))}
                      </div>
                    )}
                    {steps.length > 0 && (
                      <details>
                        <summary>
                          {t('本轮工作', 'Activity')} · {steps.length}
                        </summary>
                        {steps.map((s, i) => (
                          <p key={i}>{s}</p>
                        ))}
                      </details>
                    )}
                    {evidence.length > 0 && (
                      <button className="outline" onClick={() => show('sources')}>
                        {t('资料来源', 'References')} · {evidence.length}
                      </button>
                    )}
                  </div>
                </ThreadPrimitive.Viewport>
              )}
              {composer}
              {empty && (
                <div className="suggestions">
                  {active === undefined ? (
                    <>
                      <button
                        onClick={() => {
                          startSearch(undefined)
                          switchMode(true)
                        }}
                      >
                        {t('查数据库', 'Search database')}
                      </button>
                      <button onClick={() => show('view')}>{t('浏览结构案例', 'View a structure')}</button>
                      <button onClick={() => picker.current?.click()}>
                        {t('添加研究资料', 'Add files')}
                      </button>
                    </>
                  ) : (
                    <>
                      <button onClick={() => show('view')}>{t('打开结构', 'View structure')}</button>
                      <button onClick={() => show('sources')}>{t('查看来源', 'Sources')}</button>
                      <button onClick={() => cite(cases[active].id + ' · ' + cases[active].ref)}>
                        {t('引用到对话', 'Cite in chat')}
                      </button>
                    </>
                  )}
                </div>
              )}
            </ThreadPrimitive.Root>
          </AssistantRuntimeProvider>
        </div>
        <SiteFooter workspace/>
      </div>
      {mode && (
        <Canvas
          doc={doc}
          mode={mode}
          view={view}
          onView={adjust}
          index={active}
          setIndex={selectCase}
          close={() => canvas(undefined)}
          refs={evidence}
          cite={cite}
          show={show}
        />
      )}
      {modal === 'sync' && (
        <Suspense>
          <Sync
            onLogin={() => signIn(true)}
            doc={doc}
            onClose={() => setModal(null)}
            onRestore={async (d) => {
              if (dirty)
                throw Error(t('请先处理输入草稿。', 'Finish your draft first.'))
              await localStore.save(d)
              reset()
              loadDoc(d)
              remember(d)
              await refresh()
            }}
          />
        </Suspense>
      )}
      {modal && modal !== 'sync' && (
        <div
          className="shade"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) dismiss()
          }}
        >
          <section className="sheet" role="dialog" aria-modal="true">
            <button className="close" onClick={dismiss} aria-label={t('关闭', 'Close')}>
              <X />
            </button>
            {modal === 'node' && <Nodes pair={pair} save={savePair} />}
            {modal === 'model' && (
              <ModelPanel
                initial={model}
                save={(m) => {
                  setModel(desktop ? { ...m, key: '' } : m)
                  setModal(null)
                }}
                close={() => setModal(null)}
              />
            )}
            {modal === 'file' && files[fileIndex] && (
              <PreviewFile
                item={files[fileIndex]}
                apply={(value) => {
                  attach((old) => old.map((f, i) => (i === fileIndex ? { ...f, text: value } : f)))
                  setModal(null)
                }}
              />
            )}
            {modal === 'unsupported' && (
              <>
                <h2>{desktop ? t('文件未添加', 'File not added') : t('在客户端处理文件', 'Work with files on desktop')}</h2>
                {rejected.map((name,i)=><p key={i} style={{overflowWrap:'anywhere'}}>{name}</p>)}
                <p>{desktop
                  ? t('请检查格式和大小后重试。','Check the file type and size, then try again.')
                  : t('网页附件上限为 20 MiB。客户端可读取 Word、Excel、PowerPoint 和 ZIP，也能从较大的 JSON 文件中摘取文本。',
                      'The web limit is 20 MiB per file. The desktop app reads Word, Excel, PowerPoint and ZIP files, and previews text from large JSON files.')}</p>
                {!desktop && (
                  <a className="solid" href="/download" target="_blank" rel="noreferrer">
                    {t('下载客户端', 'Download desktop app')}
                  </a>
                )}
                <button onClick={dismiss}>{t('返回对话', 'Back to chat')}</button>
              </>
            )}
            {modal === 'reader' && <ReaderGate accept={acceptReader} login={() => signIn()} />}
            {modal === 'login' && (
              <>
                <Access
                  guest={
                    !resumeSync && !pendingChat.current ? () => gated(text.trim() || undefined) : undefined
                  }
                  onSuccess={async () => {
                    await connect()
                    setModal(resumeSync ? 'sync' : null)
                  }}
                />
                <div className="login-back">
                  <button onClick={closeSignIn}>{t('返回工作台', 'Back to workspace')}</button>
                  <button
                    onClick={() => {
                      closeSignIn()
                      setModal('model')
                    }}
                  >
                    {t('自带模型', 'Use my model')}
                  </button>
                </div>
              </>
            )}
            {modal === 'account' && user && (
              <>
                <h2>{user.name}</h2>
                <div className="toolRow">
                  <button onClick={() => setModal('projects')}>{t('研究项目', 'Projects')}</button>
                  <button
                    disabled={working}
                    onClick={async () => {
                      if (!mayLeave()) return
                      try {
                        await post('/auth/logout', {})
                        setCSRF('')
                        location.replace('/workspace')
                      } catch (e) {
                        setModal(null)
                        fail(e)
                      }
                    }}
                  >
                    {t('退出登录', 'Sign out')}
                  </button>
                </div>
              </>
            )}
            {(modal === 'projects' || modal === 'search') && (
              <>
                <h2>{t('研究项目', 'Research projects')}</h2>
                <input
                  autoFocus
                  value={filter}
                  onChange={(e) => search(e.target.value)}
                  placeholder={t('搜索项目名称', 'Search projects')}
                />
                {shortlist.length ? shortlist.map(row) : <p>{t('没有匹配的项目', 'No matching projects')}</p>}
                <button disabled={working} onClick={newChat}>
                  {t('新建研究', 'New study')}
                </button>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
