import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import { useSearchParams } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { useMenuDismiss } from '../../components/menu'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { when } from '../notices/notices'
import { NewApptHost } from '../schedule/NewApptHost'
import { dayShort } from '../schedule/when'
import { cereriApi, type Cerere, type CerereMark, type CereriData } from './cereri'
import { cereriMenu, setCereriMenu, useCereriMenu } from './live'

const T = {
  open: 'Deschise',
  closed: 'Închise',
  closedHint: 'Cereri programate, refuzate sau false. Se șterg din program după 30 de zile.',
  inFile: (n: string) => `are fișă · dosar ${n}`,
  newOne: 'pacient nou',
  again: (n: number) => `${n} cereri azi de la acest număr`,
  been: 'a mai fost',
  first: 'prima dată',
  got: 'primită',
  src: { app: 'din aplicație', qr: 'de pe codul QR', site: 'de pe dentpilot.md' } as Record<string, string>,
  times: '×',
  call: 'Sună',
  book: 'Programează',
  mark: 'Marchează',
  reopen: 'Redeschide cererea',
  falsAsk: 'Marcați cererea ca falsă? De pe telefonul acestui pacient nu veți mai primi cereri timp de 90 de zile. '
    + 'Dacă redeschideți cererea, blocarea se ridică, dar pacientul poate trimite una nouă abia la 24 de ore după aceasta.',
  emptyOpen: 'Nicio cerere deschisă. Cererile noi apar aici singure.',
  emptyOff: 'Clinica nu primește cereri. Directorul le pornește în contul clinicii, fila „Clinica”.',
  server: 'Serverul DentPilot nu poate citi cererile stocate. Programul le preia când pornește, apoi serverul le șterge. '
    + 'Cât calculatorul este închis, ele așteaptă pe server cel mult 14 zile.',
  who: 'Cererile sunt vizibile pentru recepție și director, nu și pentru medici.',
  lost: (n: number) => `Cereri care nu pot fi citite: ${n}. Au fost trimise pentru calculatorul vechi. `
    + 'Pacienții văd că trebuie să sune la clinică; cererile noi vin normal.',
  readonly: 'Programul este în modul „doar citire”: cererile noi nu se preiau și așteaptă pe server cel mult 14 zile.',
  while: (n: number) => `Cereri primite cât timp programul a fost închis: ${n}`,
  see: 'Vezi',
  elsewhere: 'Cererile pacienților ajung acum pe alt calculator al clinicii.',
  hereAsk: 'Primiți cererile pe acest calculator? Celălalt nu le va mai primi.',
  /* та же пара, когда с телефонов ещё и бронируют */
  elsewhereRez: 'Cererile și modificările de pe telefoane le primește alt calculator al clinicii.',
  here: 'Acest calculator le primește',
  hereAskRez: 'Mutați aici primirea cererilor și a modificărilor de pe telefoane? Celălalt calculator nu le va mai primi, '
    + 'iar telefoanele trebuie legate din nou.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

const MARKS: { state: CerereMark; icon: 'check' | 'phone-off' | 'close' | 'ban'; label: string; hint: string }[] = [
  { state: 'sunat', icon: 'check', label: 'Am sunat', hint: 'cererea rămâne deschisă' },
  { state: 'nu_raspunde', icon: 'phone-off', label: 'Nu răspunde', hint: 'cererea rămâne deschisă' },
  { state: 'refuzat', icon: 'close', label: 'Pacientul a renunțat', hint: 'cererea se închide' },
  { state: 'fals', icon: 'ban', label: 'Cerere falsă',
    hint: 'se închide, iar de pe telefonul pacientului nu mai vin cereri 90 de zile' },
]

export const loadCereri: RouteLoad<CereriData> = (signal, _params, q) =>
  cereriApi.list(queryParam(q, 'tab') === 'inchise', signal)

export function CereriScreen({ navigate = defaultNavigate }: { navigate?: (url: string) => void }) {
  const { state, pending, retry, replace, leaveIfSignedOut } = useRouteLoad<CereriData>(navigate, { keep: true })
  const [q, setQ] = useSearchParams()
  const closed = queryParam(q, 'tab') === 'inchise'
  const [menu, setMenu] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [booking, setBooking] = useState<string | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  /* строка, у которой человек стоял: команда её убирает или меняет, и фокус упал бы в начало страницы */
  const [back, setBack] = useState<{ id: string; at: number } | null>(null)
  const live = useCereriMenu()
  const list = useRef<HTMLDivElement>(null)
  const toAway = useRef(false)
  const root = useRef<HTMLElement>(null)
  /* ответ прежней вкладки или прежнего запроса свежий список не затирает */
  const turn = useRef(0)

  const reload = useCallback(async () => {
    const mine = ++turn.current
    try {
      const r = await cereriApi.list(closed)
      if (mine === turn.current) replace(r.data)
    } catch (e) {
      // список на экране остаётся: свежий принесёт следующий опрос
      if (mine === turn.current) leaveIfSignedOut(asApiError(e))
    }
  }, [closed, replace, leaveIfSignedOut])
  useEffect(() => () => { turn.current += 1 }, [closed])

  const data = state.status === 'ready' ? state.data : null
  const shownMenu = data?.menu
  useEffect(() => { if (shownMenu !== undefined) setCereriMenu(shownMenu) }, [shownMenu])
  /* опрос колокольчика сказал «менялось»: под открытым меню и во время команды строки не двигать */
  const stamp = live?.stamp
  useEffect(() => {
    // после своей команды `stamp` этой отрисовки ещё прежний: сверять с тем, что в хранилище сейчас
    const said = cereriMenu()?.stamp
    if (data && said && said !== data.menu?.stamp && !menu && !busy) void reload()
  }, [stamp, data, menu, busy, reload])

  useEffect(() => {
    if (!back || (document.activeElement && document.activeElement !== document.body)) return
    const rows = Array.from(list.current?.querySelectorAll<HTMLElement>('.cer-row') ?? [])
    const row = rows.find((x) => x.dataset.id === back.id) ?? rows[Math.min(back.at, rows.length - 1)]
    const to = row?.querySelector<HTMLElement>('.rc-acts .pri, .rc-acts button')
      ?? root.current?.querySelector<HTMLElement>('.rc-tab.on')
    to?.focus({ preventScroll: true })
  }, [back])
  const showAway = () => {
    toAway.current = false
    list.current?.querySelector('[data-away]')?.scrollIntoView({ block: 'center' })
  }
  /* «Vezi» с вкладки «Închise»: сперва приедет список открытых, потом есть к чему вести */
  useEffect(() => {
    if (toAway.current && !closed) showAway()
  }, [closed, data])

  const closeToast = useCallback(() => setToast(null), [])
  const closeBooking = useCallback(() => setBooking(null), [])

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return <section className="dp-react-root"><LoadFailed error={state.error} onRetry={retry} /></section>
  }
  if (!data) return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  const d = data

  /* отказ «заявку уже отметили» значит, что строка устарела: список перечитывается и после отказа */
  const place = (id: string) => ({ id, at: d.rows.findIndex((x) => x.id === id) })
  async function run(what: () => Promise<ApiResult<unknown>>, r?: Cerere) {
    const stood = r && place(r.id)
    setBusy(true)
    try {
      const r = await what()
      if (r.text) setToast({ tone: r.tone, text: r.text })
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
      setMenu(null)
    }
    await reload()
    if (stood) setBack(stood)
  }

  async function mark(r: Cerere, s: (typeof MARKS)[number]) {
    if (s.state === 'fals') {
      setMenu(null)
      if (!await ask({ text: T.falsAsk, ok: s.label, danger: true })) return setBack(place(r.id))
    }
    await run(() => cereriApi.mark(r, s.state), r)
  }

  async function takeOver() {
    if (await ask({ text: d.rez ? T.hereAskRez : T.hereAsk, ok: T.here })) await run(() => cereriApi.takeOver())
  }

  const pickTab = (k: boolean) => {
    setMenu(null)
    if (k !== closed) setQ(k ? { tab: 'inchise' } : {}, { replace: true })
  }
  const toFirstAway = () => {
    if (!closed) return showAway()
    toAway.current = true
    pickTab(false)
  }

  return (
    <section className="dp-react-root rc cer" ref={root}>
      {d.readonly && <div className="banner warn">{T.readonly}</div>}
      {d.app.known && d.app.elsewhere && (
        <div className="banner warn cer-strip"><span>{d.rez ? T.elsewhereRez : T.elsewhere}</span>
          {d.can_take && <button type="button" className="rc-btn" disabled={busy || d.readonly}
            onClick={() => { void takeOver() }}>{T.here}</button>}
        </div>
      )}
      {d.app.known && d.app.lost > 0 && <div className="banner warn">{T.lost(d.app.lost)}</div>}
      {d.closed_time > 0 && (
        <div className="cer-strip cer-info"><Icon name="tray" /><span>{T.while(d.closed_time)}</span>
          <button type="button" className="rc-btn" onClick={toFirstAway}>{T.see}</button></div>
      )}
      <div className="fcard rc-head">
        <div className="rc-tabs" role="tablist">
          {[false, true].map((k) => (
            <button key={String(k)} type="button" role="tab" aria-selected={closed === k}
              className={`rc-tab${closed === k ? ' on' : ''}`} onClick={() => pickTab(k)}>
              {k ? T.closed : T.open}{' '}
              <span className={`rc-n${!k && d.noua ? ' hot' : ''}`}>{k ? d.inchise : d.deschise}</span>
            </button>
          ))}
        </div>
        <span className="hint rc-tracked">{closed && d.rows.length ? T.closedHint : ''}</span>
      </div>
      {!d.rows.length ? (
        <div className="fcard rc-empty">
          <span className="rc-empty-ico"><Icon name="tray" /></span>
          <p className="hint">{closed ? T.closedHint : d.app.known && !d.app.on ? T.emptyOff : T.emptyOpen}</p>
        </div>
      ) : (
        <div className="fcard rc-list" ref={list} aria-busy={pending || undefined}>
          {d.rows.map((r) => (
            <Row key={r.id} r={r} tz={d.tz} off={busy || d.readonly} menu={menu === r.id}
              onMenu={(on) => setMenu(on ? r.id : null)} onMark={(s) => { void mark(r, s) }}
              onBook={() => { setMenu(null); setBooking(r.id) }}
              onReopen={() => { void run(() => cereriApi.reopen(r), r) }} />
          ))}
        </div>
      )}
      <div className="cer-notes">
        <p className="hint"><Icon name="lock" /><span>{T.server}</span></p>
        <p className="hint"><Icon name="user" /><span>{T.who}</span></p>
      </div>
      <NewApptHost open={booking !== null} cerere={booking} onClose={closeBooking} navigate={navigate}
        onBooked={() => {
          const stood = booking ? place(booking) : null
          void reload().then(() => setBack(stood))
        }} onStale={() => { void reload() }} />
      {toast && <Toast {...toast} onClose={closeToast} />}
    </section>
  )
}

interface RowProps {
  r: Cerere
  tz: string
  off: boolean
  menu: boolean
  onMenu: (on: boolean) => void
  onMark: (s: (typeof MARKS)[number]) => void
  onBook: () => void
  onReopen: () => void
}

function Row({ r, tz, off, menu, onMenu, onMark, onBook, onReopen }: RowProps) {
  const time = (at: string | null) => (at ? when({ at, kind: 'event' }, tz) : '')
  const mk = useRef<HTMLSpanElement>(null)
  const fost = r.a_mai_fost === null ? '' : r.a_mai_fost ? T.been : T.first
  return (
    <div className="rc-row cer-row" data-id={r.id} data-state={r.state} data-away={r.while_closed || undefined}>
      <div className="rc-who">
        <b title={r.nume}>{r.nume}</b>
        <small className="num">{r.tel}</small>
        <div className="rc-notes">
          {r.in_fisa.map((p) => (
            <AppLink key={p.id} className="rc-pill green" href={`/admin/patient/${p.id}`} title={p.name}>
              <Icon name="check" /> {T.inFile(p.file_no)}</AppLink>
          ))}
          {!r.in_fisa.length && <span className="rc-pill grey">{T.newOne}</span>}
          {r.repetata > 1 && <span className="rc-pill amber">{T.again(r.repetata)}</span>}
        </div>
      </div>
      <div className="rc-what">
        <b className="cer-day">{[dayShort(r.zi), r.parte_text].filter(Boolean).join(' · ')}</b>
        <small>{[r.ore, r.motiv_text, fost].filter(Boolean).join(' · ')}</small>
      </div>
      <div className="rc-what">
        <span className={`rc-pill ${TONE[r.state]}`}>{r.state_text}
          {r.state === 'nu_raspunde' && r.tries > 0 ? ` ${T.times}${r.tries}` : ''}
          {r.state !== 'noua' && r.state_at ? ` · ${time(r.state_at)}` : ''}</span>
        <small>{[`${T.got} ${time(r.at)}`, T.src[r.src]].filter(Boolean).join(' · ')}</small>
      </div>
      <div className="rc-acts">
        {r.open ? (
          <>
            <AppLink className="rc-btn" href={`tel:${r.tel}`}><Icon name="phone" /> {T.call}</AppLink>
            <button type="button" className="rc-btn cer-go" disabled={off} onClick={onBook}>
              <Icon name="cal" /> {T.book}</button>
            <span className="rc-mk" ref={mk}>
              <button type="button" className="rc-btn pri" disabled={off} aria-expanded={menu} aria-haspopup="menu"
                onClick={() => onMenu(!menu)}>{T.mark} <Icon name="caret-d" /></button>
              {menu && <MarkMenu off={off} wrap={mk} onMark={onMark} onClose={() => onMenu(false)} />}
            </span>
          </>
        ) : (
          <button type="button" className="rc-btn" disabled={off} onClick={onReopen}><Icon name="undo" /> {T.reopen}</button>
        )}
      </div>
    </div>
  )
}

const TONE: Record<Cerere['state'], string> = {
  noua: 'blue', sunat: 'green', nu_raspunde: 'amber', programat: 'green', refuzat: 'grey', fals: 'amber',
}

/** Запас у края: на узком экране там полоса меню программы. */
const EDGE = 64

function MarkMenu({ off, wrap, onMark, onClose }: {
  off: boolean
  /** Кнопка вместе с меню: нажатие на кнопку закрывает она сама, не «щелчок мимо». */
  wrap: RefObject<HTMLSpanElement | null>
  onMark: (s: (typeof MARKS)[number]) => void
  onClose: () => void
}) {
  const box = useRef<HTMLDivElement>(null)
  /* прокрутка меню закрывает: пункт под краем экрана был бы недоступен, поэтому без места снизу оно встаёт вверх */
  useLayoutEffect(() => {
    const el = box.current
    const at = el?.getBoundingClientRect()
    if (el && at) el.classList.toggle('up', at.bottom > window.innerHeight - EDGE && at.top - at.height > EDGE)
  }, [])
  useMenuDismiss(wrap, onClose, () => { onClose(); wrap.current?.querySelector('button')?.focus() })
  useEffect(() => { box.current?.querySelector('button')?.focus({ preventScroll: true }) }, [])
  const keys = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0
    if (e.key === 'Tab') onClose()
    if (!step) return
    e.preventDefault()
    const all = Array.from(box.current?.querySelectorAll('button') ?? [])
    const at = all.indexOf(document.activeElement as HTMLButtonElement)
    all[(at + step + all.length) % all.length]?.focus()
  }
  return (
    <div ref={box} className="rc-menu" role="menu" onKeyDown={keys}>
      {MARKS.map((s) => (
        <button key={s.state} type="button" role="menuitem" className={s.state === 'fals' ? 'cer-fals' : undefined}
          disabled={off} onClick={() => onMark(s)}>
          <Icon name={s.icon} /> {s.label}<small>{s.hint}</small></button>
      ))}
    </div>
  )
}
