export type ReadInvalidation = 'session' | 'authorization' | 'park' | 'write'

let sessionGeneration = 0
let readGeneration = 0
const listeners = new Set<(reason: ReadInvalidation) => void>()

export const sessionVersion = () => sessionGeneration
export const readVersion = () => readGeneration
export const abortedRead = () => new DOMException('读取已取消或上下文已变化', 'AbortError')
export const isReadAbort = (error: unknown) => error instanceof Error && error.name === 'AbortError'

export function invalidateReads(reason: ReadInvalidation) {
  ++readGeneration
  for (const listener of listeners) listener(reason)
}

export function onReadInvalidated(listener: (reason: ReadInvalidation) => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function changedSession() {
  ++sessionGeneration
  invalidateReads('session')
}

window.addEventListener('capyiot:session-changed', changedSession)
window.addEventListener('capyiot:unauthorized', changedSession)
window.addEventListener('capyiot:authorization-invalidated', () => invalidateReads('authorization'))

export function assertSession(version: number, token: string | null) {
  if (version !== sessionGeneration || token !== sessionStorage.getItem('capyiot.token'))
    throw abortedRead()
}
