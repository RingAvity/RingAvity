// Explicit application boundaries. Never let a missed route render the other app's homepage.
const harness = /^\/(?:|login|workspace(?:\/chat\/[\w-]+)?|projects|download|runtime|skills|guide)\/?$/
const manual =
  /^\/(?:catalog|records|agent|pathways|enzyme|design|docking|runs\/[\w-]+|research\/[\w-]+(?:\/(?:agent|pathways|enzyme|design|docking))?)\/?$/
export function isManual(path: string) {
  return manual.test(path)
}
export function isHarness(path: string) {
  return harness.test(path) && !path.startsWith('//')
}

export function returnPath(value: string | null, fallback = '/workspace') {
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return fallback
  try {
    const url = new URL(value, location.origin)
    if (url.origin !== location.origin || /^\/login\/?$/.test(url.pathname)) return fallback
    if (!isHarness(url.pathname) && !isManual(url.pathname)) return fallback
    return url.pathname + url.search + url.hash
  } catch {
    return fallback
  }
}
export function loginPath(from = location.pathname + location.search + location.hash) {
  return '/login?returnTo=' + encodeURIComponent(returnPath(from))
}
export const guestTarget = 'ringavity.public.compute-target'
