import { AgentComposer } from 'codex-ui-kit'
import 'codex-ui-kit/styles.css'
import { ArrowUp, Square } from 'lucide-react'
import type { ReactNode } from 'react'
import { useText } from '../i18n'
export default function LocalComposer(p: {
  value: string
  change: (s: string) => void
  send: (s: string) => void
  stop: () => void
  busy: boolean
  hint: string
  actions: ReactNode
  model: ReactNode
  attachments?: ReactNode
}) {
  const t = useText()
  return (
    <AgentComposer
      value={p.value}
      onValueChange={p.change}
      layout="multiline"
      onSubmit={p.send}
      isRunning={p.busy}
      onStop={p.stop}
      actions={p.model}
      controls={p.actions}
      attachments={p.attachments}
      allowAttachmentOnlySubmit={!!p.attachments}
      textareaLabel={p.hint}
      placeholder={p.hint}
      submitLabel={t('发送', 'Send')}
      stopLabel={t('停止', 'Stop')}
      submitIcon={<ArrowUp />}
      stopIcon={<Square />}
    />
  )
}
