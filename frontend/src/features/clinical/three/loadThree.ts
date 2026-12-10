import type * as THREE from 'three'

/* three.js — по требованию: файл рядом с бандлом, версия в адресе — та же, что у bundle.js (кэш живёт с бандлом).
   Отказ (потерянная копия) — вызывающему: сцена покажет текст, 2D работает, следующий вызов попробует снова. */
export type Three = typeof THREE

type Importer = (url: string) => Promise<unknown>

/** Версия статики из адреса бандла на странице; пусто, если бандл не с /static. */
export function assetVer(doc: Document = document): string {
  const s = doc.querySelector<HTMLScriptElement>('script[src*="/static/js/bundle.js"]')
  const m = /[?&]v=([^&]+)/.exec(s?.getAttribute('src') ?? '')
  return m?.[1] ?? ''
}

export function threeUrl(ver: string = assetVer()): string {
  return `/static/js/three.js${ver ? `?v=${encodeURIComponent(ver)}` : ''}`
}

let pending: Promise<Three> | null = null

const realImport: Importer = (url) => import(/* @vite-ignore */ url)

/** Один промис на программу; после отказа — снова попытка при следующем вызове. */
export function loadThree(importer: Importer = realImport): Promise<Three> {
  if (!pending) {
    pending = importer(threeUrl()).then(
      (m) => m as Three,
      (e: unknown) => { pending = null; throw e },
    )
  }
  return pending
}

/** Только для тестов: забыть загруженное. */
export function resetThree(): void { pending = null }
