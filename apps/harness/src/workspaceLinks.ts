import { returnPath } from './routes'

const key = 'ringavity.handoff.v1'
const safeId = /^[a-z0-9_-]{1,120}$/i
function read(name: string) {
  try {
    return sessionStorage.getItem('ringavity.mode.' + name) || ''
  } catch {
    return ''
  }
}
function save(name: string, value: string) {
  try {
    sessionStorage.setItem('ringavity.mode.' + name, value)
  } catch {
    /* navigation still works */
  }
}

export function studyChat(id: string, session?: string) {
  return (
    '/workspace/chat/' + encodeURIComponent(id) + (session ? '?session=' + encodeURIComponent(session) : '')
  )
}
export function markManual(owner: string, study: string, page: string) {
  if (['pathways', 'enzyme', 'design', 'docking'].includes(page)) save(owner + '.stage.' + study, page)
}
export function manualUrl(owner?: string, study?: string) {
  if (!owner || !study) return '/catalog'
  const stage = read(owner + '.stage.' + study)
  return (
    '/research/' +
    encodeURIComponent(study) +
    '/' +
    (['pathways', 'enzyme', 'design', 'docking'].includes(stage) ? stage : 'pathways')
  )
}
export function leavingChat(owner?: string, study?: string, session?: string) {
  if (study && owner) save(owner + '.session.' + study, session || '')
  else save((owner || 'guest') + '.back', location.pathname + location.search)
}
export function chatUrl(owner?: string, study?: string) {
  if (owner && study) {
    const sid = read(owner + '.session.' + study)
    return studyChat(study, safeId.test(sid) ? sid : undefined)
  }
  const target = returnPath(read((owner || 'guest') + '.back'))
  return target.startsWith('/workspace') ? target : '/workspace'
}

// Only an explicit click in this tab may request a review. No prompt, notes or sequence in URL/storage.
export function requestReview(owner: string, study: string, revision: number) {
  const nonce = crypto.randomUUID()
  sessionStorage.setItem(key, JSON.stringify({ owner, study, revision, nonce, time: Date.now() }))
  markManual(owner, study, 'design')
  location.assign(chatUrl(owner, study) + '#review=' + nonce)
}
export function takeReview(owner: string, study: string) {
  const token = location.hash.match(/^#review=([a-f0-9-]{36})$/)?.[1]
  if (!token) return
  history.replaceState(history.state, '', location.pathname + location.search)
  try {
    const intent = JSON.parse(sessionStorage.getItem(key) || 'null')
    sessionStorage.removeItem(key)
    if (
      intent?.nonce !== token ||
      intent.owner !== owner ||
      intent.study !== study ||
      !Number.isSafeInteger(intent.revision) ||
      intent.revision < 0 ||
      !Number.isFinite(intent.time) ||
      Math.abs(Date.now() - intent.time) > 120000
    )
      return
    return intent.revision as number
  } catch {
    return
  }
}
