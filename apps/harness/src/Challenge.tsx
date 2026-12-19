import { useEffect, useState, useRef } from 'react'
import { useText } from './i18n'
type Widget = {
  render: (element: HTMLElement, options: Record<string, unknown>) => string
  remove: (id: string) => void
}
const turnstileScript = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
let loading: Promise<Widget> | undefined

function loadWidget() {
  const get = () => (window as Window & { turnstile?: Widget }).turnstile
  const ready = get()
  if (ready) return Promise.resolve(ready)
  if (!loading)
    loading = new Promise<Widget>((resolve, reject) => {
      const script = document.createElement('script')
      function fail() {
        clearTimeout(timer)
        script.remove()
        loading = undefined
        reject(new Error('Turnstile unavailable'))
      }
      const timer = window.setTimeout(fail, 12000)
      script.src = turnstileScript
      script.onerror = fail
      script.onload = () => {
        clearTimeout(timer)
        const widget = get()
        if (widget) resolve(widget)
        else fail()
      }
      document.head.appendChild(script)
    })
  return loading
}

export function Challenge({
  account,
  onProof,
}: {
  account: { sitekey: string; action: string }
  onProof: (token: string) => void
}) {
  const t = useText()
  const [failed, setFailed] = useState(false)
  const [count, setCount] = useState(0)
  const root = useRef<HTMLDivElement>(null)
  const { sitekey, action } = account
  const lang = t('zh-CN', 'en')
  useEffect(() => {
    onProof('')
    if (!sitekey) return
    let active = true,
      widget: Widget | undefined,
      id: string | undefined
    const invalid = () => {
      if (active) {
        onProof('')
        setFailed(true)
      }
      return true
    }
    void loadWidget()
      .then((instance) => {
        if (!active || !root.current) return
        widget = instance
        id = instance.render(root.current, {
          sitekey,
          action,
          theme: document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light',
          language: lang,
          size: root.current.clientWidth < 300 ? 'compact' : 'normal',
          callback: (proof: string) => {
            if (active) {
              setFailed(false)
              onProof(proof)
            }
          },
          'expired-callback': invalid,
          'error-callback': invalid,
          'timeout-callback': invalid,
        })
      })
      .catch(invalid)
    return () => {
      active = false
      if (widget && id !== undefined) widget.remove(id)
    }
  }, [sitekey, action, count, onProof, lang])
  if (!sitekey)
    return (
      <p>
        {t(
          '未配置设备验证，网页登录后仍可同步。',
          'Device verification is not configured. Browser sync is available.',
        )}
      </p>
    )
  return (
    <>
      <div ref={root} aria-label={t('人机验证', 'Human verification')} />
      {failed && (
        <button
          type="button"
          onClick={() => {
            setFailed(false)
            setCount((n) => n + 1)
          }}
        >
          {t('重试人机验证', 'Retry verification')}
        </button>
      )}
    </>
  )
}
