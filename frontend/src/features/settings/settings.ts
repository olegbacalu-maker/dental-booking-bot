import { api, type ApiResult } from '../../services/api'
import type { ServerNotice } from '../../components/Notice'
import type { NoutNotes } from '../noutati/noutati'

/* Формы ответов — bot/app/modules/settings/api.py. HTML здесь (справка FAQ, проза
   «Acces din rețea») — текст СЕРВЕРА, не данные пользователя. */

/** Кусок строки состояния плитки: текст, иконка с текстом (и тоном), точка цвета. */
export interface HintPart {
  t?: string
  icon?: string
  tone?: 'amber' | 'red'
  dot?: string
}

export interface HubTile {
  href: string
  icon: string
  tone: string
  label: string
  hint: HintPart[]
  /** Ключ группы из `groups`: порядок и подписи групп задаёт сервер. */
  group: string
}

export interface HubData {
  tiles: HubTile[]
  groups: { key: string; label: string }[]
}

export interface LanData {
  enabled: boolean
  ip: string
  port: number
  url: string
  /** null — проверить нечем (нет netsh). */
  firewall: boolean | null
  /** Учётки, с которыми сеть не включится (PIN короче `min` или длина
      неизвестна); `blocked` — кнопка включения закрыта. Список — в `blocks.pins`. */
  pins: { min: number; short: string[]; unknown: string[]; blocked: boolean }
  blocks: { intro: string; status: string; pins: string; firewall: string; tips: string }
}

export interface LanSaved {
  enabled: boolean
  /** Программа сама закрывается и стартует заново (планировщик отработал). */
  restart: boolean
  /** Что сказать человеку про перезапуск; пусто вне настольного издания. */
  text: string
  note: string
}

export interface FaqItem {
  icon: string
  question: string
  /** HTML ответа — серверный текст с иконками. */
  answer: string
}

export interface FaqData {
  items: FaqItem[]
  contact: string
}

/** null — закрыто; [от, до]; [от, до, пауза от, пауза до]. Часы целые. */
export type DayHours = null | [number, number] | [number, number, number, number]

export interface HoursData {
  hours: Record<string, DayHours>
  range: { min: number; max: number }
  days: { key: string; label: string }[]
}

/** Строка таблицы услуг. */
export interface ServiceEntry {
  id: string
  ro: string
  ru: string
  price: string
  duration: number
  /** Ключ палитры или пусто (авто). */
  color: string
  urgent: boolean
  /** id врачей; пусто = все. */
  docs: string[]
  /** «Rechemări»: срок отзыва, месяцев; 0 — не участвует; нет ключа — «не сообщали», сервер берёт из конфига. */
  recall?: number
  /** Где показывается (`both` — агенда и план). Нет ключа в строке — «не сообщали»: сервер берёт из профиля. */
  where?: 'both' | 'agenda' | 'plan'
  /** Категория прайса; «Setări › Servicii» её не правит и не шлёт. */
  cat?: string
}

/** Тело записи: только тронутое. `was` — прежние значения тронутых полей, у удалённой — вся строка. */
export interface ServicesForm {
  services: Record<string, Partial<ServiceEntry>>
  new: Omit<ServiceEntry, 'id'>[]
  removed: string[]
  was: Record<string, Partial<ServiceEntry>>
}

export interface ServicesData {
  /** ВСЕ услуги профиля, и строки «только plan» тоже: экран показывает вид агенды */
  services: ServiceEntry[]
  cats?: { id: string; name: string }[]
  palette: Record<string, string>
  durations: number[]
  dur_step?: number
  dur_max?: number
  /** Белый список сроков отзыва с нулём впереди (`core/recall.MONTHS`). */
  recalls: number[]
  doctors: { id: string; name: string }[]
}

/** Шаблоны дневника визита по услуге (`/api/settings/templates`). */
export type TplFieldId = 'acuze' | 'examen' | 'diagnostic' | 'tratament' | 'recomandari'

export interface TemplatesData {
  /** услуги прайса по порядку; у каждой пять граф строками ("" — пусто) */
  services: { id: string; label: string; tpl: Record<TplFieldId, string> }[]
  fields: { id: TplFieldId; label: string; rows: number }[]
  /** метки подстановки — слова сервера (`core/visit_tpl`) */
  marks: { tooth: string; date: string }
  /** заглушка «Exemplu, editați» для пустого шаблона */
  example: Record<TplFieldId, string>
  /** встроенные заготовки («Șabloane generale») для «Copiază din șablon general»; «__» уже {dinte} */
  general: { id: string; label: string; values: Record<TplFieldId, string> }[]
  max: number
}

/** Только ТРОНУТЫЕ услуги и графы: нет ключа — «не сообщали». */
export type TemplatesForm = Record<string, Partial<Record<TplFieldId, string>>>

/** Строка шаблона плана: услуга прайса (`service_id`) или свободный текст (ключ пуст). */
export interface PlanTplRow {
  procedure: string
  service_id: string
  /** строке нужен зуб («cu dinte») — зуб выбирают при вставке в план */
  tooth: boolean
  /** цена в леях; null — из прайса на день вставки */
  price: number | null
}

export interface PlanTemplate {
  id: string
  name: string
  note: string
  rows: PlanTplRow[]
}

/** Шаблоны плана лечения (`/api/settings/plan-templates`). */
export interface PlanTemplatesData {
  templates: PlanTemplate[]
  /** прайс для выбора процедуры; `price` — строка прайса, как её написала клиника */
  services: { id: string; label: string; price: string; cat?: string; cat_name?: string }[]
  /** id только что созданных, в порядке `new` тела записи */
  created: string[]
  max: { name: number; note: number; rows: number; price: number; templates: number }
}

/** Строка в теле записи: услуга по ключу или текст; цена числом или null. */
export type PlanTplRowForm = Pick<PlanTplRow, 'tooth' | 'price'> & Partial<Pick<PlanTplRow, 'procedure' | 'service_id'>>

/** Группы врачей (`/api/settings/doctor-groups`): врачи — ключами справочника, архивных сервер не шлёт. */
export interface DoctorGroup {
  id: string
  name: string
  doctors: string[]
}

export interface DoctorGroupsData {
  groups: DoctorGroup[]
  /** id только что созданных, в порядке `new` тела записи */
  created: string[]
  max: { name: number; groups: number; doctors: number }
}

/** Тело записи — только тронутое. */
export interface DoctorGroupsForm {
  groups?: Record<string, { name?: string; doctors?: string[] }>
  new?: { name: string; doctors: string[] }[]
  deleted?: string[]
}

/** Только ТРОНУТОЕ: правка полей по id, новые шаблоны, удалённые. Строки — одно поле, целиком. */
export interface PlanTemplatesForm {
  templates?: Record<string, { name?: string; note?: string; rows?: PlanTplRowForm[] }>
  new?: { name: string; note: string; rows: PlanTplRowForm[] }[]
  deleted?: string[]
}

/** Экран «Șabloane»: обе вкладки одним ответом загрузчика. */
export interface TemplatesAll {
  consult: TemplatesData
  plan: PlanTemplatesData
}

export interface ThemeStyle {
  key: string
  label: string
  hint: string
  vars: Record<string, string>
}

/** Вариант меню (фирменное / нейтральное): переменные :root для предпросмотра. */
export interface ThemeMenu {
  key: string
  label: string
  hint: string
  vars: Record<string, string>
}

/** Шрифт интерфейса: набор семейств — значение `--font`. */
export interface ThemeFont {
  key: string
  label: string
  hint: string
  stack: string
}

/** Вид карточки визита на сетках (`<html data-card>`): name | time. */
export interface ThemeCard {
  key: string
  label: string
  hint: string
}

export interface ThemeData {
  style: string
  primary: string
  custom: boolean
  menu: string
  font: string
  card: string
  styles: ThemeStyle[]
  menus: ThemeMenu[]
  fonts: ThemeFont[]
  cards: ThemeCard[]
  presets: { hex: string; name: string }[]
  /** Палитры сервера: стиль → hex набора → переменные :root. */
  palettes: Record<string, Record<string, Record<string, string>>>
  logo: string | null
  logo_topbar: boolean
  /** Кнопка одонтограммы в блоке визита на сетках: on | hover | off. */
  odo_btn: string
  odo_modes: ThemeCard[]
  /** Врачей в ряд на сетках: auto | 3–6. */
  cols: string
  cols_modes: { key: string; label: string }[]
  /** Заливка плитки на сетках: service | status. */
  tile_fill: string
  fill_modes: ThemeCard[]
  logo_max_mb: number
}

export interface ThemeForm {
  style: string
  /** hex из набора или 'custom'. */
  primary: string
  custom: string
  logo_topbar: boolean
  menu: string
  font: string
  card: string
  odo_btn: string
  cols: string
  tile_fill: string
}

export interface UserRow {
  id: string
  name: string
  role: string
  doctor_id: string
  /** «13.08.2026 14:02» или пусто — с сервера, в часах клиники. */
  last_login: string
}

export interface SecurityData {
  users: UserRow[]
  /** Подписи ролей: director / receptie / medic. */
  roles: Record<string, string>
  doctors: { id: string; name: string }[]
  /** id вошедшего — свою учётку удалить нельзя. */
  me: string
  pin: { min: number; max: number }
  /** Открыто не с ПК программы — учётки только читаются (`auth.LOCAL_ONLY`). */
  remote: ServerNotice | null
  /** Выбор директора «Setările clinicii le schimbă»; null (или нет ключа) — блока нет. */
  clinic_by?: ClinicBy | null
  /** «Modificări în setări» — только директору; null (или нет ключа) — блока нет. */
  changes?: SettingsChanges | null
}

/** Правки профиля клиники и выборы директора за `days` дней, свежие первыми. Строки —
 *  готовые строки летописи сервера, экран их не собирает. */
export interface SettingsChanges {
  days: number
  /** Строк больше, чем отдаёт сервер: самые старые не показаны. */
  cut: boolean
  rows: { id: number; at: string; who: string; text: string }[]
}

/** «Setările clinicii le schimbă» — выбор директора. Заголовок, варианты и перечни
 *  плиток — сервера: они считаются из таблицы прав, экран их не знает. */
export interface ClinicBy {
  title: string
  value: string
  options: { value: string; label: string }[]
  /** Плитки Setări, которые откроются регистратуре. */
  opens: string[]
  /** Плитки, которые останутся у директора при любом выборе. */
  stays: string[]
  /** Что ещё остаётся директору и где второй выбор — одной строкой. */
  note: string
  /** Открыто не с ПК программы: выбор только читается (`only_local`). */
  remote: ServerNotice | null
}

/** Правка сотрудника: только тронутое; `was` — роль и врач, какими их показывала строка. */
export interface UserForm {
  uid: string
  role?: string
  doctor_id?: string
  pin?: string
  was: { role?: string; doctor_id?: string }
}

/** Новая учётка: id выбирает сервер по имени, у врача имя — из каталога
 *  врачей (`_apply_user`); занятый id чужую учётку не правит. */
export interface NewUserForm {
  new: true
  name: string
  role: string
  doctor_id: string
  pin: string
}

/** Что показывает раздел шифрования. Четвёртого состояния («ключ не читается»)
 *  здесь не бывает — оно уводит программу в режим восстановления при старте. */
export type CryptState = 'off' | 'pending' | 'on'

export interface CryptData {
  state: CryptState
  /** Проза состояния — серверный текст; пустая строка — «в этом состоянии блока нет». */
  blocks: { status: string; what: string; cost: string; limit: string; note: string }
  /** Адрес печатного листа восстановления. Он остаётся серверной страницей. */
  sheet: string
  /** Открыто не с ПК программы — лист и переключение только там. */
  remote: ServerNotice | null
}

export interface CryptPrepared {
  sheet: string
}

export interface CryptStopped {
  /** Программа сама закрывается и стартует заново (планировщик отработал). */
  restart: boolean
  /** Что сказать человеку про перезапуск; пусто вне настольного издания. */
  text: string
  note: string
}

/** Что программа знает про обновление. Слова — серверные: в них едут номера
 *  версий и причина, по которой файла ещё нет. */
export interface SystemUpdate {
  state: 'self' | 'pending' | 'link' | 'fresh' | 'unknown' | 'checking'
  /** Имя значка из icons.ts; пусто — значка у этого состояния нет. */
  icon: string
  text: string
  latest: string
  /** Адрес страницы релиза; непуст только когда скачивать надо руками. */
  url: string
  /** Что нового в новой версии (описание выпуска); null — новее нет или описания нет. */
  notes?: NoutNotes | null
}

/** Ответ под кнопкой «Trimite o notificare de test». `pending` — Windows ещё
 *  не сказала, чем кончилось: экран перечитывает состояние сам. */
export interface SystemNoticeTest {
  state: string
  tone: string
  icon: string
  /** начало фразы — жирным */
  lead: string
  text: string
  pending: boolean
}

/** Строка «Notificări Windows»: что Windows сделает с уведомлением у часов.
 *  Знает это окно программы и сообщает серверу кодами; слова — сервера. */
export interface SystemNotices {
  state: string
  why: string
  centre: boolean
  icon: string
  tone: string
  text: string
  sub: string
  /** показать «Deschide setările Windows» (в окне программы; в браузере второго ПК её нет) */
  settings: boolean
  test: SystemNoticeTest | null
}

/** «Cine actualizează programul» — выбор директора. Варианты и подписи — сервера:
 *  следующий режим появится в списке без правки экрана. */
export interface SystemUpdaters {
  value: string
  options: { value: string; label: string }[]
  /** Где регистратура нажимает и какое условие Windows — одной строкой. */
  note: string
  /** Не с ПК программы: выбор показан словами, переключатель выключен. */
  remote: ServerNotice | null
}

export interface SystemData {
  /** Весь экран — у директора. */
  scope: 'full'
  /** Не с ПК программы: кнопку обновления экран заменяет словами. */
  remote: ServerNotice | null
  /** null — строки нет: людей нет (облако) или выбирать не вправе. */
  updaters: SystemUpdaters | null
  version: string
  db: string
  /** Путь и объяснение, что в нём лежит. Пустой путь — строки нет вовсе. */
  folder: { path: string; hint: string }
  update: SystemUpdate
  /** Непусто только на НЕ-stable: этот компьютер видит версии раньше клиник. */
  channel: { name: string; warn: string; note: string } | null
  access: { icon: string; text: string }
  /** null вне настольного издания: у облака диск не наш. */
  bitlocker: { tone: string; icon: string; text: string } | null
  /** Копии картотеки: последняя локальная, последняя внешняя и куда; `tone` warn — ровно при `alert`. */
  backup: { tone: string; daily: string; local: string; external: string; alert: string; href: string }
  feedback: string
  /** Два абзаца о том, что программа работает локально (RO и RU). */
  privacy: string
  /** Запись в «Программах и компонентах»: `found=false` — установка копированием, чинить нечего; `stale` — версия отстала, правка — только за UAC. */
  uninstall: { found: boolean; version: string; stale: boolean; hive: string }
  /**
   * Запуск вместе с Windows (Tauri, контракт § 2): `on` — ФАКТ из реестра учётки,
   * а не запись в настройках. null — строки нет: движок запущен не собранной
   * оболочкой Tauri (сервер, исходники). `other` — наше значение ведёт к другому exe; `hint` —
   * подсказка включить на ПК с «Acces din rețea».
   */
  autostart: { on: boolean; other: string; hint: string } | null
  /** null — программа запущена не окном Tauri (сервер, исходники): строки нет. */
  notices: SystemNotices | null
}

/** Регистратура, которой директор дал обновлять: версия и кнопка, остального
 *  сервер не отдаёт. */
export interface SystemUpdateOnly {
  scope: 'update'
  version: string
  update: SystemUpdate
  remote: ServerNotice | null
}

export type SystemModel = SystemData | SystemUpdateOnly

/* ---- копии картотеки: core/backup_loop, core/restore ---- */

/** Состояние внешней копии по расписанию — ФАКТЫ сервера (даты, отказы),
 *  как строка «Folderul cu date»: второе описание здесь протухло бы. */
export interface BackupAuto {
  /** Выключатель «Copie zilnică automată» (clinic.json › backup.enabled; нет ключа — включено). */
  enabled: boolean
  folder: string
  /** «Ultima copie: at → where»: новейшая из двух; `where` пусто — на этом компьютере. */
  last: { at: string; where: string }
  has_pass: boolean
  /** Пароль сохранён, но не читается на этой машине (другая учётка Windows). */
  pass_unreadable: boolean
  local_at: string
  local_error: string
  ext_at: string
  ext_error: string
  ext_stale: boolean
  stale_days: number
  keep: number
  /** Текст янтарной строки директора; пусто — всё в порядке. */
  alert: string
}

export interface BackupCopy {
  name: string
  /** «17.10.2026 09:30» — часы клиники. */
  made: string
  /** «17.10.2026» — день для группировки истории. */
  day: string
  size: number
}

/** Принятая копия: что внутри — показывается ДО подтверждения. */
export interface RestoreSummary {
  kind: 'archive' | 'local'
  source: string
  name: string
  made: string
  files: number
  encrypted: boolean
  clinic: string
  patients: number
  appointments: number
  documents: number
  schema: number
}

export interface BackupData {
  min_pass: number
  filename: string
  auto: BackupAuto
  restore: {
    local: BackupCopy[]
    archives: BackupCopy[]
    staged: RestoreSummary | null
    /** Заказ лаунчеру уже лежит: восстановление — при следующем старте. */
    pending: boolean
    schema: number
  }
  /** Открыто не с ПК программы — экспорт, папка, выключатель и восстановление только там (`auth.LOCAL_ONLY`). */
  remote: ServerNotice | null
}

export type BackupAutoForm = { enabled: boolean } | { folder: string; password: string }

export interface RestoreStageForm {
  kind: 'local' | 'archive' | 'path'
  name?: string
  path?: string
  password?: string
}

export interface RestoreOrdered extends BackupData {
  restart: boolean
  /** Что сказать про перезапуск; пусто вне настольного издания. */
  text: string
  note: string
}

/* ---- SMS-пакет: Setări › SMS — bot/app/modules/settings/api.py ---- */

/** Переключатели клиники — те же ключи, что в clinic.json › sms (sms_plan.settings). */
export interface SmsSettingsForm {
  day_before: { on: boolean; hour: number; variant: string }
  same_day: { on: boolean; hours: number; variant: string }
  phone_line: boolean
  /** Кнопка «SMS» в «Rechemări», по умолчанию включена; вариант — `options.recall_variants`, предпросмотр — `previews.recall`. */
  recall: { on: boolean; variant: string; auto: boolean }
  /** Ответ пациента ссылкой (Premium): `confirm` — галочка в «Cu o zi înainte», `notify` — плашка на главной; нет ключа — блока нет. */
  link?: SmsLinkForm
}

/** Ключ `link` настроек SMS: ответ ссылкой и места SMS-ом (Premium). Ключей мест может не быть
 *  у прежнего сервера — блок мест читает их с умолчаниями. `offer_ack` пишет только сервер. */
export interface SmsLinkForm {
  confirm: boolean
  notify: boolean
  /** SMS о свободном месте желающим «Vrea mai devreme». */
  offer?: boolean
  /** Нажатие «Vreau acest loc» переносит само (только после «Am citit și accept»). */
  offer_auto?: boolean
  /** Потолок SMS о местах в день. */
  offer_daily?: number
  /** До какой глубины цепочки место предлагается SMS-ом (0 — нет). */
  offer_chain?: number
  offer_ack?: { ed: number; by: string; at: string } | null
  /** Страница визита на телефоне пациента; нет ключа — включена. */
  page?: boolean
  /** «Cum ajung» на этой странице. */
  way?: boolean
  /** Ссылка на страницу визита в напоминании у клиники без права ответа (Plus). */
  plus?: boolean
}

/** Вариант текста: `parts` — сколько SMS он обещает (румынский, худший случай); `null` — личный текст. */
export interface SmsVariant { key: string; label: string; parts?: number | null }

/** Ответ пациента ссылкой — состояние для экрана (`plink_loop.screen`). */
export interface SmsLink {
  /** Право `sms_link` в файле лицензии (Premium). */
  allowed: boolean
  until: string
  confirm: boolean
  /** Работает: право И галочка. */
  on: boolean
  notify: boolean
  notify_on: boolean
  /** У какого напоминания ссылка (`day_before`). */
  event: string
  /** Чем заперт `textul` этого напоминания при `on`. */
  variant: string
  /** Сколько SMS стоит напоминание со ссылкой. */
  parts: number
}

/** Подарки Premium из счёта облака. `bonus_day` — день начисления в часах клиники. */
export interface SmsGifts { bonus_units: number; bonus_day: string; name_free: boolean }

export interface SmsPreview {
  text: string
  /** Сколько SMS стоит текст — счёт сервера (sms_rule.parts); больше одной — словами на экране. */
  segments: number
}

export interface SmsAccount {
  balance: number
  /** От какого имени уходят SMS сейчас (общее DentPilot, пока своё не одобрено). */
  from: string
  sender: string
  sender_state: string
  sender_note: string
  sender_until: string
  /** Конец оплаченного года имени — день в часах клиники; `sender_over` — год кончился, имя не действует. */
  sender_day?: string
  sender_over?: boolean
  packs: { units: number; price: number }[]
  name_price: number
  name_days: number
  daily_cap: number
  used_today: number
  /** Ожидающие ноты SMS (пакет, год имени); `null` или поля нет — видна только нота последнего заказа. */
  notes?: SmsNote[] | null
  /** Год имени отправителя у облака: `free` — имя включено в Premium, оплаченный на год. */
  name_year?: string | null
  /** Подарки Premium; `null` или поля нет — облако их не шлёт: строк нет. */
  gifts?: SmsGifts | null
}

/** Нота SMS: поля ответа заказа, они же — у нот счёта. `pay_url` — страница оплаты DentPilot;
 *  пусто — карты нет (maib не настроен или адрес не того сервера), остаётся перевод. */
export interface SmsNote {
  kind: string
  reference: string
  amount: number
  units: number | null
  pay_url: string
}

export interface SmsLow {
  left: number
  /** Порог, до которого опустился остаток: 30 у платного, 10 в пробном периоде. */
  limit: number
  trial: boolean
  title: string
  text: string
}

export interface SmsData {
  /** Есть кого спрашивать: файл лицензии с `renew`. Нет — SMS взять неоткуда. */
  available: boolean
  /** Сервер предлагает пакет этой клинике (выключатель на сервере). */
  offered: boolean
  /** Сервер пустит отправку: включён, план и имя в порядке. */
  enabled: boolean
  /** Пакет работает: сервер пускает и хоть одно событие включено. */
  active: boolean
  /** Почему нельзя сейчас — проза сервера; пусто, когда можно. */
  why: string
  /** Код отказа сервера (`sms_basic` — тариф DentPilot Basic, `sms_off` — выключено тумблером облака); пусто, когда можно. */
  blocked: string
  account: SmsAccount | null
  settings: SmsSettingsForm
  options: {
    hours: number[]; leads: number[]; variants: SmsVariant[]
    recall_variants: { key: string; label: string }[]
    /** Потолок автоматических рекламаций в день — константа сервера, экран её печатает. */
    recall_auto_daily: number
    /** Пределы потолка SMS о местах в день [от, до] и самая глубокая цепочка. */
    offer_daily?: [number, number]
    offer_chain?: number
  }
  /** Предпросмотр: событие → вариант → язык → текст с данными клиники. */
  previews: Record<string, Record<string, Record<string, SmsPreview>>>
  /** `parts` — SMS на визит по событию (0 — выключено); `month` уже считает части. */
  forecast: { visits: number; month: number; daily: number; days_left: number | null; parts?: Record<string, number> }
  /** «Мало SMS» по штукам (`sms_loop.low`): то же правило и те же слова, что у
   *  пункта меню и уведомления у часов; null — остатка хватает. */
  low: SmsLow | null
  counts: { queued: number; today: number; delivered: number; failed: number }
  /** `at` — UTC для проверок; `when` — то же время в поясе клиники, «dd.mm.yyyy HH:MM» */
  last: { at: string | null; when: string; outcome: string; error_text: string }
  /** Директор: «Comandă» (пополнение, имя), тестовая SMS. */
  can_order: boolean
  clinic: { name: string; phone: string }
  /** Контакты DentPilot — для возобновления выключенного пакета. */
  support: { phone: string; email: string }
  /** Ответ пациента ссылкой; нет поля — блока нет. */
  link?: SmsLink
  /** Ссылка на визит без вопроса (Plus): уходит ли, сколько SMS стоит, предпросмотр по языкам. */
  visit?: { on: boolean; parts: number; preview: Record<string, SmsPreview> }
  /** Места SMS-ом: кто вправе включать SMS о местах (`PERM_PLACES`) и автоперенос (директор). */
  can_places?: boolean
  can_auto?: boolean
  /** Редакция текста окна «Am citit și accept» — уходит назад `offer_accept`. */
  offer_edition?: number
  /** Стоп-краны DentPilot: SMS о местах и автоперенос остановлены поставщиком. */
  offer_stop?: { sms: boolean; auto: boolean }
  /** Строка чисел окна «Am citit și accept» за 30 дней; пусто — нажатий не было. */
  offer_stats?: string
}

export interface SmsOrder extends SmsNote {
  created: boolean
  /** Свежие данные экрана: счёт перечитан после заказа, нота уже в `account.notes`. */
  screen?: SmsData
}

export const settings = {
  sms: (signal?: AbortSignal): Promise<ApiResult<SmsData>> =>
    api.get<SmsData>('/settings/sms', signal ? { signal } : {}),
  /** `accept` — редакция окна «Am citit și accept», когда директор включает автоперенос. */
  smsSave: (form: SmsSettingsForm, accept?: number): Promise<ApiResult<SmsData>> =>
    api.post<SmsData>('/settings/sms', accept === undefined ? form : { ...form, offer_accept: accept }),
  smsRefresh: (): Promise<ApiResult<SmsData>> =>
    api.post<SmsData>('/settings/sms/refresh', {}),
  smsOrder: (pack: number): Promise<ApiResult<SmsOrder>> =>
    api.post<SmsOrder>('/settings/sms/order', { pack }),
  smsOrderName: (): Promise<ApiResult<SmsOrder>> =>
    api.post<SmsOrder>('/settings/sms/order', { name: 1 }),
  smsSender: (name: string): Promise<ApiResult<SmsData>> =>
    api.post<SmsData>('/settings/sms/sender', { name }),
  smsTest: (phone: string): Promise<ApiResult<undefined>> =>
    api.post<undefined>('/settings/sms/test', { phone }),
  security: (signal?: AbortSignal): Promise<ApiResult<SecurityData>> =>
    api.get<SecurityData>('/settings/security', signal ? { signal } : {}),
  userSave: (form: UserForm | NewUserForm): Promise<ApiResult<SecurityData>> =>
    api.post<SecurityData>('/settings/users', form),
  userDelete: (uid: string): Promise<ApiResult<SecurityData>> =>
    api.post<SecurityData>(`/settings/users/${encodeURIComponent(uid)}/delete`, {}),
  clinicBy: (value: string): Promise<ApiResult<SecurityData>> =>
    api.post<SecurityData>('/settings/security/clinic-by', { value }),
  pinChange: (old_pin: string, new1: string, new2: string): Promise<ApiResult<undefined>> =>
    api.post<undefined>('/settings/pin', { old_pin, new1, new2 }),
  backup: (signal?: AbortSignal): Promise<ApiResult<BackupData>> =>
    api.get<BackupData>('/settings/backup', signal ? { signal } : {}),
  /** Только тронутое: выключатель — {enabled}, форма — {folder, password}; нет ключа ≠ стереть. */
  backupAuto: (form: BackupAutoForm): Promise<ApiResult<BackupData>> =>
    api.post<BackupData>('/settings/backup/auto', form),
  backupRun: (): Promise<ApiResult<BackupData>> =>
    api.post<BackupData>('/settings/backup/auto/run', {}),
  restoreStage: (form: RestoreStageForm): Promise<ApiResult<BackupData>> =>
    api.post<BackupData>('/settings/backup/restore/stage', form),
  restoreConfirm: (): Promise<ApiResult<RestoreOrdered>> =>
    api.post<RestoreOrdered>('/settings/backup/restore/confirm', {}),
  restoreCancel: (): Promise<ApiResult<BackupData>> =>
    api.post<BackupData>('/settings/backup/restore/cancel', {}),
  services: (signal?: AbortSignal): Promise<ApiResult<ServicesData>> =>
    api.get<ServicesData>('/settings/services', signal ? { signal } : {}),
  /** Вид агенды (`scope: "agenda"`): строки «только plan», которых нет в теле, сервер переносит как есть. */
  servicesSave: (form: ServicesForm): Promise<ApiResult<ServicesData>> =>
    api.post<ServicesData>('/settings/services', { ...form, scope: 'agenda' }),
  templates: (signal?: AbortSignal): Promise<ApiResult<TemplatesData>> =>
    api.get<TemplatesData>('/settings/templates', signal ? { signal } : {}),
  templatesSave: (templates: TemplatesForm): Promise<ApiResult<TemplatesData>> =>
    api.post<TemplatesData>('/settings/templates', { templates }),
  doctorGroups: (signal?: AbortSignal): Promise<ApiResult<DoctorGroupsData>> =>
    api.get<DoctorGroupsData>('/settings/doctor-groups', signal ? { signal } : {}),
  doctorGroupsSave: (form: DoctorGroupsForm): Promise<ApiResult<DoctorGroupsData>> =>
    api.post<DoctorGroupsData>('/settings/doctor-groups', form),
  planTemplates: (signal?: AbortSignal): Promise<ApiResult<PlanTemplatesData>> =>
    api.get<PlanTemplatesData>('/settings/plan-templates', signal ? { signal } : {}),
  planTemplatesSave: (form: PlanTemplatesForm): Promise<ApiResult<PlanTemplatesData>> =>
    api.post<PlanTemplatesData>('/settings/plan-templates', form),
  theme: (signal?: AbortSignal): Promise<ApiResult<ThemeData>> =>
    api.get<ThemeData>('/settings/theme', signal ? { signal } : {}),
  themePalette: (hex: string, style: string): Promise<ApiResult<Record<string, string>>> =>
    api.get<Record<string, string>>(
      `/settings/theme/palette?c=${encodeURIComponent(hex)}&style=${encodeURIComponent(style)}`,
    ),
  themeSave: (form: ThemeForm): Promise<ApiResult<ThemeData>> =>
    api.post<ThemeData>('/settings/theme', form),
  themeLogo: (file: File): Promise<ApiResult<ThemeData>> => {
    const fd = new FormData()
    fd.append('file', file)
    return api.postForm<ThemeData>('/settings/theme/logo', fd)
  },
  themeLogoDelete: (): Promise<ApiResult<ThemeData>> =>
    api.post<ThemeData>('/settings/theme/logo/delete', {}),
  hub: (signal?: AbortSignal): Promise<ApiResult<HubData>> =>
    api.get<HubData>('/settings/hub', signal ? { signal } : {}),
  lan: (signal?: AbortSignal): Promise<ApiResult<LanData>> =>
    api.get<LanData>('/settings/lan', signal ? { signal } : {}),
  lanSave: (mode: 'on' | 'off'): Promise<ApiResult<LanSaved>> =>
    api.post<LanSaved>('/settings/lan', { mode }),
  lanFirewall: (): Promise<ApiResult<{ asked: boolean }>> =>
    api.post<{ asked: boolean }>('/settings/lan/firewall', {}),
  system: (signal?: AbortSignal): Promise<ApiResult<SystemModel>> =>
    api.get<SystemModel>('/settings/system', signal ? { signal } : {}),
  /** «Cine actualizează programul»: ответ — свежая модель экрана. */
  updaters: (value: string): Promise<ApiResult<SystemData>> =>
    api.post<SystemData>('/settings/system/updaters', { value }),
  systemCheck: (): Promise<ApiResult<SystemData>> =>
    api.post<SystemData>('/settings/system/check', {}),
  /** Правка записи установщика за окном UAC; ответ — свежая модель, не «сделано»: итог окна серверу не виден. */
  uninstallSync: (): Promise<ApiResult<SystemData>> =>
    api.post<SystemData>('/settings/system/uninstall-sync', {}),
  /** «Pornește odată cu Windows»: ответ — свежая модель, галочка из реестра. */
  autostart: (on: boolean): Promise<ApiResult<SystemData>> =>
    api.post<SystemData>('/settings/autostart', { on }),
  /** Пробное уведомление у часов. Ответ — модель с «ещё ждём», а не исход:
      был ли баннер, Windows говорит через несколько секунд. */
  noticesTest: (): Promise<ApiResult<SystemData>> =>
    api.post<SystemData>('/settings/notices/test', {}),
  crypt: (signal?: AbortSignal): Promise<ApiResult<CryptData>> =>
    api.get<CryptData>('/settings/crypt', signal ? { signal } : {}),
  cryptPrepare: (): Promise<ApiResult<CryptPrepared>> =>
    api.post<CryptPrepared>('/settings/crypt/prepare', {}),
  cryptStop: (): Promise<ApiResult<CryptStopped>> =>
    api.post<CryptStopped>('/settings/crypt/off', {}),
  faq: (signal?: AbortSignal): Promise<ApiResult<FaqData>> =>
    api.get<FaqData>('/settings/faq', signal ? { signal } : {}),
  hours: (signal?: AbortSignal): Promise<ApiResult<HoursData>> =>
    api.get<HoursData>('/settings/hours', signal ? { signal } : {}),
  /** Только тронутые дни; `was` — какими экран их видел. */
  hoursSave: (hours: Record<string, DayHours>, was: Record<string, DayHours>): Promise<ApiResult<HoursData>> =>
    api.post<HoursData>('/settings/hours', { hours, was }),
}
