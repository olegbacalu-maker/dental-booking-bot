import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { AppLink } from '../../components/AppLink'
import { whenAct } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { defaultNavigate } from '../../hooks/useLoad'
import { asApiError } from '../../services/api'
import { useDialogFromOrigin, useKeepTop } from '../patients/card/dialog'
import { day, svcLabel, type ServiceOption, type StatusAction, type VisitCardView } from './day'
import { CALL_WORDS, type CallResult } from './desk'
import { EarlierRow } from './Earlier'
import { labRows } from './marks'
import type { Room } from './move'
import { DurField, durOk, durRule, type DurRule } from './DurPick'
import { copyText, next, type NextAsk, type NextBooked, type NextModel, type WaHint, type WaText } from './next'
import { askLink, copyLater, ticketUrl, type LinkWhy } from './visitLink'

/* Окно визита в две колонки: слева факты, связь с пациентом и комментарий, справа ход визита и действия, внизу
   шкала. Комментарий правится полный (`cards`): в блоке сетки он обрезан. Кнопки — матрица сервера по классу. */
const T = {
  fisa: 'Fișa pacientului',
  visitNew: 'Completează consultația',
  visitOld: 'Consultația',
  comment: 'Comentariu: alergii, preferințe, de sunat înapoi…',
  save: 'Salvează comentariul',
  svc: 'Procedura',
  svcChange: 'Schimbă procedura',
  svcSave: 'Schimbă',
  svcCancel: 'Renunță',
  dur: 'Durată',
  durChange: 'Schimbă durata',
  /* смена процедуры при длительности, заданной руками: процедура её
     не перебивает — сказать до «Schimbă», а не удивить после */
  durKept: (n: number) => `Durata rămâne ${n} min — aleasă manual.`,
  doctor: 'Medic',
  room: 'Cabinet',
  roomChange: 'Schimbă cabinetul',
  years: (n: number) => `${n} ani`,
  facts: 'Detaliile vizitei',
  visit: 'Vizita',
  acts: 'Acțiuni',
  scale: 'Etapele vizitei',
  planned: 'Programat',
  move: 'Mută',
  tray: 'În altă zi',
  trayHint: 'Programarea rămâne la ora ei până o puneți în altă zi',
  moveHint: 'Mută programarea: altă zi, oră, medic sau cabinet',
  control: 'Control în paralel',
  controlHint: 'Încă un pacient la aceeași oră, în coloana Control a medicului',
  add: 'Adaugă programare',
  addHint: 'Programare nouă pentru acest pacient: peste 1, 2 sau 4 săptămâni sau altă dată',
  addHead: 'Programare nouă peste',
  addOther: 'Alt medic sau altă procedură — în fereastra următoare',
  close: 'Închide',
  done: 'Vizită finalizată.',
  nextHead: 'Următoarea vizită peste',
  nextWeeks: (n: number) => (n === 1 ? '1 săptămână' : `${n} săptămâni`),
  nextOther: 'altă dată…',
  nextOtherHint: 'alegeți ziua',
  nextBooked: 'Următoarea vizită:',
  nextJournal: 'Deschide în jurnal',
  nextMore: 'Încă o programare',
  wa: 'Copiază pentru WhatsApp',
  waHint: 'Copiază mesajul cu ziua, ora și adresa clinicii — îl lipiți în conversația cu pacientul',
  waDone: 'Copiat — lipiți în WhatsApp',
  waFail: 'Nu s-a copiat',
  waBare: 'Copiat fără link',
  waBareHead: 'Mesajul s-a copiat, dar fără link',
  waBareUse: 'Puteți lipi mesajul așa: ziua și ora sunt în el.',
  ticket: 'Tipărește talonul',
  ticketHint: 'Foaie A4 cu ziua, ora și codul QR al vizitei',
  ticketHead: 'Codul QR nu s-a putut pregăti',
  ticketNot: 'Talonul nu s-a tipărit.',
  ticketAgain: 'Reîncearcă',
  ticketBare: 'Tipărește fără cod',
  noServer: 'Nu există legătură cu serverul DentPilot.',
  waManual: 'Copierea automată nu a reușit. Selectați textul de mai jos și copiați-l (Ctrl+C):',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

/* Исход, после которого окно остаётся открытым: у завершённого визита оно
   предлагает следующий. Остальные исходы окно закрывают. */
const DONE = 'done'
const PLANNED = 'confirmed'
/* Сколько чип держит «Copiat», «Copiat fără link» и «Nu s-a copiat». */
const WA_SAY_MS = 3000

/** Исключения ряда исходов — по классу кнопки сервера; всё остальное — ступени. */
const NEG_CLS = ['b-noshow', 'b-cancel']
export function splitActions(actions: StatusAction[]): {
  steps: StatusAction[]; neg: StatusAction[]; reopen: StatusAction | null
} {
  return {
    steps: actions.filter((a) => !NEG_CLS.includes(a.cls) && a.cls !== 'b-reopen'),
    neg: actions.filter((a) => NEG_CLS.includes(a.cls)),
    reopen: actions.find((a) => a.cls === 'b-reopen') ?? null,
  }
}

/** Ступени шкалы: «Programat» и шаги матрицы у запланированного визита, по порядку сервера. */
export function ladderSteps(ladder: StatusAction[]): { to: string; label: string }[] {
  return [{ to: PLANNED, label: T.planned }, ...splitActions(ladder).steps.map((a) => ({ to: a.to, label: a.label }))]
}

/** Отметка звонка в шапке: слово и тон; без отметки — ничего. */
function callPill(c: VisitCardView): { cls: string; text: string; icon: 'check' | 'phone-off' } | null {
  if (c.call === 'ok') return { cls: 'ok', text: c.call_via === 'sms' ? CALL_WORDS.okSms : CALL_WORDS.ok, icon: 'check' }
  if (c.call === 'noanswer') return { cls: 'no', text: CALL_WORDS.no, icon: 'phone-off' }
  if (c.call === 'cant') return { cls: 'no', text: CALL_WORDS.cantSms, icon: 'phone-off' }
  return null
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

interface Props {
  open: boolean
  id: number
  card: VisitCardView & WaHint
  actions: StatusAction[]
  /** Кнопки запланированного визита (`actions.confirmed`): из них шкала берёт ступени и их слова. */
  ladder?: StatusAction[]
  /** День экрана — год в датах строки лаборатории. */
  date?: string
  /** Надгробие: непусто — запись исчезла, действовать не над чем; кнопок тогда не приходит. */
  note?: string
  /** Адрес возврата для дневника визита — та же страница того же дня. */
  back: string
  busy: boolean
  onClose: () => void
  /** `true` — сохранено, окно закрывается; `false` — отказ, набранное остаётся. */
  onComment: (text: string, was?: string, fail?: (text: string) => void) => Promise<boolean>
  onStatus: (to: string, by?: string) => Promise<boolean>
  /** Отметка звонка: сегмент — только при `callable` сервера; окно остаётся открытым, отметка приезжает каналом. */
  onCall?: (result: CallResult) => Promise<boolean>
  /** Переключатель «Vrea mai devreme», когда сервер положил `card.earlier`; окно остаётся открытым. */
  onEarlier?: (on: boolean) => Promise<boolean>
  /** Крестик «Am văzut» на опоздании, о котором предупредил пациент; минуты — те, что показаны. */
  onLateSeen?: (minutes: number) => Promise<boolean>
  /** Смена процедуры: список окно спрашивает само при `service_edit`; `true` — сменено, отказ — словом в окне. */
  onService?: (serviceId: string, fail: (text: string) => void) => Promise<boolean>
  /** Длительность руками — по тому же `service_edit` и ответу `GET …/service`; отказ (сосед, закрыт) — словом в окне. */
  onDuration?: (minutes: number, fail: (text: string) => void) => Promise<boolean>
  /** Кабинеты врача этой записи; с двумя и больше окно называет кабинет и
   *  даёт перевести запись в другой (`onRoom`, тем же карандашом). */
  rooms?: readonly Room[]
  onRoom?: (room: string, fail: (text: string) => void) => Promise<boolean>
  /** «Control în paralel» — окно часа этой записи в полосе Control её врача. */
  onControl?: () => void
  /** «Mută» — окно переноса на другой день, час, врача или кабинет. Экран даёт
   *  его только записи, которую можно и перетащить: закрытая остаётся без кнопки. */
  onMove?: () => void
  /** «Mută în altă zi»: визит ложится в лоток «De mutat» и держит своё время, пока его не поставят. */
  onTray?: () => void
  /** Следующий визит: у завершённой записи окно показывает недели сразу, у прочих — по «Adaugă programare».
   *  Данные блока и место окно спрашивает само (`next.model`, `next.place`); экран открывает окно записи. */
  onNext?: (ask: NextAsk) => void
  /** «Deschide în jurnal» у будущей записи пациента — экран уходит на её день. */
  onJournal?: (booked: NextBooked) => void
  /** «Copiază pentru WhatsApp» и «Tipărește talonul» у будущей записи с пациентом (то же `callable` сервера, что у
   *  отметки звонка). Прежний текст окно получает при открытии, ссылку просит только нажатие. */
  wa?: boolean
}

const NO_ROOMS: readonly Room[] = []
const NO_STEPS: StatusAction[] = []

export function CardDialog({ open, id, card, actions, ladder = NO_STEPS, date = '', note = '', back, busy,
  onClose, onComment, onStatus, onCall, onEarlier, onLateSeen, onService, onDuration, rooms = NO_ROOMS, onRoom, onControl,
  onMove, onTray, onNext, onJournal, wa = false }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  /* Черновик и то, чем его засеяли, — ОДНИМ состоянием: «тронут ли» решается
     сравнением этих двух, и оба нужны на рендере (кнопка сохранения), где
     ref читать нельзя. */
  const [cmt, setCmt] = useState<{ text: string; seeded: string; saved?: string }>(
    { text: card.comment, seeded: card.comment })
  const text = cmt.text
  /* `saved` — записано этим окном, а карточка ещё едет каналом с прежним текстом */
  const base = cmt.saved ?? cmt.seeded
  const dirty = text !== base
  const [cmtFail, setCmtFail] = useState('')
  /* выбор процедуры — по правилу черновика: нетронутый пересевается сменой со второго места, тронутый
     остаётся; закрытый список — нетронутый выбор */
  const [svc, setSvc] = useState(card.service_id)
  const svcSeeded = useRef(card.service_id)
  const [svcOpen, setSvcOpen] = useState(false)
  const [svcFail, setSvcFail] = useState('')
  /* Список услуг врача этого визита — ответ сервера; `null` — ещё не пришёл
     (или не спрашивали), карандаша на экране нет. */
  const [svcOpts, setSvcOpts] = useState<ServiceOption[] | null>(null)
  /* Длительность: правило выбора и «задана руками» — тем же ответом, что
     список услуг; выбор живёт до «Renunță» или закрытия окна. */
  const [durList, setDurList] = useState<DurRule | null>(null)
  const [durSet, setDurSet] = useState(false)
  const [durOpen, setDurOpen] = useState(false)
  const [durPick, setDurPick] = useState<number | null>(null)
  const [durFail, setDurFail] = useState('')
  const [roomOpen, setRoomOpen] = useState(false)
  const [roomPick, setRoomPick] = useState<string | null>(null)
  const [roomFail, setRoomFail] = useState('')
  const roomVal = roomPick ?? card.room_id ?? ''
  /* кабинет называется только там, где их у врача несколько; карандаш — по
     тому же флагу сервера, что у процедуры: у закрытой записи его нет */
  const roomShown = rooms.length > 1 && !!card.room
  const roomEdit = roomShown && !!onRoom && !note && card.service_edit
  const svcAsk = (!!onService || !!onDuration) && !note && card.service_edit
  const canMove = !!onMove && !note
  /* «Finalizat» нажали в ЭТОМ окне: зелёная строка — местное состояние, сервер
     её не шлёт. У визита, открытого завершённым, блок тот же, строки нет. */
  const [justDone, setJustDone] = useState(false)
  const nextAsk = !!onNext && !note && card.status === DONE && !!card.pid
  /* «Adaugă programare» у незавершённого визита: тот же блок недель на месте списка действий */
  const [addOpen, setAdding] = useState(false)
  const addable = !!onNext && !note && card.status !== DONE && !!card.pid
  const adding = addOpen && addable
  const nxWant = nextAsk || adding
  /* блок следующего визита: `null` — ответ в пути (место под блок уже занято),
     `m: null` — блока не будет (сервер отказал или не ответил, `why` — его слово) */
  const [nx, setNx] = useState<{ m: NextModel | null; why?: string } | null>(null)
  const [nxMore, setNxMore] = useState(false)
  const [nxBusy, setNxBusy] = useState(false)
  const [nxFail, setNxFail] = useState('')
  /* визит завершили со второго места, пока блок раскрыт: раскрытие гаснет вместе с кнопкой (на рендере, как пересев) */
  if (addOpen && !addable) { setAdding(false); setNxMore(false) }
  const waAsk = wa && !note && card.callable && !!card.pid
  /* текст для WhatsApp: `null` — в пути (чип стоит выключенным), `false` — не пришёл */
  const [waText, setWaText] = useState<(WaText & { page?: boolean }) | null | false>(null)
  const [waSay, setWaSay] = useState<'' | 'ok' | 'bare' | 'fail'>('')
  const [waBusy, setWaBusy] = useState(false)
  /* почему сообщение ушло без ссылки: строка под фактами стоит до следующего нажатия */
  const [waBare, setWaBare] = useState<LinkWhy>('')
  /* буфер не дался — текст на виду, и второе нажатие копирует его же, уже без ожидания сети */
  const [waLeft, setWaLeft] = useState<{ text: string; why: LinkWhy } | null>(null)
  const [tkBusy, setTkBusy] = useState(false)
  const [tkWhy, setTkWhy] = useState<LinkWhy>('')
  /* визит закрыли, пока окно открыто: ни сообщения, ни талона, только слово сервера */
  const [linkNo, setLinkNo] = useState('')
  /* черновик держит окно, не экран: нетронутое поле пересевается правкой со второго места, тронутое остаётся;
     чистоту решает сравнение с засевом, а не с карточкой — иначе совпавший слово в слово текст был бы грязным */

  /* передача окну записи: окно визита гаснет на месте, а не сворачивается в плитку */
  const handOff = useRef(false)
  useDialogFromOrigin(ref, open, handOff)
  useKeepTop(ref, open)

  /* Пересев — НА РЕНДЕРЕ по смене пришедшего значения (приём React «состояние
     от прошлого рендера»), а не эффектом: эффект сработал бы кадром позже, и
     кнопка сохранения на этот кадр показалась бы у нетронутого поля. */
  if (cmt.seeded !== card.comment && !dirty) {
    setCmt({ text: card.comment, seeded: card.comment })
  }

  /* Спросить список при открытии — один раз на окно (другой визит — другое
     окно, экран пересоздаёт его по номеру). Отказ сети — карандаша нет, а
     остальное окно живёт как жило. */
  useEffect(() => {
    if (!svcAsk) return
    const ctl = new AbortController()
    day.serviceOptions(id, ctl.signal).then(
      (r) => {
        if (ctl.signal.aborted) return
        setSvcOpts(r.data.options)
        setDurList(durRule(r.data))
        setDurSet(!!r.data.dur_set)
      },
      () => { if (!ctl.signal.aborted) { setSvcOpts([]); setDurList(durRule({})) } },
    )
    return () => ctl.abort()
  }, [svcAsk, id])

  /* Блок следующего визита — тем же приёмом, что список услуг: один вопрос на окно, когда запись завершена
     (в том числе только что, этим же окном) или попросили «Adaugă programare». */
  useEffect(() => {
    if (!nxWant) return
    const ctl = new AbortController()
    next.model(id, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) setNx({ m: r.data?.person ? r.data : null }) },
      (e) => { if (!ctl.signal.aborted) setNx({ m: null, why: asApiError(e).text }) },
    )
    return () => ctl.abort()
  }, [nxWant, id])

  /* Текст без ссылки — заранее: он уходит, если ссылка не пришла за три секунды. Час в зависимостях: запись
     перенесли со второго рабочего места — текст новый. */
  useEffect(() => {
    if (!waAsk) return
    const ctl = new AbortController()
    next.wa(id, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) { setWaText(r.data?.text ? r.data : false); setWaLeft(null) } },
      () => { if (!ctl.signal.aborted) setWaText(false) },
    )
    return () => ctl.abort()
  }, [waAsk, id, card.time])

  useEffect(() => {
    if (!waSay) return
    const t = setTimeout(() => setWaSay(''), WA_SAY_MS)
    return () => clearTimeout(t)
  }, [waSay])

  useEffect(() => {
    setSvc((cur) => {
      if (cur !== svcSeeded.current) return cur
      svcSeeded.current = card.service_id
      return card.service_id
    })
  }, [card.service_id])

  /* «можно ли» и список решает сервер: у закрытого визита, врача в отпуске и старой записи `service_edit`
     снят, и окно не спрашивает вовсе */
  const svcList = svcAsk && onService ? svcOpts ?? [] : []
  const svcShown = svcList.length > 0
  /* длительность — только когда она в карточке есть и сервер дал список */
  const durShown = !!onDuration && svcAsk && !!card.dur && !!durList?.durations.length
  const durVal = durPick ?? card.dur ?? 0
  /* Нынешней услуги в списке может не быть (легаси-строка без ключа, услугу
     убрали из clinic.json): тогда она стоит первой строкой, выбрать её нельзя. */
  const svcKnown = svcList.some((s) => s.id === card.service_id)

  /* Набранный комментарий пишется вместе с командой окна, которая его закроет. Его отказ команду не
     отменяет, но окно с текстом остаётся открытым. */
  async function keepText(): Promise<boolean> {
    if (!dirty || note) return true
    setCmtFail('')
    const ok = await onComment(text, base, setCmtFail)
    if (ok) setCmt((c) => ({ ...c, saved: text }))
    return ok
  }

  /* Окно уступает место другому: сперва текст, при отказе остаёмся здесь. */
  const leave = (go: () => void) => () => {
    if (!dirty || note) go()
    else void keepText().then((ok) => { if (ok) go() })
  }

  async function saveSvc(e: FormEvent) {
    e.preventDefault()
    if (!onService) return
    setSvcFail('')
    const kept = await keepText()
    if (await onService(svc, setSvcFail) && kept) onClose()
  }

  function closeSvc() {
    setSvcOpen(false)
    setSvcFail('')
    setSvc(card.service_id)
    svcSeeded.current = card.service_id
  }

  async function saveDur(e: FormEvent) {
    e.preventDefault()
    if (!onDuration) return
    setDurFail('')
    const kept = await keepText()
    if (await onDuration(durVal, setDurFail) && kept) onClose()
  }

  function closeDur() {
    setDurOpen(false)
    setDurFail('')
    setDurPick(null)
  }

  async function saveRoom(e: FormEvent) {
    e.preventDefault()
    if (!onRoom) return
    setRoomFail('')
    const kept = await keepText()
    if (await onRoom(roomVal, setRoomFail) && kept) onClose()
  }

  function closeRoom() {
    setRoomOpen(false)
    setRoomFail('')
    setRoomPick(null)
  }

  /* открыт всегда один список: второй карандаш закрывает первый */
  function openSvc() { closeDur(); closeRoom(); setSvcOpen(true) }
  function openDur() { closeSvc(); closeRoom(); setDurOpen(true) }
  function openRoom() { closeSvc(); closeDur(); setRoomOpen(true) }

  /* человек сам попросил запись: недели сразу, даже если у пациента уже есть будущая */
  function openAdd() { setNx(null); setNxFail(''); setNxMore(true); setAdding(true) }
  function closeAdd() { setAdding(false); setNx(null); setNxFail(''); setNxMore(false) }

  /* сохранённый комментарий закрывает окно, как исход визита; отказ оставляет набранное. Отметка звонка
     окно держит — она часто идёт перед исходом */
  async function save(e: FormEvent) {
    e.preventDefault()
    setCmtFail('')
    if (await onComment(text)) onClose()
  }

  async function copyWa() {
    if (!waText || waBusy) return
    const host = ref.current ?? document.body
    const plain = waText.text
    let text = waLeft?.text ?? plain
    let why: LinkWhy = waLeft?.why ?? 'off'
    let ok: boolean
    setWaBare('')
    setLinkNo('')
    if (waLeft || !waText.page) {
      ok = await copyText(text, host)
    } else {
      setWaBusy(true)
      const asked = askLink(id)
      ok = await copyLater(asked.then((r) => (r.why === 'no' ? null : r.text || plain)), host)
      const r = await asked
      text = r.text || plain
      why = r.why
      setWaBusy(false)
      if (why === 'no') {
        setWaSay('fail')
        setLinkNo(r.say ?? '')
        return
      }
    }
    const bare = why !== '' && why !== 'off'
    setWaSay(!ok ? 'fail' : bare ? 'bare' : 'ok')
    setWaBare(ok && bare ? why : '')
    setWaLeft(ok ? null : { text, why })
  }

  async function printTicket() {
    if (tkBusy) return
    setTkWhy('')
    setLinkNo('')
    setTkBusy(true)
    const { why, say } = await askLink(id, true)
    setTkBusy(false)
    /* страницы у клиники нет или визит вот-вот начнётся: ждать кода незачем, спрашивать не о чем */
    if (why === '' || why === 'off' || why === 'gone') openTicket(why !== '')
    else if (why === 'no') setLinkNo(say ?? '')
    else setTkWhy(why)
  }

  /* тем же окном: новое окно Tauri отдаёт системному браузеру, а там нет входа */
  const openTicket = (bare: boolean) => leave(() => defaultNavigate(ticketUrl(id, back, bare)))()

  async function pickNext(m: NextModel, weeks: number) {
    if (!onNext) return
    setNxFail('')
    setNxBusy(true)
    try {
      if (!await keepText()) return
      const r = await next.place(id, weeks)
      handOff.current = true
      onNext({ id, model: m, place: r.data })
    } catch (e) {
      setNxFail(asApiError(e).text || T.offline)
    } finally {
      setNxBusy(false)
    }
  }

  const { steps, neg, reopen } = splitActions(actions)
  const late = card.late
  const [first, ...rest] = steps
  /* Исход закрывает окно, кроме «Finalizat»: после него окно остаётся и
     предлагает следующий визит. Отказ оставляет окно как было. */
  const run = (a: StatusAction) => {
    void whenAct(a, (to, by) => {
      void keepText().then(async (kept) => {
        if (!await onStatus(to, by)) return
        if (a.to === DONE) { setJustDone(true); setAdding(false); setNxMore(false) } else if (kept) onClose()
      })
    })
  }
  const nxModel = nxWant ? nx?.m : null
  const nxOff = nxBusy || busy
  /* Фирменная заливка блока — приглашение записать: сразу после «Finalizat» или по «Adaugă programare». У пациента
     с будущей записью после «Finalizat» звать не к чему: блок тихий, пока не попросили «Încă o programare». */
  const nxLoud = (justDone || adding) && !(nxModel?.booked && !nxMore)
  const weekButtons = (m: NextModel) => (
    <div className={`dp-card-wks${nxBusy ? ' asking' : ''}`}>
      {m.targets.map((t) => (
        <button key={t.weeks} type="button" className="dp-card-wk" disabled={nxOff}
                onClick={() => { void pickNext(m, t.weeks) }}>
          <b>{T.nextWeeks(t.weeks)}</b><small>{t.label}</small>
        </button>
      ))}
      <button type="button" className="dp-card-wk other" disabled={nxOff}
              onClick={() => { void pickNext(m, 0) }}>
        <b>{T.nextOther}</b><small>{T.nextOtherHint}</small>
      </button>
    </div>
  )
  /* строка «без адреса» — из карточки, с первого кадра; с чипом она и уходит */
  const waWarn = waAsk && waText !== false ? card.wa_warn ?? '' : ''
  const [waLead, ...waRest] = waWarn.split(' — ')
  const pill = callPill(card)
  const sub = [card.age ? T.years(card.age) : '', card.phone].filter(Boolean).join(' · ')
  const lab = card.lab?.length ? labRows(card.lab, date) : []
  const labOk = !!card.lab?.length && card.lab.every((o) => o.state === 'gata')
  const closed = card.closed ?? null
  const nodes = ladderSteps(ladder)
  const at = nodes.findIndex((n) => n.to === card.status)
  /* у завершённого «Redeschide» — ход визита справа; у неявки и отмены — в строке исхода внизу */
  const reopenSide = reopen && !closed ? reopen : null
  const waShown = waAsk && waText !== false
  const anyAct = addable || !!card.pid || waShown || canMove || !!onControl || nxWant

  /* блок недель: после «Finalizat» — вместо списка действий, по «Adaugă programare» — поверх него */
  const block: ReactNode = nxWant && nx?.m !== null ? (
    <div className={`dp-card-nx${nxLoud ? '' : ' plain'}`} aria-busy={nxModel ? undefined : true}>
      {nxModel?.booked ? (
        <>
          <div className="dp-card-nx-has">
            <Icon name="cal" />
            <span>{T.nextBooked} <b>{nxModel.booked.when}</b> · {nxModel.booked.doctor}</span>
          </div>
          {/* по «Încă o programare» блок становится выбором недели: кнопки записи уходят, окно растёт меньше */}
          {!nxMore ? <div className="dp-card-nx-b">
            {onJournal && nxModel.booked.mine ? (
              <button type="button" className="dp-card-chip" disabled={nxOff}
                      onClick={leave(() => onJournal(nxModel.booked!))}>
                <Icon name="cal" /> {T.nextJournal}
              </button>
            ) : null}
            {nxModel.targets.length ? (
              <button type="button" className="dp-card-quiet" disabled={nxOff}
                      onClick={() => setNxMore(true)}>
                <Icon name="plus" /> {T.nextMore}
              </button>
            ) : null}
          </div> : null}
        </>
      ) : null}
      {nxModel && nxModel.targets.length && (!nxModel.booked || nxMore) ? (
        <>
          <div className="dp-card-nx-h">
            <Icon name="cal" /><span>{adding ? T.addHead : T.nextHead}</span>
            <small>{nxModel.doctor.name}, {nxModel.dur} min</small>
          </div>
          {weekButtons(nxModel)}
        </>
      ) : null}
      {nxModel?.blocked ? (
        <div className="dp-card-nx-off"><Icon name="excl" /><span>{nxModel.blocked.text}</span></div>
      ) : null}
      {nxFail ? <div className="banner err" role="alert">{nxFail}</div> : null}
      {adding ? (
        <div className="dp-card-nx-f">
          <small>{T.addOther}</small>
          <button type="button" className="dp-card-quiet" onClick={closeAdd}>{T.svcCancel}</button>
        </div>
      ) : null}
    </div>
  ) : adding && nx?.m === null ? (
    <div className="dp-card-nx plain">
      <div className="banner err" role="alert">{nx.why || T.offline}</div>
      <div className="dp-card-nx-f">
        <span />
        <button type="button" className="dp-card-quiet" onClick={closeAdd}>{T.svcCancel}</button>
      </div>
    </div>
  ) : null

  const list = (
    <div className={`dp-card-acts${adding ? ' under' : ''}`} inert={adding || undefined}
         aria-hidden={adding || undefined}>
      {addable ? (
        <button type="button" className="dp-card-act dp-card-add" disabled={busy} title={T.addHint}
                onClick={openAdd}>
          <Icon name="plus" /> {T.add}
        </button>
      ) : null}
      {card.pid ? (
        <>
          <AppLink className="dp-card-act dp-card-link" href={`/admin/patient/${card.pid}`}>
            <Icon name="id" /> {T.fisa}
          </AppLink>
          <AppLink className="dp-card-act dp-card-link"
             href={`/admin/visit/${id}?back=${encodeURIComponent(back)}`}>
            <Icon name="med" /> {card.rec ? T.visitOld : T.visitNew}
          </AppLink>
        </>
      ) : null}
      {/* Три подписи лежат одна на другой, видна одна: ширина кнопки — по самой длинной с первого кадра. */}
      {waShown ? (
        <button type="button" title={T.waHint} disabled={busy || !waText} aria-busy={waBusy || undefined}
                className={`dp-card-act dp-card-wa${waSay === 'ok' ? ' strong' : ''}${waSay === 'fail' || waSay === 'bare' ? ' bad' : ''}`}
                onClick={() => { void copyWa() }}>
          <span aria-hidden={waSay !== ''}><Icon name="clipboard" /> {T.wa}</span>
          <span aria-hidden={waSay !== 'ok'}><Icon name="check" /> {T.waDone}</span>
          <span aria-hidden={waSay !== 'bare'}><Icon name="excl" /> {T.waBare}</span>
          <span aria-hidden={waSay !== 'fail'}><Icon name="excl" /> {T.waFail}</span>
        </button>
      ) : null}
      {waAsk ? (
        <button type="button" className="dp-card-act dp-card-talon" title={T.ticketHint} disabled={busy}
                aria-busy={tkBusy || undefined} onClick={() => { void printTicket() }}>
          <Icon name="print" /> {T.ticket}
        </button>
      ) : null}
      {canMove ? (
        <div className="dp-card-pair">
          <button type="button" className="dp-card-act dp-card-move" disabled={busy}
                  title={T.moveHint} onClick={leave(onMove)}>
            <Icon name="cal" /> {T.move}
          </button>
          {onTray ? (
            <button type="button" className="dp-card-act dp-card-tray" disabled={busy}
                    title={T.trayHint} onClick={leave(onTray)}>
              <Icon name="pin" /> {T.tray}
            </button>
          ) : null}
        </div>
      ) : null}
      {onControl ? (
        <button type="button" className="dp-card-act dp-card-ctl" disabled={busy}
                title={T.controlHint} onClick={leave(onControl)}>
          <Icon name="users" /> {T.control}
        </button>
      ) : null}
    </div>
  )

  return (
    <dialog ref={ref} onClose={onClose} className="dp-card-dlg">
      <div className="dlg-head dp-card-hd">
        <div className="dp-card-t">
          <span>{card.time} — {card.name}</span>
          {sub ? <small>{sub}</small> : null}
        </div>
        {pill ? (
          <span className={`dp-card-pill ${pill.cls}`}><Icon name={pill.icon} /> {pill.text}</span>
        ) : null}
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <div className="dlg-form dp-card-cols">
        <div className="dp-card-main">
          <dl className="dp-card-facts" aria-label={T.facts}>
            <div>
              <dt>{T.svc}</dt>
              <dd>
                <span>{card.service}</span>
                {svcShown && !svcOpen && (
                  <button type="button" className="dp-card-pen" disabled={busy}
                    title={T.svcChange} aria-label={T.svcChange}
                    onClick={openSvc}><Icon name="pen" /></button>
                )}
                {/* место под карандаш с первого кадра: список услуг приходит позже окна */}
                {svcAsk && !!onService && svcOpts === null && <span className="dp-card-pen" aria-hidden="true" />}
              </dd>
            </div>
            {card.dur ? (
              <div>
                <dt>{T.dur}</dt>
                <dd>
                  <span>{card.dur} min</span>
                  {durShown && !durOpen && (
                    <button type="button" className="dp-card-pen" disabled={busy}
                      title={T.durChange} aria-label={T.durChange}
                      onClick={openDur}><Icon name="pen" /></button>
                  )}
                  {!!onDuration && svcAsk && durList === null && <span className="dp-card-pen" aria-hidden="true" />}
                </dd>
              </div>
            ) : null}
            {card.doctor ? <div><dt>{T.doctor}</dt><dd><span>{card.doctor}</span></dd></div> : null}
            {roomShown ? (
              <div>
                <dt>{T.room}</dt>
                <dd className="dp-card-room">
                  <Icon name="door" /><span>{card.room}</span>
                  {roomEdit && !roomOpen && (
                    <button type="button" className="dp-card-pen" disabled={busy}
                      title={T.roomChange} aria-label={T.roomChange}
                      onClick={openRoom}><Icon name="pen" /></button>
                  )}
                </dd>
              </div>
            ) : null}
          </dl>
          {svcShown && svcOpen && (
            <form onSubmit={saveSvc} className="dp-card-svc" aria-label={T.svc}>
              {svcFail ? <div className="banner err" role="alert">{svcFail}</div> : null}
              <select value={svc} aria-label={T.svc} autoFocus
                      onChange={(e) => { setSvc(e.target.value); setSvcFail('') }}>
                {svcKnown ? null : <option value={card.service_id} disabled>{card.service}</option>}
                {svcList.map((s) => <option key={s.id} value={s.id}>{svcLabel(s)}</option>)}
              </select>
              <button className="dp-card-chip strong" disabled={busy || svc === card.service_id}>
                <Icon name="pen" /> {T.svcSave}
              </button>
              <button type="button" className="dp-card-quiet" onClick={closeSvc}>{T.svcCancel}</button>
              {durSet && card.dur ? <small className="hint dp-card-kept">{T.durKept(card.dur)}</small> : null}
            </form>
          )}
          {durShown && durOpen && (
            <form onSubmit={saveDur} className="dp-card-svc dp-card-dur" aria-label={T.dur}>
              {durFail ? <div className="banner err" role="alert">{durFail}</div> : null}
              <DurField rule={durList!} value={durVal} label={T.dur} autoFocus
                        onPick={(n) => { setDurPick(n); setDurFail('') }} />
              <button className="dp-card-chip strong"
                      disabled={busy || durVal === card.dur || !durOk(durVal, durList!)}>
                <Icon name="pen" /> {T.svcSave}
              </button>
              <button type="button" className="dp-card-quiet" onClick={closeDur}>{T.svcCancel}</button>
            </form>
          )}
          {roomEdit && roomOpen && (
            <form onSubmit={saveRoom} className="dp-card-svc dp-card-dur" aria-label={T.room}>
              {roomFail ? <div className="banner err" role="alert">{roomFail}</div> : null}
              <select value={roomVal} aria-label={T.room} autoFocus
                      onChange={(e) => { setRoomPick(e.target.value); setRoomFail('') }}>
                {rooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
              <button className="dp-card-chip strong" disabled={busy || roomVal === card.room_id}>
                <Icon name="pen" /> {T.svcSave}
              </button>
              <button type="button" className="dp-card-quiet" onClick={closeRoom}>{T.svcCancel}</button>
            </form>
          )}
          {card.callable && onCall && !note && (
            <div className="dp-card-call" role="group" aria-label={CALL_WORDS.call}>
              <span className="dp-card-cap">{CALL_WORDS.call}</span>
              <span className="dp-card-seg">
                <button type="button" className={`dp-card-seg-b ok${card.call === 'ok' ? ' on' : ''}`}
                  aria-pressed={card.call === 'ok'} disabled={busy}
                  title={card.call === 'ok' ? CALL_WORDS.undo : CALL_WORDS.ok}
                  onClick={() => { void onCall(card.call === 'ok' ? '' : 'ok') }}>
                  <Icon name="check" /> {card.call === 'ok' && card.call_via === 'sms' ? CALL_WORDS.okSms : CALL_WORDS.ok}
                </button>
                <button type="button" className={`dp-card-seg-b no${card.call === 'noanswer' ? ' on' : ''}`}
                  aria-pressed={card.call === 'noanswer'} disabled={busy}
                  title={card.call === 'noanswer' ? CALL_WORDS.undo : CALL_WORDS.no}
                  onClick={() => { void onCall(card.call === 'noanswer' ? '' : 'noanswer') }}>
                  <Icon name="phone-off" /> {CALL_WORDS.no}
                </button>
              </span>
              {/* Ответ пациента ссылкой (Premium): «Vin» горит в сегменте, строкой ниже — когда нажал;
                  «Nu pot veni» в сегменте не горит — полосой предупреждения: стойке звонить. */}
              {card.call === 'ok' && card.call_via === 'sms' && card.call_at ? (
                <div className="dp-card-when">{CALL_WORDS.okSmsWhen.replace('{at}', card.call_at)}</div>
              ) : null}
              {card.call === 'cant' ? (
                <div className="dp-card-cant" role="status">
                  <Icon name="phone-off" />
                  <b>{CALL_WORDS.cantSms}</b>
                  <span>
                    {card.call_at ? `${CALL_WORDS.cantSmsWhen.replace('{at}', card.call_at)} ` : ''}{CALL_WORDS.cantSay}
                  </span>
                </div>
              ) : null}
            </div>
          )}
          {late && !note ? (
            <div className="dp-card-cant late" role="status">
              <Icon name="clock" />
              <b>{CALL_WORDS.late.replace('{n}', String(late.min))}</b>
              <span>{CALL_WORDS.lateWhen.replace('{at}', late.at).replace('{time}', card.time)}</span>
              {onLateSeen && (
                <button type="button" className="dp-card-seen" title={CALL_WORDS.lateSeen} aria-label={CALL_WORDS.lateSeen}
                  disabled={busy} onClick={() => { void onLateSeen(late.min) }}><Icon name="close" /></button>
              )}
            </div>
          ) : null}
          {waWarn ? (
            <div className="dp-card-warn" role="note">
              <Icon name="excl" />
              <span><b>{waLead}</b>{waRest.length ? ` — ${waRest.join(' — ')}` : ''}</span>
            </div>
          ) : null}
          {waAsk && waBare ? (
            <div className="dp-card-warn dp-card-bare" role="status">
              <Icon name="excl" />
              <span><b>{T.waBareHead}</b><br />{waBare === 'wait' ? `${T.noServer} ` : ''}{T.waBareUse}</span>
            </div>
          ) : null}
          {waAsk && linkNo ? (
            <div className="dp-card-warn dp-card-linkno" role="alert">
              <Icon name="excl" />
              <span>{linkNo}</span>
            </div>
          ) : null}
          {waAsk && tkWhy ? (
            <div className="dp-card-warn dp-card-tkask" role="alert">
              <Icon name="excl" />
              <div>
                <span><b>{T.ticketHead}</b><br />{tkWhy === 'wait' ? `${T.noServer} ` : ''}{T.ticketNot}</span>
                <div className="dp-card-tkask-b">
                  <button type="button" className="dp-card-chip strong" disabled={busy}
                          onClick={() => { void printTicket() }}>{T.ticketAgain}</button>
                  <button type="button" className="dp-card-chip" disabled={busy}
                          onClick={() => { setTkWhy(''); openTicket(true) }}>{T.ticketBare}</button>
                </div>
              </div>
            </div>
          ) : null}
          {waAsk && waLeft ? (
            <div className="dp-card-wa-txt" role="alert">
              <small className="hint">{T.waManual}</small>
              <p tabIndex={0}>{waLeft.text}</p>
            </div>
          ) : null}
          {lab.map((r) => (
            <div key={r.key} className={`dp-card-lab${labOk ? ' ok' : ''}`} title={r.title}>
              <Icon name={r.icon} /><span>{r.full}</span>
            </div>
          ))}
          {/* Надгробие: запись исчезла, пока окно открыто. Слово взято у
              легаси (`MSG_BANNER["mv_gone"]`), а не придумано. */}
          {note && <div className="banner err" role="alert">{note}</div>}
          {!note && (
            <EarlierRow mark={card.earlier} gone={card.earlier_gone} busy={busy}
              onSet={onEarlier ? (on) => { void onEarlier(on) } : undefined} />
          )}
          <form onSubmit={save} className="dp-card-cmt">
            {cmtFail ? <div className="banner err" role="alert">{cmtFail}</div> : null}
            <textarea value={text} rows={2} maxLength={300} placeholder={T.comment}
                      onChange={(e) => { setCmtFail(''); setCmt((c) => ({ ...c, text: e.target.value })) }} />
            {dirty && (
              <div className="dp-card-cmt-b">
                <button className="dp-card-chip strong" disabled={busy}><Icon name="chat" /> {T.save}</button>
              </div>
            )}
          </form>
        </div>
        <div className="dp-card-side">
          {first || reopenSide ? (
            <div className="dp-card-grp" role="group" aria-label={T.visit}>
              <span className="dp-card-cap">{T.visit}</span>
              {first && (
                <button type="button" className="dp-card-next" disabled={busy} onClick={() => run(first)}>
                  {first.label}
                </button>
              )}
              {rest.length ? (
                <div className="dp-card-steps">
                  {rest.map((a) => (
                    <button key={a.to} type="button" className="dp-card-step" disabled={busy} onClick={() => run(a)}>
                      {a.label}
                    </button>
                  ))}
                </div>
              ) : null}
              {reopenSide && (
                <button type="button" className="dp-card-step reopen" disabled={busy} onClick={() => run(reopenSide)}>
                  <Icon name="undo" /> {reopenSide.label}
                </button>
              )}
            </div>
          ) : null}
          {justDone && card.status === DONE && !note ? (
            <div className="dp-card-done" role="status"><Icon name="check" /> {T.done}</div>
          ) : null}
          {anyAct ? (
            <div className="dp-card-grp" role="group" aria-label={T.acts}>
              <span className="dp-card-cap">{T.acts}</span>
              {/* «Adaugă programare»: блок встаёт поверх списка в ту же клетку — высота окна не прыгает ни туда,
                  ни обратно; после «Finalizat» блок стоит над списком всегда, место под него занято */}
              {nextAsk ? <>{block}{list}</> : (
                <div className="dp-card-pile">
                  {list}{block}
                  {addable ? (
                    <div className="dp-card-ghost" aria-hidden="true">
                      <div className="dp-card-ghost-f"><small>{T.addOther}</small><span className="dp-card-quiet">{T.svcCancel}</span></div>
                    </div>
                  ) : null}
                </div>
              )}
            </div>
          ) : null}
          {neg.length > 0 && (
            <div className="dp-card-neg">
              {neg.map((a) => (
                <button key={a.to} type="button" className={`dp-card-quiet ${a.cls}`} disabled={busy}
                  onClick={() => run(a)}>{a.label}</button>
              ))}
            </div>
          )}
        </div>
      </div>
      {closed ? (
        <div className={`dp-card-closed ${card.status}`} role="status">
          <Icon name={card.status === 'noshow' ? 'ban' : 'close'} />
          <span><b>{cap(closed.word)}</b>{closed.at ? ` · ${closed.at}` : ''}</span>
          {reopen && (
            <button type="button" className="dp-card-step reopen" disabled={busy} onClick={() => run(reopen)}>
              <Icon name="undo" /> {reopen.label}
            </button>
          )}
        </div>
      ) : at >= 0 && nodes.length > 1 ? (
        <ol className="dp-card-track" aria-label={T.scale}>
          {nodes.map((n, i) => (
            <li key={n.to} className={i < at ? 'done' : i === at ? 'done now' : i === at + 1 ? 'next' : undefined}
                aria-current={i === at ? 'step' : undefined}>
              {n.label}<small>{i <= at ? card.step_at?.[n.to] ?? '' : ''}</small>
            </li>
          ))}
        </ol>
      ) : null}
    </dialog>
  )
}
