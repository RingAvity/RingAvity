import { useEffect, useRef, useState } from 'react'
import { post, type Study } from '../api'
import { useText } from '../i18n'
import {Access} from './Access'
import { guestTarget, returnPath } from '../routes'
import { Brand } from './common'
import { ThemeTools, type ThemeProps } from './Portal'

export function SignIn({
  settings,
  ready,
  signedIn,
  connect,
}: {
  settings: ThemeProps
  ready: boolean
  signedIn: boolean
  connect: () => Promise<void>
}) {
  const t = useText()
  const query = new URLSearchParams(location.search)
  const back = returnPath(query.get('returnTo'), '/')
  const after = returnPath(query.get('returnTo'))
  const [error, setError] = useState('')
  const busy = useRef(false)
  function leave() {
    sessionStorage.removeItem(guestTarget)
    location.replace(back)
  }
  useEffect(() => {
    if (!signedIn || busy.current) return
    busy.current = true
    const target =
      query.get('continue') === 'compute' && after === '/catalog' && sessionStorage.getItem(guestTarget)
    sessionStorage.removeItem(guestTarget)
    if (!target) {
      location.replace(after)
      return
    }
    void post<Study>('/studies', { compound_id: target, plant_context: 'Viridiplantae' })
      .then((study) => location.replace('/research/' + encodeURIComponent(study.id) + '/docking'))
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [signedIn])
  return (
    <div className="login-screen">
      <header>
        <Brand />
        <nav>
          <ThemeTools {...settings} />
        </nav>
      </header>
      <main className="sheet">
        {error ? (
          <p role="alert">{error}</p>
        ) : !ready || signedIn ? (
          <p role="status">{t('正在连接…', 'Connecting…')}</p>
        ) : (
          <Access onSuccess={connect} guest={()=>location.assign('/workspace?guest=1')}/>
        )}
        <div className="login-back">
          <button onClick={leave}>{back === '/' ? t('返回首页', 'Back to home') : t('返回', 'Back')}</button>
        </div>
      </main>
      <footer>
        <a href="mailto:contact@ringavity.org">contact@ringavity.org</a>
      </footer>
    </div>
  )
}
