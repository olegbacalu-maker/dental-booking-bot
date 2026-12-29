import { api, asApiError } from '../../services/api'
import type { ApiFailure } from '../../types/api'
import { copyText } from './next'

/* Адрес страницы визита для сообщения и талона. Код рождается этим запросом, поэтому он уходит только по нажатию. */

/** Дольше человек у стойки не ждёт: сообщение уходит без ссылки, талон переспрашивает. */
export const LINK_WAIT_MS = 3000
/** Текст уже есть, а буфер молчит: у окна без фокуса запись может не кончиться никогда. */
const CLIP_WAIT_MS = 1500

/** Почему ссылки нет: слова сервера, `wait` — связи нет или ответ не успел, `no` — визита больше нет или он закрыт. */
export type LinkWhy = '' | 'off' | 'old' | 'refused' | 'wait' | 'gone' | 'no'

export interface VisitLink {
  why: LinkWhy
  /** Готовое сообщение; пусто — ответа не было, зовущий берёт прежний текст. */
  text: string
  /** Слово сервера при `no`: приглашать не на что, прежний текст не отдавать. */
  say?: string
}

const after = <T,>(ms: number, value: T) => new Promise<T>((done) => { setTimeout(() => done(value), ms) })

/** 423 — программа в режиме чтения: страницы визита у клиники нет, печать открыта, спрашивать не о чем. */
function whyNot(f: ApiFailure): LinkWhy {
  if (f.kind === 'server') return f.status === 423 ? 'off' : 'wait'
  if (f.kind === 'network') return 'wait'
  return f.kind === 'unauthenticated' ? 'refused' : 'no'
}

/** Не отвергается никогда: отвергнутое обещание оставило бы в буфере прежнее содержимое молча. `ticket` — слова
 *  отказа о талоне, а не о сообщении. */
export function askLink(id: number, ticket = false): Promise<VisitLink> {
  const asked = api.post<{ link: boolean; why: LinkWhy; text: string }>(`/schedule/appointments/${id}/link${ticket ? '?ticket=1' : ''}`).then(
    (r): VisitLink => ({ why: r.data.link ? '' : r.data.why || 'refused', text: r.data.text }),
    (e): VisitLink => ({ why: whyNot(asApiError(e).failure), text: '', say: asApiError(e).text }),
  )
  return Promise.race([asked, after<VisitLink>(LINK_WAIT_MS, { why: 'wait', text: '' })])
}

/** Скопировать текст, которого ещё нет; `null` — копировать нельзя, буфер остаётся прежним. Звать прямо в обработчике нажатия: `ClipboardItem` берёт обещание сразу,
 *  пока жест жив; без него (второй ПК по адресу сети) копирует `execCommand` после ожидания. */
export async function copyLater(text: Promise<string | null>, host: HTMLElement): Promise<boolean> {
  if (typeof ClipboardItem === 'function' && typeof navigator.clipboard?.write === 'function') {
    try {
      const blob = text.then((t) => {
        if (t === null) throw new Error('closed')
        return new Blob([t], { type: 'text/plain' })
      })
      blob.catch(() => {})
      const item = new ClipboardItem({ 'text/plain': blob })
      const wrote = navigator.clipboard.write([item]).then(() => true, () => false)
      if (await Promise.race([wrote, text.then((t) => t !== null && after(CLIP_WAIT_MS, false))])) return true
    } catch {
      /* обещание в `ClipboardItem` браузер не берёт — запасной путь */
    }
  }
  const ready = await text
  return ready !== null && copyText(ready, host)
}

export const ticketUrl = (id: number, back: string, bare: boolean) =>
  `/admin/visit/${id}/talon?${bare ? 'fara=1&' : ''}back=${encodeURIComponent(back)}`
