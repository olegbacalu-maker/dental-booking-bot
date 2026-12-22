import { useState, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'

/* Сворачиваемый блок правой колонки главной; выбор помнит этот компьютер (localStorage — удобство, не данные).
   При сворачивании колонка держит высоту (`holdColumn`): короче документ — заголовок уехал бы из-под мыши. */

const KEY = 'dp_fold:'

/** '1' — открыт, '0' — свёрнут, нет записи — умолчание; открытое пишется явно, иначе свёрнутое умолчание его забыло бы. */
function storedOpen(id: string, byDefault: boolean): boolean {
  try {
    const v = localStorage.getItem(KEY + id)
    return v === null ? byDefault : v !== '0'
  } catch {
    return byDefault
  }
}

function remember(id: string, open: boolean): void {
  try {
    localStorage.setItem(KEY + id, open ? '1' : '0')
  } catch {
    /* приватный режим: просто без памяти */
  }
}

/** Колонка отпустила удержанную высоту: низ страницы другой, час сетки подгоняется заново. */
export const FOLD_FREE = 'dp-fold-free'

/** Колонка, которую держим, и её проверка «можно отпускать». */
const held = new WeakMap<HTMLElement, () => void>()

/** Отпустить удержанную высоту, если на экране ничего не сдвинется: страница наверху, освобождённое ниже окна
 *  или страницу держит соседняя колонка (сетка длиннее). Иначе — ждать прокрутки. */
function settle(col: HTMLElement): boolean {
  const last = col.lastElementChild ?? col
  const natural = last.getBoundingClientRect().bottom
  const heldEnd = col.getBoundingClientRect().bottom
  const others = Array.from(col.parentElement?.children ?? [])
    .filter((c) => c !== col)
    .reduce((m, c) => Math.max(m, c.getBoundingClientRect().bottom), -Infinity)
  if (window.scrollY < 1 || natural >= window.innerHeight - 1 || others >= heldEnd - 1) {
    col.style.minHeight = ''
    col.dispatchEvent(new Event(FOLD_FREE))
    return true
  }
  return false
}

export function holdColumn(from: Element): void {
  const col = from.closest<HTMLElement>('.rail')
  if (!col) return
  const prev = held.get(col)
  if (prev) {
    window.removeEventListener('scroll', prev)
    window.removeEventListener('resize', prev)
  }
  col.style.minHeight = `${col.offsetHeight}px`
  const check = (): void => {
    if (!settle(col)) return
    window.removeEventListener('scroll', check)
    window.removeEventListener('resize', check)
    held.delete(col)
  }
  held.set(col, check)
  window.addEventListener('scroll', check, { passive: true })
  window.addEventListener('resize', check)
  // сразу после сворачивания: вверху страницы отпускается тут же, невидимо
  requestAnimationFrame(check)
}

interface Props {
  /** Ключ памяти: `agenda`, `free`, `desk:confirm`… */
  id: string
  className: string
  /** Классы заголовка-summary (у повестки — `ag-h`). */
  headClass?: string
  head: ReactNode
  children: ReactNode
  /** Каким блок встречает человека, который его ещё не трогал. Колонка главной
   *  свёрнута целиком: читается как оглавление с числами в шапках. */
  defaultOpen?: boolean
}

export function Fold({ id, className, headClass = '', head, children, defaultOpen = true }: Props) {
  const [open, setOpen] = useState(() => storedOpen(id, defaultOpen))
  return (
    <details className={`${className} dp-fold`} open={open} data-fold={id}
      onToggle={(e) => {
        const now = e.currentTarget.open
        if (now === open) return
        setOpen(now)
        remember(id, now)
      }}>
      <summary className={headClass} onClick={(e) => { if (open) holdColumn(e.currentTarget) }}>
        {head}
        <span className="dp-fold-c" aria-hidden="true"><Icon name="chev-r" /></span>
      </summary>
      {children}
    </details>
  )
}
