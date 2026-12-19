import { useState } from 'react'
import { useText } from '../i18n'

const first = [
  ['你好，想从哪个研究问题开始？', 'What would you like to explore today?'],
  ['今天想查点资料，还是聊聊你的想法？', 'Look something up or talk through an idea?'],
  ['手头有想一起看的资料吗？', 'Have anything you’d like to review together?'],
  ['从一个名字、一个问题或者一份资料开始吧。', 'Start with a name, a question, or a document.'],
  ['今天有什么想弄清楚的？', 'What would you like to find out today?'],
] as const

// A local opening line, never included in project history, exports or model context.
export default function Greeting({ subject, existing }: { subject?: string; existing: boolean }) {
  const t = useText()
  const [index] = useState(() => Math.floor(Math.random() * first.length))
  const [zh, en] = first[index]
  return (
    <div className="welcomeTitle">
      {subject && <h1>{subject}</h1>}
      <article className="opening" aria-label="RingAgent" aria-live="polite">
        {subject
          ? t('想先看这个案例的出处，还是三维结构？', 'Explore the sources or view the structure?')
          : existing
            ? t('项目已打开。想先回顾哪些记录？', 'Which project records would you like to review?')
            : t(zh, en)}
      </article>
    </div>
  )
}
