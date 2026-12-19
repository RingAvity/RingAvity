import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, post } from './api'
import { useText } from './i18n'
import { Challenge } from './Challenge'
import './EmailLogin.css'

function emailLanguage() {
  return (
    (navigator.languages || [navigator.language])
      .map((v) => v.toLowerCase().split('-')[0])
      .find((v) => v === 'zh' || v === 'en') || 'en'
  )
}

export default function EmailLogin({ onSuccess }: { onSuccess: () => Promise<void> }) {
  const t = useText()
  const config = useQuery({
    queryKey: ['email-auth-config'],
    queryFn: () => api<{ enabled: boolean; sitekey: string }>('/auth/email/config'),
    retry: false,
    staleTime: 60000,
  })
  const [mode, setMode] = useState<'address' | 'code' | 'verified'>('address'),
    [address, setAddress] = useState(''),
    [code, setCode] = useState(''),
    [token, setToken] = useState('')
  const [sending, setSending] = useState(false),
    [error, setError] = useState<unknown>(),
    [cycle, setCycle] = useState(0)
  const [retryAt, setRetryAt] = useState(0),
    [expiresAt, setExpiresAt] = useState(0),
    [clock, setClock] = useState(Date.now())
  const running = useRef(false)
  const sitekey = config.data?.enabled && config.data.sitekey
  const cooldown = Math.max(0, Math.ceil((retryAt - clock) / 1000))
  const expired = mode === 'code' && expiresAt > 0 && clock >= expiresAt
  useEffect(() => {
    if (clock >= Math.max(retryAt, expiresAt)) return
    const timer = window.setTimeout(() => setClock(Date.now()), 1000)
    return () => clearTimeout(timer)
  }, [clock, retryAt, expiresAt])
  async function send(event: FormEvent) {
    event.preventDefault()
    if (!token || running.current || cooldown || !sitekey) return
    running.current = true
    setSending(true)
    setError(undefined)
    try {
      const result = await post<{ expires_in: number; resend_after: number }>('/auth/email/request', {
        email: address.trim(),
        turnstile_token: token,
        language: emailLanguage(),
      })
      const stamp = Date.now()
      setClock(stamp)
      setRetryAt(stamp + result.resend_after * 1000)
      setExpiresAt(stamp + result.expires_in * 1000)
      setCode('')
      setMode('code')
    } catch (e) {
      setError(e)
      setCycle((v) => v + 1)
    } finally {
      setToken('')
      running.current = false
      setSending(false)
    }
  }
  async function verify(event: FormEvent) {
    event.preventDefault()
    if (running.current || expired || !/^\d{6}$/.test(code)) return
    running.current = true
    setSending(true)
    setError(undefined)
    try {
      if (mode !== 'verified') {
        await post('/auth/email/verify', { code })
        setMode('verified')
      }
      await onSuccess()
    } catch (e) {
      setError(e)
    } finally {
      running.current = false
      setSending(false)
    }
  }
  return (
    <section className="email-login" aria-label={t('邮箱登录', 'Email sign-in')}>
      <h2>{mode === 'code' ? t('输入验证码', 'Enter the code') : t('邮箱登录', 'Sign in with email')}</h2>
      {!!error && <p role="alert">{error instanceof Error ? error.message : String(error)}</p>}
      {mode === 'address' ? (
        <form onSubmit={send}>
          <label>
            {t('邮箱地址', 'Email address')}
            <input
              autoFocus
              type="email"
              inputMode="email"
              autoComplete="email"
              spellCheck={false}
              required
              maxLength={254}
              disabled={sending}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
            />
          </label>
          {sitekey ? (
            <Challenge
              key={cycle}
              account={{ sitekey, action: 'ringavity_email_login' }}
              onProof={setToken}
            />
          ) : config.isFetching ? (
            <p role="status">{t('正在连接验证服务…', 'Connecting…')}</p>
          ) : (
            <div role="alert">
              <p>{t('当前环境无法发送验证码。', 'Email verification is unavailable here.')}</p>
              <button type="button" onClick={() => void config.refetch()}>
                {t('重新连接', 'Retry')}
              </button>
            </div>
          )}
          <button className="solid" type="submit" disabled={!sitekey || !token || sending || !!cooldown}>
            {sending
              ? t('发送中…', 'Sending…')
              : cooldown
                ? t(`${cooldown} 秒后可重发`, `Resend in ${cooldown}s`)
                : t('发送验证码', 'Send code')}
          </button>
        </form>
      ) : (
        <form onSubmit={verify}>
          {mode === 'code' && (
            <>
              <p>
                {t('验证码已发送至', 'Code sent to')} <strong>{address.trim()}</strong>
              </p>
              <label>
                {t('6 位验证码', '6-digit code')}
                <input
                  autoFocus
                  type="text"
                  className="email-login-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  required
                  maxLength={6}
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                />
              </label>
              {expired && <p role="status">{t('验证码已过期。', 'The code has expired.')}</p>}
            </>
          )}
          <button className="solid" type="submit" disabled={sending || expired || code.length !== 6}>
            {sending
              ? t('登录中…', 'Signing in…')
              : mode === 'verified'
                ? t('重新连接', 'Reconnect')
                : t('登录', 'Sign in')}
          </button>
          {mode === 'code' && (
            <button
              type="button"
              disabled={sending}
              onClick={() => {
                setError(undefined)
                setMode('address')
              }}
            >
              {t('更换邮箱或重新获取验证码', 'Change email or resend code')}
            </button>
          )}
        </form>
      )}
    </section>
  )
}
