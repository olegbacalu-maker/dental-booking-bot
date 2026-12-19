import type { NavItem } from '../../layouts/shell'
import { api } from '../../services/api'

export interface NoutItem {
  icon: string
  title: string
  text: string
  where: string
}

export interface NoutEntry {
  version: string
  date: string
  main: string
  items: NoutItem[]
}

/** `unseen` — новее выше, всего ≤ 5 пунктов, `more` — сколько не влезло; `history` — только с `?all=1`. */
export interface NoutModel {
  version: string
  show: boolean
  unseen: NoutEntry[]
  more: number
  history?: NoutEntry[]
}

/** Описание выпуска новой версии — простой текст, без значков и «где». */
export interface NoutNotes {
  main: string
  items: { title: string; text: string }[]
}

export const noutati = {
  get: (all: boolean, signal?: AbortSignal) =>
    api.get<NoutModel>(all ? '/noutati?all=1' : '/noutati', signal ? { signal } : {}),
  seen: (version: string) => api.post<NoutModel>('/noutati/seen', { version }),
}

const MONTHS = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august',
  'septembrie', 'octombrie', 'noiembrie', 'decembrie']

export function dateWords(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  const month = m ? MONTHS[Number(m[2]) - 1] : undefined
  return m && month ? `${Number(m[3])} ${month} ${m[1]}` : iso
}

/** Подпись «где» — имя раздела меню вошедшего: слова экрана, а не вторая копия в файле описаний. */
export function whereLabel(where: string, nav: { items: NavItem[]; sync: NavItem[] }): string {
  const path = where.split(/[?#]/)[0] ?? ''
  let best: NavItem | null = null
  for (const it of [...nav.items, ...nav.sync]) {
    if (!it.href) continue
    // `/admin` — начало любого адреса
    const hit = path === it.href || (it.href !== '/admin' && path.startsWith(`${it.href}/`))
    if (hit && (!best || it.href.length > best.href.length)) best = it
  }
  return best?.label ?? ''
}
