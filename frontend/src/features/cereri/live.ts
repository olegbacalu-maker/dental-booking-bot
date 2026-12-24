import { useSyncExternalStore } from 'react'
import type { NavItem } from '../../layouts/shell'

/** Пункт меню «Cereri» и отпечаток списка: едут опросом колокольчика, своего опроса у раздела нет. */
export interface CereriMenu {
  item: NavItem
  stamp: string
}

/* `undefined` — опрос ещё не отвечал: действует пункт из модели документа; `null` — раздела нет */
let now: CereriMenu | null | undefined
const listeners = new Set<() => void>()

export function setCereriMenu(next: CereriMenu | null | undefined): void {
  if (next === now || (next && now && next.stamp === now.stamp && next.item.count === now.item.count)) return
  now = next
  listeners.forEach((f) => f())
}

const subscribe = (f: () => void) => {
  listeners.add(f)
  return () => { listeners.delete(f) }
}

/** Что в хранилище сейчас, а не при последней отрисовке. */
export const cereriMenu = (): CereriMenu | null | undefined => now

export const useCereriMenu = (): CereriMenu | null | undefined => useSyncExternalStore(subscribe, cereriMenu)

/** Меню оболочки со свежим пунктом: место — после «Programări», как у сервера. */
export function navWith(items: NavItem[], live: CereriMenu | null | undefined): NavItem[] {
  if (live === undefined) return items
  const rest = items.filter((x) => x.key !== 'cer')
  if (!live) return rest.length === items.length ? items : rest
  const at = rest.findIndex((x) => x.key === 'prog') + 1
  return [...rest.slice(0, at), live.item, ...rest.slice(at)]
}
