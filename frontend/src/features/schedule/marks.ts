import type { IconName } from '../../components/icons'
import { api } from '../../services/api'
import { dm } from '../../utils/date'
import { roCount } from '../../utils/plural'
import type { VisitLab } from './day'

/* Неявки, поздние отмены за 12 месяцев и работа лаборатории не в клинике — одни слова у карточки дня врача, строки
   над сеткой и окна «Programare nouă»: регистратура видит то же, что врач на карточке. */

/** ISO-даты визитов, свежие первыми (`routes._patient_marks`, `_visit_facts`). */
export interface Misses {
  noshow: string[]
  late_cancel: string[]
}

/** Ответ окну записи: счёт пропусков и заказы лаборатории на день и врача записи (`routes._patient_marks`). */
export interface PatientMarks extends Misses {
  lab: VisitLab[]
}

/** Строка предупреждения: `short` — полосе имени, `full` — списку, `title` начинается с числа (её берёт «+N»);
 *  `end` — хвост `full`, который в узкой строке не срезается. */
export interface MarkRow {
  key: string
  cls: string
  icon: IconName
  short: string
  full: string
  title: string
  end?: string
}

const T = {
  noshow: { one: '{n} neprezentare', few: '{n} neprezentări', many: '{n} de neprezentări' },
  noshowOn: 'Nu a venit',
  late: { one: '{n} anulare târzie', few: '{n} anulări târzii', many: '{n} de anulări târzii' },
  lateOn: 'Anulate de pacient cu mai puțin de 24 de ore înainte',
  inYear: 'în 12 luni',
  lab: 'Laborator',
  labState: { vine: 'vine abia pe', neprimita: 'neprimită', gata: 'gata, de ridicat' },
  labDue: 'termen',
  labNr: 'comanda nr.',
  labHead: 'Comanda nr.',
} as const

export const LAB = T.lab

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

/** Неявки и поздние отмены одной строкой — когда третьей строке нет места; подсказка — обе. */
export function missLine(x: Misses, date: string): MarkRow[] {
  const [a, b] = missRows(x, date)
  if (!a || !b) return a ? [a] : []
  const full = `${a.short} · ${b.short} ${T.inYear}`
  return [{ key: 'miss', cls: `${a.cls} ${b.cls}`, icon: a.icon, short: `${a.short} · ${b.short}`, full,
    title: `${a.title}\n${b.title}` }]
}

type LabState = Pick<VisitLab, 'state' | 'due'>

/** Что с работой к дню `date`: «vine abia pe 14.12», «neprimită», «gata, de ridicat» — полосе карточки. */
export function labWhat(o: LabState, date: string): string {
  return o.state === 'vine' ? `${T.labState.vine} ${o.due ? shortDay(o.due, date) : ''}`.trim() : T.labState[o.state]
}

/** Срок у «neprimită» — списку и подсказке: « · termen 10.12»; у прочих пусто. */
export function labTail(o: LabState, date: string): string {
  return o.state === 'neprimita' && o.due ? ` · ${T.labDue} ${shortDay(o.due, date)}` : ''
}

/** Номер, работа и лаборатория — хвост подсказки метки карточки. */
export const labAbout = (o: Pick<VisitLab, 'nr' | 'work' | 'lab'>) =>
  [`${T.labHead} ${o.nr}`, o.work, o.lab].filter(Boolean).join(' · ')

/** Заказ одной фразой: «comanda nr. 14 (Coroană) — vine abia pe 14.12». */
export function labOrder(o: LabState & { nr: number; work: string }, date: string): string {
  return `${T.labNr} ${o.nr}${o.work ? ` (${o.work})` : ''} — ${labWhat(o, date)}${labTail(o, date)}`
}

/* окну записи важнее всего работа, которая придёт позже визита: она первая, затем просроченная, затем готовая */
const RANK = { vine: 0, neprimita: 1, gata: 2 } as const

/** Заказы окну записи одной строкой: работа главного заказа и что с ней, остальные — «+N»; номера — в подсказке. */
export function labRows(lab: VisitLab[], date: string): MarkRow[] {
  const all = [...lab].sort((a, b) => RANK[a.state] - RANK[b.state]
    || (a.state === 'vine' ? (b.due ?? '').localeCompare(a.due ?? '') : (a.due ?? '').localeCompare(b.due ?? '')))
  const top = all[0]
  if (!top) return []
  const end = ` — ${labWhat(top, date)}${labTail(top, date)}${all.length > 1 ? ` · +${all.length - 1}` : ''}`
  return [{ key: 'lab', cls: 'vf-lab', icon: 'flask', short: `${T.lab}: ${labWhat(top, date)}`, end,
    full: `${T.lab}: ${top.work || `${T.labNr} ${top.nr}`}${end}`,
    title: [`${T.lab}:`, ...all.map((o) => labOrder(o, date))].join(all.length > 1 ? '\n' : ' ') }]
}

/** Счёт пациента и заказы лаборатории на день записи к врачу — окну «Programare nouă» при выбранной фише. */
export const patientMarks = (pid: number, date: string, doctor: string, signal?: AbortSignal) =>
  api.get<PatientMarks>(`/schedule/patient/${pid}/marks?date=${encodeURIComponent(date)}&doctor=${encodeURIComponent(doctor)}`,
    signal ? { signal } : {})
