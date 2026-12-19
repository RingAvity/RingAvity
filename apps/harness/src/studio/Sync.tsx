import { Challenge } from '../Challenge'
import { useEffect, useRef, useState } from 'react'
import { CloudDownload, CloudUpload, Link2, RefreshCw, X } from 'lucide-react'
import { api, APIError, post } from '../api'
import { useText } from '../i18n'
import { desktop, type Doc } from './common'
import { localStore } from './providers'
import './Sync.css'

type SyncProps = {
  onLogin: () => void
  onClose: () => void
  onRestore: (doc: Doc) => Promise<void>
  doc: Doc
}
type Listing = {
  id: string
  title: string
  version: number
  updated_at: string
  lines: number
}
type Account = {
  owner: string
  name: string
  docs: Listing[]
  sitekey: string
  action: string
  device: string | null
  devices: { id: string; active: number; created_at: string }[]
}
type Download = { doc: Doc; version: number; owner: string }
type Marker = { version: number; hash: string }
const base = '/workspace-sync'
const server = 'https://ringavity.org'
let deviceToken = ''

async function request<T>(path: string, body?: unknown): Promise<T> {
  if (!desktop) return body === undefined ? api<T>(base + path) : post<T>(base + path, body)
  const response = await fetch(server + '/api/v1' + base + path, {
    method: body === undefined ? 'GET' : 'POST',
    redirect: 'error',
    credentials: 'omit',
    headers: {
      ...(deviceToken ? { Authorization: 'Bearer ' + deviceToken } : {}),
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(18000),
  })
  const result = await response.json()
  if (!response.ok)
    throw new APIError(result.code || 'SYNC_FAILED', result.message || 'HTTP ' + response.status)
  return result.data as T
}

// Select the portable fields explicitly. In particular never spread project or model settings.
function portable(doc: Doc): Doc {
  return {
    id: doc.id,
    title: doc.title,
    updated_at: doc.updated_at,
    lines: doc.lines.map(({ role, content, id }) => ({ role, content, id })),
    versions: [],
    caseId: doc.caseId,
  }
}

function marker(owner: string, id: string) {
  return 'ringavity.sync.v1.' + owner + '.' + id
}

function previous(owner: string, id: string): Marker | undefined {
  try {
    return JSON.parse(localStorage.getItem(marker(owner, id)) || 'null') ?? undefined
  } catch {
    return undefined
  }
}

async function fingerprint(doc: Doc) {
  const data = new TextEncoder().encode(JSON.stringify(portable(doc)))
  const hash = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

async function remember(owner: string, doc: Doc, version: number) {
  const hash = await fingerprint(doc)
  try {
    localStorage.setItem(marker(owner, doc.id), JSON.stringify({ version, hash }))
  } catch {
    /* If storage is unavailable, protect existing cloud records with version zero. */
  }
}

const warning =
  /\b(?:sk-|cfut_|ghp_|LTAI|AKIA)[\w-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer\s+[\w._~-]{12,}|\b(?:api[_-]?key|access[_-]?key[_-]?secret|password|node[_-]?token|ringavity_session)\b[\\"'\s]*[=:][\\"'\s]*\S{6,}/i

export default function Sync({ onLogin, onClose, onRestore, doc }: SyncProps) {
  const t = useText()
  const modal = useRef<HTMLDialogElement>(null)
  const [account, setAccount] = useState<Account>()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [devices, setDevices] = useState(false)
  const [input, setInput] = useState('')
  const [code, setCode] = useState('')
  const [proof, setProof] = useState('')
  const [cycle, setCycle] = useState(0)
  const baseline = useRef<{ owner: string; version: number } | undefined>(undefined)
  const local = doc.id.startsWith('local-') && doc.lines.length > 0
  const remote = account?.docs.find((item) => item.id === doc.id)
  const conflict = !!account && !!remote && remote.version !== baseline.current?.version
  const active = useRef(false)

  async function refresh() {
    const state = await request<Account>('/state')
    if (baseline.current?.owner !== state.owner) {
      baseline.current = { owner: state.owner, version: previous(state.owner, doc.id)?.version ?? 0 }
    }
    setAccount(state)
  }
  async function run(fn: () => Promise<void>) {
    if (active.current) return
    active.current = true
    setBusy(true)
    setMessage('')
    setError('')
    try {
      await fn()
    } catch (e) {
      const err = e instanceof APIError ? e.code : ''
      if (['SYNC_EXPIRED', 'AUTH_REQUIRED'].includes(err)) {
        setAccount(undefined)
        deviceToken = ''
      }
      const msg: Record<string, string> = {
        SYNC_CODE: t('配对码无效或已过期', 'Invalid or expired pairing code'),
        SYNC_EXPIRED: t('授权已过期，请重新配对。', 'Pair again to reconnect.'),
        SYNC_CONFLICT: t(
          '云端已有新版本，请刷新后选择取回或另存。',
          'A newer version is available. Refresh to download or fork.',
        ),
        SYNC_SECRET: t(
          '请先移除对话中的密钥。',
          'Remove credentials from messages before syncing.',
        ),
        SYNC_CHALLENGE: t('请重新完成人机验证。', 'Please repeat the human verification.'),
        SYNC_SIZE: t('该项目超过 1 MiB。', 'This document exceeds 1 MiB.'),
        SYNC_QUOTA: t('已达到账号同步容量上限。', 'Your sync quota is full.'),
        AUTH_REQUIRED: t('请登录后继续。', 'Sign in to continue.'),
      }
      setError(
        msg[err] || t(e instanceof Error ? e.message : '同步未完成，请重试。', 'Sync failed. Please retry.'),
      )
    } finally {
      active.current = false
      setBusy(false)
    }
  }

  useEffect(() => {
    const opened = modal.current!
    opened.showModal()
    if (!desktop || deviceToken) void run(refresh)
    return () => opened.close()
  }, [])
  useEffect(() => {
    if (!code) return
    const timer = setTimeout(() => setCode(''), 300000)
    return () => clearTimeout(timer)
  }, [code])

  async function upload(fork: boolean) {
    if (!account) return
    const clean = portable(doc)
    if (fork) {
      clean.id = 'local-' + crypto.randomUUID()
      clean.title = clean.title.slice(0, 138) + t(' · 副本', ' · Copy')
    }
    if (warning.test(JSON.stringify(clean))) throw new APIError('SYNC_SECRET', '')
    const expected = fork ? 0 : (baseline.current?.version ?? 0)
    const result = await request<{ version: number }>('/documents', {
      owner: account.owner,
      doc: clean,
      expected_version: expected,
    })
    if (!fork) baseline.current = { owner: account.owner, version: result.version }
    await remember(account.owner, clean, result.version)
    await refresh()
    setMessage(t('已同步至云端 · 版本 ', 'Synced · Version ') + result.version)
  }

  async function restore(item: Listing) {
    const data = await request<Download>('/documents/' + encodeURIComponent(item.id))
    if (account?.owner !== data.owner || data.doc.id !== item.id)
      throw new Error(t('当前账号已改变，请刷新。', 'Account changed. Refresh.'))
    const record = portable(data.doc)
    const stored = (await localStore.list()).some((d) => d.id === record.id)
    const current = doc.id === record.id ? doc : stored ? await localStore.read(record.id) : undefined
    if (current) {
      const hash = await fingerprint(current)
      if (hash !== previous(data.owner, item.id)?.hash && hash !== (await fingerprint(record))) {
        record.id = 'local-' + crypto.randomUUID()
        record.title = record.title.slice(0, 138) + t(' · 云端副本', ' · Cloud copy')
      }
    }
    await onRestore(record)
    if (item.id === record.id) await remember(data.owner, record, data.version)
    onClose()
  }

  async function pair() {
    try {
      const result = await request<{ code: string }>('/pair', { turnstile_token: proof })
      setCode(result.code)
      await refresh()
    } finally {
      setProof('')
      setCycle((n) => n + 1)
    }
  }
  async function exchange() {
    const normalized = input.replace(/[-\s]/g, '').toUpperCase()
    if (!/^[0-9A-F]{24}$/.test(normalized)) throw new APIError('SYNC_CODE', '')
    const result = await request<{ token: string }>('/exchange', { code: normalized })
    deviceToken = result.token
    setInput('')
    await refresh()
  }

  async function revoke(id: string) {
    await request('/disconnect', { id })
    if (desktop) {
      deviceToken = ''
      setAccount(undefined)
    } else {
      setProof('')
      setCode('')
      await refresh()
    }
  }
  const ui = devices && !desktop
  return (
    <dialog
      ref={modal}
      className="ra-sync"
      aria-labelledby="ra-sync-title"
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) onClose()
      }}
    >
      <header>
        <h2 id="ra-sync-title">{t('对话同步', 'Conversation sync')}</h2>
        <button type="button" disabled={busy} onClick={onClose} aria-label={t('关闭', 'Close')}>
          <X size={18} />
        </button>
      </header>
      <div className="ra-sync-content">
        {account ? (
          <>
            <div className="ra-sync-row">
              <strong>{account.name}</strong>
              <button
                type="button"
                disabled={busy}
                onClick={() => void run(refresh)}
                aria-label={t('刷新', 'Refresh')}
              >
                <RefreshCw size={15} />
              </button>
              {desktop ? (
                <button type="button" disabled={busy} onClick={() => void run(() => revoke(account.device!))}>
                  {t('断开配对', 'Disconnect')}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setDevices(!ui)
                    setProof('')
                    setMessage('')
                    setError('')
                  }}
                >
                  <Link2 size={15} />
                  {ui ? t('返回项目', 'Projects') : t('配对客户端', 'Pair desktop')}
                </button>
              )}
            </div>
            {ui ? (
              <>
                <p>
                  {t(
                    '完成验证后，在本地 Harness 客户端的同步窗口输入配对码。',
                    'Verify here, then enter the code in the local Harness sync window.',
                  )}
                </p>
                {code ? (
                  <>
                    <output>{code.match(/.{4}/g)?.join(' ')}</output>
                    <p>
                      {t(
                        '5 分钟内有效，仅用于你自己的客户端。',
                        'Valid for five minutes. Use only on your own desktop.',
                      )}
                    </p>
                  </>
                ) : (
                  <>
                    <Challenge key={cycle} account={account} onProof={setProof} />
                    <button
                      type="button"
                      className="ra-sync-go"
                      disabled={!proof || busy}
                      onClick={() => void run(pair)}
                    >
                      {t('生成一次性配对码', 'Create pairing code')}
                    </button>
                  </>
                )}
                {account.devices.map((d) => (
                  <div key={d.id} className="ra-sync-entry">
                    <div>
                      {d.active ? t('已配对设备', 'Paired device') : t('待配对', 'Pending')}
                      <small>{new Date(d.created_at).toLocaleString()}</small>
                    </div>
                    <button type="button" disabled={busy} onClick={() => void run(() => revoke(d.id))}>
                      {t('撤销', 'Revoke')}
                    </button>
                  </div>
                ))}
              </>
            ) : (
              <>
                {local ? (
                  <>
                    <p>
                      {t(
                        '同步当前对话，含写入消息的文件摘录。模型与节点设置留在本机。',
                        'Sync the conversation, including excerpts in messages. Settings stay local.',
                      )}
                    </p>
                    <button
                      type="button"
                      className="ra-sync-go"
                      disabled={busy}
                      onClick={() => void run(() => upload(conflict))}
                    >
                      <CloudUpload size={17} />
                      {conflict
                        ? t('另存当前对话到云端', 'Upload as a new copy')
                        : t('同步当前对话', 'Upload this conversation')}
                    </button>
                    {conflict && (
                      <p>
                        {t(
                          '云端有不同版本，当前内容将另存为副本。',
                          'A different version exists. Upload creates a new copy.',
                        )}
                      </p>
                    )}
                  </>
                ) : !desktop && !doc.id.startsWith('local-') && doc.lines.length > 0 ? (
                  <>
                    <p>
                      {t(
                        '在线会话已随账号保存。将本次对话另存一份，供已配对的客户端取回。',
                        'Save this online conversation as a separate copy for your paired client.',
                      )}
                    </p>
                    <button
                      type="button"
                      className="ra-sync-go"
                      disabled={busy}
                      onClick={() => void run(() => upload(true))}
                    >
                      {t('发送副本到已配对设备', 'Send a copy to paired devices')}
                    </button>
                  </>
                ) : (
                  <p>
                    {t(
                      '本地对话可从这里同步。在线研究对话随账号自动保存。',
                      'Local chats sync here. Online study chats are saved in your account.',
                    )}
                  </p>
                )}
                <h3>{t('从云端继续', 'Continue from cloud')}</h3>
                {account.docs.length === 0 && <p>{t('暂无已同步的对话', 'No synced conversations yet.')}</p>}
                {account.docs.map((row) => (
                  <div className="ra-sync-entry" key={row.id}>
                    <div>
                      <strong>{row.title}</strong>
                      <small>
                        {new Date(row.updated_at).toLocaleString()} · v{row.version} · {row.lines}
                        {t(' 条消息', ' messages')}
                      </small>
                    </div>
                    <button disabled={busy} onClick={() => void run(() => restore(row))} type="button">
                      <CloudDownload size={16} />
                      {t('取回', 'Open')}
                    </button>
                  </div>
                ))}
              </>
            )}
          </>
        ) : desktop ? (
          <>
            <p>
              {t(
                '在网页版「对话同步 → 配对客户端」生成一次性配对码。',
                'In the web workspace, open Conversation sync → Pair desktop to obtain a code.',
              )}
            </p>
            <a href={server + '/workspace'} rel="noreferrer" target="_blank">
              {t('打开网页版', 'Open web workspace')} ↗
            </a>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                void run(exchange)
              }}
            >
              <input
                autoComplete="off"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                aria-label={t('配对码', 'Pairing code')}
                placeholder="XXXX XXXX XXXX XXXX XXXX XXXX"
                maxLength={40}
              />
              <button type="submit" className="ra-sync-go" disabled={busy || !input.trim()}>
                {t('连接', 'Connect')}
              </button>
            </form>
          </>
        ) : (
          !busy && <button onClick={onLogin}>{t('登录 RingAvity', 'Sign in')}</button>
        )}
        {busy && <p role="status">{t('同步中…', 'Syncing…')}</p>}
        {message && <p role="status">{message}</p>}
        {error && <p role="alert">{error}</p>}
      </div>
    </dialog>
  )
}
