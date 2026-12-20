import { useSyncExternalStore } from 'react'
import type { DashCanvasModel } from './dash'

/** Стадия визита для заливки «După stare» — ключи `labels.FILL_OF_VIEW` сервера. */
export type FillKey = 'nec' | 'pb' | 'conf' | 'ven' | 'cab' | 'fin' | 'nu'

export type FillMode = 'service' | 'status'

/** Выбор клиники `<html data-fill>` — подпиской: сохранение в Setări меняет атрибут без нового документа. */
export function useTileFill(): FillMode {
  return useSyncExternalStore(onFill, fillMode)
}

/* документ без атрибута (прежний сервер) красит, как раньше, — по услуге */
function fillMode(): FillMode {
  return document.documentElement.dataset.fill === 'status' ? 'status' : 'service'
}

/* плиток на сетке до сотни, и каждая подписана: наблюдатель один на всех */
const subs = new Set<() => void>()
let watch: MutationObserver | null = null

function onFill(changed: () => void): () => void {
  subs.add(changed)
  if (!watch) {
    watch = new MutationObserver(() => { for (const f of [...subs]) f() })
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-fill'] })
  }
  return () => {
    subs.delete(changed)
    if (!subs.size) {
      watch?.disconnect()
      watch = null
    }
  }
}

export interface FillRow {
  key: FillKey
  label: string
  n: number
}

/** Строки легенды: слова и порядок — сервера, число — визиты канвы с этой стадией (заметки стойки не в счёт). */
export function fillRows(canvas: DashCanvasModel): FillRow[] {
  const n = new Map<string, number>()
  for (const c of canvas.columns) {
    for (const b of c.blocks) if (b.kind === 'appt' && b.fill) n.set(b.fill, (n.get(b.fill) ?? 0) + 1)
  }
  return (canvas.fill ?? []).map((f) => ({ ...f, n: n.get(f.key) ?? 0 }))
}
