import type { IconName } from '../../components/icons'
import { api } from '../../services/api'
import { dm } from '../../utils/date'
import { roCount } from '../../utils/plural'

/* Неявки и поздние отмены пациента за 12 месяцев — одни слова у карточки дня врача и у окна «Programare nouă»:
   в окне регистратура видит тот же счёт, что врач на карточке. */

/** ISO-даты визитов, свежие первыми (`routes._patient_marks`, `_visit_facts`). */
export interface Misses {
  noshow: string[]
  late_cancel: string[]
}

/** Строка предупреждения: `short` — полосе имени, `full` — списку, `title` начинается с числа (её берёт «+N»). */
export interface MarkRow {
  key: string
  cls: string
  icon: IconName
  short: string
  full: string
  title: string
}

const T = {
  noshow: { one: '{n} neprezentare', few: '{n} neprezentări', many: '{n} de neprezentări' },
  noshowOn: 'Nu a venit',
  late: { one: '{n} anulare târzie', few: '{n} anulări târzii', many: '{n} de anulări târzii' },
  lateOn: 'Anulate de pacient cu mai puțin de 24 de ore înainte',
  inYear: 'în 12 luni',
} as const

/** Дата визита: «12.08» в году экрана, «12.08.2025» — в другом. */
export function shortDay(iso: string, date: string): string {
  return iso.slice(0, 4) === date.slice(0, 4) ? dm(iso) : `${dm(iso)}.${iso.slice(0, 4)}`
}

function row(key: string, cls: string, icon: IconName, days: string[], forms: Record<'one' | 'few' | 'many', string>,
  on: string, date: string): MarkRow[] {
  if (!days.length) return []
  const n = roCount(days.length, forms)
  const full = `${n} ${T.inYear}`
  return [{ key, cls, icon, short: n, full, title: `${full} · ${on}: ${days.map((d) => shortDay(d, date)).join(', ')}` }]
}

/** Неявки, затем поздние отмены; нет ни тех ни других — пустой список. */
export function missRows(x: Misses, date: string): MarkRow[] {
  return [
    ...row('noshow', 'vf-ns', 'ban', x.noshow, T.noshow, T.noshowOn, date),
    ...row('late', 'vf-lc', 'hourglass', x.late_cancel, T.late, T.lateOn, date),
  ]
}

/** Счёт пациента на день записи — окну «Programare nouă» при выбранной фише. */
export const patientMarks = (pid: number, date: string, signal?: AbortSignal) =>
  api.get<Misses>(`/schedule/patient/${pid}/marks?date=${encodeURIComponent(date)}`, signal ? { signal } : {})
