import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, loginUrl } from '../../services/api'
import { roCount } from '../../utils/plural'
import { AddDialog } from '../schedule/AddDialog'
import { day, type DayForm, type NewAppt } from '../schedule/day'
import { showDoctor } from '../schedule/docPick'
import { CalButton, MiniCal } from '../schedule/MiniCal'
import {
  dayTitle, fileSource, firstLine, gcalApi, minutesOf, presetOf, queryOf, shortWhen, spanOf, whereOf,
  type GcalList, type GcalLoad, type GcalRow, type GcalWhere,
} from './gcal'
import {
  AutoRow, BatchBar, BatchDialog, ChangedActs, HistoryDialog, StayPill, undoAsk, W as WB,
  type BatchDone, type BatchRequest,
} from './GcalBatch'
import { GcalLink } from './GcalLink'

/* Вкладка «Google Calendar»: правила, слова фильтров, причин и отказов — сервера;
   экран держит только отбор, поиск и окна. Список после команды приходит в её ответе. */
const T = {
  title: 'Evenimentele din Google Calendar',
  lead: 'Încărcați calendarul clinicii dintr-un fișier sau, în variantele Plus și Premium, conectați contul Google. '
    + 'Programările se mută în jurnal una câte una sau toate odată, iar cu contul conectat — și automat.',
  how: 'Cum obțin fișierul',
  pick: 'Alege fișierul (.ics sau .zip)',
  again: 'Încarcă din nou',
  reading: 'Se citește fișierul…',
  limit: 'Fișier .ics sau .zip, cel mult {n} MB. Se păstrează doar evenimentele viitoare, până la 12 luni.',
  src: 'Fișier .ics',
  cal: 'calendarul',
  loadedAt: 'încărcat',
  by: 'de',
  loadTitle: 'Fișierul a fost citit',
  taken: 'Primite',
  left: 'Lăsate deoparte',
  nNew: { one: '{n} eveniment nou', few: '{n} evenimente noi', many: '{n} de evenimente noi' },
  nUpdated: { one: '{n} actualizat', few: '{n} actualizate', many: '{n} actualizate' },
  nSame: { one: '{n} neschimbat', few: '{n} neschimbate', many: '{n} neschimbate' },
  nPast: { one: '{n} trecut', few: '{n} trecute', many: '{n} trecute' },
  nAllDay: { one: '{n} pe toată ziua', few: '{n} pe toată ziua', many: '{n} pe toată ziua' },
  nCancelled: { one: '{n} anulat în Google', few: '{n} anulate în Google', many: '{n} anulate în Google' },
  nBeyond: { one: '{n} peste 12 luni', few: '{n} peste 12 luni', many: '{n} peste 12 luni' },
  nUnparsed: { one: '{n} nerecunoscut', few: '{n} nerecunoscute', many: '{n} nerecunoscute' },
  nGone: { one: '{n} dispărut din calendar', few: '{n} dispărute din calendar', many: '{n} dispărute din calendar' },
  nChanged: { one: '{n} mutat deja s-a schimbat în Google', few: '{n} mutate deja s-au schimbat în Google',
    many: '{n} mutate deja s-au schimbat în Google' },
  nothing: 'nimic',
  refused: 'Calendar necitit',
  search: 'Caută în evenimente',
  total: { one: '{n} eveniment', few: '{n} evenimente', many: '{n} de evenimente' },
  empty: '— niciun eveniment aici —',
  emptyNew: 'Toate evenimentele au fost mutate sau lăsate deoparte.',
  undated: 'Fără dată',
  allDays: 'Arată toate zilele',
  allDaysLabel: 'Toate zilele',
  onlyDay: 'Doar',
  emptyDay: '— niciun eveniment în această zi —',
  legend: 'zi cu evenimente în lista aleasă',
  withEvents: 'are evenimente',
  allDay: 'toată ziua',
  min: 'min',
  series: 'serie',
  rounded: 'ora rotunjită',
  details: 'Detalii',
  maybe: 'posibil',
  card: 'fișă',
  exists: 'Există deja în jurnal',
  link: 'Leagă',
  move: 'Mută în jurnal',
  skip: 'Nu muta',
  back: 'Readu în listă',
  sNew: 'nemutat',
  sMoved: 'mutat',
  sSkipped: 'omis',
  byHand: 'de dvs.',
  sUnparsed: 'nerecunoscut',
  changed: 's-a schimbat în Google',
  inGoogle: 'în Google acum',
  inJournal: 'în jurnal',
  noAppt: 'programarea nu mai este în jurnal',
  see: 'Vezi în jurnal ›',
  from: 'Din Google',
  keep: 'Evenimentele sunt păstrate doar în programul clinicii, pe calculatorul ei — nu sunt trimise nicăieri. '
    + 'Textul unui eveniment se șterge după mutare și la {n} zile după data lui.',
  clear: 'Șterge tot din Google',
  clearAsk: 'Ștergeți toate evenimentele din Google Calendar din program? Programările deja mutate rămân în jurnal. '
    + 'Evenimentele nemutate dispar din listă.',
  clearOk: 'Șterge',
  close: 'Închide',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

const SEARCH_MS = 300
/** Состояния связи, у которых под блоком стоит строка автопереноса (связь есть, человек ничего не ждёт). */
const CALM = new Set(['on', 'paused', 'reconnect', 'plus', 'readonly'])
/** Пока браузер Windows не вернулся со входа Google: окно программы о нём само не узнаёт. */
const WAIT_MS = 3000

export const loadGcal: RouteLoad<GcalList> = (signal, _params, search) => gcalApi.list(whereOf(search), signal)

interface Props {
  navigate?: (url: string) => void
}

export function GcalScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<GcalList>(navigate)
  const go = useNavigate()
  const [search] = useSearchParams()
  const where = whereOf(search)
  /* отбор в момент ответа, а не в момент набора: отложенный поиск и команда
     берут адрес, который стоит сейчас */
  const at = useRef(where)
  useLayoutEffect(() => { at.current = where })
  const [query, setQuery] = useState(where.q)
  const [busy, setBusy] = useState(false)
  const [report, setReport] = useState<GcalLoad | null>(null)
  const [moving, setMoving] = useState<GcalRow | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [checking, setChecking] = useState(false)
  /* «Se citește fișierul…» — только пока читается файл: на любой команде вкладки подпись
     расширяла бы кнопку и сдвигала полосу файла (каждое «Verifică acum») */
  const [reading, setReading] = useState(false)
  const closeToast = useCallback(() => setToast(null), [])
  const [batchReq, setBatchReq] = useState<BatchRequest | null>(null)
  const [histOpen, setHistOpen] = useState(false)
  const [done, setDone] = useState<BatchDone | null>(null)
  const batchSeq = useRef(0)
  const fileRef = useRef<HTMLInputElement>(null)
  const google = state.status === 'ready' ? state.data.google ?? null : null
  const waiting = !!google?.waiting
  const live = google?.state === 'on'

  /* Отбор — в адресе: день календаря — ссылка, вкладка и поиск пишут адрес
     сами, список приносит загрузчик маршрута. */
  const show = useCallback((next: Partial<GcalWhere>) => {
    void go(`/admin/google${queryOf({ ...at.current, ...next })}`, { replace: true })
  }, [go])

  /* номер команды: тихое перечитывание, начатое до неё, не перепишет её ответ прежним списком */
  const turn = useRef(0)
  const run = useCallback(async (call: (w: GcalWhere) => ReturnType<typeof gcalApi.list>, quiet = false) => {
    turn.current += 1
    setBusy(true)
    try {
      const r = await call(at.current)
      replace(r.data)
      if (!quiet && r.text) setToast({ tone: r.tone, text: r.text })
      return r
    } catch (e) {
      const err = asApiError(e)
      if (!leaveIfSignedOut(err)) setToast({ tone: 'err', text: err.text || T.offline })
      return null
    } finally {
      setBusy(false)
    }
  }, [leaveIfSignedOut, replace])

  useEffect(() => {
    if (query === at.current.q) return
    const timer = window.setTimeout(() => show({ q: query }), SEARCH_MS)
    return () => window.clearTimeout(timer)
  }, [query, show])

  /* Тихое перечитывание без busy: кнопки не бледнеют на каждом опросе. Ответ другого отбора
     (вкладку сменили, пока шёл запрос) или ответ, обогнанный командой, отбрасывается — иначе он
     вернул бы прежнюю вкладку или список до команды. */
  const reread = useCallback(async () => {
    const w = at.current
    const mine = turn.current
    try {
      const r = await gcalApi.list(w)
      if (queryOf(at.current) === queryOf(w) && turn.current === mine) replace(r.data)
    } catch (e) {
      leaveIfSignedOut(asApiError(e))
    }
  }, [leaveIfSignedOut, replace])

  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => { void reread() }, WAIT_MS)
    return () => window.clearInterval(timer)
  }, [waiting, reread])

  /* Вернулись в окно — вход в браузере мог закончиться, а опрос мог принести события:
     перечитываем, пока ждём браузер или связь работает. */
  useEffect(() => {
    if (!waiting && !live) return
    const back = () => { if (!document.hidden) void reread() }
    window.addEventListener('focus', back)
    document.addEventListener('visibilitychange', back)
    return () => {
      window.removeEventListener('focus', back)
      document.removeEventListener('visibilitychange', back)
    }
  }, [waiting, live, reread])

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return <section className="dp-react-root"><LoadFailed error={state.error} onRetry={retry} /></section>
  }
  if (state.status === 'loading') {
    return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  }
  const d = state.data
  const f = d.f

  const pickFile = () => fileRef.current?.click()
  async function upload(file: File | undefined) {
    if (!file) return
    setReading(true)
    const r = await run((w) => gcalApi.file(file, w), true)
    setReading(false)
    if (fileRef.current) fileRef.current.value = ''
    if (r) setReport(r.data.load ?? null)
  }
  const fileInput = (
    <input ref={fileRef} type="file" accept=".ics,.zip,text/calendar,application/zip" hidden
           aria-label={T.pick} onChange={(e) => { void upload(e.target.files?.[0]) }} />
  )

  async function clearAll() {
    if (!await ask({ text: T.clearAsk, ok: T.clearOk, danger: true })) return
    setReport(null)
    setQuery('')
    await run(() => gcalApi.clear())
  }

  const g = d.google ?? null
  const auto = d.automove ?? null
  function openBatch(withAuto: boolean) {
    batchSeq.current += 1
    setBatchReq({ auto: withAuto, seq: batchSeq.current })
  }
  async function undoMove(key: string) {
    const m = auto?.moves.find((x) => x.key === key)
    if (!m || !await ask({ text: undoAsk(m), ok: WB.undo, danger: true })) return
    if (await run((w) => gcalApi.undo(key, w))) setDone(null)
  }
  const dialogs = auto ? (
    <>
      <BatchDialog req={batchReq} where={where} services={d.form?.services ?? []} onList={replace}
                   onAuthLost={leaveIfSignedOut} onClose={() => setBatchReq(null)}
                   onDone={(r, withAuto) => {
                     replace(r.data)
                     setToast({ tone: r.tone, text: r.text })
                     const b = r.data.batch
                     setDone(!withAuto && b && b.n ? { key: b.key, n: b.n, fresh: b.fresh } : null)
                     setBatchReq(null)
                   }} />
      <HistoryDialog open={histOpen} moves={auto.moves} can={auto.batch.can} busy={busy}
                     onUndo={(m) => { void undoMove(m.key) }} onClose={() => setHistOpen(false)} />
    </>
  ) : null
  async function connect() {
    const r = await run((w) => gcalApi.google.connect(w))
    // новым окном: оболочка отдаёт чужой адрес браузеру Windows, окно программы остаётся
    if (r?.data.url) window.open(r.data.url, '_blank', 'noopener')
  }
  async function checkNow() {
    setChecking(true)
    await run((w) => gcalApi.google.check(w))
    setChecking(false)
  }
  async function disconnect() {
    if (!g || !await ask({ text: g.words.disconnect_ask, ok: g.words.disconnect_ok, danger: true })) return
    await run((w) => gcalApi.google.disconnect(w))
  }
  const link = g ? (
    <div className="fcard gl-strip">
      {/* ключ — состояние: новое проявляется заново, а «conectat» ↔ «nu a reușit» опроса — на месте */}
      <GcalLink key={`${g.state}${g.waiting ? '.w' : ''}`} g={g} busy={busy} checking={checking}
                onConnect={() => { void connect() }}
                onCancel={() => { void run((w) => gcalApi.google.cancel(w)) }}
                onCalendar={async (id) => !!await run((w) => gcalApi.google.calendar(id, w))}
                onCheck={() => { void checkNow() }}
                onDisconnect={() => { void disconnect() }} />
      {auto && g.auto && !g.waiting && CALM.has(g.state) ? (
        <AutoRow g={g} a={auto} busy={busy}
                 onAuto={(on) => { if (on) openBatch(true); else void run((w) => gcalApi.autoOff(w)) }}
                 onSms={(on) => { void run((w) => gcalApi.sms(on, w)) }}
                 onHistory={() => setHistOpen(true)} />
      ) : null}
    </div>
  ) : null

  if (!d.source) {
    return (
      <section className="dp-react-root gc">
        {link}
        <div className="fcard gc-empty">
          <span className="rc-empty-ico"><Icon name="cal" /></span>
          <b>{T.title}</b>
          <p className="hint">{T.lead}</p>
          <ol className="gc-help">{d.help.map((line) => <li key={line}>{line}</li>)}</ol>
          {fileInput}
          <button type="button" className="rc-btn pri" disabled={busy} onClick={pickFile}>
            <Icon name="upload" /> {reading ? T.reading : T.pick}
          </button>
          <p className="hint">{T.limit.replace('{n}', String(d.max_mb))}</p>
        </div>
        {toast ? <Toast {...toast} onClose={closeToast} /> : null}
      </section>
    )
  }

  const src = fileSource(d)
  const rows = d.days.reduce((n, x) => n + x.rows.length, 0) + d.undated.length
  const act = (r: GcalRow) => ({
    onMove: () => setMoving(r),
    onSkip: (on: boolean) => { void run((w) => gcalApi.skip(r.id, on, w)) },
    onLink: (apptId: number) => { void run((w) => gcalApi.link(r.id, apptId, w)) },
    onFollow: () => { void run((w) => gcalApi.follow(r.id, w)) },
    onCancel: () => { void run((w) => gcalApi.cancelAppt(r.id, w)) },
    onKeep: () => { void run((w) => gcalApi.keep(r.id, w)) },
  })
  const allDays = d.date ? (
    <button type="button" className="rc-btn gc-all" onClick={() => show({ date: '', month: d.date })}>
      <Icon name="close" /> {T.allDays}
    </button>
  ) : null
  return (
    <section className="dp-react-root rc gc">
      {link}
      <div className="fcard gc-src">
        <div className="gc-src-l">
          <Icon name="cal" />
          {/* события могли прийти только из Google: тогда файла не было, и «din nou» неверно */}
          {src ? (
            <span>
              {T.src}{src.name ? <> · {T.cal} <b>„{src.name}”</b></> : null}
              {src.loaded_at ? ` · ${T.loadedAt} ${src.loaded_at}` : ''}
              {src.loaded_by ? ` ${T.by} ${src.loaded_by}` : ''}
            </span>
          ) : <span>{T.src}</span>}
        </div>
        {fileInput}
        <button type="button" className="rc-btn" disabled={busy} onClick={pickFile}>
          <Icon name="upload" /> {reading ? T.reading : src ? T.again : T.pick}
        </button>
        <details className="gc-how">
          <summary>{T.how}</summary>
          <ol className="gc-help">{d.help.map((line) => <li key={line}>{line}</li>)}</ol>
        </details>
      </div>

      {report ? <LoadReport load={report} onClose={() => setReport(null)} /> : null}

      <div className="gc-cols">
        <div className="gc-main">
          <div className="fcard rc-head">
            <div className="rc-tabs" role="tablist">
              {d.filters.map((x) => (
                <button key={x.key} type="button" role="tab" aria-selected={f === x.key}
                        className={`rc-tab${f === x.key ? ' on' : ''}`}
                        onClick={() => show({ f: x.key, q: query })}>
                  {/* место под жирную подпись нажатой вкладки занято заранее: соседи не едут при выборе */}
                  <span className="gc-tl" data-t={x.label}>{x.label}</span>{' '}
                  <span className={`rc-n${x.key === 'nou' && x.n ? ' hot' : ''}`}>{x.n}</span>
                </button>
              ))}
            </div>
            <div className="rc-tools">
              {/* на узком экране месяц — под кнопкой с датой, как в шапке журнала */}
              <span className="gc-calbtn">
                <CalButton label={d.date ? dayTitle(d.date) : T.allDaysLabel} cal={d.minical} busyWord={T.withEvents} />
              </span>
              <span className="hint gc-total">{roCount(d.total, T.total)}</span>
              <input type="search" className="gc-q" value={query} placeholder={T.search} aria-label={T.search}
                     onChange={(e) => setQuery(e.target.value)} />
            </div>
            {d.date ? (
              <p className="gc-dayline">
                <Icon name="cal" /> {T.onlyDay} <b>{dayTitle(d.date)}</b> {allDays}
              </p>
            ) : null}
          </div>
          {auto && f === 'nou' ? (
            <BatchBar a={auto} auto={!!g?.auto?.on && !g.auto.stopped} stopped={!!g?.auto?.on && !!g.auto.stopped}
                      done={done} busy={busy} onOpen={() => openBatch(false)}
                      onUndo={(key) => { void undoMove(key) }} onClose={() => setDone(null)} />
          ) : null}

          {!rows ? (
            <div className="fcard rc-empty">
              {f === 'nou' && !d.q && !d.date
                ? <><span className="rc-empty-ico"><Icon name="check" /></span><b>{T.emptyNew}</b></>
                : <p className="hint">{d.date ? T.emptyDay : T.empty}</p>}
            </div>
          ) : null}
          {d.days.map((g) => (
            <div key={g.date} className="fcard gc-day">
              <h3 className="gc-day-h">{dayTitle(g.date)}</h3>
              {g.rows.map((r) => <Row key={r.id} r={r} busy={busy} {...act(r)} />)}
            </div>
          ))}
          {d.undated.length ? (
            <div className="fcard gc-day">
              <h3 className="gc-day-h">{T.undated}</h3>
              {d.undated.map((r) => <Row key={r.id} r={r} busy={busy} {...act(r)} />)}
            </div>
          ) : null}
        </div>

        <aside className="gc-side">
          <MiniCal cal={d.minical} busyWord={T.withEvents} />
          <p className="hint gc-legend"><i className="gc-dot" /> {T.legend}</p>
          {allDays}
        </aside>
      </div>

      <div className="gc-foot">
        <p className="hint"><Icon name="shield" /> {T.keep.replace('{n}', String(d.keep_days))}</p>
        <span className="gcb-footacts">
          {auto?.moves.length ? (
            <button type="button" className="rc-btn" onClick={() => setHistOpen(true)}>
              <Icon name="clock" /> {WB.history}
            </button>
          ) : null}
          {d.can.clear ? (
            <button type="button" className="rc-btn gc-clear" disabled={busy} onClick={() => { void clearAll() }}>
              <Icon name="trash" /> {T.clear}
            </button>
          ) : null}
        </span>
      </div>

      {moving ? (
        <MoveWindow key={moving.id} row={moving} where={where} navigate={navigate}
                    onClose={() => setMoving(null)}
                    onStale={() => { void run((w) => gcalApi.list(w), true) }}
                    onDone={(list, t) => { replace(list); setToast(t) }} />
      ) : null}
      {dialogs}
      {toast ? <Toast {...toast} onClose={closeToast} /> : null}
    </section>
  )
}

function LoadReport({ load, onClose }: { load: GcalLoad; onClose: () => void }) {
  const part = (n: number, forms: Parameters<typeof roCount>[1]) => (n ? [roCount(n, forms)] : [])
  const taken = [...part(load.new, T.nNew), ...part(load.updated, T.nUpdated), ...part(load.same, T.nSame)]
  const left = [...part(load.past, T.nPast), ...part(load.all_day, T.nAllDay),
    ...part(load.cancelled, T.nCancelled), ...part(load.beyond, T.nBeyond),
    ...part(load.unparsed, T.nUnparsed), ...part(load.gone, T.nGone)]
  return (
    <div className="fcard gc-report" role="status">
      <div className="gc-report-b">
        <b><Icon name="check" /> {T.loadTitle}</b>
        <span>{T.taken}: {taken.join(', ') || T.nothing}.</span>
        <span>{T.left}: {left.join(', ') || T.nothing}.</span>
        {load.changed ? <span className="gc-warn">{roCount(load.changed, T.nChanged)}.</span> : null}
        {load.refused.map((x) => (
          <span key={x.name + x.code} className="gc-warn">{T.refused}: {x.name || x.code}</span>
        ))}
      </div>
      <button type="button" className="gc-x" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
    </div>
  )
}

interface RowProps {
  r: GcalRow
  busy: boolean
  onMove: () => void
  onSkip: (on: boolean) => void
  onLink: (apptId: number) => void
  onFollow: () => void
  onCancel: () => void
  onKeep: () => void
}

function Row({ r, busy, onMove, onSkip, onLink, onFollow, onCancel, onKeep }: RowProps) {
  const moved = r.state === 'mutat'
  const span = moved ? '' : spanOf(r)
  const minutes = moved ? 0 : minutesOf(r)
  const why = r.why?.text ?? ''
  const skippedSelf = r.state === 'omis' && !!why && ['all_day', 'cancelled', 'gone'].includes(r.why?.code ?? '')
  const line = firstLine(r.body)
  return (
    <div className={`gc-row${r.state === 'omis' ? ' dim' : ''}`} data-id={r.id} data-state={r.state}>
      <div className="gc-time">
        {moved
          ? <b className="num">{r.appt ? shortWhen(r.appt.when).split(' ')[1] : r.time}</b>
          : <b className="num">{span || (r.date ? T.allDay : '—')}</b>}
        {minutes ? <small>{minutes} {T.min}</small> : null}
      </div>
      <div className="gc-what">
        {moved ? (
          r.appt
            ? <AppLink href={r.appt.day_href}><b>{r.appt.patient}</b> · {r.appt.doctor} · {shortWhen(r.appt.when)}</AppLink>
            : <span className="hint">{T.noAppt}</span>
        ) : <b className="gc-title">{r.title || '—'}</b>}
        {r.round ? <span className="rc-pill grey">{T.rounded} {r.round.from} › {r.round.to}</span> : null}
        {r.series ? <span className="rc-pill grey">{T.series}</span> : null}
        {r.hint?.doctor ? <span className="rc-pill blue">{T.maybe} {r.hint.doctor.name}</span> : null}
        {r.hint?.patients.map((p) => (
          <span key={p.id} className="rc-pill blue">{T.card}: {p.name}</span>
        ))}
        {!moved && why && !skippedSelf ? <span className="rc-pill amber">{why}</span> : null}
        <StayPill r={r} />
        {moved && r.changed ? (
          <span className="rc-pill amber">
            <Icon name="excl" /> {T.changed}
            {r.gstatus ? ` — ${why}` : r.when ? ` — ${T.inGoogle} ${shortWhen(r.when)}` : ''}
          </span>
        ) : null}
        {r.hint?.exists ? (
          <span className="gc-exists">
            <Icon name="info" /> {T.exists}: {r.hint.exists.text}{' '}
            <button type="button" className="rc-btn" disabled={busy}
                    onClick={() => onLink(r.hint?.exists?.appt_id ?? 0)}>{T.link}</button>
          </span>
        ) : null}
        {r.body ? (
          <details className="gc-body">
            <summary><span className="gc-desc">{line}</span><span className="gc-more">{T.details}</span></summary>
            <pre>{r.body}</pre>
          </details>
        ) : null}
      </div>
      <div className="gc-state">
        {moved ? (
          <span className="rc-pill green">
            <Icon name={r.auto?.how === 'auto' ? 'refresh' : 'check'} /> {r.auto?.how === 'auto' ? WB.autoPill : T.sMoved}
          </span>
        ) : null}
        {r.state === 'nou' ? <span className="rc-pill grey">{T.sNew}</span> : null}
        {r.state === 'nerecunoscut' ? <span className="rc-pill amber">{T.sUnparsed}</span> : null}
        {r.state === 'omis'
          ? <span className="rc-pill grey">{T.sSkipped} — {skippedSelf ? why : T.byHand}</span> : null}
      </div>
      <div className="rc-acts">
        <ChangedActs r={r} busy={busy} onFollow={onFollow} onCancel={onCancel} onKeep={onKeep} />
        {r.can.move ? (
          <button type="button" className="rc-btn pri" disabled={busy} onClick={onMove}>
            <Icon name="plus" /> {T.move}
          </button>
        ) : null}
        {r.can.skip
          ? <button type="button" className="rc-btn" disabled={busy} onClick={() => onSkip(true)}>{T.skip}</button>
          : null}
        {r.can.back ? (
          <button type="button" className="rc-btn" disabled={busy} onClick={() => onSkip(false)}>
            <Icon name="undo" /> {T.back}
          </button>
        ) : null}
      </div>
    </div>
  )
}

interface MoveProps {
  row: GcalRow
  where: GcalWhere
  navigate: (url: string) => void
  onClose: () => void
  /** Событие уже не то, что на экране (перенёс сосед): перечитать список. */
  onStale: () => void
  onDone: (list: GcalList, toast: ToastState) => void
}

/** Окно записи журнала над строкой события; форму дня даёт журнал. */
function MoveWindow({ row, where, navigate, onClose, onStale, onDone }: MoveProps) {
  const [got, setGot] = useState<{ date: string; form: DayForm } | null>(null)
  const [busy, setBusy] = useState(false)
  const date = row.preset?.date ?? ''

  useEffect(() => {
    const ctl = new AbortController()
    day.get(date, '', '', ctl.signal).then(
      (r) => {
        if (ctl.signal.aborted) return
        if (r.data.form) setGot({ date: r.data.date, form: r.data.form })
        else onClose()
      },
      (e: unknown) => {
        if (ctl.signal.aborted) return
        const err = asApiError(e)
        if (err.failure.kind === 'unauthenticated') navigate(loginUrl())
        onClose()
      },
    )
    return () => ctl.abort()
  }, [date, navigate, onClose])

  const add = async (body: NewAppt & { pid?: number }, fail: (text: string) => void): Promise<boolean> => {
    setBusy(true)
    try {
      const r = await gcalApi.move(row.id, body, where)
      onDone(r.data, { tone: r.tone, text: r.text, link: { href: `/admin/all?date=${body.date}`, label: T.see,
        onOpen: () => showDoctor(body.doctor, got?.form.doctors ?? []) } })
      return true
    } catch (e) {
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') navigate(loginUrl())
      else fail(err.text || T.offline)
      if (err.failure.kind === 'conflict' && err.failure.code.startsWith('gc_')) onStale()
      return false
    } finally {
      setBusy(false)
    }
  }

  if (!got) return null
  const when = [row.date ? dayTitle(row.date) : '', row.round?.from ?? spanOf(row)].filter(Boolean).join(', ')
  const note = `${T.from}: ${[when, row.title].filter(Boolean).join(' · ')}`
  return (
    <AddDialog open form={got.form} date={got.date} of="" busy={busy} onClose={onClose} onAdd={add}
               preset={presetOf(row)} note={note} people={row.hint?.patients} askDoctor />
  )
}
