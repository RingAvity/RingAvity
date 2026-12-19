import { useEffect, useRef, useState } from 'react'
import { api, post } from '../api'
import EmailLogin from '../EmailLogin'
import { Challenge } from '../Challenge'
import { useText } from '../i18n'

export type Reader = { csrf: string; expires: number }
type ChallengeInfo = { nonce?: string; question?: string; sitekey?: string; action?: string }
export function ReaderGate({ accept, login }: { accept: (value: Reader) => void; login: () => void }) {
  const t = useText()
  const [data, set] = useState<ChallengeInfo>()
  const [proof, enter] = useState('')
  const form = useRef<HTMLFormElement>(null)
  const submitting = useRef(false)
  useEffect(() => {
    if (data?.sitekey && proof && !submitting.current) form.current?.requestSubmit()
  }, [data, proof])
  const [error, fail] = useState('')
  const [busy, lock] = useState(false)
  const [cycle, revise] = useState(0)
  useEffect(() => {
    let active = true
    set(undefined)
    enter('')
    api<Reader & ChallengeInfo>('/workspace/review')
      .then((d) => {
        if (active) {
          if (d.csrf) accept(d)
          else set(d)
        }
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [cycle])
  return (
    <form ref={form}
      className="reader-form"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!data || !proof.trim() || submitting.current) return
        submitting.current = true
        lock(true)
        fail('')
        try {
          accept(await post<Reader>('/workspace/review', { proof: proof.trim(), nonce: data.nonce || '' }))
        } catch (e) {
          fail((e as Error).message)
          revise((x) => x + 1)
        } finally {
          submitting.current = false
          lock(false)
        }
      }}
    >
      <h2>{t('免登录使用 RingAgent', 'Use RingAgent without signing in')}</h2>
      <p>{t('通过人机验证后即可免费对话，消息会自动发出。','Verify to chat for free. Your message will send automatically.')}</p>
      {data?.nonce ? (
        <label>
          {t('本机验证', 'Local verification')} · {data.question} ={' '}
          <input
            required
            autoFocus
            inputMode="numeric"
            autoComplete="off"
            maxLength={3}
            value={proof}
            onChange={(e) => enter(e.target.value)}
          />
        </label>
      ) : data?.sitekey && data.action ? (
        <Challenge key={cycle} account={{ sitekey: data.sitekey, action: data.action }} onProof={enter} />
      ) : data ? (
        <p role="alert">{t('暂时无法加载验证服务。', 'Verification unavailable.')}</p>
      ) : (
        !error && <p role="status">{t('正在获取验证…', 'Loading verification…')}</p>
      )}
      {error && (
        <div role="alert">
          {error}{' '}
          <button
            type="button"
            onClick={() => {
              fail('')
              revise((n) => n + 1)
            }}
          >
            {t('重试', 'Retry')}
          </button>
        </div>
      )}
      {data?.nonce && <button type="submit" className="solid" disabled={busy || !proof.trim()}>
        {t('验证并继续', 'Verify and continue')}
      </button>}
      {busy&&<p role="status">{t('正在验证…','Verifying…')}</p>}
      <button type="button" onClick={login}>
        {t('使用账号登录', 'Sign in instead')}
      </button>
    </form>
  )
}

function University({ connect }: { connect: () => Promise<void> }) {
  const t = useText()
  const [image, set] = useState('')
  const [status, show] = useState('')
  const [error, fail] = useState('')
  const [cycle, retry] = useState(0)
  useEffect(() => {
    let active = true,
      timer = 0
    const controller = new AbortController()
    const signal = controller.signal
    set('')
    show('')
    fail('')
    async function load() {
      try {
        const data = await api<{ qr_image: string; expires_in: number }>('/auth/qr', { signal })
        if (!active) return
        if (!data.qr_image.startsWith('data:image/png;base64,'))
          throw Error(t('二维码无效', 'Invalid QR code'))
        set(data.qr_image)
        const until = Date.now() + Math.min(data.expires_in || 180, 600) * 1000
        async function poll() {
          try {
            const { status } = await api<{ status: string }>('/auth/status', { signal })
            if (!active) return
            if (status === 'success') return await connect()
            if (status === 'expired' || Date.now() >= until) throw Error(t('二维码已过期', 'QR code expired'))
            show(status)
            timer = window.setTimeout(poll, 2200)
          } catch (e) {
            if (active) fail((e as Error).message)
          }
        }
        timer = window.setTimeout(poll, 1800)
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    void load()
    return () => {
      active = false
      clearTimeout(timer)
      controller.abort()
    }
  }, [cycle])
  return (
    <section className="university">
      <h2>{t('内部登录', 'Internal login')}</h2>
      {error ? (
        <>
          <p role="alert">{error}</p>
          <button onClick={() => retry((x) => x + 1)}>{t('重新获取', 'Refresh')}</button>
        </>
      ) : (
        <>
          {image && (
            <img
              width="190"
              height="190"
              src={image}
              alt={t('福师大扫码登录', 'Fujian Normal University sign-in')}
            />
          )}
          <p>
            {!image
              ? t('正在获取二维码…', 'Loading…')
              : status === 'scanned'
                ? t('请在手机上确认', 'Confirm on your phone')
                : t('请用福Star扫码', 'Scan with FuStar')}
          </p>
        </>
      )}
    </section>
  )
}
export function Access({ onSuccess, guest }: { onSuccess: () => Promise<void>; guest?: () => void }) {
  const [internal, switchTo] = useState(false)
  const t = useText()
  return (
    <>
      {internal ? <University connect={onSuccess} /> : <EmailLogin onSuccess={onSuccess} />}
      <div className="other-login">
        {guest && (
          <button type="button" onClick={guest}>
            {t('免登录使用', 'Continue as guest')}
          </button>
        )}
        <button type="button" onClick={() => switchTo(!internal)}>
          {internal ? t('返回邮箱登录', 'Back to email') : t('内部登录', 'Internal login')}
        </button>
      </div>
    </>
  )
}
