import { useText } from './i18n'
import { chatUrl, manualUrl, leavingChat } from './workspaceLinks'
import './WorkspaceModes.css'

export default function WorkspaceModes({
  manual,
  owner,
  study,
  session,
  canLeave,
  onMode,
}: {
  manual?: boolean
  owner?: string
  study?: string
  session?: string
  onMode?: (manual: boolean) => void
  canLeave?: () => boolean
}) {
  const t = useText()
  const chat = 'RingAgent'
  const tools = t('研究画布', 'Research')
  if (onMode)
    return (
      <div className="workspace-modes" role="group" aria-label={t('工作方式', 'Workspace mode')}>
        <button type="button" aria-pressed={!manual} onClick={() => onMode(false)}>
          {chat}
        </button>
        <button type="button" aria-pressed={!!manual} onClick={() => onMode(true)}>
          {tools}
        </button>
      </div>
    )
  return (
    <div className="workspace-modes" role="group" aria-label={t('工作方式', 'Workspace mode')}>
      {manual ? <a href={chatUrl(owner, study)}>{chat}</a> : <span aria-current="page">{chat}</span>}
      {manual ? (
        <span aria-current="page">{tools}</span>
      ) : (
        <a
          href={manualUrl(owner, study)}
          onClick={(e) => {
            if (canLeave && !canLeave()) {
              e.preventDefault()
              return
            }
            leavingChat(owner, study, session)
          }}
        >
          {tools}
        </a>
      )}
    </div>
  )
}
