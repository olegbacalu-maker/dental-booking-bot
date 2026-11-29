/**
 * Панель дня (`/admin`) — контракт данных живого канала.
 *
 * ⛔ Это НЕ модель дня (`day.ts`) другими словами. Ключ колонки здесь свой:
 * легаси-строка без `doctor_id`, но с именем ЖИВОГО врача, получает тут
 * ОТДЕЛЬНУЮ колонку с формой relink, а день сливает её в колонку врача.
 * Собери панель по модели дня — визит выпавшего из справочника врача исчезнет
 * с экрана, а час будет выглядеть свободным (разбор — `admin-contract.md`).
 *
 * ⚠️ Чего в модели НЕТ намеренно: линии «сейчас» и ступеней сжатия блока.
 * Первая меняется непрерывно, вторые ставятся ПО ЗАМЕРУ в браузере — высоту
 * ряда решает окно, и порог числом соврал бы на одном из двух мониторов.
 * Обе живут в `dashFx.ts`.
 */

import type { EarlierMark } from './waitlist'
import type { DashData as StockDash } from '../stock/stock'
import type { DashData } from '../lab/lab'
import type { ServerNotice } from '../../components/Notice'
import { api } from '../../services/api'
import type { FormService, NewAppt, NewNote, NoteView, VisitCardView } from './day'
import type { CallMark, CallResult, Desk } from './desk'
import { CONTROL, dragOf, type Drag, type Occupies, type Room } from './move'
import type { Slot, SlotFormView } from './slot'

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
  /** ⛔ ПОЛНЫЙ текст (до 120). На панели он не виден нигде, кроме диалога:
   *  в блоке 40 знаков, в подсказке 80, а хранится 120. */
  text: string
  /** Подпись в блоке, 40 знаков. Обрезает сервер (`live-contract` › 6e). */
  label: string
  /** Состояние — им спрашивается кнопка в `note_actions` (C26.5.3-d). */
  status: string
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
  /** ⚠️ СНИМОК имени врача из самой записи, а не имя колонки: после
   *  переименования шапка колонки и диалог говорят РАЗНОЕ, и так надо. */
  doctor: string
  /** Пациент; `null` у легаси-строки — тогда ссылки на фишу нет. */
  pid: number | null
  /** Дневник визита уже заполнен. */
  rec: boolean
  /** Отметка звонка и можно ли её ставить (12.10) — `core.visits.call_fields`. */
  call: CallMark
  /** `'sms'` — отметку поставил пациент ссылкой; `call_at` — когда нажал («27.11, 10:04»). */
  call_via?: string
  call_at?: string
  callable: boolean
  /** Процедура и можно ли её менять (22.10) — `core.visits.service_fields`,
   *  тем же правилом, что у карточки дня. ⛔ Списка услуг в блоке нет: блок
   *  едет в каждом конверте канала, список окно спрашивает само. */
  service_id: string
  service_edit: boolean
  room_id?: string
  room?: string
  /** «Vrea mai devreme» (`core.visits.earlier_fields`): будильник у имени на плитке. */
  earlier?: EarlierMark | null
  clickable: boolean
  bg: string
  bar: string
  /** ⛔ Только ОТМЕТКА времени: минуты считает браузер, иначе серверная
   *  строка меняла бы отпечаток каждую минуту. */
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
  /** Пациенты. ⛔ Заметку стойки не считает. */
  count: number
  /** Ближайший свободный час — а ЭТО смотрит на занятость, и заметка её
   *  занимает. Два числа шапки питаются разными списками намеренно. */
  free: string | null
  /** ⚠️ `pct` НЕ обрезан сотней: «130%» — единственный признак перебронирования. */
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
}


export interface DashAgendaItem {
  id: number
  time: string
  dur: number
  name: string
  service: string
  status: string
  badge: { cls: string; label: string }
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
  /* поток пациента (03.10, вкладки над повесткой): отметки, не слова — минуты
     считает браузер по тику (flow.ts) */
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
}

export interface DashAgenda {
  count: number
  today: boolean
  items: DashAgendaItem[]
}

/** Загрузка кресел дня — одно число для подзаголовка. ⚠️ Тренда к вчера и
 *  ряда за две недели здесь больше нет: они жили на плитках «Azi», которые
 *  React не рисует с 01.10, а сервер перестал считать 13.10. */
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
  /** Есть живые записи в этот день — точка под числом (08.10). */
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

/** Кнопки исхода по состоянию: `{состояние: [кнопки]}`. ⛔ Слово кнопки и
 *  вопрос подтверждения приходят С СЕРВЕРА: второго словаря статусов в
 *  браузере нет, он разводился уже дважды (08-12, 08-16). */
export type DashActions = Record<string, {
  to: string
  cls: string
  label: string
  /** Непусто — спросить подтверждение этим текстом. */
  confirm: string
}[]>

/** Что нужно диалогу пустого часа. ⚠️ Имя `slotform`, а не `form`: у модели
 *  дня `form` несёт ещё врачей, их часы и предвыбор. */
export interface DashSlotForm {
  services: FormService[]
  /** Длительности на выбор в «Durată» (10.11); нет поля — выбора нет. */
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
  /** Эхо дня, на который ответил сервер. ⭐ Адрес без `?date=` — это «сегодня
   *  сервера», и в полночь эхо меняется само: шапка и ссылки строятся ОТСЮДА,
   *  а не из адреса и не из узла. */
  date: string
  /** Подпись дня для шапки: «Jo 24.09.2026». ⛔ Строит СЕРВЕР (`day.day_title`,
   *  та же, что у старой шапки): сокращения дней недели румынские, и второй их
   *  список в браузере разошёлся бы с первым молча (08-12, 08-16). Едет ОДНИМ
   *  конвертом с `date` — новый день приезжает датой и подписью разом. */
  day_label: string
  /** Дата словами для подзаголовка (08.10): «Joi, 8 octombrie 2026». Тоже
   *  строит сервер — румынские дни и месяцы живут у него. */
  day_long: string
  live: boolean
  canvas: DashCanvasModel
  agenda: DashAgenda
  occupancy: DashOccupancy
  minical: DashMiniCal
  /* ---- то, чем живут диалоги (C26.5.3-a) ---- */
  actions: DashActions
  note_actions: DashActions
  /** Часы, которыми может кончиться блокировка слота. */
  note_ends: number[]
  slotform: DashSlotForm
  /** «La recepție» (01.10): списки стойки — тем же конвертом, про СЕГОДНЯ. */
  desk: Desk
  /** Подсказка-состояние сервера (22.10, права врача): учётка врача без
   *  привязки — пустая панель и «contul nu e legat de un medic». */
  notice?: ServerNotice | null
  /** Работы лаборатории про сегодня: опоздания, визит без работы, готовое к выдаче. */
  lab?: DashData | null
  /** Склад: ниже порога и сроки; `null` — врачу и пустому складу. */
  stock?: StockDash | null
}

/**
 * ⛔ Сторож ТИПАМИ: блок канвы обязан подходить диалогу карточки целиком.
 *
 * Диалог у панели и у дня ОДИН (`CardDialog` принимает `VisitCardView`), и
 * держаться это должно построением, а не памятью. Пропадёт у блока поле —
 * `npm run typecheck` покраснеет ЗДЕСЬ, на одной строке с объяснением, а не
 * у клиники ссылкой на фишу, которой нет на одном экране из двух.
 */
type Fits<T extends true> = T
export type _DashApptFitsCard = Fits<DashAppt extends VisitCardView ? true : false>

/** ⛔ И то же самое у диалога пустого часа: он один на день и на панель, а
 *  конверты у них разные. Сузится `slotform` — покраснеет здесь. */
export type _DashSlotFormFitsDialog = Fits<DashSlotForm extends SlotFormView ? true : false>

/** ⛔ И у заметки: пропадёт `status` — диалог остался бы без кнопок молча,
 *  потому что `note_actions[undefined]` это просто пустой список. */
export type _DashNoteFitsDialog = Fits<DashNote extends NoteView ? true : false>

/* Канва глазами экрана — ОДНИ на панель и на «Programări» (06.10): оба
   экрана рисуют одну канву, и вопросы к ней («чья колонка», «что в ней
   лежит», «какой блок под этим номером») не заводят по копии на экран. */

/** Имя колонки по ключу врача — для строк «De la» / «La». ⛔ Из КАНВЫ, а не
 *  из модели дня: ключ колонки здесь свой, и у выпавшего из справочника врача
 *  колонка отдельная. */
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

/** Блок по номеру. ⚠️ Номер один на визиты и заметки (заметка — строка
 *  `appointments` с `source='note'`), поэтому ищется блок, а вид — после. */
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

/** Адрес живого канала панели. Путь — без `/api`, как у `api.get`.
 *  ⛔ `date` — день АДРЕСА как есть: пусто значит «сегодня сервера», и так и
 *  уходит. Подставь сюда конкретный день, посчитанный при загрузке, — и
 *  вкладка, оставленная на ночь, утром опрашивала бы вчера. */
export function livePath(date: string): string {
  return `/schedule/live?screen=panel${date ? `&date=${encodeURIComponent(date)}` : ''}`
}

/**
 * Команды панели.
 *
 * ⛔ Ответ НЕ несёт состояния — ни на удаче, ни на отказе (`screen=panel`).
 * ⚠️ И параметр обязан быть ОБЪЯВЛЕН маршрутом, а не просто послан: FastAPI
 * молча игнорирует неизвестный параметр строки запроса, и такая команда
 * вернула бы полную модель дня, не сказав об этом ничем. Сторож — не тип
 * `void`, а проверка на сервере (`suite_panel_cmds`): типом это не ловится.
 * Состояние на живой поверхности выпускается ровно одной дверью — конвертом
 * с его отпечатком, — и въезжает одной: `apply` в `useLive`. Ответ действия
 * отпечатка не несёт, значит любое состояние в нём стало бы вторым
 * источником истины, не участвующим в протоколе. После команды экран просто
 * спрашивает канал: `refresh()`.
 * ⚠️ Отсюда же и тип `void`: брать из ответа нечего, и соблазна нет.
 */
export const dash = {
  /* ⚠️ Тело у записи и у заметки ТО ЖЕ, что шлёт день (`NewAppt`/`NewNote`):
     правило на сервере одно, и два описания одного тела разошлись бы молча —
     `nophone` остался бы намерением на одном экране и «пустым телефоном» на
     другом (08-16). ⛔ Отличие ровно одно и оно в АДРЕСЕ: `screen=panel`. */
  add: (date: string, body: NewAppt) =>
    api.post<void>(`/schedule/appointments${cmdQuery(date)}`, body),
  note: (date: string, body: NewNote) =>
    api.post<void>(`/schedule/notes${cmdQuery(date)}`, body),
  /* ⚠️ Тело переноса — то же, что у дня: {date, time, doctor}. День в нём
     ЕСТЬ и он не лишний: перенос бывает и на другой день (с недели), а
     маршрут один. */
  move: (date: string, id: number,
    body: { date: string; time: string; doctor: string; room?: string }) =>
    api.post<void>(`/schedule/appointments/${id}/move${cmdQuery(date)}`, body),
  room: (date: string, id: number, room: string) =>
    api.post<void>(`/schedule/appointments/${id}/room${cmdQuery(date)}`, { room }),
  comment: (date: string, id: number, text: string) =>
    api.post<void>(`/schedule/appointments/${id}/comment${cmdQuery(date)}`,
      { comment: text }),
  status: (date: string, id: number, to: string) =>
    api.post<void>(`/schedule/appointments/${id}/status${cmdQuery(date)}`, { to }),
  /* смена процедуры (22.10): команда без состояния, как статус — новая
     длительность и подпись приезжают каналом */
  service: (date: string, id: number, serviceId: string) =>
    api.post<void>(`/schedule/appointments/${id}/service${cmdQuery(date)}`,
      { service_id: serviceId }),
  /* длительность руками (10.11): тоже команда без состояния — новая
     длительность приезжает каналом */
  duration: (date: string, id: number, minutes: number) =>
    api.post<void>(`/schedule/appointments/${id}/duration${cmdQuery(date)}`,
      { minutes }),
  /* отметка звонка-подтверждения («De confirmat», 01.10): как статус —
     команда без состояния, экран спрашивает канал */
  call: (date: string, id: number, result: CallResult) =>
    api.post<void>(`/schedule/desk/call/${id}${cmdQuery(date)}`, { result }),
  /* «Vrea mai devreme» окна визита — как отметка звонка: команда, состояние едет каналом */
  earlier: (date: string, id: number, on: boolean) =>
    api.post<void>(`/schedule/appointments/${id}/earlier${cmdQuery(date)}`, { on }),
}

function cmdQuery(date: string): string {
  const q = new URLSearchParams({ screen: 'panel' })
  if (date) q.set('date', date)
  return `?${q.toString()}`
}
