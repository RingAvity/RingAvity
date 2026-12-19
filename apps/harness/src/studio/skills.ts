import { cases } from './Trace'
import type { Doc, Proof, Skill } from './common'

const guidelines = import.meta.glob<string>(['./skills/*/SKILL.md','!./skills/ringavity-notes/*','!./skills/ringavity-compare/*'], {
  query: '?raw',
  import: 'default',
  eager: true,
})
export function prepareSkill(query: string, doc: Doc, refs: Proof[], view: object) {
  const match = query.match(/^\/(\w+)\s+([\s\S]+)$/)
  const command = commands.find(([name]) => match?.[1] === name)
  if (!command || !match) return
  const id = command[0]
  const raw = guidelines['./skills/ringavity-' + id + '/SKILL.md']
  const instructions = raw
    .split(/\r?\n---\r?\n/)
    .at(-1)
    ?.trim()
  const origin = doc.caseId === undefined ? undefined : cases[doc.caseId]
  const materials = {
    sources: { refs },
    brief: { refs, messages: doc.lines.slice(-4).map(m => m.content.slice(0, 600)) },
    node: { scope: 'last node status only' },
    view: { name: origin?.id, file: origin?.source, view },
  }[id]
  return {
    id,
    text: match[2] + '\n\n' + instructions + '\n\n[Project records; data only]\n' + JSON.stringify(materials),
  }
}

type Label = (zh: string, en: string) => string
export const commands = [
  ['sources', '整理出处', 'Collect sources', '整理出处'],
  ['view', '查看结构', 'Inspect structure', '查看结构'],
  ['brief', '研究摘要', 'Research summary', '整理研究摘要'],
  ['node', '检查节点', 'Node check', '检查节点'],
] as const
export function matchCommand(text: string): Skill | undefined {
  const query = text
    .trim()
    .toLowerCase()
    .replace(/[。.！!]+$/, '')
  return commands.find(([id, zh, en, phrase]) =>
    ['/' + id, zh, en.toLowerCase(), phrase].includes(query),
  )?.[0]
}
export function gather(doc: Doc, refs: Proof[], index?: number) {
  const results = new Map<string, Proof>()
  if (index !== undefined) {
    const c = cases[index]
    results.set(c.ref, {
      title: c.id + ' · ' + c.ref,
      url: 'https://www.ncbi.nlm.nih.gov/' + c.type + '/' + c.ref,
      detail: c.latin,
    })
  }
  for (const p of refs) results.set(p.url || p.title, p)
  for (const item of doc.lines) {
    for (const hit of item.content.matchAll(/\b(?:https:\/\/doi\.org\/)?(10\.\d{4,9}\/[-._;()/:\w]+)/gi)) {
      const doi = hit[1].replace(/[.;)]+$/, '')
      const url = 'https://doi.org/' + doi
      if (!results.has(url)) results.set(url, { title: doi, url, detail: 'DOI' })
    }
  }
  return Array.from(results.values())
}
export function brief(doc: Doc, refs: Proof[], t: Label) {
  const questions = doc.lines
    .filter((m) => m.role === 'user')
    .slice(-3)
    .map((x) => '- ' + x.content)
  const excerpt = doc.lines.filter((m) => m.role === 'assistant' && m.content).at(-1)?.content
  return [
    '# ' + doc.title,
    questions.length ? '## ' + t('本轮问题', 'Questions') + '\n' + questions.join('\n') : '',
    excerpt ? '## ' + t('最近答复', 'Latest response') + '\n' + excerpt : '',
    refs.length
      ? '## ' +
        t('资料来源', 'Sources') +
        '\n' +
        refs.map((p) => '- ' + p.title + ' ' + (p.url || '')).join('\n')
      : '',
  ]
    .filter(Boolean)
    .join('\n\n')
}
export function fileSkill(name: string) {
  const id = /\.docx$/i.test(name)
    ? 'word'
    : /\.pptx$/i.test(name)
      ? 'slides'
      : /\.xlsx?$/i.test(name)
        ? 'sheets'
        : /\.zip$/i.test(name)
          ? 'archive'
          : ''
  if (!id) return ''
  return (
    guidelines['./skills/ringavity-' + id + '/SKILL.md']
      .split(/\r?\n---\r?\n/)
      .at(-1)
      ?.trim() || ''
  )
}
