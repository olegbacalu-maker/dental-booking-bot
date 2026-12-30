import type { EarlierGone, EarlierMark } from './waitlist'
import type { Choice } from '../../components/confirm'
import type { ServerNotice } from '../../components/Notice'
import { api, type ApiResult } from '../../services/api'
import type { DashCanvasModel, DashMiniCal } from './dash'
import type { CallMark, CallResult, VisitLate } from './desk'
import { withWas, type Was } from './was'

/* Сетка дня: колонки, часы, исход ячейки и цвет считает сервер. Колонки — список, ячейка ссылается на позицию:
   врачей бывает ноль, один или все, а выключенный остаётся колонкой, пока у него есть записи. */

export type CellKind = 'appts' | 'busy' | 'off' | 'free'

export interface DayAppt {
  kind: 'appt'
  id: number
  time: string
  name: string
  service: string
  phone: string
  status: string
  /** Слово статуса — сервера; второго словаря в клиенте нет. */
  status_label: string
  urgent: boolean
  source: string
  dur: number
  /** Полное значение: правят из него (окно визита). */
  comment: string
  /** Обрезок ячейки сетки (60 знаков); обратно не писать — сервер примет и молча укоротит текст в базе. */
  comment_cut: string
  /** Возраст считает сервер той же функцией, что печатает карточку. */
  age: number | null
  clickable: boolean
  /** Переменные темы для фона и полосы. */
  bg: string
  bar: string
  /** Минуты от полуночи — для переноса. */
  min: number
  /** Визит занимает интервал (те же статусы, что считает сервер). */
  busy: boolean
  movable: boolean
  room_id?: string
  room?: string
}

/** Час, забронированный с телефона, пациента ещё нет (`core/visits.hold_fields`); вписан — это обычный визит. */
export interface HoldView {
  id: number
  by: string
  interval: string
  at: string
  /** Кнопка брони со своим вопросом: освободить или восстановить. */
  actions: StatusAction[]
}

export interface DayNote {
  kind: 'note'
  hold?: HoldView
  id: number
  time: string
  text: string
  /** День его не читает (у строки списка свой), но тип описывает ответ сервера целиком; читает панель. */
  status: string
  min: number
  dur: number
  busy: boolean
  movable: boolean
}

export type DayItem = DayAppt | DayNote

export interface DayCell {
  kind: CellKind
  /** Приёмный час врача: мишень переноса, занят он или нет. */
  drop: boolean
  items: DayItem[]
}

export interface DayHour {
  h: number
  label: string
  /** «» — рабочий час, «pauza» — обед клиники, «inchis» — вне графика. */
  closed: '' | 'pauza' | 'inchis'
  now: boolean
  cells: DayCell[]
}

export interface DayColumn {
  id: string
  name: string
  /** Специальность; у выключенного врача сюда дописано «· inactiv». */
  spec: string
  rooms?: { id: string; name: string; control?: boolean }[]
  /** Галочка «Programări paralele»: у врача есть дорожка Control. */
  parallel?: boolean
}

/** Что нужно окну визита: узкий вид под `DayCard` и `DashAppt` — окно у двух экранов одно, второе разошлось бы молча. */
export interface VisitCardView {
  time: string
  name: string
  service: string
  doctor: string
  phone: string
  age: number | null
  /** ПОЛНОЕ значение: из него правят. Никогда не `comment_cut`. */
  comment: string
  status: string
  pid: number | null
  rec: boolean
  /** Отметка звонка и можно ли её ставить — поля сервера. */
  call: CallMark
  call_via?: string
  call_at?: string
  callable: boolean
  late?: VisitLate
  /** Ключ процедуры (пусто у старой записи); списка услуг нет — он раздул бы каждый опрос главной, окно спросит само. */
  service_id: string
  service_edit: boolean
  /** Длительность визита, минут: правится по флагу `service_edit`; нет поля — строки длительности нет. */
  dur?: number
  /** Кабинет, который запись занимает сейчас; окно показывает его у врача с несколькими. */
  room_id?: string
  room?: string
  /** «Vrea mai devreme» (`core.visits.earlier_fields`): `null` — записи не положена. */
  earlier?: EarlierMark | null
  /** Слово сервера: галочка больше не действует. */
  earlier_gone?: EarlierGone | null
  /** Когда визит прошёл ступень (`visits.step_fields`), ключ — статус: «HH:MM» в день визита, иначе «dd.mm, HH:MM». */
  step_at?: Readonly<Record<string, string>>
  /** Неявка и отмена — строкой вместо шкалы: слово сервера и когда; у живого визита `null`. */
  closed?: VisitClosed | null
  /** Заказы лаборатории к визиту (`lab.visit_marks`); нет ключа — заказов нет. */
  lab?: VisitLab[]
}

export interface VisitClosed {
  word: string
  at: string | null
}

/** Что нужно окну заметки стойки: узкий вид под `DashNote` и `DayNote`; поля правки нет — текст заметки не правится нигде. */
export interface NoteView {
  time: string
  dur: number
  /** Полный текст (до 120), не `label` (40) и не `title` (80). */
  text: string
  /** Ключ кнопок в `note_actions`: у заметки два состояния («убрать», «вернуть»), чужой статус даёт пустой список. */
  status: string
}

/** Карточка визита — полная, с комментарием целиком; есть и у отменённой записи: её открывают, чтобы вернуть. */
export interface DayCard {
  name: string
  phone: string
  service: string
  doctor: string
  time: string
  comment: string
  age: number | null
  /** Ключ кнопок в `actions`; имя — как в блоке сетки, чтобы у одного состояния не было двух имён. */
  status: string
  pid: number | null
  /** Дневник визита уже заполнен. */
  rec: boolean
  /** Отметка звонка и можно ли её ставить — сервер (`core.visits.call_fields`); дату браузер не считает. */
  call: CallMark
  call_via?: string
  call_at?: string
  callable: boolean
  late?: VisitLate
  /** Процедура и можно ли её менять — `core.visits.service_fields`. */
  service_id: string
  service_edit: boolean
  /** Длительность визита в минутах (`_collect_cards`). */
  dur?: number
  room_id?: string
  room?: string
}

/** Услуга, на которую можно сменить процедуру визита: ключ clinic.json, подпись и длительность. */
export interface ServiceOption {
  id: string
  label: string
  dur?: number
}

/** Что окно визита спрашивает при открытии: услуги на смену, длительность визита и из чего её выбирать. */
export interface ServiceOptions {
  service_id: string
  options: ServiceOption[]
  dur?: number
  /** Длительность задана руками — смена процедуры её не тронет. */
  dur_set?: boolean
  durations?: number[]
  dur_step?: number
  dur_max?: number
}

/** Услуга окна записи; её длительностью заполнена «Durată», пока ту не тронули. */
export interface FormService {
  id: string
  label: string
  dur?: number
}

/** Подпись услуги с минутами, «Consultație · 15 min»; без минут — одна подпись. */
export function svcLabel(s: { label: string; dur?: number }): string {
  return s.dur ? `${s.label} · ${s.dur} min` : s.label
}

/** Кнопка исхода — сервер говорит и слово, и класс, и нужен ли вопрос. */
export interface StatusAction {
  to: string
  cls: string
  label: string
  /** Непустое — спросить подтверждение этим текстом. */
  confirm: string
  /** У отмены — кнопки «кто отменил» вместо одного согласия. */
  by?: Choice[]
}

/** Что предлагает форма записи. `doctors` — НЕ колонки сетки: выключенный
 *  врач остаётся колонкой, пока у него есть записи, а записать в него нельзя. */
export interface DayForm {
  doctors: DayColumn[]
  /** Часы («HH:00») по врачам; минуту окно выбирает само с шагом `step`.
   *  Пустое окно врача подменено часами клиники. */
  times: Record<string, string[]>
  /** Часы клиники — ими живёт форма, когда активных врачей нет вовсе. */
  hours: string[]
  services: FormService[]
  /** Быстрые значения «Durată» (`eng.DURATIONS`); нет поля — выбора нет, визит берёт длительность услуги. */
  durations?: number[]
  /** Правило «другой» длительности: шаг и потолок, минут. */
  dur_step?: number
  dur_max?: number
  /** Шаг сетки стартов, минут. */
  step?: number
  doctor: string
  time: string
  birth_max: string
  /** Часы клиники в момент ответа, `YYYY-MM-DDTHH:MM:SS`; «сейчас» из них считает `when.nowOf`. */
  now?: string
  /** Приход ответа по часам браузера, мс: день журнала стоит открытым часами, и `now` устаревает. */
  got?: number
  /** Рисовать ли галочку «SMS reminder» (`day.sms_box`: пакет работает и у
   *  вошедшего право SMS). Нет поля — галочки нет. */
  sms?: boolean
}

/** Строка «Lista zilei»: печатает обрезок комментария (80), правят полный — в окне визита. */
export interface DayListRow {
  id: number
  is_note: boolean
  hold?: HoldView
  time: string
  name: string
  age: number | null
  phone: string
  service: string
  urgent: boolean
  /** Полное значение; строка списка печатает `comment_cut` (80). */
  comment: string
  comment_cut: string
  /** Снимок имени врача из самой записи, а не колонка сетки. */
  doctor: string
  source: string
  source_label: string
  status: string
  /** Вид статуса с учётом звонка (`confirmed` → `called`/`noanswer`): плашка — по нему, кнопки — по `status`. */
  status_view: string
  status_label: string
  reminded: boolean
  /** Напомнили именно SMS: подсказка колокольчика называет канал. */
  reminded_sms: boolean
  rec: boolean
}

/** Отбор плитки панели дня: режет СПИСОК, сетку не трогает. */
export interface DayFilter {
  key: string
  label: string
  count: number
}

export interface DayModel {
  date: string
  /** Подпись дня для шапки, `Mi 07.10.2026`, — строит сервер (`day.day_title`): дни недели по-румынски знает он. */
  day_label: string
  /** Дата словами для подзаголовка, `Joi, 8 octombrie 2026`, — тоже сервер. */
  day_long: string
  /** Канва дня — та же, что у главной (`canvas.model`); ключ колонки у неё свой, не как у `doctors`/`hours`. */
  canvas: DashCanvasModel
  doctors: DayColumn[]
  hours: DayHour[]
  /** `null` — формы нет (страница выключенного врача). */
  form: DayForm | null
  /** Часы, которыми может кончиться блокировка слота. */
  note_ends: number[]
  cards: Record<string, DayCard>
  actions: Record<string, StatusAction[]>
  /** Кнопки заметки — своя матрица: у неё «убрать» и «вернуть», не исходы. */
  note_actions: Record<string, StatusAction[]>
  list: DayListRow[]
  filter: DayFilter | null
  /** Только у дня одного врача: что окно визита знает о пациенте; не в канве — та обязана совпадать с главной. */
  extras?: Record<string, VisitFacts>
  /** Календарь кнопки даты в шапке: ссылки на тот же вид дня, точки — записи этого вида. */
  minical?: DashMiniCal
  /** Подсказка сервера, например учётке врача без привязки к врачу; нет или `null` — журнал обычный. */
  notice?: ServerNotice | null
  /** Открыто не с ПК программы (`auth.LOCAL_ONLY`): слова сервера вместо кнопки выгрузки; нет — кнопка есть. */
  remote?: ServerNotice | null
  lab?: DayLab | null
  /** Группы врачей для выбора на экране; у того, кто весь журнал не видит, — пусто. */
  groups?: DayGroup[]
}

/** Группа врачей клиники (`core/doctor_groups.live`): только работающие врачи, в порядке справочника. */
export interface DayGroup {
  id: string
  name: string
  doctors: string[]
}

/** «Laborator: n din of primite» (`core/lab.day_line`, без заказов — `null`): `n` — в клинике, `out` — ещё нет. */
export interface DayLab {
  n: number
  of: number
  out: DayLabOut[]
}

export interface DayLabOut {
  nr: number
  time: string
  patient: string
  work: string
  state: VisitLab['state']
  due: string | null
}

/** Строка колонки рисков: atenționare фиши или часть анамнеза. Сведены без
 *  дублей СЕРВЕРОМ (`core.risks.merge`) — второго правила здесь нет. Тон —
 *  `red` | `orange` | `amber` | `grey`, значок — имя `layout._I` (пусто — без). */
export interface VisitRisk {
  tone: string
  icon: string
  text: string
  title: string
}

/** Факты окна визита дня врача (`routes._visit_facts`); «сейчас» в них нет — давность экран считает от своего дня. */
export interface VisitFacts {
  /** Какой это визит пациента: 1 — первый («Pacient nou»). */
  nth: number
  /** Прошлые визиты, последний первым, до трёх: ISO-дата и что делали (графа «Tratament», иначе услуга). */
  last: { date: string; what: string }[]
  /** Первая запись после этого визита (не после «сегодня»): ISO-дата, «HH:MM», услуга; нет — null. */
  next: { date: string; time: string; what: string } | null
  risks: VisitRisk[]
  /** Собран ли анамнез. */
  anam: boolean
  /** Дата опроса, где отрицал все болезни списка, иначе null: без рисков — серое «Neagă afecțiunile din chestionar». */
  denies: string | null
  /** Активный план: зуб, процедура, «în lucru». */
  plan: { tooth: number | null; proc: string; work: boolean }[]
  /** Неподписанные бланки — то же правило, что у вкладки «Documente» (`core/forms.marks`); всё подписано — []. */
  docs: VisitDoc[]
  /** Неявки за 12 месяцев до дня экрана, раньше этого визита: ISO-даты, свежие первыми. */
  noshow: string[]
  /** Поздние отмены пациента (меньше суток до визита) за те же 12 месяцев; отмена клиникой и неизвестно чья — нет. */
  late_cancel: string[]
  lab: VisitLab[]
  /* Денег здесь нет: долг — в фише и у статистики. */
}

/** Работа не в клинике (`core/lab.visit_marks`), статус — сегодняшний: `vine` — срок позже дня визита, `neprimita` — срок прошёл или не задан, `gata` — не забрана. */
export interface VisitLab {
  nr: number
  state: 'vine' | 'neprimita' | 'gata'
  due: string | null
  work: string
  lab: string
}

/** Бланк без подписи: `none` — нет подписанного, `stale` — план изменён после подписи; `sign` — подписать на экране. */
export interface VisitDoc {
  key: string
  state: 'none' | 'stale'
  sign: boolean
}

/** Где мы стоим: свежий день в ответе действия приезжает для ЭКРАНА. */
function screen(date: string, doctor: string, f = ''): string {
  const q = new URLSearchParams()
  if (date) q.set('date', date)
  if (doctor) q.set('doctor', doctor)
  if (f) q.set('f', f)
  const tail = q.toString()
  return tail ? `?${tail}` : ''
}

export interface NewAppt {
  date: string
  time: string
  doctor: string
  service: string
  name: string
  phone: string
  nophone: boolean
  birth: string
  /** Галочка «SMS reminder» — только ТРОНУТАЯ (`SmsBox`); нет поля —
   *  `sms_off` пациента сервер не трогает. */
  sms?: boolean
  /** Галочка «Vizita a avut loc»: только на прошедший день — визит ложится сразу «finalizată»; нет поля — нет. */
  done?: boolean
  /** «Durată» — только тронутая: нет поля — длительность услуги, есть — эта, и смена процедуры её не перебьёт. */
  duration?: number
  /** Кабинет — только ВЫБРАННЫЙ в окне; нет поля — первый свободный у врача. */
  room?: string
  /** Фиша, выбранная в окне: визит ей по номеру, имя и телефон сервер не читает. */
  pid?: number
  /** Галочка «Vrea mai devreme» — только поставленная; нет поля — без просьбы. */
  earlier?: boolean
  /** Заявка пациента, из которой запись: удача закрывает её, отказ оставляет открытой.
   *  `visit` — человек согласился на ещё один при этом, уже стоящем. */
  cerere?: { id: string; rev: number; visit?: number }
  /** Бронь, чей час занимает запись: вписали, освободили или перенесли (`was` — какой её видели) — отказ. */
  hold?: number
  was?: Was
  /** Поручение с телефона, взамен которого запись: удача закрывает его. */
  por?: string
}

export interface NewNote {
  date: string
  time: string
  doctor: string
  text: string
  until: number
}

const dated = (reply: Promise<ApiResult<DayModel>>) => reply.then((r) => {
  if (r.data.form) r.data.form.got = Date.now()
  return r
})

const act = (path: string, body: unknown) => dated(api.post<DayModel>(path, body))

export const day = {
  get: (date: string, doctor: string, f = '', signal?: AbortSignal) =>
    dated(api.get<DayModel>(`/schedule/day${screen(date, doctor, f)}`,
      signal ? { signal } : {})),

  /** Форма окна вне журнала: даты никто не назвал, и день с непрошедшим часом выбирает сервер (`eng.open_day`). */
  opening: (signal?: AbortSignal, date = '') =>
    api.get<DayModel>(`/schedule/day?screen=new_appt${date ? `&date=${date}` : ''}`, signal ? { signal } : {}),

  add: (at: string, doctor: string, f: string, body: NewAppt) =>
    act(`/schedule/appointments${screen(at, doctor, f)}`, body),

  /** Запись из окна шапки вне дня журнала: дня экрана нет, ответ — код и слово; тело то же `NewAppt`. */
  record: (body: NewAppt) =>
    api.post<void>('/schedule/appointments?screen=new_appt', body),

  /** С чем стоит галочка «SMS reminder» для этого номера: согласие того, в
   *  чью карточку ляжет запись, у нового — `true`. Номер — телом, не адресом. */
  smsOf: (phone: string, signal?: AbortSignal) =>
    api.post<{ sms: boolean }>('/schedule/sms-of', { phone }, signal ? { signal } : {}),

  note: (at: string, doctor: string, f: string, body: NewNote) =>
    act(`/schedule/notes${screen(at, doctor, f)}`, body),

  /** `was` — текст, с которого правили: в базе уже другой — отказ `comment_stale`, чужая правка цела. */
  comment: (at: string, doctor: string, f: string, id: number, comment: string, was?: string) =>
    act(`/schedule/appointments/${id}/comment${screen(at, doctor, f)}`, was === undefined ? { comment } : { comment, was }),

  /** `seen` — каким визит стоял на экране: в базе он уже другой — отказ, чужая правка цела. */
  status: (at: string, doctor: string, f: string, id: number, to: string, by: string | undefined, seen: Was) =>
    withWas(id, seen, { status: to }, (was) =>
      act(`/schedule/appointments/${id}/status${screen(at, doctor, f)}`, { to, ...(by ? { by } : {}), was })),

  /** `hold: true` — у часа, где уже есть пациент, сервер откажет, а не отменит визит. */
  hold: (at: string, doctor: string, f: string, id: number, to: string, seen: Was) =>
    withWas(id, seen, { status: to }, (was) =>
      act(`/schedule/appointments/${id}/status${screen(at, doctor, f)}`, { to, hold: true, was })),

  /** На какие услуги можно сменить процедуру (`visits.service_refusal`); правду при смене говорит POST под замком. */
  serviceOptions: (id: number, signal?: AbortSignal) =>
    api.get<ServiceOptions>(
      `/schedule/appointments/${id}/service`, signal ? { signal } : {}),

  /** Смена процедуры у стоящей записи: ответ — свежий день, как у комментария. */
  service: (at: string, doctor: string, f: string, id: number, serviceId: string) =>
    act(`/schedule/appointments/${id}/service${screen(at, doctor, f)}`,
      { service_id: serviceId }),

  /** Длительность визита руками: ответ — свежий день. */
  duration: (at: string, doctor: string, f: string, id: number, minutes: number) =>
    act(`/schedule/appointments/${id}/duration${screen(at, doctor, f)}`, { minutes }),

  room: (at: string, doctor: string, f: string, id: number, room: string) =>
    act(`/schedule/appointments/${id}/room${screen(at, doctor, f)}`, { room }),

  move: (at: string, doctor: string, f: string, id: number,
         body: { date: string; time: string; doctor: string; room?: string }, seen: Was) =>
    withWas(id, seen, { date: body.date, time: body.time, doctor: body.doctor }, (was) =>
      act(`/schedule/appointments/${id}/move${screen(at, doctor, f)}`, { ...body, was })),

  /** Отметка звонка из окна и меню — маршрут «De confirmat» главной; дню журнала он отвечает свежим днём. */
  call: (at: string, doctor: string, f: string, id: number, result: CallResult) =>
    act(`/schedule/desk/call/${id}${screen(at, doctor, f)}`, { result }),
  /** Крестик «Am văzut» — на минутах с экрана (`dash.lateSeen`). */
  lateSeen: (at: string, doctor: string, f: string, id: number, minutes: number) =>
    act(`/schedule/appointments/${id}/late/seen${screen(at, doctor, f)}`, { minutes }),
  earlier: (at: string, doctor: string, f: string, id: number, on: boolean) =>
    act(`/schedule/appointments/${id}/earlier${screen(at, doctor, f)}`, { on }),
}
