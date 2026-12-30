import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useCommand } from '../../app/bridge'
import { enterFull, takeFocus, useFullSlot, useFullWide } from '../../app/full'
import { AppLink } from '../../components/AppLink'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Notice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import {
  hashChangeKeepsData, queryParam, useRouteLoad, type RouteLoad, type ScreenData,
} from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { dm, shift } from '../../utils/date'
import { AddDialog } from './AddDialog'
import { CardDialog } from './CardDialog'
import { CardMenu, type CardMenuAt } from './CardMenu'
import { DashCanvas } from './DashCanvas'
import { FillChips } from './FillLegend'
import { DayList } from './DayList'
import { LAB, labOrder } from './marks'
import { CalButton } from './MiniCal'
import { MoveDialog } from './MoveDialog'
import type { NextAsk } from './next'
import { NextVisit } from './NextVisit'
import { NoteDialog } from './NoteDialog'
import { Reschedule } from './Reschedule'
import { SlotDialog } from './SlotDialog'
import { canvasAppt, canvasBlocks, canvasColName, canvasColOf, canvasDrag, canvasHold, canvasNote, holdOf, holdWas, canvasOpenHours, canvasOthers,
  canvasRooms, canvasRoomsOf, controlSlot, type DashNote, type HoldSlot } from './dash'
import { useClockTick } from './dashFx'
import { useLastShown, useLingering, useOpening } from '../../utils/motion'
import { day, type DayColumn, type DayModel, type NewAppt } from './day'
import { groupOf, members, NO_GROUPS, orAll, pickCanvas, PICKED, pickOf, pickRows, readPick, remembered, savePick,
  showDoctor, useEditsGroups, useSeesAll } from './docPick'
import { DoctorPick } from './DoctorPick'
import type { Slot } from './slot'
import { fromOf, hhmm, sameSlot, type Drag, type Target } from './move'
import { T as TRAY, TrayChip, TrayShelf, useTrayDock } from './TrayShelf'
import { itemOf, keyOf, useTray, type TrayItem } from './tray'
import { isStale, type Was } from './was'

/* День журнала «Programări»: общий день и день одного врача — один экран, та же канва, что у главной. Экран
   не живой: свежесть даёт переход по дате и ответ действия — каждый POST возвращает свежий день. */
const T = {
  /* шапка дня — те же слова, что у панели дня: подпись дня с сервера, соседний день числом */
  today: 'Azi',
  prevDay: 'Ziua precedentă',
  nextDay: 'Ziua următoare',
  period: 'Perioadă',
  day: 'Zi',
  week: 'Săptămâna',
  excel: 'Excel',
  excelDay: 'Excel — ziua întreagă, toți medicii',
  excelAll: 'Excel — doar la «Toți medicii»',
  full: 'Ecran complet',
  fullTip: 'Ecran complet — doar programările (ieșire: Esc)',
  /* сводка: «1 programare · 3% ocupare» */
  one: 'programare',
  many: 'programări',
  occ: 'ocupare',
  /* показаны не все врачи: «31 din 60 programări» */
  of: 'din',
  noneShown: 'Medicii afișați nu au programări în această zi',
  /* «Laborator: 2 din 3 primite» — заказы визитов дня; подсказка — чего ещё нет, словами метки карточки */
  labOf: 'din',
  labIn: 'primite',
  /* подсказка одной строкой: место — действие */
  hintFree: 'Interval liber',
  hintFreeT: 'programare nouă sau notiță',
  hintAppt: 'Programare',
  hintApptT: 'detalii și statusuri',
  hintDrag: 'Trage o programare pentru a o muta la altă oră sau alt medic.',
  /* Слово своё — у сервера его нет (снятие блокировки отвечает пустым кодом);
     то же, что у панели дня. */
  noteGone: 'Notița nu mai există.',
  offline: 'Programul nu răspunde. Reîncercați.',
  // запись ушла с экрана на другой день — те же слова, что у окна «Programare nouă»
  see: 'Vezi în jurnal ›',
} as const

/* Два разных периода, как и у панели дня: линия «сейчас» — раз в 30 с,
   минуты ожидания — раз в минуту. */
const LINE_MS = 30_000
const WAIT_MS = 60_000
/** Подсветки «только что приехал» здесь нет: экран не живой, приезжать нечему. */
const NO_FRESH: ReadonlySet<number> = new Set()
/** Якорь «Programare nouă»: с ним сюда ведёт кнопка шапки программы. */
const ADD_HASH = '#addform'
/* Окно визита по адресу: `#vizita-<id>` — сюда ведёт строка колокольчика «Deschide vizita»
   (ответ пациента «Nu pot veni»). Окно — то же, что по щелчку; закрытие снимает якорь. */
const VISIT_HASH = /^#vizita-(\d+)$/
/* То же для брони без пациента: строка колокольчика «Deschide rezervarea». */
const HOLD_HASH = /^#rezervare-(\d+)$/

const ALL_DOCS: readonly string[] = []
const NO_DOCS: readonly DayColumn[] = []

/** Галочки окошка выбора, пока оно открыто и пока едет выбранный в нём день. */
interface Ticks {
  /** Врач и день экрана, на которых окошко открыли: на другом экране галочки не в счёт. */
  at: string
  ids: readonly string[]
  /** С чем открыли: тот же список — человек ничего не менял. */
  was: readonly string[]
  /** Окошко закрыто, едет выбранный в нём день: его путь; пусто — окошко открыто. */
  next: string
  /** Адрес, с которого уехали: сменился, а день прежний — переход перебили. */
  key?: string
  /** Общий день: на дне одного врача остальных экран не знает. */
  whole: DayModel | null
}

interface Props {
  /** Врач из ПУТИ (`/admin/doctor/:dk`): пусто — все. */
  doctor?: string
  navigate?: (url: string) => void
}

/** Что грузить — только `?date=`, `?f=` и путь; прочий query не пересылается: старый `?doctor=` из закладки открыл бы день врача. */
export const loadDay: ScreenData = {
  load: ((signal, p, q) =>
    day.get(queryParam(q, 'date'), p.dk ?? '', queryParam(q, 'f'), signal)) satisfies RouteLoad<DayModel>,
  shouldRevalidate: hashChangeKeepsData,
}

/* слова даты — сервера, здесь только сокращение месяца: в ряду шапки полная дата отнимает место у сводки */
const MONTH_ABBR: Record<string, string> = { noi: 'nov', sep: 'sept' }
export const shortDay = (long: string): string =>
  long.replace(/(\p{L}{3})\p{L}{2,}(?= \d{4}$)/u, (_, m: string) => `${MONTH_ABBR[m] ?? m}.`)

/** Заказы визитов дня рядом со сводкой; чего нет в клинике — в подсказке, по строке на заказ. */
function LabLine({ lab, date }: { lab: NonNullable<DayModel['lab']>; date: string }) {
  const n = `${lab.n} ${T.labOf} ${lab.of}`
  const full = `${LAB}: ${n} ${T.labIn}`
  const tip = [full, ...lab.out.map((o) => `${o.time} · ${o.patient} · ${labOrder(o, date)}`)].join('\n')
  return (
    <span className={`dp-daylab${lab.n < lab.of ? ' out' : ''}`} role="note" aria-label={full} title={tip}>
      <Icon name="flask" /> <i>{LAB}: </i>{n}<i> {T.labIn}</i>
    </span>
  )
}

export function DayScreen({ doctor = '', navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<DayModel>(navigate)
  const to = useNavigate()
  const loc = useLocation()
  const [q] = useSearchParams()
  /* День действий — дата АДРЕСА как есть, без своей копии: пусто так и
     уходит пустым, и «сегодня» решает сервер в момент запроса (после
     полуночи — уже новый день), а не браузер и не первая загрузка. */
  const at = queryParam(q, 'date')
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [slot, setSlot] = useState<Slot | HoldSlot | null>(null)
  const shutSlot = () => {
    setSlot(null)
    if (HOLD_HASH.test(loc.hash)) void to(`${loc.pathname}${loc.search}`, { replace: true })
  }
  const [card, setCard] = useState<number | null>(null)
  /* закрыть окно визита — и снять якорь `#vizita-…`, если окно открыл он */
  const shutCard = () => {
    setCard(null)
    if (VISIT_HASH.test(loc.hash)) void to(`${loc.pathname}${loc.search}`, { replace: true })
  }
  /* Заметка — со СНИМКОМ, как у панели: после действия день приезжает
     свежим, и убранная заметка остаётся в окне тем, что человек открывал. */
  const [note, setNote] = useState<{ id: number; at: DashNote } | null>(null)
  /* Меню по правой кнопке и по «⋯» списка — те же исходы, что в диалоге. */
  const [menu, setMenu] = useState<CardMenuAt | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  const [drag, setDrag] = useState<Drag | null>(null)
  const [hover, setHover] = useState('')
  /* `item` — карточка лотка, которую несут: у неё день и врач «откуда», а копии — фиша и услуга */
  const [move, setMove] = useState<{ drag: Drag; target: Target; item?: TrayItem } | null>(null)
  /* «Mută» окна визита: запись, снятая с канвы в момент нажатия */
  const [resched, setResched] = useState<Drag | null>(null)
  /* следующий визит: что окно завершённого визита отдало по кнопке блока */
  const [nextAsk, setNextAsk] = useState<NextAsk | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  /* Рельса у этого экрана нет: сетка тянется по окну (`useFitGrid`). */
  const noRail = useRef<HTMLDivElement | null>(null)
  const lineTick = useClockTick(LINE_MS)
  const waitTick = useClockTick(WAIT_MS)
  /* «Ecran complet»: место строки дня в верхней строке программы; нет — обычный вид */
  const fullSlot = useFullSlot()
  const fullWide = useFullWide()

  const shownDay = useRef('')
  const shownDoc = useRef(doctor)
  useEffect(() => {
    shownDay.current = state.status === 'ready' ? state.data.date : ''
    shownDoc.current = doctor
  })
  /* Одно действие на все формы и диалоги: удача подменяет день и показывает
     плашку сервера, отказ — только плашку. Возвращает «получилось ли», чтобы
     диалог закрывался лишь на удаче. */
  const f0 = state.status === 'ready' ? state.data.filter?.key ?? '' : ''
  const act = useCallback(async (run: () => Promise<ApiResult<DayModel>>,
    fail?: (text: string, code?: string, data?: unknown) => void): Promise<boolean> => {
    setBusy(true)
    try {
      const r = await run()
      /* ответ команды прежнего дня, пришедший после перехода на другой, новый день не подменяет */
      if (!shownDay.current || r.data.date === shownDay.current) replace(r.data)
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return true
    } catch (e) {
      const err = asApiError(e)
      /* `fail` — окно, которое остаётся открытым: плашка экрана под
         модальным окном не видна (top layer), слово отказа печатает оно само */
      if (!leaveIfSignedOut(err)) {
        const text = err.text || T.offline
        const code = 'code' in err.failure ? err.failure.code : ''
        /* отказ дня не несёт, а своего опроса у экрана нет: без перечитывания кнопка отказывала бы и дальше */
        if (isStale(code)) {
          day.get(at, doctor, f0).then((r) => { if (r.data.date === shownDay.current && shownDoc.current === doctor) replace(r.data) }, () => { /* останется прежний день */ })
        }
        if (fail) fail(text, code,
          'data' in err.failure ? err.failure.data : undefined)
        else setToast({ tone: 'err', text })
      }
      return false
    } finally {
      setBusy(false)
    }
  }, [replace, leaveIfSignedOut, at, doctor, f0])

  const sees = useSeesAll()
  const shown = state.status === 'ready' ? state.data.date : ''
  /* лоток спрашивает сервер заново с каждым свежим днём: место и комментарий визита могли смениться */
  const tray = useTray(state.status === 'ready' ? state.data : null, (text) => setToast({ tone: 'err', text }))
  const dock = useTrayDock(tray.items.length)

  const onDrop = useCallback((t: Target) => {
    setHover('')
    const d = drag
    setDrag(null)
    /* бросок на своё же место — не перенос: сервер принял бы его и записал в летопись */
    if (!d || sameSlot(d, t, shown)) return
    const item = d.date ? tray.items.find((i) => i.id === d.id && i.copy === !!d.copy) : undefined
    setMove({ drag: d, target: t, ...(item ? { item } : {}) })
  }, [drag, shown, tray.items])

  /* «Excel» дня — у общего журнала; день врача выгрузки не имеет. Ссылка одна
     на кнопку и на «Exportă în Excel…» меню окна Tauri. */
  /* из сети журнал файлом не отдаётся (`auth.LOCAL_ONLY`) — вместо кнопки слова */
  const remote = state.status === 'ready' ? state.data.remote ?? null : null
  const excelUrl = !doctor && shown && !remote ? `/admin/export.xlsx?from=${shown}&to=${shown}` : ''
  useCommand('act:export', excelUrl !== '' && (() => navigate(excelUrl)))
  /* закрытое окно и меню стоят ещё ступень и гаснут по CSS (`open={false}` / `leaving`);
     хуки — до ранних возвратов ниже */
  const asked = VISIT_HASH.exec(loc.hash)?.[1] ?? ''
  const hashCard = asked && state.status === 'ready' && state.data.cards[asked] ? Number(asked) : null
  const cardL = useLingering(card ?? hashCard)
  const askedHold = Number(HOLD_HASH.exec(loc.hash)?.[1] ?? 0)
  const dayCanvas = state.status === 'ready' ? state.data.canvas : null
  /* снимком, как у щелчка: бронь, снятая с другого компьютера, не закрывает окно с набранным */
  const [hashHold, setHashHold] = useState<HoldSlot | null>(null)
  if ((hashHold?.hold.id ?? 0) !== askedHold) {
    const h = askedHold ? canvasHold(dayCanvas, askedHold) : null
    if (h || hashHold) setHashHold(h)
  }
  const menuL = useLingering(menu)
  const noteL = useLingering(note)
  const slotL = useLingering(slot ?? hashHold)
  const moveL = useLingering(move)
  const reschedL = useLingering(resched)
  const nextL = useLingering(nextAsk)
  const addL = useLingering(loc.hash === ADD_HASH && state.status === 'ready' && state.data.form ? true : null)
  /* уходящее окно и меню гаснут с тем, что было при открытии: ответ команды
     несёт новый день раньше, чем окно закроется, и кнопки сменились бы на глазах */
  const cards = state.status === 'ready' ? state.data.cards : null
  /* окно визита уходит с последним открытым кадром: после «Finalizat» оно жило дальше */
  const cardAt = useLastShown(cardL.shown, cardL.shown !== null ? cards?.[String(cardL.shown)] : undefined,
    cardL.leaving)
  const menuAt = useOpening(menuL.shown, menuL.shown !== null ? cards?.[String(menuL.shown.id)] : undefined)

  const edits = useEditsGroups()
  const [pick, setPick] = useState(readPick)
  const [ticksOf, setTicks] = useState<Ticks | null>(null)
  const asking = useRef<AbortController | null>(null)
  const [asks, setAsks] = useState(false)
  const model = state.status === 'ready' ? state.data : null
  const here = model ? `${doctor}|${model.date}` : ''
  const ticks = ticksOf?.at === here && (!ticksOf.next || ticksOf.key === loc.key) ? ticksOf : null
  /* галочки меняют вид сразу; без единой отметки и с одним врачом этого дня вид прежний */
  const peek = !!ticks?.ids.length && !(doctor && ticks.ids.length === 1 && ticks.ids[0] === doctor)
  const source = peek ? ticks?.whole ?? model : model
  const docs = source?.doctors ?? NO_DOCS
  const groups = source?.groups ?? NO_GROUPS
  const tickIds = ticks?.ids ?? ALL_DOCS
  const ids = useMemo(() => (!sees ? ALL_DOCS : peek ? orAll(tickIds, docs) : doctor ? ALL_DOCS
    : remembered(pick, docs, groups)), [sees, peek, tickIds, doctor, pick, docs, groups])
  /* одна ссылка, пока не сменились день или выбор: новая канва на каждый рендер перемеряла бы все блоки */
  const canvas = useMemo(() => (source && ids.length ? pickCanvas(source.canvas, ids) : source?.canvas ?? null), [source, ids])

  /* память компьютера идёт за состоянием; отмеченное в открытом окошке — тоже, иначе его терял бы F5 */
  const kept = useMemo(() => (ticks && !ticks.next && ticks.ids.length > 1 ? pickOf(ticks.ids, docs, groups, pick) : pick),
    [ticks, docs, groups, pick])
  useEffect(() => { if (sees) savePick(kept) }, [sees, kept])

  useEffect(() => {
    const reread = () => setPick(readPick())
    window.addEventListener(PICKED, reread)
    return () => window.removeEventListener(PICKED, reread)
  }, [])
  /* адрес открыл визит скрытого врача */
  const asksId = hashCard ?? (hashHold ? askedHold : null)
  const asksFor = sees && !doctor && asksId !== null ? canvasColOf(model?.canvas, asksId)?.id ?? '' : ''
  useEffect(() => { if (asksFor) showDoctor(asksFor, docs, groups) }, [asksFor, docs, groups])
  useEffect(() => () => {
    asking.current?.abort()
    setTicks(null)
  }, [here])

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <LoadFailed error={state.error} onRetry={retry} text={T.offline} />
      </section>
    )
  }
  if (state.status === 'loading') {
    return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  }

  const m = state.data
  const pathOf = (dk: string) => (dk ? `/admin/doctor/${dk}` : '/admin/all')
  /* стрелка, нажатая сразу после окошка, листает уже выбранный в нём день */
  const base = ticks?.next || pathOf(doctor)
  /* Отбор — ЭХО сервера, а не сырой `?f=`: чужой ключ сервер отбрасывает
     (`filter: null`), и в адрес и в действия дальше уходит только признанный. */
  const tile = m.filter?.key ?? ''
  /* другой день или отбор — через роутер с `replace`: F5 откроет тот же вид, а листание не копит шаги
     «Назад»; query собирается заново, без `msg` и прочего хвоста */
  const go = (iso: string, f: string = tile) => {
    const next = new URLSearchParams()
    if (iso) next.set('date', iso)
    if (f) next.set('f', f)
    const tail = next.toString()
    void to(tail ? `${base}?${tail}` : base, { replace: true })
  }
  /* окно записи открыто, пока в адресе `#addform` (с ним сюда ведёт кнопка шапки); закрыть — снять якорь
     `replace`-ом, день при этом не перечитывается (`loadDay` › `hashChangeKeepsData`) */
  const closeAdd = () => { void to(`${loc.pathname}${loc.search}`, { replace: true }) }
  /* открыто — живая карточка (запись пропала — окна нет, как было); уходит — последний открытый кадр */
  const openCard = cardL.leaving ? cardAt ?? undefined
    : cardL.shown !== null ? m.cards[String(cardL.shown)] : undefined
  const menuCard = menuL.leaving ? menuAt : menuL.shown !== null ? m.cards[String(menuL.shown.id)] : undefined
  const openMenu = (id: number, x: number, y: number) => setMenu({ id, x, y })
  const openNote = (id: number) => {
    const h = canvasHold(m.canvas, id)
    const n = canvasNote(m.canvas, id)
    if (h) setSlot(h)
    else if (n) setNote({ id, at: n })
  }
  const foundNote = note === null ? null : canvasNote(m.canvas, note.id)
  const shownNote = foundNote ?? noteL.shown?.at ?? null
  const noteGone = note !== null && foundNote === null
  const seen = (id: number): Was => {
    const v = m.cards[String(id)] ?? m.list.find((r) => r.id === id) ?? canvasNote(m.canvas, id)
    const dk = canvasColOf(m.canvas, id)?.id
    return { date: m.date, time: v?.time ?? '', ...(dk ? { doctor: dk } : {}), status: v?.status ?? '' }
  }
  const listNode = (
    <DayList model={m} busy={busy} onCard={setCard} onCardMenu={openMenu} onAll={() => go(m.date, '')}
             onStatus={(id, to, by) => { void act(() => day.status(at, doctor, tile, id, to, by, seen(id))) }}
             onHold={openNote}
             onHoldStatus={(id, to) => { void act(() => day.hold(at, doctor, tile, id, to, seen(id))) }} />
  )

  /* сводка подзаголовка: записи — по списку без заметок и отменённых, загрузка — по канве; те же цифры,
     что у шапок колонок */
  const src = source ?? m
  const view = canvas ?? m.canvas
  const part = ids.length > 0
  const sum = (c: typeof view) => c.columns.reduce((n, x) => n + x.count, 0)
  const count = part ? sum(view) : src.list.filter((r) => !r.is_note && r.status !== 'cancelled').length
  const total = part ? sum(src.canvas) : count
  const occ = view.columns.reduce((a, c) => ({
    busy: a.busy + (c.occupancy?.busy ?? 0), cap: a.cap + (c.occupancy?.cap ?? 0),
  }), { busy: 0, cap: 0 })
  const occPct = occ.cap ? Math.min(100, Math.round(100 * occ.busy / occ.cap)) : 0
  const docName = doctor ? m.doctors.find((d) => d.id === doctor)?.name ?? '' : ''
  const countWord = total === 1 ? T.one : T.many
  const countOf = part ? ` ${T.of} ${total}` : ''

  /* запись легла сюда — её врач виден; на другой день или с дня врача к другому врачу ведёт плашка */
  const placed = (dk: string, date: string) => {
    const show = sees && !doctor ? () => showDoctor(dk, m.doctors, m.groups) : undefined
    if (date === m.date && (!doctor || dk === doctor)) show?.()
    else {
      setToast((t) => t && { ...t, link: {
        href: `${pathOf(doctor && dk)}?date=${date}`, label: T.see, onOpen: show } })
    }
  }
  const book = async (b: NewAppt, fail: (text: string, code?: string, data?: unknown) => void) => {
    const ok = await act(() => day.add(at, doctor, tile, b), fail)
    if (ok) placed(b.doctor, b.date)
    return ok
  }
  /* визит — в лоток «De mutat»: на сервере ничего не меняется, плитка бледнеет и держит своё время */
  const toTray = (id: number, copy: boolean, asks: boolean) => {
    const b = canvasAppt(m.canvas, id)
    const dk = canvasColOf(m.canvas, id)?.id
    if (!b || !dk) return false
    const it = itemOf(b, dk, m.date, copy, Date.now())
    const no = tray.put(it)
    if (no) {
      setToast(no === 'full' ? { tone: 'warn', text: TRAY.full } : { tone: 'err', text: tray.locked })
      return false
    }
    dock.show(keyOf(it), asks)
    return true
  }
  /* в руке плитка этого дня — её можно положить в лоток; заметку стойки и карточку с полки — нет */
  const canTake = drag !== null && !drag.date && canvasAppt(m.canvas, drag.id) !== null
  const takeDrag = () => {
    const d = drag
    setDrag(null)
    setHover('')
    if (d) toTray(d.id, false, true)
  }
  const trayNote = async (id: number, text: string, was?: string) => {
    const ok = await act(() => day.comment(at, doctor, tile, id, text, was))
    if (ok) tray.note(id, text)
    return ok
  }
  /* карточку лотка поставили: перенос — прежней дверью, копия — дверью записи с фишей оригинала */
  const place = (d: Drag, t: Target, min: number, room: string | undefined, item: TrayItem | undefined, svc?: string) => {
    const where = { date: m.date, time: hhmm(min), doctor: t.dk, ...(room ? { room } : {}) }
    const key = item ? keyOf(item) : ''
    /* визита больше нет или он закрыт — карточке на полке делать нечего */
    const fail = (text: string, code?: string) => {
      setToast({ tone: 'err', text })
      if (key && (code === 'mv_gone' || code === 'mv_closed' || code === 'pick_gone')) tray.remove(key)
      if (isStale(code)) tray.again()
    }
    const run = d.copy && item
      ? () => day.add(at, doctor, tile, { ...where, service: svc ?? item.sid, name: '', phone: '', nophone: false, birth: '',
        duration: d.dur, ...(item.pid !== null ? { pid: item.pid } : {}) })
      : () => day.move(at, doctor, tile, d.id, where, fromOf(d, m.date))
    void act(run, fail).then((ok) => {
      if (!ok || !key) return
      tray.remove(key)
      placed(t.dk, m.date)
    })
  }
  /* выбранное видно сразу, день врача или общий день приезжает следом */
  const leave = (dk: string, shown: readonly string[]) => {
    const path = pathOf(dk)
    setTicks(ticks && { ...ticks, ids: shown, next: path, key: loc.key })
    void to(`${path}?date=${m.date}`)
  }
  const openPick = async () => {
    let whole: DayModel | null = null
    if (doctor) {
      if (asks) return
      const ctl = new AbortController()
      asking.current = ctl
      setAsks(true)
      try {
        whole = (await day.get(m.date, '', '', ctl.signal)).data
      } catch (e) {
        const err = asApiError(e)
        if (!ctl.signal.aborted && !leaveIfSignedOut(err)) setToast({ tone: 'err', text: err.text || T.offline })
        return
      } finally {
        setAsks(false)
      }
      if (ctl.signal.aborted) return
    }
    const was = doctor ? [doctor] : ids.length ? ids : m.doctors.map((d) => d.id)
    setTicks({ at: here, ids: was, was, next: '', whole })
  }
  const tick = (next: string[]) => {
    if (!ticks) return
    setTicks({ ...ticks, ids: next })
  }
  /* окошко закрыто: двое и больше — набор этого компьютера, один — его день, никого — прежний вид */
  const closePick = () => {
    if (!ticks || ticks.next) return
    if (ticks.ids === ticks.was || !peek) {
      setTicks(null)
      return
    }
    const next = orAll(ticks.ids, src.doctors)
    if (next.length === 1) {
      leave(next[0]!, next)
      return
    }
    setPick(pickOf(ticks.ids, src.doctors, groups, pick))
    if (doctor) leave('', ticks.ids)
    else setTicks(null)
  }
  const onlyOne = (dk: string) => {
    if (dk === doctor) setTicks(null)
    else leave(dk, [dk])
  }
  /* общий день знает всех и на дне одного врача, когда окошко открыто */
  const whole = ticks?.whole ?? m
  const chips = (whole.groups ?? NO_GROUPS).map((g) => ({ id: g.id, name: g.name, n: members(g, whole.doctors).length }))
    .filter((g) => g.n)
  const onGroup = (id: string) => {
    const g = whole.groups?.find((x) => x.id === id)
    const shown = g ? members(g, whole.doctors) : []
    if (shown.length === 1) onlyOne(shown[0]!)
    if (shown.length < 2) return
    setPick({ g: id, plus: ALL_DOCS })
    if (doctor) leave('', shown)
    else setTicks(null)
  }
  const showAll = () => {
    setPick(ALL_DOCS)
    if (doctor) leave('', src.doctors.map((d) => d.id))
    else setTicks(null)
  }

  const head = (
    <div className="nav dp-daynav dp-dayhead">
      {/* дата — кнопка календаря: тот же `MiniCal`, что на главной, с точками этого вида */}
      {m.minical
        ? <CalButton label={shortDay(m.day_long)} cal={m.minical} />
        : <b className="dp-daysub-date">{shortDay(m.day_long)}</b>}
      <AppLink className="dp-ibtn" href={`${base}?date=${shift(m.date, -1)}`}
         title={`${T.prevDay} · ${dm(shift(m.date, -1))}`} aria-label={T.prevDay}
         onClick={(e) => { e.preventDefault(); go(shift(m.date, -1)) }}><Icon name="chev-l" /></AppLink>
      <AppLink className="dp-ibtn" href={`${base}?date=${shift(m.date, 1)}`}
         title={`${T.nextDay} · ${dm(shift(m.date, 1))}`} aria-label={T.nextDay}
         onClick={(e) => { e.preventDefault(); go(shift(m.date, 1)) }}><Icon name="chev-r" /></AppLink>
      <AppLink href={base} onClick={(e) => { e.preventDefault(); go('') }}>{T.today}</AppLink>
      {/* что не влезло, уходит целиком: части переносятся на строку, которую прячет высота */}
      <span className="dp-dh-sum" title={`${count}${countOf} ${countWord} · ${occPct}% ${T.occ}`}>
        <span><strong>{count}</strong>{countOf} {countWord}</span>
        <span><strong>{occPct}%</strong> {T.occ}</span>
      </span>
      {src.lab ? <LabLine lab={src.lab} date={m.date} /> : null}
      <span className="dp-dh-r">
        {sees && (doctor || m.doctors.length > 0)
          ? <DoctorPick rows={ticks && !ticks.next ? pickRows(ticks.whole ?? m) : null} ticked={ticks?.ids ?? ALL_DOCS}
              groups={chips} group={groupOf(ids, pick, docs, groups)} edit={edits ? '/admin/medici' : ''}
              onGroup={onGroup}
              one={doctor && !peek ? docName : ''}
              some={src.doctors.filter((d) => ids.includes(d.id)).map((d) => d.name)} total={src.doctors.length}
              busy={asks} onOpen={() => void openPick()} onClose={closePick} onTick={tick} onOnly={onlyOne}
              onAll={showAll} />
          : null}
        {/* «Zi / Săptămâna» — как у панели: неделя живёт в этом же разделе */}
        <span className="dp-seg" role="group" aria-label={T.period}>
          <AppLink className="on" href={`${base}?date=${m.date}`} aria-current="page"
             onClick={(e) => { e.preventDefault(); go(m.date) }}>{T.day}</AppLink>
          <AppLink href={`/admin/week?date=${m.date}`}>{T.week}</AppLink>
        </span>
        {/* место кнопки занято и там, где выгрузки нет: иначе выбор врача уезжал бы из-под мыши;
            в режиме выгрузка — командой окна */}
        {fullSlot ? null : excelUrl
          ? <AppLink className="dp-ibtn" href={excelUrl} title={part ? T.excelDay : T.excel} aria-label={T.excel}><Icon name="download" /></AppLink>
          : <button type="button" className="dp-ibtn" disabled={!!doctor || !remote} aria-label={T.excel}
              title={doctor ? T.excelAll : remote?.text ?? T.excel}
              onClick={() => { if (remote) setToast({ tone: 'warn', text: remote.text }) }}><Icon name="download" /></button>}
        {fullSlot || !fullWide ? null : (
          <button type="button" className="dp-ibtn dp-fs-in" ref={takeFocus} aria-label={T.full} title={T.fullTip}
            onClick={enterFull}><Icon name="full-in" /></button>
        )}
      </span>
    </div>
  )

  return (
    <section className="dp-react-root">
      {toast ? <Toast {...toast} onClose={closeToast} /> : null}
      {fullSlot ? createPortal(head, fullSlot) : head}
      {/* учётка врача без привязки: пустой день и слова сервера */}
      <Notice n={m.notice} />

      {/* место списка зависит от отбора: пришедший с плитки видит свои строки сразу, а не под сеткой;
          полный список — внизу */}
      {m.filter ? listNode : null}

      <FillChips canvas={view} />
      <div className="dp-daymain">
        <DashCanvas model={view} rail={noRail} waitTick={waitTick} lineTick={lineTick}
                    onCard={setCard} onCardMenu={openMenu}
                    onSlot={(dk, name, hour, minute, room) =>
                      setSlot({ dk, name, hour, minute, ...(room ? { room } : {}) })}
                    onNote={openNote}
                    drag={drag} hover={hover} onDrag={setDrag} onHover={setHover} onDrop={onDrop}
                    fresh={NO_FRESH} facts={peek ? undefined : m.extras} refit={fullSlot} row="day"
                    held={tray.held} shelf={dock.open}
                    tray={tray.items.length || canTake
                      ? <TrayChip n={tray.items.length} dock={dock} aim={canTake} onTake={takeDrag} /> : null}
                    {...(part ? { emptyWord: T.noneShown } : {})} />
      </div>
      <TrayShelf tray={tray} dock={dock} today={m.form?.birth_max ?? ''} busy={busy} canTake={canTake}
                 onDrag={(d) => { setDrag(d); if (!d) setHover('') }} onTake={takeDrag}
                 onNote={trayNote} onRefuse={(text) => setToast({ tone: 'err', text })} />
      <p className="hint dp-dayhint">
        <b>{T.hintFree}</b> — {T.hintFreeT} · <b>{T.hintAppt}</b> — {T.hintApptT} · {T.hintDrag}
      </p>

      {m.filter ? null : listNode}

      {/* ключ — день экрана: окно засевает дату при открытии, а роутер экземпляр не пересоздаёт —
          без ключа окно записывало бы в первый день вкладки */}
      {addL.shown && m.form
        ? <AddDialog key={m.date} open={!addL.leaving} form={m.form} date={m.date} of={doctor} busy={busy}
                     onClose={closeAdd}
                     onAdd={book} />
        : null}

      {slotL.shown && m.form
        ? <SlotDialog key={`${slotL.shown.dk}|${slotL.shown.hour}|${slotL.shown.minute ?? ''}|${slotL.shown.room ?? ''}|${holdOf(slotL.shown)?.id ?? ''}`} open={!slotL.leaving} slot={slotL.shown}
                      date={m.date} form={m.form}
                      noteEnds={m.note_ends} busy={busy}
                      taken={canvasBlocks(m.canvas, slotL.shown.dk)}
                      rooms={canvasRooms(m.canvas, slotL.shown.dk)}
                      others={canvasOthers(m.canvas, slotL.shown.dk)}
                      hold={holdOf(slotL.shown)}
                      onFree={(id, to, fail) => act(() => day.hold(at, doctor, tile, id, to, holdWas(m.date, slotL.shown!)), fail)}
                      onClose={shutSlot}
                      onAdd={book}
                      onNote={(b, fail) => act(() => day.note(at, doctor, tile, b), fail)} />
        : null}

      {menuL.shown !== null && menuCard
        ? <CardMenu at={menuL.shown} card={menuCard} actions={m.actions[menuCard.status] ?? []}
                    busy={busy} onClose={closeMenu} leaving={menuL.leaving}
                    onStatus={async (to, by) => {
                      const ok = await act(() => day.status(at, doctor, tile, menuL.shown!.id, to, by, seen(menuL.shown!.id)))
                      if (ok) setMenu(null)
                      return ok
                    }}
                    onCall={(result) => act(() => day.call(at, doctor, tile, menuL.shown!.id, result))}
                    onMoveDay={canvasAppt(m.canvas, menuL.shown.id)?.movable ? (text, was) => {
                      const id = menuL.shown!.id
                      setMenu(null)
                      if (toTray(id, false, text === undefined) && text !== undefined) void trayNote(id, text, was)
                    } : undefined}
                    wishId={canvasAppt(m.canvas, menuL.shown.id)?.movable ? menuL.shown.id : undefined}
                    onWish={(text, was) => { void trayNote(menuL.shown!.id, text, was) }}
                    onCopyDay={menuCard.pid !== null && canvasAppt(m.canvas, menuL.shown.id) ? () => {
                      const id = menuL.shown!.id
                      setMenu(null)
                      toTray(id, true, false)
                    } : undefined} />
        : null}

      {cardL.shown !== null && openCard
        ? <CardDialog key={cardL.shown} open={!cardL.leaving} id={cardL.shown} card={openCard}
                      actions={m.actions[openCard.status] ?? []} ladder={m.actions.confirmed ?? []} date={m.date}
                      back={`${base}?date=${m.date}`} busy={busy}
                      onClose={() => shutCard()}
                      onComment={(text, was, fail) =>
                        act(() => day.comment(at, doctor, tile, cardL.shown!, text, was), fail)}
                      /* закрывает ли исход окно, решает оно само: после «Finalizat» остаётся */
                      onStatus={(to, by) => act(() => day.status(at, doctor, tile, cardL.shown!, to, by, seen(cardL.shown!)))}
                      wa
                      onNext={(ask) => { shutCard(); setNextAsk(ask) }}
                      /* будущая запись пациента: на этом дне — её окно сразу, иначе общий
                         журнал её дня (на дне одного врача записи другого не видно) */
                      onJournal={(b) => {
                        if (b.date === m.date && m.cards[String(b.id)]) { setCard(b.id); return }
                        shutCard()
                        if (sees) showDoctor(m.doctors.find((d) => d.name === b.doctor)?.id ?? '', m.doctors, m.groups)
                        void to(`/admin/all?date=${b.date}`)
                      }}
                      onCall={(result) => act(() => day.call(at, doctor, tile, cardL.shown!, result))}
                      onEarlier={(on) => act(() => day.earlier(at, doctor, tile, cardL.shown!, on))}
                      onLateSeen={(m) => act(() => day.lateSeen(at, doctor, tile, cardL.shown!, m))}
                      onService={(sid, fail) =>
                        act(() => day.service(at, doctor, tile, cardL.shown!, sid), fail)}
                      onDuration={(min, fail) =>
                        act(() => day.duration(at, doctor, tile, cardL.shown!, min), fail)}
                      rooms={canvasRoomsOf(m.canvas, cardL.shown)}
                      {...((qc) => (qc ? { onControl: () => { shutCard(); setSlot(qc) } } : {}))(
                        controlSlot(m.canvas, cardL.shown, openCard.time))}
                      onRoom={(room, fail) =>
                        act(() => day.room(at, doctor, tile, cardL.shown!, room), fail)}
                      {...((d) => (d ? { onMove: () => { shutCard(); setResched(d) } } : {}))(
                        canvasDrag(m.canvas, cardL.shown))}
                      {...(canvasAppt(m.canvas, cardL.shown)?.movable
                        ? { onTray: () => { const id = cardL.shown!; shutCard(); toTray(id, false, true) } } : {})} />
        : null}

      {noteL.shown !== null && shownNote
        ? <NoteDialog key={noteL.shown.id} open={!noteL.leaving} note={shownNote}
                      actions={noteGone ? [] : m.note_actions[shownNote.status] ?? []}
                      gone={noteGone ? T.noteGone : ''}
                      busy={busy} onClose={() => setNote(null)}
                      onStatus={async (to) => {
                        const ok = await act(() => day.status(at, doctor, tile, noteL.shown!.id, to, undefined, seen(noteL.shown!.id)))
                        if (ok) setNote(null)
                        return ok
                      }} />
        : null}

      {moveL.shown
        ? <MoveDialog open={!moveL.leaving} drag={moveL.shown.drag} target={moveL.shown.target} busy={busy}
                      day={moveL.shown.drag.date ? m.date : undefined}
                      fromName={moveL.shown.item?.doctor || canvasColName(m.canvas, moveL.shown.drag.dk)}
                      toName={canvasColName(m.canvas, moveL.shown.target.dk)}
                      taken={canvasBlocks(m.canvas, moveL.shown.target.dk)} step={m.form?.step}
                      hours={canvasOpenHours(m.canvas, moveL.shown.target.dk)}
                      rooms={canvasRooms(m.canvas, moveL.shown.target.dk)}
                      others={canvasOthers(m.canvas, moveL.shown.target.dk)}
                      service={moveL.shown.drag.copy && moveL.shown.item?.pickSvc
                        ? { was: moveL.shown.item.service, list: m.form?.services ?? [] } : undefined}
                      onClose={() => setMove(null)}
                      onMove={(min, room, svc) => {
                        const { drag: d, target: t, item } = moveL.shown!
                        setMove(null)
                        if (d.date) place(d, t, min, room, item, svc)
                        else {
                          void act(() => day.move(at, doctor, tile, d.id,
                            { date: m.date, time: hhmm(min), doctor: t.dk, ...(room ? { room } : {}) }, fromOf(d, m.date)))
                        }
                      }} />
        : null}

      {reschedL.shown
        ? <Reschedule key={reschedL.shown.id} open={!reschedL.leaving} drag={reschedL.shown}
                      canvas={m.canvas} step={m.form?.step} today={m.form?.birth_max ?? ''} busy={busy}
                      onClose={() => setResched(null)}
                      onMove={async (body, fail) => {
                        const ok = await act(() => day.move(at, doctor, tile, reschedL.shown!.id, body, fromOf(reschedL.shown!, m.date)), fail)
                        if (ok) placed(body.doctor, body.date)
                        return ok
                      }} />
        : null}

      {nextL.shown
        /* ключ — визит и место: окно записи читает подставленное при монтировании */
        ? <NextVisit key={`${nextL.shown.id}|${nextL.shown.place.date}|${nextL.shown.place.time}`}
                     open={!nextL.leaving} ask={nextL.shown} of={doctor} busy={busy}
                     onClose={() => setNextAsk(null)}
                     onFail={(text) => setToast({ tone: 'err', text })}
                     onAdd={book} />
        : null}
    </section>
  )
}
