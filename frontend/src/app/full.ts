import { useEffect, useSyncExternalStore } from 'react'

/* «Ecran complet» журнала — состояние раскладки оболочки, не адрес и не окно Windows (F11 — другое).
   Помнит вкладка: F5 режим держит, новый запуск программы — нет; значение — чей режим. */
const KEY = 'dp_full'
const EVT = 'dp:full'

/* без sessionStorage (приватный режим) — до перезагрузки */
let mem: string | null = null

function stored(): string | null {
  try {
    return sessionStorage.getItem(KEY)
  } catch {
    return mem
  }
}

function store(v: string | null): void {
  mem = v
  try {
    if (v === null) sessionStorage.removeItem(KEY)
    else sessionStorage.setItem(KEY, v)
  } catch {
    /* остаётся `mem` */
  }
}

const onFlip = (f: () => void): (() => void) => {
  window.addEventListener(EVT, f)
  return () => window.removeEventListener(EVT, f)
}

/* Кто вошёл: кнопку входа рисует экран дня, а он человека не знает. */
let owner = ''
const own = (who: string): void => { owner = who }

/** Включён ли режим у этого человека; `who` заодно становится владельцем следующего входа. */
export function useFull(who: string): boolean {
  useEffect(() => own(who), [who])
  return useSyncExternalStore(onFlip, () => stored() === who)
}

/* до перекладки: канва запоминает час посреди окна, пока страница ещё прежняя */
const before = new Set<() => void>()

/** Подписка «режим сейчас сменится»; отписка — возвращённой функцией. */
export function beforeFull(f: () => void): () => void {
  before.add(f)
  return () => { before.delete(f) }
}

let refocus = false

function flip(v: string | null, focus: boolean): void {
  if (stored() === v) return
  for (const f of before) f()
  store(v)
  refocus = focus
  window.dispatchEvent(new Event(EVT))
}

export const enterFull = (): void => flip(owner, true)
export const leaveFull = (): void => flip(null, true)
/** Выход из учётки: режим снят, фокус никому не заказан. */
export const dropFull = (): void => flip(null, false)

/** Кнопка, вставшая после смены режима, забирает фокус один раз. */
export function takeFocus(el: HTMLElement | null): void {
  if (!el || !refocus) return
  refocus = false
  el.focus({ preventScroll: true })
}

/* Место строки дня в верхней строке программы: экран дня переносит туда свою шапку. */
let slot: HTMLElement | null = null
const slotSubs = new Set<() => void>()

export function setFullSlot(el: HTMLElement | null): void {
  if (slot === el) return
  slot = el
  for (const f of slotSubs) f()
}

const onSlot = (f: () => void): (() => void) => {
  slotSubs.add(f)
  return () => { slotSubs.delete(f) }
}

export function useFullSlot(): HTMLElement | null {
  return useSyncExternalStore(onSlot, () => slot)
}

/* до 1000 px меню и так узкое или снизу: режима нет */
const wide = (): boolean => window.innerWidth > 1000
const onResize = (f: () => void): (() => void) => {
  window.addEventListener('resize', f)
  return () => window.removeEventListener('resize', f)
}

export function useFullWide(): boolean {
  return useSyncExternalStore(onResize, wide)
}

/* Открытый слой забирает Esc себе; поле ввода сперва теряет фокус. Панель колокольчика стоит в DOM и
   закрытой — её открытость говорит кнопка (`aria-expanded`). */
const LAYER = 'dialog[open], [role="dialog"]:not(.dp-bell-pop), [role="menu"], [aria-expanded="true"]'

/** Esc режима: один слой за нажатие; `true` — нажатие ушло на выход из режима. */
export function escLeaves(): boolean {
  if (document.querySelector(LAYER)) return false
  const a = document.activeElement
  if (a instanceof HTMLElement && a.matches('input, textarea, select, [contenteditable="true"]')) {
    a.blur()
    return false
  }
  return true
}
