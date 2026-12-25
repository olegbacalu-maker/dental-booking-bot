import type { ServerNotice } from '../../components/Notice'
import { api } from '../../services/api'
import type { DashMiniCal } from './dash'
import type { HoldView } from './day'

/* Неделю считает сервер. Дни — списком показанных (пустой закрытый день выпадает): раскладка по дню недели
   поставила бы данные под чужой день. Цвет — строкой `var(--…)`: зашитый хекс не следовал бы теме. */

export interface WeekItemAppt {
  kind: 'appt'
  id: number
  time: string
  name: string
  service: string
  noshow: boolean
  /** Переменная темы для фона чипа. */
  bg: string
  /** Переменная темы для левой полосы. */
  bar: string
}

export interface WeekItemNote {
  kind: 'note'
  hold?: HoldView
  time: string
  /** Обрезок, 30 знаков: чип недели показывает начало заметки. Полного
   *  значения у недели нет — ни диалога, ни живого канала здесь тоже нет. */
  text_cut: string
}

export type WeekItem = WeekItemAppt | WeekItemNote

export interface WeekDay {
  /** ISO-дата колонки. Ключ и адрес ссылки — она, а не индекс. */
  date: string
  /** Та же дата человеку: «22.09». */
  dm: string
  /** Короткая подпись дня недели словами сервера. */
  label: string
  /** Сколько ПАЦИЕНТОВ: заметки стойки сюда не входят. */
  count: number
  today: boolean
  /** Рабочий ли день по графику клиники. */
  open: boolean
  items: WeekItem[]
}

export interface WeekModel {
  monday: string
  sunday: string
  prev: string
  next: string
  /** «21.09 – 27.09.2026», собирает сервер. */
  span: string
  total: number
  days: WeekDay[]
  /** День, от которого открыли неделю: ссылки «Zi» ведут на него. */
  day: string
  minical?: DashMiniCal
  /** Подсказка сервера: учётка врача без привязки — пустая неделя и «contul nu e legat de un medic». */
  notice?: ServerNotice | null
}

export const week = {
  get: (date: string, signal?: AbortSignal) =>
    api.get<WeekModel>(`/schedule/week${date ? `?date=${date}` : ''}`,
      signal ? { signal } : {}),
}
