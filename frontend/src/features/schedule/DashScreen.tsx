import { DashLab } from '../lab/DashLab'
import { DashStock } from '../stock/DashStock'
import { layerOpen } from '../../app/layer'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { CardDialog } from './CardDialog'
import { CardMenu, type CardMenuAt } from './CardMenu'
import { asApiError, type ApiResult } from '../../services/api'
import { pollLive } from '../../services/live'
import { ApiError } from '../../types/api'
import { dm, shift } from '../../utils/date'
import { defaultReload, useLive, type LiveSeed } from '../../hooks/useLive'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { DashCanvas } from './DashCanvas'
import { DashRail } from './DashRail'
import { FillDots } from './FillLegend'
import { MoveDialog } from './MoveDialog'
import type { NextAsk } from './next'
import { NextVisit } from './NextVisit'
import { NoteDialog } from './NoteDialog'
import { Reschedule } from './Reschedule'
import { SlotDialog } from './SlotDialog'
import { DayMarks } from './DayMarks'
import { hasTel, TEL_HASH, TelBadge, TelInbox, TelWindow } from './TelInbox'
import { clinicNow, clinicTz, useClockTick } from './dashFx'
import {
  canvasAppt, canvasBlocks, canvasColName, canvasColOf, canvasDrag, canvasHold, canvasNote, canvasOpenHours, canvasOthers,
  canvasRooms, canvasRoomsOf, controlSlot, dash, holdOf, holdWas, livePath, seenOf,
  type DashAppt, type DashModel, type DashNote, type HoldSlot, type TelAct, type TelRow,
} from './dash'
import type { Slot } from './slot'
import { dayShort } from './when'
import { freshOf, movedOf, readSeen, vinOf, writeSeen, FRESH_MS, MOVED_MS, VIN_MS } from './fresh'
import {
  answerDay, answerKeys, dropSeenLate, newAnswers, newPlaces, placeKeys, stackAnswers, stackPlaces, type Plate, type PlacePlate,
} from './answers'
import { AnswerToasts } from './AnswerToasts'
import type { DeskAnswer } from './desk'
import { useLastShown, useLingering, useOpening } from '../../utils/motion'
import { fromOf, hhmm, sameSlot, type Drag, type Target } from './move'
import { T as TRAY, TrayChip, TrayShelf, useTrayDock } from './TrayShelf'
import { itemOf, keyOf, useTray, type TrayItem } from './tray'
import { isStale } from './was'

/** Панель дня (`/admin`) — единственный живой экран: о бронях второго места узнаёт сам (`useLive`), команды без состояния. */
const T = {
  /* слово `MSG_BANNER["mv_gone"]` без «reîmprospătați pagina»: панель освежается сама */
  gone: 'Programarea nu mai există.',
  /* шапка дня */
  today: 'Azi',
  prevDay: 'Ziua precedentă',
  nextDay: 'Ziua următoare',
  period: 'Perioadă',
  day: 'Zi',
  week: 'Săptămâna',
  /* подзаголовок: «1 programare · 3% ocupare» */
  one: 'programare',
  many: 'programări',
  occ: 'ocupare',
  /* своё слово: снятие блокировки сервер отвечает пустым кодом, а «Programarea…» назвало бы заметку записью */
  noteGone: 'Notița nu mai există.',
  /* отказ команды: ответа нет, а набранное в диалоге остаётся — повторить */
  offline: 'Programul nu răspunde. Reîncercați.',
  /* отказ канала: экран повторяет сам, кнопка — когда повтор не помогает (страница устарела) */
  down: 'Programul nu răspunde. Reîncercăm automat…',
  stopped: 'Panoul nu se mai actualizează singur. Reîncercăm automat…',
  reload: 'Reîncarcă',
  // запись ушла с экрана на другой день — те же слова, что у окна «Programare nouă»
  see: 'Vezi în jurnal ›',
  held: (day: string, at: string, doc: string) => `Oră rezervată de pe telefon: ${day}, ${at} · ${doc}`,
} as const

/* Автоповтор упавшего канала. Короче периода опроса (12 с) намеренно: человек
   смотрит на отказ, а не на панель, и ждать ему нечего. Запрос — по
   127.0.0.1, повтор раз в пять секунд движку ничего не стоит. */
const RETRY_MS = 5_000

/* у линии «сейчас» и у минут ожидания свои тики — почему, у `useClockTick` */
const LINE_MS = 30_000
const WAIT_MS = 60_000

/** Первый ответ канала — загрузчиком (иначе панель вставала пустой на круг сети): засев `useLive`, дальше — опрос. */
export const loadDash: RouteLoad<LiveSeed<DashModel>> = async (signal, _p, q) => {
  const path = livePath(queryParam(q, 'date'))
  const res = await pollLive<DashModel>(path, '', signal)
  if (res.kind === 'signout') throw new ApiError({ kind: 'unauthenticated' }, 'signout')
  return { data: { path, res }, code: '', text: '', tone: 'ok' }
}

interface Props {
  /** Полная перезагрузка документа («Reîncarcă»). Подменяется в проверках —
   *  jsdom не умеет перезагрузок. */
  reload?: () => void
}

export function DashScreen({ reload = defaultReload }: Props = {}) {
  const at = useAddressDay()
  const navigate = useNavigate()
  /* Засев из загрузчика. Кадр ожидания (F5) — `'pending'`: канал ждёт, а не
     шлёт второй такой же запрос; загрузчик отказал — `null`: канал грузит сам,
     как и раньше, со своим отказом и повтором. */
  const { state: seedState } = useRouteLoad<LiveSeed<DashModel>>()
  const seed = seedState.status === 'ready' ? seedState.data
    : seedState.status === 'loading' ? 'pending' : null
  const rail = useRef<HTMLDivElement | null>(null)
  /* со снимком записи на момент клика — он станет надгробием, если запись исчезнет; снимок — в обработчике:
     в рендере реф писать нельзя, а `setState` в эффекте даёт каскад */
  const [card, setCard] = useState<{ id: number; at: DashAppt } | null>(null)
  /* Меню по правой кнопке: номер записи и место у курсора. Надгробия у меню
     нет — исчезла запись, исчезло и меню: действовать не над чем. */
  const [menu, setMenu] = useState<CardMenuAt | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  /* у слота надгробия нет: это место, а не запись — занятый со второго места час отвечает отказом команды */
  const [slot, setSlot] = useState<Slot | HoldSlot | null>(null)
  /* Что приехало ПРЯМО СЕЙЧАС — номера, которых в прошлом конверте не было. */
  const [fresh, setFresh] = useState<ReadonlySet<number>>(NO_FRESH)
  /* у кого сменился статус в последнем конверте: подсветка видна и при смене с другого компьютера */
  const [moved, setMoved] = useState<ReadonlySet<number>>(NO_FRESH)
  /* Кто только что ответил «Vin» ссылкой (Premium): галочка на блоке на миг — из разницы двух
     конвертов, как `moved`. */
  const [vin, setVin] = useState<ReadonlySet<number>>(NO_FRESH)
  /* Плашки «пациент ответил» (Premium, вид A): стопка внизу справа, новое — из разницы конвертов. */
  const [plates, setPlates] = useState<Plate[]>([])
  /* «Deschide locurile» плашки: каждый щелчок раскрывает раздел мест заново, даже при том же якоре. */
  const [placesAsk, setPlacesAsk] = useState(0)
  /* Окно визита другого дня, заказанное плашкой: откроется, когда канал принесёт тот день. */
  const [want, setWant] = useState<{ id: number; date: string } | null>(null)
  /* со снимком, как у карточки: заметку могли убрать со второго места, пока окно открыто */
  const [note, setNote] = useState<{ id: number; at: DashNote } | null>(null)
  /* между `dragstart` и `drop` — намерение, не состояние: канал придерживается только на время броска */
  const [drag, setDrag] = useState<Drag | null>(null)
  const [hover, setHover] = useState('')
  /* `item` — карточка лотка, которую несут: у неё день и врач «откуда», а копии — фиша и услуга */
  const [move, setMove] = useState<{ drag: Drag; target: Target; item?: TrayItem } | null>(null)
  /* «Mută» окна визита: запись, снятая с канвы в момент нажатия */
  const [resched, setResched] = useState<Drag | null>(null)
  /* следующий визит: что окно завершённого визита отдало по кнопке блока */
  const [nextAsk, setNextAsk] = useState<NextAsk | null>(null)
  /* список «пришло с телефона»: открывает его только человек — значком или строкой колокольчика */
  const [telOpen, setTelOpen] = useState(false)
  /* «Alege altă oră» списка: строка, какой её видели при нажатии */
  const [tel, setTel] = useState<TelRow | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  /* «команда в полёте» — рефом, синхронно: состояние доехало бы до предиката кадром позже */
  const flying = useRef(false)
  /* версия этой страницы: разошлась с ответом — exe обновили под вкладкой, она перезагрузится сама */
  const version = document.body.dataset.v ?? ''
  /* `hold` — только команда в полёте и идущий бросок, не открытое окно: забытая карточка глушила бы брони;
     предикат над рефами — проп доехал бы кадром позже */
  const dragging = useRef(false)
  const startDrag = useCallback((d: Drag | null) => {
    /* реф — в обработчике: в рендере писать нельзя, а состояние доехало бы кадром позже */
    dragging.current = d !== null
    setDrag(d)
  }, [])
  /* повод колокольчика «loc liber» ведёт сюда якорем: раздел мест раскрывается сам */
  const { hash, key: visit } = useLocation()
  const how = useNavigationType()
  const { state, retry, refresh } = useLive<DashModel>(
    livePath(at), version,
    { hold: () => flying.current || dragging.current, seed })
  /* щелчок по строке колокольчика — новый ключ перехода, даже при том же адресе; F5 и «назад» (`POP`) списка не открывают */
  const [telVisit, setTelVisit] = useState('')
  if (hash === TEL_HASH && how !== 'POP' && visit !== telVisit) {
    setTelVisit(visit)
    setTelOpen(true)
  }
  /* в новом конверте ничего нет — закрыт: иначе следующее поручение открыло бы список само */
  const [telData, setTelData] = useState(state.data)
  if (telData !== state.data) {
    setTelData(state.data)
    if (state.data && !hasTel(state.data.inbox)) setTelOpen(false)
  }
  useEffect(() => { if (telVisit) refresh() }, [telVisit, refresh])
  /* лоток «De mutat» — состояние компьютера: в канал не едет, сервер спрашивается с каждым новым конвертом */
  const tray = useTray(state.data ?? null, (text) => setToast({ tone: 'err', text }))
  const dock = useTrayDock(tray.items.length)
  /* автоповтор отказа — тот же `retry`; таймер на смене признака, а не интервал: повтор гасит признак и таймер,
     два повтора внахлёст невозможны */
  const down = state.status === 'failed' || state.status === 'stopped'
  useEffect(() => {
    if (!down) return
    const t = setTimeout(retry, RETRY_MS)
    return () => clearTimeout(t)
  }, [down, retry])
  const lineTick = useClockTick(LINE_MS)
  const waitTick = useClockTick(WAIT_MS)

  /* смена дня под открытым экраном (полночь) закрывает окна прежнего дня — иначе пустой час записал бы набранное
     на новый день; поправка в отрисовке, не эффектом: `setState` в эффекте даёт каскад */
  const onDay = state.data?.date ?? ''
  const [day, setDay] = useState(onDay)
  if (onDay !== day) {
    setDay(onDay)
    if (day !== '' && onDay !== '') {
      setCard(null)
      setNote(null)
      setSlot(null)
      setMove(null)
      setResched(null)
      setNextAsk(null)
      setTel(null)
    }
  }
  /* Плашка ответа про визит другого дня (завтра): адрес уже сменён, окно открывается, когда
     приехал тот день. Поправка во время отрисовки, как смена дня выше (и ПОСЛЕ неё: смена дня
     закрывает окна прежнего, а это окно — уже нового). Визита в том дне нет — молча ничего. */
  if (want && state.data && state.data.date === want.date) {
    const a = findAppt(state.data, want.id)
    setWant(null)
    if (a) setCard({ id: want.id, at: a })
  }

  /* `anim` снимает только этот экран, на первом ОБНОВЛЕНИИ: иначе входная анимация оборвалась бы или
     переигрывалась на каждом узле канала; по ссылке, не счётчиком — StrictMode зовёт эффекты дважды */
  const shown = useRef<DashModel | null>(null)
  /* память дня для подсветки приехавшего — на день, первый раз из хранилища вкладки: в полночь снимок
     прошлого дня подсветил бы весь новый */
  const seen = useRef<{ day: string; ids: string[] } | null>(null)
  /* статусы прошлого конверта — только в памяти и на день: первый показ дня сравнивать не с чем */
  const statuses = useRef<{ day: string; map: Map<string, string> } | null>(null)
  /* Отметки звонка прошлого конверта (с каналом) — для галочки «Vin»; на день, как `statuses`. */
  const calls = useRef<{ day: string; map: Map<string, string> } | null>(null)
  /* ключи ответов прошлого конверта (`desk.answers`) — только в памяти: первый показ `null`, ночные ответы
     не всплывают; `desk` — про сегодня, день листания не важен */
  const answered = useRef<Set<string> | null>(null)
  /* Ключи новостей о местах прошлого конверта (`desk.earlier`) — по тем же правилам. */
  const placed = useRef<Set<string> | null>(null)
  /* Брони дня, которые этот экран уже видел: возвращённая «Restabilește» новой не считается. */
  const held = useRef<{ day: string; ids: Set<number> } | null>(null)
  useEffect(() => {
    const d = state.data
    if (!d || shown.current === d) return
    if (shown.current) document.documentElement.classList.remove('anim')
    shown.current = d
    const ids = idsOf(d)
    const was = seen.current?.day === d.date ? seen.current.ids : readSeen(d.date)
    seen.current = { day: d.date, ids }
    writeSeen(d.date, ids)
    /* подсветка рождается только из разницы двух конвертов, не из своего действия */
    const got = freshOf(was, ids)
    if (got.length) setFresh(new Set(got.map(Number)))
    /* «сменился статус» — оттуда же: своя команда и чужой опрос видны одинаково; 204 сюда не доходит */
    const now = statusOf(d)
    const before = statuses.current?.day === d.date ? statuses.current.map : null
    statuses.current = { day: d.date, map: now }
    const turned = movedOf(before, now)
    if (turned.length) setMoved(new Set(turned.map(Number)))
    /* «Vin» ссылкой — оттуда же: отметка стала `ok` каналом `sms` */
    const cNow = callOf(d)
    const cBefore = calls.current?.day === d.date ? calls.current.map : null
    calls.current = { day: d.date, map: cNow }
    const yes = vinOf(cBefore, cNow)
    if (yes.length) setVin(new Set(yes.map(Number)))
    const holds = d.agenda.holds ?? []
    const known = held.current?.day === d.date ? held.current.ids : null
    held.current = { day: d.date, ids: new Set([...(known ?? []), ...holds.map((h) => h.id)]) }
    const come = known ? holds.filter((h) => !known.has(h.id)).at(-1) : undefined
    if (come) {
      const text = T.held(dayShort(d.date).replace(',', ''), come.hold.interval, come.doctor)
      setToast((t) => (t?.tone === 'err' ? t : { tone: 'warn', text }))
    }
    /* плашки ответа: только новое с прошлого опроса */
    const list = d.desk.answers
    const fresher = newAnswers(answered.current, list)
    answered.current = answerKeys(list)
    setPlates((p) => dropSeenLate(stackAnswers(p, fresher), list))
    /* плашки о местах — включены вместе с плашками ответа: та же галочка «Anunță pe ecran» */
    const on = list != null
    const gotPlaces = newPlaces(placed.current, d.desk.earlier)
    placed.current = placeKeys(d.desk.earlier, on)
    if (gotPlaces.length && on) setPlates((p) => stackPlaces(p, gotPlaces))
    if (!on) setPlates((p) => (p.length ? [] : p))
  }, [state.data])

  /* пометку снимает таймер, не `animationend`: под reduced-motion события нет, пометка залипла бы */
  useEffect(() => {
    if (!fresh.size) return
    const t = setTimeout(() => setFresh(NO_FRESH), FRESH_MS)
    return () => clearTimeout(t)
  }, [fresh])

  /* та же пометка-на-таймере у сменившегося статуса */
  useEffect(() => {
    if (!moved.size) return
    const t = setTimeout(() => setMoved(NO_FRESH), MOVED_MS)
    return () => clearTimeout(t)
  }, [moved])

  /* и у галочки «Vin» */
  useEffect(() => {
    if (!vin.size) return
    const t = setTimeout(() => setVin(NO_FRESH), VIN_MS)
    return () => clearTimeout(t)
  }, [vin])

  const dropPlate = useCallback((key: string) => setPlates((p) => p.filter((x) => x.key !== key)), [])

  /* надгробие: запись убрали со второго места при открытом окне — окно остаётся на последнем блоке, говорит
     «этого больше нет» и запирает кнопки; закрытое окно стоит ещё ступень, пока гаснет */
  const cardL = useLingering(card)
  const menuL = useLingering(menu)
  const noteL = useLingering(note)
  const slotL = useLingering(slot)
  const moveL = useLingering(move)
  const reschedL = useLingering(resched)
  const nextL = useLingering(nextAsk)
  const telL = useLingering(tel)
  /* по живому `card`, не по уходящему окну: запись, отменённая этим окном, успела бы стать «nu mai există» */
  const found = card === null ? null : findAppt(state.data, card.id)
  /* уходит — с тем, что было в последнем открытом кадре (после «Finalizat» это уже
     «finalizată» с блоком), а не со снимком щелчка */
  const openCard = useLastShown(cardL.shown?.id ?? null, found, cardL.leaving) ?? cardL.shown?.at ?? null
  const gone = card !== null && found === null
  const menuLive = menuL.shown === null ? null : findAppt(state.data, menuL.shown.id)
  const menuAt = useOpening(menuL.shown, menuLive)
  const menuCard = menuL.leaving ? menuAt : menuLive
  const foundNote = note === null ? null : findNote(state.data, note.id)
  const openNote = foundNote ?? noteL.shown?.at ?? null
  const noteGone = note !== null && foundNote === null

  /* одно действие на все команды: ответ без состояния, `refresh()` — на любом исходе, и на 409: отказ
     приходит без данных, а день под ним уже другой */
  const act = useCallback(async (run: () => Promise<ApiResult<void>>,
    fail?: (text: string, code?: string, data?: unknown) => void) => {
    flying.current = true
    setBusy(true)
    try {
      const r = await run()
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return true
    } catch (e) {
      const err = asApiError(e)
      /* `fail` — окно, которое остаётся открытым: плашка экрана под
         модальным окном не видна (top layer), слово отказа печатает оно само */
      const text = err.text || T.offline
      if (fail) fail(text, 'code' in err.failure ? err.failure.code : '',
          'data' in err.failure ? err.failure.data : undefined)
      else setToast({ tone: 'err', text })
      return false
    } finally {
      flying.current = false
      setBusy(false)
      refresh()
    }
  }, [refresh])

  /* Открыть карточку: снимок записи берётся ЗДЕСЬ, в обработчике клика. */
  const openById = (m: DashModel, id: number) => {
    const at = findAppt(m, id)
    if (at) setCard({ id, at })
  }

  /* Плашка ответа: окно визита. Визит сегодня (на показанном дне) — сразу; другого дня —
     переход на его день, окно откроется, когда канал его принесёт (`want`). */
  const openAnswer = (a: DeskAnswer) => {
    const d = state.data
    if (!d) return
    const day = answerDay(a, [d.desk.confirm_today, d.desk.confirm])
    if (day === null || day === d.date) { openById(d, a.id); return }
    setWant({ id: a.id, date: day })
    navigate(`/admin?date=${day}`)
  }

  const openPlace = (x: PlacePlate) => {
    const d = state.data
    if (!d) return
    if (x.p.kind === 'want' || x.p.appt === undefined) { setPlacesAsk((n) => n + 1); return }
    if (x.p.date === d.date) { openById(d, x.p.appt); return }
    setWant({ id: x.p.appt, date: x.p.date })
    navigate(`/admin?date=${x.p.date}`)
  }

  const openNoteById = (m: DashModel, id: number) => {
    const h = canvasHold(m.canvas, id)
    const at = findNote(m, id)
    if (h) setSlot(h)
    else if (at) setNote({ id, at })
  }

  /* бросок на своё же место — не перенос: сервер принял бы (`ok_move`) и записал строку в летопись */
  const onDrop = useCallback((t: Target) => {
    setHover('')
    const d = drag
    startDrag(null)
    if (!d || sameSlot(d, t, state.data?.date ?? '')) return
    const item = d.date ? tray.items.find((i) => i.id === d.id && i.copy === !!d.copy) : undefined
    setMove({ drag: d, target: t, ...(item ? { item } : {}) })
  }, [drag, startDrag, state.data?.date, tray.items])

  /* шапка — по эху канала, и при отказе (уйти с упавшего канала): без данных — от дня адреса, без подписи;
     клавиши листают от дня адреса: второе нажатие до ответа топталось бы на месте */
  useDayKeys(linkDay(at))
  const [rowSlot, setRowSlot] = useState<HTMLDivElement | null>(null)

  const navNode = () => {
    const m = state.data
    const on = m ? m.date : linkDay(at)
    /* стрелки — иконки с aria-label, дата соседнего дня — подсказкой: слепой переход «куда-то назад» хуже */
    return (
      <div className="nav dp-daynav">
        <AppLink className="dp-ibtn" href={`/admin?date=${shift(on, -1)}`}
          title={`${T.prevDay} · ${dm(shift(on, -1))}`} aria-label={T.prevDay}>
          <Icon name="chev-l" />
        </AppLink>
        <AppLink className="dp-ibtn" href={`/admin?date=${shift(on, 1)}`}
          title={`${T.nextDay} · ${dm(shift(on, 1))}`} aria-label={T.nextDay}>
          <Icon name="chev-r" />
        </AppLink>
        <AppLink href="/admin">{T.today}</AppLink>
        <span className="dp-seg" role="group" aria-label={T.period}>
          <AppLink className="on" href={`/admin?date=${on}`} aria-current="page">{T.day}</AppLink>
          <AppLink href={`/admin/week?date=${on}`}>{T.week}</AppLink>
        </span>
        {m && <FillDots canvas={m.canvas} />}
        {/* ряд лиц рисует канва (состояние ряда у неё одно); слот — последним в строке, ширина его — остаток строки */}
        <div className="drow-slot" ref={setRowSlot} />
      </div>
    )
  }

  /* подзаголовок — в области `.sub` шапки (у оболочки он пуст); число — из повестки, загрузка — `occupancy` */
  const subNode = (m: DashModel) => (
    <div className="sub dp-daysub">
      <b>{m.day_long}</b> · {m.agenda.count} {m.agenda.count === 1 ? T.one : T.many}
      {' · '}{m.occupancy.value}% {T.occ}
    </div>
  )

  if (down) {
    /* свой отказ, не `LoadFailed`: у канала четыре исхода без исключений; кнопка — перезагрузка документа */
    return (
      <section className="dp-react-root">
        {navNode()}
        <div className="banner err" role="alert">
          {state.status === 'failed' ? T.down : T.stopped}
        </div>
        <p className="dp-actions">
          <button type="button" className="savebtn" onClick={() => reload()}>
            <Icon name="refresh" /> {T.reload}
          </button>
        </p>
      </section>
    )
  }
  if (!state.data) {
    /* `loading` и `leaving`: на уходе форму не показываем даже кадр.
       `aria-busy` — на ожидании: это же и первый кадр F5 (`hydrateFallback`). */
    return <section className="dp-react-root" aria-busy={state.status === 'loading' || undefined} />
  }

  const d = state.data
  /* визит — в лоток «De mutat»: на сервере ничего не меняется, плитка бледнеет и держит своё время */
  const toTray = (id: number, copy: boolean, asks: boolean) => {
    const b = findAppt(d, id)
    const dk = canvasColOf(d.canvas, id)?.id
    if (!b || !dk) return false
    const it = itemOf(b, dk, d.date, copy, Date.now())
    const no = tray.put(it)
    if (no) {
      setToast(no === 'full' ? { tone: 'warn', text: TRAY.full } : { tone: 'err', text: tray.locked })
      return false
    }
    dock.show(keyOf(it), asks)
    return true
  }
  /* в руке плитка этого дня — её можно положить в лоток; заметку стойки и карточку с полки — нет */
  const canTake = drag !== null && !drag.date && findAppt(d, drag.id) !== null
  const takeDrag = () => {
    const what = drag
    startDrag(null)
    setHover('')
    if (what) toTray(what.id, false, true)
  }
  const trayNote = async (id: number, text: string, was?: string) => {
    const ok = await act(() => dash.comment(d.date, id, text, was))
    if (ok) tray.note(id, text)
    return ok
  }
  /* карточку лотка поставили: перенос — прежней дверью, копия — дверью записи с фишей оригинала */
  const place = (what: Drag, to: Target, min: number, room: string | undefined, item: TrayItem | undefined, svc?: string) => {
    const where = { date: d.date, time: hhmm(min), doctor: to.dk, ...(room ? { room } : {}) }
    const key = item ? keyOf(item) : ''
    /* визита больше нет или он закрыт — карточке на полке делать нечего */
    const fail = (text: string, code?: string) => {
      setToast({ tone: 'err', text })
      if (key && (code === 'mv_gone' || code === 'mv_closed' || code === 'pick_gone')) tray.remove(key)
      if (isStale(code)) tray.again()
    }
    const run = what.copy && item
      ? () => dash.add(d.date, { ...where, service: svc ?? item.sid, name: '', phone: '', nophone: false, birth: '',
        duration: what.dur, ...(item.pid !== null ? { pid: item.pid } : {}) })
      : () => dash.move(d.date, what.id, where, fromOf(what, d.date))
    void act(run, fail).then((ok) => { if (ok && key) tray.remove(key) })
  }
  /* ответ на невошедшее с телефона: визит правят те же команды, `por` закрывает вопрос вместе с удачей */
  const answerTel = (a: TelAct, r: TelRow) => {
    if (a === 'alege') { setTel(r); return }
    if (!r.viz || (a !== 'muta' && a !== 'anuleaza')) { void act(() => dash.telClose(r.id)); return }
    const { id, la, dk, st } = r.viz
    const was = { date: la.slice(0, 10), time: la.slice(11, 16), ...(dk ? { doctor: dk } : {}), status: st }
    void act(a === 'anuleaza'
      ? () => dash.status(d.date, id, 'cancelled', r.ask.cine, was, r.id)
      : () => dash.move(d.date, id, { date: r.ask.la.slice(0, 10), time: r.ask.la.slice(11, 16), doctor: r.ask.dk, por: r.id }, was))
  }
  const seeDay = (on: string) => {
    if (on !== d.date) setToast((t) => t && { ...t, link: { href: `/admin?date=${on}`, label: T.see } })
  }
  return (
    <section className="dp-react-root">
      {hasTel(d.inbox) && <DayMarks><TelBadge m={d.inbox} open={telOpen} onToggle={() => setTelOpen((x) => !x)} /></DayMarks>}
      {navNode()}
      {subNode(d)}
      {/* учётка врача без привязки: пустая панель и слова сервера */}
      <Notice n={d.notice} />
      <DashLab m={d.lab} />
      <DashStock m={d.stock} />
      <div className="dash">
        <div className="dashmain">
          <DashCanvas model={d.canvas} rail={rail} waitTick={waitTick}
            lineTick={lineTick} onCard={(id) => openById(d, id)}
            onCardMenu={(id, x, y) => setMenu({ id, x, y })}
            onSlot={(dk, name, hour, minute, room) =>
              setSlot({ dk, name, hour, minute, ...(room ? { room } : {}) })}
            onNote={(id) => openNoteById(d, id)}
            drag={drag} hover={hover} onDrag={startDrag} onHover={setHover}
            onDrop={onDrop} fresh={fresh} moved={moved} vin={vin} row="dash" rowSlot={rowSlot}
            held={tray.held} shelf={dock.open}
            tray={tray.items.length || canTake
              ? <TrayChip n={tray.items.length} dock={dock} aim={canTake} onTake={takeDrag} /> : null} />
        </div>
        <div className="rail" ref={rail}>
          <DashRail minical={d.minical} agenda={d.agenda} canvas={d.canvas}
            desk={d.desk} date={d.date} waitTick={waitTick}
            busy={busy} onCard={(id) => openById(d, id)} onHold={(id) => openNoteById(d, id)}
            onCardMenu={(id, x, y) => setMenu({ id, x, y })} fresh={fresh} moved={moved}
            onCall={(id, result) => { void act(() => dash.call(d.date, id, result)) }}
            onFlow={(id, to) => { void act(() => dash.status(d.date, id, to, undefined, seenOf(d, id))) }}
            actions={d.actions}
            onSlot={(dk, name, hour, minute) => setSlot({ dk, name, hour, minute })}
            onStatus={(id, to) => { void act(() => dash.status(d.date, id, to, undefined, seenOf(d, id))) }}
            onPlaces={refresh} placesHash={hash} placesAsk={placesAsk} />
        </div>
      </div>
      {/* после колонки: место списка меряется по ней, а её `ref` ставится раньше только стоящему ниже */}
      {telOpen && hasTel(d.inbox) && (
        <TelInbox m={d.inbox} busy={busy} rail={rail} onAct={answerTel} onClose={() => setTelOpen(false)} />
      )}
      <TrayShelf tray={tray} dock={dock} today={d.slotform.birth_max} busy={busy} canTake={canTake}
        onDrag={(what) => { startDrag(what); if (!what) setHover('') }} onTake={takeDrag}
        onNote={trayNote} onRefuse={(text) => setToast({ tone: 'err', text })} />

      {menuL.shown !== null && menuCard && (
        <CardMenu at={menuL.shown} card={menuCard} actions={d.actions[menuCard.status] ?? []}
          busy={busy} onClose={closeMenu} leaving={menuL.leaving}
          onStatus={async (to, by) => {
            const ok = await act(() => dash.status(d.date, menuL.shown!.id, to, by, seenOf(d, menuL.shown!.id)))
            if (ok) setMenu(null)
            return ok
          }}
          onCall={(result) => act(() => dash.call(d.date, menuL.shown!.id, result))}
          onMoveDay={findAppt(d, menuL.shown.id)?.movable ? (text, was) => {
            const id = menuL.shown!.id
            setMenu(null)
            if (toTray(id, false, text === undefined) && text !== undefined) void trayNote(id, text, was)
          } : undefined}
          wishId={findAppt(d, menuL.shown.id)?.movable ? menuL.shown.id : undefined}
          onWish={(text, was) => { void trayNote(menuL.shown!.id, text, was) }}
          onCopyDay={menuCard.pid !== null && findAppt(d, menuL.shown.id) ? () => {
            const id = menuL.shown!.id
            setMenu(null)
            toTray(id, true, false)
          } : undefined} />
      )}
      {cardL.shown !== null && openCard && (
        <CardDialog key={cardL.shown.id} open={!cardL.leaving} id={cardL.shown.id} card={openCard}
          /* кнопки — с сервера по состоянию записи; у надгробия их нет */
          actions={gone ? [] : d.actions[openCard.status] ?? []}
          ladder={d.actions.confirmed ?? []} date={d.date}
          note={gone ? T.gone : ''}
          back={`/admin?date=${d.date}`} busy={busy}
          onClose={() => setCard(null)}
          onComment={(text, was, fail) => act(() => dash.comment(d.date, cardL.shown!.id, text, was), fail)}
          /* закрывает ли исход окно, решает оно само: после «Finalizat» остаётся */
          onStatus={(to, by) => act(() => dash.status(d.date, cardL.shown!.id, to, by, seenOf(d, cardL.shown!.id)))}
          wa={!gone}
          {...(gone ? {} : {
            onNext: (ask: NextAsk) => { setCard(null); setNextAsk(ask) },
            /* будущая запись пациента: на этом дне — её окно сразу, на другом — переход,
               окно откроется, когда канал принесёт тот день (`want`) */
            onJournal: (b: { id: number; date: string }) => {
              const at = findAppt(d, b.id)
              if (b.date === d.date && at) { setCard({ id: b.id, at }); return }
              setCard(null)
              setWant({ id: b.id, date: b.date })
              navigate(`/admin?date=${b.date}`)
            },
          })}
          onCall={(result) => act(() => dash.call(d.date, cardL.shown!.id, result))}
          onEarlier={(on) => act(() => dash.earlier(d.date, cardL.shown!.id, on))}
          onLateSeen={(m) => act(() => dash.lateSeen(d.date, cardL.shown!.id, m))}
          /* смена процедуры — команда без состояния: подпись и длительность приезжают каналом */
          onService={(sid, fail) => act(() => dash.service(d.date, cardL.shown!.id, sid), fail)}
          /* длительность — так же: команда, новая длительность едет каналом */
          onDuration={(min, fail) => act(() => dash.duration(d.date, cardL.shown!.id, min), fail)}
          rooms={canvasRoomsOf(d.canvas, cardL.shown.id)}
          {...((qc) => (qc && !gone ? { onControl: () => { setCard(null); setSlot(qc) } } : {}))(
            controlSlot(d.canvas, cardL.shown.id, openCard.time))}
          onRoom={(room, fail) => act(() => dash.room(d.date, cardL.shown!.id, room), fail)}
          {...((what) => (what && !gone ? { onMove: () => { setCard(null); setResched(what) } } : {}))(
            canvasDrag(d.canvas, cardL.shown.id))}
          {...(!gone && findAppt(d, cardL.shown.id)?.movable
            ? { onTray: () => { const id = cardL.shown!.id; setCard(null); toTray(id, false, true) } } : {})} />
      )}
      {noteL.shown !== null && openNote && (
        /* кнопка — с сервера по состоянию заметки, матрицей списка дня; у надгробия и чужого статуса её нет */
        <NoteDialog key={noteL.shown.id} open={!noteL.leaving} note={openNote}
          actions={noteGone ? [] : d.note_actions[openNote.status] ?? []}
          gone={noteGone ? T.noteGone : ''}
          busy={busy} onClose={() => setNote(null)}
          onStatus={async (to) => {
            const ok = await act(() => dash.status(d.date, noteL.shown!.id, to, undefined, seenOf(d, noteL.shown!.id)))
            if (ok) setNote(null)
            return ok
          }} />
      )}
      {slotL.shown && (
        /* ключ — место: другая ячейка — другое окно, имя не переезжает; данные — из конверта, второй двери нет */
        <SlotDialog key={`${slotL.shown.dk}|${slotL.shown.hour}|${slotL.shown.minute ?? ''}|${slotL.shown.room ?? ''}|${holdOf(slotL.shown)?.id ?? ''}`} open={!slotL.leaving} slot={slotL.shown}
          date={d.date} form={d.slotform} noteEnds={d.note_ends} busy={busy}
          /* занятость стартов — подсказка по канве; отказ сервера приходит
             словом в само окно (`fail`) */
          taken={blocksOf(d, slotL.shown.dk)}
          rooms={canvasRooms(d.canvas, slotL.shown.dk)}
          others={canvasOthers(d.canvas, slotL.shown.dk)}
          hold={holdOf(slotL.shown)}
          onFree={(id, to, fail) => act(() => dash.hold(d.date, id, to, holdWas(d.date, slotL.shown!)), fail)}
          onClose={() => setSlot(null)}
          onAdd={(b, fail) => act(() => dash.add(d.date, b), fail)}
          onNote={(b, fail) => act(() => dash.note(d.date, b), fail)} />
      )}
      {moveL.shown && (
        /* помеху считает экран по своей канве (окно одно на день и панель, модели разные); правду говорит сервер */
        <MoveDialog open={!moveL.leaving} drag={moveL.shown.drag} target={moveL.shown.target} busy={busy}
          day={moveL.shown.drag.date ? d.date : undefined}
          fromName={moveL.shown.item?.doctor || colName(d, moveL.shown.drag.dk)} toName={colName(d, moveL.shown.target.dk)}
          taken={blocksOf(d, moveL.shown.target.dk)} step={d.slotform.step}
          hours={canvasOpenHours(d.canvas, moveL.shown.target.dk)}
          rooms={canvasRooms(d.canvas, moveL.shown.target.dk)}
          others={canvasOthers(d.canvas, moveL.shown.target.dk)}
          service={moveL.shown.drag.copy && moveL.shown.item?.pickSvc
            ? { was: moveL.shown.item.service, list: d.slotform.services } : undefined}
          onClose={() => setMove(null)}
          onMove={(min, room, svc) => {
            /* окно закрывается до ответа: набранного нет, ответ — сам блок, переехавший или оставшийся */
            const { drag: what, target: to, item } = moveL.shown!
            setMove(null)
            if (what.date) place(what, to, min, room, item, svc)
            else {
              void act(() => dash.move(d.date, what.id,
                { date: d.date, time: hhmm(min), doctor: to.dk, ...(room ? { room } : {}) }, fromOf(what, d.date)))
            }
          }} />
      )}
      {reschedL.shown && (
        /* в отличие от броска окно ждёт ответа: отказ («ocupat», «în afara programului»)
           печатается в нём словами сервера, выбранные день и час остаются */
        <Reschedule key={reschedL.shown.id} open={!reschedL.leaving} drag={reschedL.shown}
          canvas={d.canvas} step={d.slotform.step} today={d.slotform.birth_max} busy={busy}
          onClose={() => setResched(null)}
          onMove={async (body, fail) => {
            const ok = await act(() => dash.move(d.date, reschedL.shown!.id, body, fromOf(reschedL.shown!, d.date)), fail)
            /* запись ушла с этого дня: плашка ведёт туда, где она теперь */
            if (ok && body.date !== d.date) {
              setToast((t) => t && { ...t, link: { href: `/admin?date=${body.date}`, label: T.see } })
            }
            return ok
          }} />
      )}
      {nextL.shown && (
        /* ключ — визит и место: окно записи читает подставленное при монтировании */
        <NextVisit key={`${nextL.shown.id}|${nextL.shown.place.date}|${nextL.shown.place.time}`}
          open={!nextL.leaving} ask={nextL.shown} of="" busy={busy}
          onClose={() => setNextAsk(null)}
          onFail={(text) => setToast({ tone: 'err', text })}
          onAdd={async (b, fail) => {
            const ok = await act(() => dash.add(d.date, b), fail)
            /* запись легла на другой день: плашка ведёт туда */
            if (ok && b.date !== d.date) {
              setToast((t) => t && { ...t, link: { href: `/admin?date=${b.date}`, label: T.see } })
            }
            return ok
          }} />
      )}
      {telL.shown && (
        <TelWindow key={telL.shown.id} open={!telL.leaving} row={telL.shown} busy={busy}
          today={d.slotform.birth_max} step={d.slotform.step}
          onClose={() => setTel(null)}
          onFail={(text) => { setToast({ tone: 'err', text }); refresh() }}
          onAdd={async (b, fail) => {
            const ok = await act(() => dash.add(d.date, b), fail)
            if (ok) seeDay(b.date)
            return ok
          }}
          onMove={async (what, from, body, fail) => {
            const ok = await act(() => dash.move(d.date, what.id, { ...body, por: telL.shown!.id }, fromOf(what, from)), fail)
            if (ok) seeDay(body.date)
            return ok
          }} />
      )}
      {toast && <Toast {...toast} onClose={() => setToast(null)} />}
      {/* после плашки действия: стопка ответов встаёт над ней (`.toastbox ~ .dp-ans`) */}
      <AnswerToasts plates={plates} onOpen={openAnswer} onPlace={openPlace} onGone={dropPlate}
        onSeen={(a, m) => { void act(() => dash.lateSeen(d.date, a.id, m)) }} />
    </section>
  )
}

/** День адреса как есть (пусто — «сегодня сервера»); своим хуком — иначе компилятор React теряет мемоизацию `onDrop`. */
function useAddressDay(): string {
  const [q] = useSearchParams()
  return queryParam(q, 'date')
}

/** День ссылок шапки без данных: адрес или сегодня по часам клиники; кривая дата ссылкой не станет — `shift` бросил бы. */
function linkDay(at: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(at) && !Number.isNaN(new Date(`${at}T12:00:00`).getTime())
    ? at : clinicNow(clinicTz(), new Date()).day
}

/** Пустая пометка — ОДНА ссылка на всех: новый `new Set()` в состоянии давал
 *  бы новый объект на каждый тик и перезапускал бы эффект таймера. */
const NO_FRESH: ReadonlySet<number> = new Set()

/** Номера всего, что видно на панели: блоки канвы (визиты и заметки стойки) и строки повестки. */
function idsOf(m: DashModel): string[] {
  const out: string[] = []
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) out.push(String(b.id))
  }
  for (const it of m.agenda.items) out.push(String(it.id))
  return out
}

/** Отметка звонка каждого визита канвы с каналом («ok|sms», «cant|sms», «ok|») — для галочки «Vin». */
function callOf(m: DashModel): Map<string, string> {
  const out = new Map<string, string>()
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) if (b.kind === 'appt') out.set(String(b.id), `${b.call}|${b.call_via ?? ''}`)
  }
  return out
}

/** Статус каждой записи на панели: блоки канвы и строки повестки (номер один
 *  и тот же, статус — тоже; повестка покрывает запись без колонки). */
function statusOf(m: DashModel): Map<string, string> {
  const out = new Map<string, string>()
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) out.set(String(b.id), b.status)
  }
  for (const it of m.agenda.items) out.set(String(it.id), it.status)
  return out
}

/* вопросы к канве — общие с «Programări» (`dash.ts`) */
const colName = (m: DashModel, dk: string) => canvasColName(m.canvas, dk)
const blocksOf = (m: DashModel, dk: string) => canvasBlocks(m.canvas, dk)
const findAppt = (m: DashModel | null, id: number): DashAppt | null => canvasAppt(m?.canvas, id)
const findNote = (m: DashModel | null, id: number): DashNote | null => canvasNote(m?.canvas, id)

/** Клавиши главной без Ctrl — T сегодня, ← / → день,
 *  N «Programare nouă» (та же кнопка шапки), / поиск (Ctrl K остаётся).
 *  Не перехватывать, когда человек печатает (поле ввода) или открыто окно. */
function useDayKeys(on: string): void {
  const to = useNavigate()
  useEffect(() => {
    function onKey(e: KeyboardEvent): void {
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return
      const t = e.target as HTMLElement | null
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return
      if (layerOpen()) return
      if (e.code === 'KeyT') to('/admin')
      else if (e.code === 'ArrowLeft') to(`/admin?date=${shift(on, -1)}`)
      else if (e.code === 'ArrowRight') to(`/admin?date=${shift(on, 1)}`)
      else if (e.code === 'KeyN') document.querySelector<HTMLElement>('.newbtn')?.click()
      else if (e.code === 'Slash' || e.key === '/') document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))
      else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [on, to])
}
