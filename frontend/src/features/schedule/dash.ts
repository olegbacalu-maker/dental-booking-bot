/* Панель дня (`/admin`) — контракт живого канала, не модель дня (`day.ts`): легаси-строка с именем живого врача
   здесь отдельной колонкой с relink — иначе визит выпавшего врача пропал бы, а час выглядел свободным. */

import type { EarlierMark } from './waitlist'
import type { DashData as StockDash } from '../stock/stock'
import type { DashData } from '../lab/lab'
import type { Choice } from '../../components/confirm'
import type { ServerNotice } from '../../components/Notice'
import { api } from '../../services/api'
import type { FormService, HoldView, NewAppt, NewNote, NoteView, VisitCardView, VisitDoc } from './day'
import type { CallMark, CallResult, Desk, VisitLate } from './desk'
import { CONTROL, dragOf, type Drag, type Occupies, type Room } from './move'
import type { PickRow } from './PatientPick'
import type { Slot, SlotFormView } from './slot'
import type { FillKey } from './tileFill'
import { withWas, type Was } from './was'

/** Полоска «закрыто» вместо срезанных крайних часов. */
export interface DashBand {
  from: string
  to: string
}

interface BlockBase {
  id: number
  time: string
  /** Минуты от полуночи и длительность — те же поля, что у переноса. */
  min: number
  dur: number
  busy: boolean
  movable: boolean
  /** Доли ячейки: `top` от `base_min`, `height` от длительности. */
  top: number
  height: number
  /** Место в кластере пересечений: `col`-я из `of`. */
  col: number
  of: number
  /** Подсказка. У короткого блока она единственное, что отвечает «кто это». */
  title: string
}

export interface DashNote extends BlockBase {
  kind: 'note'
  hold?: HoldView
  /** Полный текст (до 120): в блоке 40 знаков, в подсказке 80 — целиком его видит только диалог. */
  text: string
  /** Подпись в блоке, 40 знаков. Обрезает сервер (`live-contract` › 6e). */
  label: string
  /** Состояние — им спрашивается кнопка в `note_actions`. */
  status: string
  room_id?: string
}

export interface DashAppt extends BlockBase {
  kind: 'appt'
  name: string
  service: string
  phone: string
  status: string
  /** Слово статуса — сервера; второго словаря в клиенте нет. */
  status_label: string
  urgent: boolean
  source: string
  /** Полное значение. */
  comment: string
  /** Обрезок для ячейки сетки, 60 знаков. */
  comment_cut: string
  age: number | null
  /** Снимок имени врача из записи, не имя колонки: после переименования они говорят разное — так и надо. */
  doctor: string
  /** Пациент; `null` у легаси-строки — тогда ссылки на фишу нет. */
  pid: number | null
  /** Дневник визита уже заполнен. */
  rec: boolean
  /** Отметка звонка и можно ли её ставить — `core.visits.call_fields`. */
  call: CallMark
  /** `'sms'` — отметку поставил пациент ссылкой; `call_at` — когда нажал (`27.11, 10:04`). */
  call_via?: string
  call_at?: string
  late?: VisitLate
  /** Визит сегодня поставили с телефона сотрудника: кто и когда (стена клиники). */
  tel?: { by: string; at: string }
  callable: boolean
  /** Процедура и можно ли её менять — `core.visits.service_fields`; списка услуг нет: блок едет в каждом конверте. */
  service_id: string
  service_edit: boolean
  room_id?: string
  room?: string
  /** «Vrea mai devreme» (`core.visits.earlier_fields`): будильник у имени на плитке. */
  earlier?: EarlierMark | null
  /** Неподписанные бланки (`core.visits.docs_fields`) — лист с ручкой после имени; всё подписано — ключа нет. */
  docs?: VisitDoc[]
  clickable: boolean
  bg: string
  bar: string
  /** Стадия для заливки «După stare» (`core.visits.fill_fields`); старый сервер ключа не шлёт. */
  fill?: FillKey | ''
  /** Только отметка времени: минуты считает браузер, иначе строка меняла бы отпечаток каждую минуту. */
  wait_since: number | null
}

export type DashBlock = DashNote | DashAppt

export interface DashColumn {
  key: string
  /** `null` у колонки-сироты: врача с таким именем в справочнике уже нет. */
  id: string | null
  name: string
  orphan: boolean
  spec: string
  off: boolean
  hue: string
  photo: string
  initials: string
  /** Кабинеты врача по порядку; с двумя и больше колонка делится на дорожки. */
  rooms?: Room[]
  room?: string
  phone?: string
  /** Пациенты; заметку стойки не считает. */
  count: number
  /** Ближайший свободный час — а ЭТО смотрит на занятость, и заметка её
   *  занимает. Два числа шапки питаются разными списками намеренно. */
  free: string | null
  /** `pct` не обрезан сотней: «130%» — единственный признак перебронирования. */
  occupancy: { busy: number; cap: number; pct: number } | null
  title: string
  /** По одному признаку на ряд часа: принимает ли он клик и перенос. */
  cells: boolean[]
  blocks: DashBlock[]
  relink: { name: string; options: { id: string; name: string }[] } | null
}

export interface DashCanvasModel {
  date: string
  /** Ни графика, ни записей: сетки нет вовсе. */
  empty: boolean
  base_min: number | null
  /** Больше четырёх колонок — карточка врача ужимается. */
  tight: boolean
  hours: { h: number; label: string; now: boolean }[]
  bands: { top: DashBand | null; bottom: DashBand | null }
  columns: DashColumn[]
  /** Слова легенды «După stare» по порядку стадий (`labels.FILL_LEGEND`); у пустого дня ключа нет. */
  fill?: { key: FillKey; label: string }[]
}


export interface DashAgendaItem {
  id: number
  time: string
  dur: number
  name: string
  service: string
  status: string
  /** `by` — кто ответил, если это сам пациент: компактная строка повестки его не печатает. */
  badge: { cls: string; label: string; by?: string }
  urgent: boolean
  bar: string
  /** `future` / `current` / `past`, и `null` в ЧУЖОМ дне: там «прошло»
   *  не значит ничего, а тусклый список читался бы как отменённый. */
  state: 'future' | 'current' | 'past' | null
  clickable: boolean
  patient_id: number | null
  wait_since: number | null
  /** Комментарий визита полностью: строка показывает значок, текст — подсказкой. */
  comment: string
  /* поток пациента: отметки, не слова — минуты считает браузер по тику (flow.ts) */
  doctor: string
  doctor_id: string
  /** Кабинет записи: «свободен ли врач» и «кого задержит» считаются внутри него. */
  room_id?: string
  phone: string
  start_ms: number
  end_ms: number
  /** плановый конец и вход в кабинет — HH:MM в поясе клиники ("" — не в кабинете) */
  end: string
  in_at: string
  late?: VisitLate
}

/** Бронь без пациента строкой повестки: в `count` и на вкладки потока не входит. */
export interface DashAgendaHold {
  id: number
  time: string
  end: string
  dur: number
  name: string
  state: DashAgendaItem['state']
  doctor: string
  doctor_id: string
  start_ms: number
  end_ms: number
  hold: HoldView
}

export interface DashAgenda {
  count: number
  today: boolean
  items: DashAgendaItem[]
  holds?: DashAgendaHold[]
}

/** Загрузка кресел дня — одно число для подзаголовка. */
export interface DashOccupancy {
  value: number
}

export interface DashMiniCalCell {
  date: string
  day: number
  /** Три НЕЗАВИСИМЫЕ метки: один день бывает сразу и сегодняшним, и выбранным. */
  other: boolean
  today: boolean
  selected: boolean
  /** Есть живые записи в этот день — точка под числом. */
  busy: boolean
  href: string
}

export interface DashMiniCal {
  title: string
  weekdays: string[]
  /** Недель пять ИЛИ шесть — это не константа. */
  weeks: DashMiniCalCell[][]
  prev: { date: string; href: string }
  next: { date: string; href: string }
}

/** Кнопки исхода по состоянию; слово и вопрос — с сервера: второй словарь статусов в браузере разошёлся бы. */
export type DashActions = Record<string, {
  to: string
  cls: string
  label: string
  /** Непусто — спросить подтверждение этим текстом. */
  confirm: string
  /** У отмены — кнопки «кто отменил» вместо одного согласия. */
  by?: Choice[]
}[]>

/** Что нужно диалогу пустого часа; не `form`: у модели дня `form` несёт ещё врачей, их часы и предвыбор. */
export interface DashSlotForm {
  services: FormService[]
  /** Длительности на выбор в «Durată»; нет поля — выбора нет. */
  durations?: number[]
  dur_step?: number
  dur_max?: number
  step?: number
  /** Потолок поля «дата рождения» — сегодня В ЧАСАХ КЛИНИКИ. */
  birth_max: string
  /** Галочка «SMS reminder»: пакет работает и у вошедшего право SMS. */
  sms: boolean
}

/** Живое состояние панели целиком — то, что везёт `GET /api/schedule/live`. */
export interface DashModel {
  screen: string
  /** Эхо дня ответа: без `?date=` это «сегодня сервера» и в полночь меняется само — шапку и ссылки строить отсюда. */
  date: string
  /** Подпись дня (`Jo 24.09.2026`) строит сервер (`day.day_title`): второй список сокращений разошёлся бы молча. */
  day_label: string
  /** Дата словами для подзаголовка («Joi, 8 octombrie 2026»); тоже строит сервер. */
  day_long: string
  live: boolean
  canvas: DashCanvasModel
  agenda: DashAgenda
  occupancy: DashOccupancy
  minical: DashMiniCal
  /* ---- то, чем живут диалоги ---- */
  actions: DashActions
  note_actions: DashActions
  /** Часы, которыми может кончиться блокировка слота. */
  note_ends: number[]
  slotform: DashSlotForm
  /** «La recepție»: списки стойки — тем же конвертом, про СЕГОДНЯ. */
  desk: Desk
  /** Подсказка-состояние сервера: учётка врача без привязки — пустая панель и «contul nu e legat de un medic». */
  notice?: ServerNotice | null
  /** Работы лаборатории про сегодня: опоздания, визит без работы, готовое к выдаче. */
  lab?: DashData | null
  /** Склад: ниже порога и сроки; `null` — врачу и пустому складу. */
  stock?: StockDash | null
  /** Пришло с телефонов сотрудников; не приходило ничего — нет и ключа. */
  inbox?: TelInboxModel
}

export type TelAct = 'renunta' | 'alege' | 'ramane' | 'muta' | 'anuleaza' | 'inteles'

/** Невошедшее поручение (`inbox._ask`); времена — стена клиники «YYYY-MM-DDTHH:MM», пусто — неизвестно. */
export interface TelRow {
  id: string
  op: string
  /** Чей телефон. */
  by: string
  who: { name: string; phone: string; nou?: boolean; pid?: number } | null
  /** `who` / `at` — кто занял час и когда записан здесь; `free` — час уже свободен. */
  why: { cod: string; who?: string; at?: string; free?: boolean }
  acts: TelAct[]
  ask: { la: string; dk: string; med: string; serv: string; mark: string; cine: string }
  /** Визит, о котором просили, каким он стоит сейчас. */
  viz?: { id: number; la: string; dk: string; med: string; st: string }
}

export interface TelDone {
  id: string
  op: string
  by: string
  at: string
  viz: number
  name: string
  la: string
  med: string
  serv: string
}

export interface TelInboxModel {
  open: TelRow[]
  /** Счёт — всех, строк в конверте может быть меньше. */
  n_open: number
  done: TelDone[]
  n_done: number
  /** Сколько связи не было — только когда всё показанное ждало одного перерыва. */
  from?: string
  to?: string
}

/** Окно записи взамен невошедшей. */
export interface TelWindowData {
  preset: { date?: string; time?: string; duration?: number; doctor?: string; service?: string; name?: string; phone?: string }
  cerere: { id: string; rev: number } | null
  people: PickRow[]
}

/** Сторож типами: блок канвы подходит диалогу карточки (он один у панели и дня), иначе краснеет typecheck здесь. */
type Fits<T extends true> = T
export type _DashApptFitsCard = Fits<DashAppt extends VisitCardView ? true : false>

/** То же у диалога пустого часа: он один на день и панель, а конверты разные. */
export type _DashSlotFormFitsDialog = Fits<DashSlotForm extends SlotFormView ? true : false>

/** И у заметки: без `status` диалог остался бы без кнопок молча (`note_actions[undefined]` — пустой список). */
export type _DashNoteFitsDialog = Fits<DashNote extends NoteView ? true : false>

/* канва глазами экрана — одни вопросы на панель и «Programări»: обе рисуют одну канву */

/** Имя колонки по ключу врача для «De la» / «La» — из канвы: у выпавшего из справочника врача колонка своя. */
export function canvasColName(c: DashCanvasModel | null | undefined, dk: string): string {
  return c?.columns.find((col) => col.id === dk)?.name ?? '—'
}

/** Блоки ЭТОЙ колонки — по ним считается подсказка о помехе переноса. */
export function canvasBlocks(c: DashCanvasModel | null | undefined, dk: string): DashBlock[] {
  return c?.columns.find((col) => col.id === dk)?.blocks ?? []
}

/** Колонка, в которой стоит блок с этим номером. */
export function canvasColOf(c: DashCanvasModel | null | undefined, id: number): DashColumn | undefined {
  return c?.columns.find((col) => col.blocks.some((b) => b.id === id))
}

/** «+ Control în paralel»: окно часа записи `id` в полосе Control её врача;
 *  `null` — у врача полосы нет. */
export function controlSlot(c: DashCanvasModel | null | undefined, id: number, time: string): Slot | null {
  const col = canvasColOf(c, id)
  if (!col?.id || !col.rooms?.some((r) => r.control)) return null
  const [hh, mm] = time.split(':')
  return { dk: col.id, name: col.name, hour: `${hh}:00`, minute: Number(mm) || 0, room: CONTROL }
}

export function canvasRooms(c: DashCanvasModel | null | undefined, dk: string): Room[] {
  return c?.columns.find((col) => col.id === dk)?.rooms ?? []
}

/** Кабинеты врача, в чьей колонке стоит блок с этим номером. */
export function canvasRoomsOf(c: DashCanvasModel | null | undefined, id: number): Room[] {
  return c?.columns.find((col) => col.blocks.some((b) => b.id === id))?.rooms ?? []
}

/** Блоки ОСТАЛЬНЫХ колонок: по ним окно предупреждает о кабинете, занятом другим врачом. */
export function canvasOthers(c: DashCanvasModel | null | undefined, dk: string): Occupies[] {
  return (c?.columns ?? []).filter((col) => col.id !== dk).flatMap((col) => col.blocks)
}

/** Часы «HH:00», открытые у ЭТОЙ колонки, — из них окно переноса даёт выбрать час. */
export function canvasOpenHours(c: DashCanvasModel | null | undefined, dk: string): string[] {
  const col = c?.columns.find((x) => x.id === dk)
  if (!c || !col) return []
  return c.hours.filter((_, i) => col.cells[i] === true)
    .map((x) => `${String(x.h).padStart(2, '0')}:00`)
}

/** Блок по номеру; номер один на визиты и заметки (заметка — строка `appointments`), вид — после. */
export function canvasBlock(c: DashCanvasModel | null | undefined, id: number): DashBlock | null {
  for (const col of c?.columns ?? []) {
    for (const b of col.blocks) if (b.id === id) return b
  }
  return null
}

/** Что переносит окно «Mută» визита `id` — то же, что сняло бы перетаскивание;
 *  `null` — запись закрыта, стоит в колонке без врача или её нет на канве. */
export function canvasDrag(c: DashCanvasModel | null | undefined, id: number): Drag | null {
  const col = canvasColOf(c, id)
  const b = col?.blocks.find((x) => x.id === id)
  return col?.id && b && b.kind === 'appt' ? dragOf(b, col.id) : null
}

export function canvasAppt(c: DashCanvasModel | null | undefined, id: number): DashAppt | null {
  const b = canvasBlock(c, id)
  return b && b.kind === 'appt' ? b : null
}

export function canvasNote(c: DashCanvasModel | null | undefined, id: number): DashNote | null {
  const b = canvasBlock(c, id)
  return b && b.kind === 'note' ? b : null
}

/** Каким экран показывает визит, заметку или строку прошлых дней — для «было» команды. */
export function seenOf(d: DashModel, id: number): Was {
  const col = canvasColOf(d.canvas, id)
  const b = canvasBlock(d.canvas, id)
  if (b) return { date: d.date, time: b.time, ...(col?.id ? { doctor: col.id } : {}), status: b.status }
  const past = d.desk.unclosed.items.find((x) => x.id === id)
  return { date: past?.iso ?? d.date, time: past?.time ?? '', status: past?.status ?? '' }
}

/** Час брони для окна «Completează pacientul». */
export interface HoldSlot extends Slot {
  hold: HoldView & { dur: number }
}

/** Снимок брони в миг щелчка: набранное держится за него, что бы ни привёз канал; `null` — брони на канве нет. */
export function canvasHold(c: DashCanvasModel | null | undefined, id: number): HoldSlot | null {
  const n = canvasNote(c, id)
  const col = canvasColOf(c, id)
  if (!n?.hold || !col) return null
  return { dk: col.id ?? '', name: col.name, hour: `${n.time.slice(0, 2)}:00`, minute: Number(n.time.slice(3)),
    ...(n.room_id ? { room: n.room_id } : {}), hold: { ...n.hold, dur: n.dur } }
}

export function holdOf(s: Slot | HoldSlot): HoldSlot['hold'] | undefined {
  return 'hold' in s ? s.hold : undefined
}

/** «Было» брони — по открытому окну, а не по свежей канве: в окне стоит час щелчка. */
export function holdWas(date: string, s: Slot): Was {
  return { date, time: `${s.hour.slice(0, 2)}:${String(s.minute ?? 0).padStart(2, '0')}`, ...(s.dk ? { doctor: s.dk } : {}),
    status: 'confirmed' }
}

/** Адрес канала (без `/api`); `date` — день адреса как есть: подставленный день держал бы ночную вкладку во вчера. */
export function livePath(date: string): string {
  return `/schedule/live?screen=panel${date ? `&date=${encodeURIComponent(date)}` : ''}`
}

/** Команды панели: ответ без состояния (`screen=panel` объявлен маршрутом — `suite_panel_cmds`); после — `refresh()`. */
export const dash = {
  /* тело записи и заметки — то же, что у дня (`NewAppt`/`NewNote`): отличие только в адресе, `screen=panel` */
  add: (date: string, body: NewAppt) =>
    api.post<void>(`/schedule/appointments${cmdQuery(date)}`, body),
  note: (date: string, body: NewNote) =>
    api.post<void>(`/schedule/notes${cmdQuery(date)}`, body),
  /* тело переноса — как у дня, с датой: перенос бывает и на другой день, а маршрут один */
  move: (date: string, id: number,
    body: { date: string; time: string; doctor: string; room?: string; por?: string }, seen: Was) =>
    withWas(id, seen, { date: body.date, time: body.time, doctor: body.doctor }, (was) =>
      api.post<void>(`/schedule/appointments/${id}/move${cmdQuery(date)}`, { ...body, was })),
  room: (date: string, id: number, room: string) =>
    api.post<void>(`/schedule/appointments/${id}/room${cmdQuery(date)}`, { room }),
  comment: (date: string, id: number, text: string, was?: string) =>
    api.post<void>(`/schedule/appointments/${id}/comment${cmdQuery(date)}`,
      was === undefined ? { comment: text } : { comment: text, was }),
  /* `por` — поручение с телефона, на которое отвечают этой командой: удача закрывает его */
  status: (date: string, id: number, to: string, by: string | undefined, seen: Was, por?: string) =>
    withWas(id, seen, { status: to }, (was) =>
      api.post<void>(`/schedule/appointments/${id}/status${cmdQuery(date)}`, { to, ...(by ? { by } : {}), ...(por ? { por } : {}), was })),
  telClose: (id: string) => api.post<void>(`/schedule/inbox/${encodeURIComponent(id)}/close`, {}),
  telWindow: (id: string, signal?: AbortSignal) =>
    api.get<TelWindowData>(`/schedule/inbox/${encodeURIComponent(id)}`, signal ? { signal } : {}),
  hold: (date: string, id: number, to: string, seen: Was) =>
    withWas(id, seen, { status: to }, (was) =>
      api.post<void>(`/schedule/appointments/${id}/status${cmdQuery(date)}`, { to, hold: true, was })),
  /* смена процедуры: команда без состояния, как статус — длительность и подпись приезжают каналом */
  service: (date: string, id: number, serviceId: string) =>
    api.post<void>(`/schedule/appointments/${id}/service${cmdQuery(date)}`,
      { service_id: serviceId }),
  /* длительность руками: тоже команда без состояния — новая длительность приезжает каналом */
  duration: (date: string, id: number, minutes: number) =>
    api.post<void>(`/schedule/appointments/${id}/duration${cmdQuery(date)}`,
      { minutes }),
  /* отметка звонка («De confirmat»): как статус — команда без состояния, экран спрашивает канал */
  call: (date: string, id: number, result: CallResult) =>
    api.post<void>(`/schedule/desk/call/${id}${cmdQuery(date)}`, { result }),
  /* крестик «Am văzut»: минуты с экрана — пациент мог уже назвать другие, их стойка не видела */
  lateSeen: (date: string, id: number, minutes: number) =>
    api.post<void>(`/schedule/appointments/${id}/late/seen${cmdQuery(date)}`, { minutes }),
  /* «Vrea mai devreme» окна визита — как отметка звонка: команда, состояние едет каналом */
  earlier: (date: string, id: number, on: boolean) =>
    api.post<void>(`/schedule/appointments/${id}/earlier${cmdQuery(date)}`, { on }),
}

function cmdQuery(date: string): string {
  const q = new URLSearchParams({ screen: 'panel' })
  if (date) q.set('date', date)
  return `?${q.toString()}`
}
