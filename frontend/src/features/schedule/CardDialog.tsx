import { useEffect, useRef, useState, type FormEvent } from 'react'
import { AppLink } from '../../components/AppLink'
import { whenAct } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { useDialogFromOrigin, useKeepTop } from '../patients/card/dialog'
import { day, svcLabel, type ServiceOption, type StatusAction, type VisitCardView } from './day'
import { CALL_WORDS, type CallResult } from './desk'
import { EarlierRow } from './Earlier'
import type { Room } from './move'
import { DurField, durOk, durRule, type DurRule } from './DurPick'
import { copyText, next, type NextAsk, type NextBooked, type NextModel, type WaHint, type WaText } from './next'

/* Окно визита: факты, связь, работа и ряд исходов. Комментарий правится полный (`cards`): в блоке сетки он
   обрезан, и сохранение обрезанного укоротило бы текст; кнопки — матрица сервера, окно делит её по классу. */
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
  room: 'Cabinet',
  roomChange: 'Schimbă cabinetul',
  move: 'Mută',
  moveHint: 'Mută programarea: altă zi, oră, medic sau cabinet',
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
  waManual: 'Copierea automată nu a reușit. Selectați textul de mai jos și copiați-l (Ctrl+C):',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

/* Исход, после которого окно остаётся открытым: у завершённого визита оно
   предлагает следующий. Остальные исходы окно закрывают. */
const DONE = 'done'
/* Сколько чип держит «Copiat» — и «Nu s-a copiat». */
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

interface Props {
  open: boolean
  id: number
  card: VisitCardView & WaHint
  actions: StatusAction[]
  /** Надгробие: непусто — запись исчезла, действовать не над чем; кнопок тогда не приходит. */
  note?: string
  /** Адрес возврата для дневника визита — та же страница того же дня. */
  back: string
  busy: boolean
  onClose: () => void
  /** `true` — сохранено, окно закрывается; `false` — отказ, набранное остаётся. */
  onComment: (text: string) => Promise<boolean>
  onStatus: (to: string, by?: string) => Promise<boolean>
  /** Отметка звонка: сегмент — только при `callable` сервера; окно остаётся открытым, отметка приезжает каналом. */
  onCall?: (result: CallResult) => Promise<boolean>
  /** Галочка «Vrea mai devreme» — строкой под отметкой звонка, когда сервер её положил
   *  (`card.earlier`); окно остаётся открытым — отметка приезжает с каналом. */
  onEarlier?: (on: boolean) => Promise<boolean>
  /** Смена процедуры: список окно спрашивает само при `service_edit`; `true` — сменено, отказ — словом в окне. */
  onService?: (serviceId: string, fail: (text: string) => void) => Promise<boolean>
  /** Длительность руками — по тому же `service_edit` и ответу `GET …/service`; отказ (сосед, закрыт) — словом в окне. */
  onDuration?: (minutes: number, fail: (text: string) => void) => Promise<boolean>
  /** Кабинеты врача этой записи; с двумя и больше окно называет кабинет и
   *  даёт перевести запись в другой (`onRoom`, тем же карандашом). */
  rooms?: readonly Room[]
  onRoom?: (room: string, fail: (text: string) => void) => Promise<boolean>
  /** «+ Control în paralel» — окно часа этой записи в полосе Control её врача. */
  onControl?: () => void
  /** «Mută» — окно переноса на другой день, час, врача или кабинет. Экран даёт
   *  его только записи, которую можно и перетащить: закрытая остаётся без кнопки. */
  onMove?: () => void
  /** Следующий визит: у завершённой записи с пациентом окно показывает кнопки
   *  «через 1, 2, 4 недели». Данные блока и место окно спрашивает само
   *  (`next.model`, `next.place`); экран по нажатию открывает окно записи. */
  onNext?: (ask: NextAsk) => void
  /** «Deschide în jurnal» у будущей записи пациента — экран уходит на её день. */
  onJournal?: (booked: NextBooked) => void
  /** Чип «Copiază pentru WhatsApp» у будущей записи с пациентом (то же
   *  `callable` сервера, что у отметки звонка). Текст окно получает при
   *  открытии и по щелчку копирует готовую строку. */
  wa?: boolean
}

const NO_ROOMS: readonly Room[] = []

export function CardDialog({ open, id, card, actions, note = '', back, busy,
  onClose, onComment, onStatus, onCall, onEarlier, onService, onDuration, rooms = NO_ROOMS, onRoom, onControl,
  onMove, onNext, onJournal, wa = false }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  /* Черновик и то, чем его засеяли, — ОДНИМ состоянием: «тронут ли» решается
     сравнением этих двух, и оба нужны на рендере (кнопка сохранения), где
     ref читать нельзя. */
  const [cmt, setCmt] = useState({ text: card.comment, seeded: card.comment })
  const text = cmt.text
  const dirty = cmt.text !== cmt.seeded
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
  /* блок следующего визита: `null` — ответ в пути (место под блок уже занято),
     `m: null` — блока не будет (сервер отказал или не ответил) */
  const [nx, setNx] = useState<{ m: NextModel | null } | null>(null)
  const [nxMore, setNxMore] = useState(false)
  const [nxBusy, setNxBusy] = useState(false)
  const [nxFail, setNxFail] = useState('')
  const waAsk = wa && !note && card.callable && !!card.pid
  /* текст для WhatsApp: `null` — в пути (чип стоит выключенным), `false` — не пришёл */
  const [waText, setWaText] = useState<WaText | null | false>(null)
  const [waSay, setWaSay] = useState<'' | 'ok' | 'fail'>('')
  const [waManual, setWaManual] = useState(false)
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

  /* Блок следующего визита — тем же приёмом, что список услуг: один вопрос на
     окно, когда запись завершена (в том числе только что, этим же окном). */
  useEffect(() => {
    if (!nextAsk) return
    const ctl = new AbortController()
    next.model(id, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) setNx({ m: r.data?.person ? r.data : null }) },
      () => { if (!ctl.signal.aborted) setNx({ m: null }) },
    )
    return () => ctl.abort()
  }, [nextAsk, id])

  /* Текст для WhatsApp — заранее: по щелчку копируется готовая строка, а не
     ответ сети (запись в буфер после ожидания браузер может не пустить). Час
     в зависимостях: запись перенесли со второго рабочего места — текст новый. */
  useEffect(() => {
    if (!waAsk) return
    const ctl = new AbortController()
    next.wa(id, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) setWaText(r.data?.text ? r.data : false) },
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

  async function saveSvc(e: FormEvent) {
    e.preventDefault()
    if (!onService) return
    setSvcFail('')
    if (await onService(svc, setSvcFail)) onClose()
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
    if (await onDuration(durVal, setDurFail)) onClose()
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
    if (await onRoom(roomVal, setRoomFail)) onClose()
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

  /* сохранённый комментарий закрывает окно, как исход визита; отказ оставляет набранное. Отметка звонка
     окно держит — она часто идёт перед исходом */
  async function save(e: FormEvent) {
    e.preventDefault()
    if (await onComment(text)) onClose()
  }

  async function copyWa() {
    if (!waText) return
    const ok = await copyText(waText.text, ref.current ?? document.body)
    setWaSay(ok ? 'ok' : 'fail')
    /* не вышло — текст на виду, чтобы скопировать руками: молчащая кнопка хуже отказа */
    setWaManual(!ok)
  }

  async function pickNext(m: NextModel, weeks: number) {
    if (!onNext) return
    setNxFail('')
    setNxBusy(true)
    try {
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
  const [first, ...rest] = steps
  /* Исход закрывает окно, кроме «Finalizat»: после него окно остаётся и
     предлагает следующий визит. Отказ оставляет окно как было. */
  const run = (a: StatusAction) => {
    void whenAct(a, (to, by) => {
      void onStatus(to, by).then((ok) => {
        if (!ok) return
        if (a.to === DONE) setJustDone(true)
        else onClose()
      })
    })
  }
  const nxModel = nextAsk ? nx?.m : null
  const nxOff = nxBusy || busy
  /* Фирменная заливка блока — приглашение записать сразу после «Finalizat». У пациента
     с будущей записью звать не к чему: блок тихий, пока не попросили «Încă o programare». */
  const nxLoud = justDone && !(nxModel?.booked && !nxMore)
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

  return (
    <dialog ref={ref} onClose={onClose}>
      <div className="dlg-head">
        <span>{card.time} — {card.name}</span>
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <div className="dlg-form">
        {/* Надгробие: запись исчезла, пока диалог открыт. Слово взято у
            легаси (`MSG_BANNER["mv_gone"]`), а не придумано. */}
        {note && <div className="banner err" role="alert">{note}</div>}
        <div className="dp-card-facts">
          <div className="dp-card-fl">
            <span className="dp-card-w">
              {card.service}
              {svcShown && !svcOpen && (
                <button type="button" className="dp-card-pen" disabled={busy}
                  title={T.svcChange} aria-label={T.svcChange}
                  onClick={openSvc}><Icon name="pen" /></button>
              )}
              {/* место под карандаш с первого кадра: список услуг приходит позже окна, и карандаш
                  толкал бы врача в строке и подращивал окно */}
              {svcAsk && !!onService && svcOpts === null && <span className="dp-card-pen" aria-hidden="true" />}
            </span>
            {card.dur ? (
              <span className="dp-card-w">
                <span className="dp-card-dot">·</span>{card.dur} min
                {durShown && !durOpen && (
                  <button type="button" className="dp-card-pen" disabled={busy}
                    title={T.durChange} aria-label={T.durChange}
                    onClick={openDur}><Icon name="pen" /></button>
                )}
                {/* место под карандаш, пока ответ в пути — как у процедуры */}
                {!!onDuration && svcAsk && durList === null && <span className="dp-card-pen" aria-hidden="true" />}
              </span>
            ) : null}
            {card.doctor ? <span className="dp-card-w"><span className="dp-card-dot">·</span>{card.doctor}</span> : null}
            {onControl
              ? <button type="button" className="dp-card-ctl" onClick={onControl}
                  title="Încă un pacient la aceeași oră, în coloana Control a medicului">+ Control în paralel</button>
              : null}
            {roomShown ? (
              <span className="dp-card-w dp-card-room">
                <span className="dp-card-dot">·</span><Icon name="door" /> {card.room}
                {roomEdit && !roomOpen && (
                  <button type="button" className="dp-card-pen" disabled={busy}
                    title={T.roomChange} aria-label={T.roomChange}
                    onClick={openRoom}><Icon name="pen" /></button>
                )}
              </span>
            ) : null}
          </div>
          {(card.phone || card.age) ? (
            <div className="dp-card-fl dp-card-sub">
              {card.phone ? <span>{card.phone}</span> : null}
              {card.age ? (
                <span className="dp-card-w">
                  {card.phone ? <span className="dp-card-dot">·</span> : null}{card.age} ani
                </span>
              ) : null}
            </div>
          ) : null}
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
        </div>
        {card.pid || canMove ? (
          <div className="dp-card-links">
            {card.pid ? (
              <>
                <AppLink className="dp-card-link dp-card-chip" href={`/admin/patient/${card.pid}`}>
                  <Icon name="id" /> {T.fisa}
                </AppLink>
                <AppLink className="dp-card-link dp-card-chip"
                   href={`/admin/visit/${id}?back=${encodeURIComponent(back)}`}>
                  <Icon name="med" /> {card.rec ? T.visitOld : T.visitNew}
                </AppLink>
              </>
            ) : null}
            {canMove ? (
              <button type="button" className="dp-card-chip dp-card-move" disabled={busy}
                      title={T.moveHint} onClick={onMove}>
                <Icon name="cal" /> {T.move}
              </button>
            ) : null}
            {/* Три подписи лежат одна на другой, видна одна: ширина чипа — по самой
                длинной с первого кадра, и «Copiat» не переносит ряд и не двигает окно. */}
            {waAsk && waText !== false ? (
              <button type="button" title={T.waHint} disabled={busy || !waText}
                      className={`dp-card-chip dp-card-wa${waSay === 'ok' ? ' strong' : ''}${waSay === 'fail' ? ' bad' : ''}`}
                      onClick={() => { void copyWa() }}>
                <span aria-hidden={waSay !== ''}><Icon name="clipboard" /> {T.wa}</span>
                <span aria-hidden={waSay !== 'ok'}><Icon name="check" /> {T.waDone}</span>
                <span aria-hidden={waSay !== 'fail'}><Icon name="excl" /> {T.waFail}</span>
              </button>
            ) : null}
          </div>
        ) : null}
        {waWarn ? (
          <div className="dp-card-warn" role="note">
            <Icon name="excl" />
            <span><b>{waLead}</b>{waRest.length ? ` — ${waRest.join(' — ')}` : ''}</span>
          </div>
        ) : null}
        {waAsk && waText && waManual ? (
          <div className="dp-card-wa-txt" role="alert">
            <small className="hint">{T.waManual}</small>
            <p tabIndex={0}>{waText.text}</p>
          </div>
        ) : null}
        {card.callable && onCall && !note && (
          <div className="dp-card-call" role="group" aria-label={CALL_WORDS.call}>
            <span className="dp-card-call-l"><Icon name="phone" /> {CALL_WORDS.call}</span>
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
                «Nu pot veni» в сегменте не горит — полосой предупреждения: стойке звонить. Звонок
                стойки поверх ответа сегментом, как всегда (сервер снимает `call_via`). */}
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
        {!note && (
          <EarlierRow mark={card.earlier} gone={card.earlier_gone} busy={busy}
            onSet={onEarlier ? (on) => { void onEarlier(on) } : undefined} />
        )}
        <form onSubmit={save} className="dp-card-cmt">
          <textarea value={text} rows={2} maxLength={300} placeholder={T.comment}
                    onChange={(e) => setCmt((c) => ({ ...c, text: e.target.value }))} />
          {dirty && (
            <div className="dp-card-cmt-b">
              <button className="dp-card-chip strong" disabled={busy}><Icon name="chat" /> {T.save}</button>
            </div>
          )}
        </form>
        {justDone && card.status === DONE && !note ? (
          <div className="dp-card-done" role="status"><Icon name="check" /> {T.done}</div>
        ) : null}
        {/* Место под блок занято, пока ответ в пути: блок приходит кадром позже окна
            и иначе подращивал бы его под рукой. */}
        {nextAsk && nx?.m !== null ? (
          <div className={`dp-card-nx${nxLoud ? '' : ' plain'}`} aria-busy={nxModel ? undefined : true}>
            {nxModel?.booked ? (
              <>
                <div className="dp-card-nx-has">
                  <Icon name="cal" />
                  <span>{T.nextBooked} <b>{nxModel.booked.when}</b> · {nxModel.booked.doctor}</span>
                </div>
                <div className="dp-card-nx-b">
                  {onJournal && nxModel.booked.mine ? (
                    <button type="button" className="dp-card-chip" disabled={nxOff}
                            onClick={() => onJournal(nxModel.booked!)}>
                      <Icon name="cal" /> {T.nextJournal}
                    </button>
                  ) : null}
                  {nxModel.targets.length && !nxMore ? (
                    <button type="button" className="dp-card-quiet" disabled={nxOff}
                            onClick={() => setNxMore(true)}>
                      <Icon name="plus" /> {T.nextMore}
                    </button>
                  ) : null}
                </div>
              </>
            ) : null}
            {nxModel && nxModel.targets.length && (!nxModel.booked || nxMore) ? (
              <>
                <div className="dp-card-nx-h">
                  <Icon name="cal" /><span>{T.nextHead}</span>
                  <small>· {nxModel.doctor.name}, {nxModel.dur} min</small>
                </div>
                {weekButtons(nxModel)}
              </>
            ) : null}
            {nxModel?.blocked ? (
              <div className="dp-card-nx-off"><Icon name="excl" /><span>{nxModel.blocked.text}</span></div>
            ) : null}
            {nxFail ? <div className="banner err" role="alert">{nxFail}</div> : null}
          </div>
        ) : null}
      </div>
      {(first || reopen) && (
        <div className="dlg-status dp-card-foot">
          {first && (
            <button type="button" className="dp-card-next" disabled={busy} onClick={() => run(first)}>
              {first.label}
            </button>
          )}
          {rest.map((a) => (
            <button key={a.to} type="button" className="dp-card-step" disabled={busy} onClick={() => run(a)}>
              {a.label}
            </button>
          ))}
          {reopen && (
            <button type="button" className="dp-card-step reopen" disabled={busy} onClick={() => run(reopen)}>
              <Icon name="undo" /> {reopen.label}
            </button>
          )}
        </div>
      )}
      {neg.length > 0 && (
        <div className="dp-card-neg">
          {neg.map((a) => (
            <button key={a.to} type="button" className={`dp-card-quiet ${a.cls}`} disabled={busy}
              onClick={() => run(a)}>{a.label}</button>
          ))}
        </div>
      )}
    </dialog>
  )
}
