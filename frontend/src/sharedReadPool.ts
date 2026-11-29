import { abortedRead } from './readContext'

interface Subscriber {
  cancel: () => void
}
interface Entry {
  controller: AbortController
  promise: Promise<unknown>
  subscribers: Set<Subscriber>
  settled: boolean
}

/** Only the last departing subscriber cancels a shared GET. No values are persisted here. */
export class SharedReadPool {
  private entries = new Map<string, Entry>()

  read<T>(
    key: string,
    load: (signal: AbortSignal) => Promise<T>,
    signal?: AbortSignal,
  ): Promise<T> {
    if (signal?.aborted) return Promise.reject(abortedRead())
    let entry = this.entries.get(key)
    if (!entry) {
      const controller = new AbortController()
      entry = { controller, subscribers: new Set(), settled: false, promise: Promise.resolve() }
      const created = entry
      entry.promise = Promise.resolve()
        .then(() => {
          if (controller.signal.aborted) throw abortedRead()
          return load(controller.signal)
        })
        .finally(() => {
          created.settled = true
          if (this.entries.get(key) === created) this.entries.delete(key)
        })
      this.entries.set(key, entry)
    }
    const current = entry
    return new Promise<T>((resolve, reject) => {
      let finished = false
      const finish = (result: () => void) => {
        if (finished) return
        finished = true
        signal?.removeEventListener('abort', subscriber.cancel)
        current.subscribers.delete(subscriber)
        if (!current.settled && current.subscribers.size === 0) {
          if (this.entries.get(key) === current) this.entries.delete(key)
          current.controller.abort()
        }
        result()
      }
      const subscriber: Subscriber = { cancel: () => finish(() => reject(abortedRead())) }
      current.subscribers.add(subscriber)
      signal?.addEventListener('abort', subscriber.cancel, { once: true })
      current.promise.then(
        (result) => finish(() => resolve(result as T)),
        (error) => finish(() => reject(error)),
      )
      if (signal?.aborted) subscriber.cancel()
    })
  }

  clear() {
    for (const entry of [...this.entries.values()]) {
      entry.controller.abort()
      for (const subscriber of [...entry.subscribers]) subscriber.cancel()
    }
    this.entries.clear()
  }
}
