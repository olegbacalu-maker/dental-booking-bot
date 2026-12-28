import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useBlocker } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { ask } from '../../components/confirm'
import { Avatar } from '../../components/Avatar'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { useUnsavedPage } from '../../hooks/useUnsavedPage'
import { isStale, type Was } from '../schedule/was'
import { asApiError, type ApiResult } from '../../services/api'
import { DoctorGoogle } from './DoctorGoogle'
import { DoctorPhoto } from './DoctorPhoto'
import { DoctorProfileForm, profileDirty, type ProfileEdits } from './DoctorProfileForm'
import { DoctorServices } from './DoctorServices'
import { DoctorWeek } from './DoctorWeek'
import { doctors, type DoctorCard, type ServiceRow } from './doctors'
import { gdoc, viewOf, type GdocReply, type GdocView } from './gdoc'

/* Подписи фиши — свои; предупреждение об услугах, подписи состояний и все
   числа приходят с сервера. */
const T = {
  all: 'Toți medicii',
  day: 'Ziua medicului',
  panel: 'Panou',
  contact: 'Date de contact și program',
  hintA: 'Programul «—» = ca al clinicii. Culoarea se folosește în calendarul zilei. ',
  hintB: 'Arhivarea e posibilă doar fără programări viitoare (acum: ',
  services: 'Servicii pe care le face',
  servicesHint:
    'Serviciul fără bife explicite se oferă la toți medicii activi. Dacă scoateți bifa ' +
    'de la un astfel de serviciu, lista lui devine explicită — un medic nou va trebui bifat manual.',
  last30: 'Ultimele 30 de zile',
  rows: { n: 'Programări', pct: 'Ocupare', noshow: 'Neprezentări', future: 'Programări viitoare' },
  statsLink: 'Statistica întregii clinici',
  notFound: 'Medicul nu există sau a fost șters din profilul clinicii.',
  offline: 'Programul nu răspunde. Reîncercați.',
  unsaved: 'Fișa medicului are modificări nesalvate.',
  leaveAsk: 'Părăsiți pagina fără să le salvați?',
  leave: 'Părăsește',
} as const

/** Пока браузер Windows не вернулся со входа врача: окно программы о нём само не узнаёт. */
const WAIT_MS = 3000

interface Props {
  dk: string
  navigate?: (url: string) => void
}

/** Несохранённое карточки. Врач назван: правка не должна лечь в карточку другого. */
interface Draft { dk: string; edits: ProfileEdits; touched: Record<string, boolean> }

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadDoctorCard: RouteLoad<DoctorCard> = (signal, params) => doctors.card(params.dk ?? '', signal)

export function DoctorCardScreen({ dk, navigate = defaultNavigate }: Props) {
  const { state, reloading, retry, replace, leaveIfSignedOut } = useRouteLoad<DoctorCard>(navigate, { keep: true })
  const [own, setOwn] = useState<Draft>({ dk, edits: {}, touched: {} })
  const draft: Draft = own.dk === dk ? own : { dk, edits: {}, touched: {} }
  const edit = (patch: Partial<Draft>) => setOwn((d) => ({ dk, edits: {}, touched: {}, ...(d.dk === dk ? d : {}), ...patch }))
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  const closeToast = useCallback(() => setToast(null), [])
  const [gBusy, setGBusy] = useState(false)
  const [checking, setChecking] = useState(false)
  /* Блок Google живёт внутри модели карточки: ответ команды и опрос подменяют только его, а формы
     карточки читают модель один раз при монтировании и правок не теряют. */
  const card0 = state.status === 'ready' ? state.data : null
  const dirty = card0 !== null && (profileDirty(card0, draft.edits)
    || card0.services.some((s) => (draft.touched[s.id] ?? s.checked) !== s.checked))
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (!dirty) { blocker.proceed(); return }
    void ask({ text: `${T.unsaved} ${T.leaveAsk}`, ok: T.leave, danger: true }).then((yes) => {
      if (yes) blocker.proceed()
      else blocker.reset()
    })
  }, [blocker, dirty])
  useUnsavedPage(dirty ? T.unsaved : null)
  const latest = useRef(card0)
  useLayoutEffect(() => { latest.current = card0 })
  const putView = useCallback((v: GdocView | null) => {
    const c = latest.current
    if (c) replace({ ...c, google: v })
  }, [replace])
  /* номер команды: опрос, начатый до неё, не перепишет её ответ прежним видом */
  const turn = useRef(0)
  const waiting = !!card0?.google?.waiting

  const reread = useCallback(async () => {
    const mine = turn.current
    try {
      const r = await gdoc.view(dk)
      if (turn.current === mine) putView(r.data ?? null)
    } catch (e) {
      leaveIfSignedOut(asApiError(e))
    }
  }, [dk, leaveIfSignedOut, putView])

  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => { void reread() }, WAIT_MS)
    /* вернулись в окно — вход в браузере мог закончиться */
    const back = () => { if (!document.hidden) void reread() }
    window.addEventListener('focus', back)
    document.addEventListener('visibilitychange', back)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', back)
      document.removeEventListener('visibilitychange', back)
    }
  }, [waiting, reread])

  const fail = useCallback(
    (e: unknown) => {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    },
    [leaveIfSignedOut],
  )
  const said = useCallback((r: ApiResult<unknown>) => setToast({ tone: r.tone, text: r.text }), [])

  /** Команда состояния не возвращает — экран перечитывает себя; удача молчалива, ответ — сама строка. */
  const send = useCallback((call: Promise<ApiResult<undefined>>) => {
    setBusy(true)
    call.then(
      (r) => {
        if (r.text) said(r)
        setBusy(false)
        retry()
      },
      (e: unknown) => {
        setBusy(false)
        fail(e)
        const { failure } = asApiError(e)
        if ('code' in failure && isStale(failure.code)) retry()
      },
    )
  }, [fail, retry, said])
  const seen = useCallback((id: number): Was => {
    const first = latest.current?.week[0]
    const row = latest.current?.today.find((r) => r.id === id)
    return { date: first?.date ?? '', time: row?.time ?? '', doctor: dk, status: row?.status ?? '' }
  }, [dk])
  const onStatus = useCallback((id: number, to: string, by?: string) => send(doctors.status(id, to, by, seen(id))), [seen, send])
  const onHold = useCallback((id: number, to: string) => send(doctors.hold(id, to, seen(id))), [seen, send])

  /* Команда блока: вид после неё — и в ответе-отказе (409), там сервер кладёт его тоже. */
  const gRun = useCallback(async (call: () => Promise<ApiResult<GdocReply>>) => {
    turn.current += 1
    setGBusy(true)
    try {
      const r = await call()
      putView(r.data.view ?? null)
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return r
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return null
      const v = viewOf('data' in err.failure ? err.failure.data : undefined)
      if (v !== undefined) putView(v)
      setToast({ tone: 'err', text: err.text || T.offline })
      return null
    } finally {
      setGBusy(false)
    }
  }, [leaveIfSignedOut, putView])

  if (state.status === 'leaving') return null

  const nav = (
    <div className="nav">
      <AppLink href="/admin/medici"><Icon name="med" /> {T.all}</AppLink>
      <AppLink href={`/admin/doctor/${encodeURIComponent(dk)}`}><Icon name="cal" /> {T.day}</AppLink>
      <AppLink href="/admin"><Icon name="home" /> {T.panel}</AppLink>
    </div>
  )

  if (state.status === 'failed') {
    const notFound = state.error.failure.kind === 'server' && state.error.failure.status === 404
    return (
      <section className="dp-react-root">
        {nav}
        <LoadFailed error={state.error} onRetry={retry} {...(notFound ? { text: T.notFound } : {})} />
      </section>
    )
  }

  if (state.status === 'loading') {
    return (
      <section className="dp-react-root" aria-busy="true">
        {nav}
        <div className="fisa med"><div className="fcol-l"><div className="fcard" /></div></div>
      </section>
    )
  }

  const card = state.data
  const onPhoto = (photo: string, r: ApiResult<unknown>) => {
    replace({ ...card, photo })
    said(r)
  }
  const onServices = (services: ServiceRow[], r: ApiResult<unknown>) => {
    replace({ ...card, services })
    edit({ touched: {} })
    said(r)
  }
  const onSaved = (r: ApiResult<DoctorCard>) => {
    replace(r.data)
    said(r)
  }
  const onProfile = (r: ApiResult<DoctorCard>) => {
    edit({ edits: {} })
    onSaved(r)
  }
  const g = card.google ?? null
  async function connect() {
    const r = await gRun(() => gdoc.connect(dk))
    // новым окном: оболочка отдаёт чужой адрес браузеру Windows, окно программы остаётся
    if (r?.data.url) window.open(r.data.url, '_blank', 'noopener')
  }
  async function checkNow() {
    setChecking(true)
    await gRun(() => gdoc.check(dk))
    setChecking(false)
  }
  async function disconnect() {
    if (!g || !await ask({ text: g.words.disconnect_ask, ok: g.words.disconnect, danger: true })) return
    await gRun(() => gdoc.disconnect(dk))
  }

  return (
    <section className="dp-react-root">
      {nav}
      {card.warning && <div className="banner err">{card.warning}</div>}
      <div className="fisa med">
        <div className="fcol-l">
          <div className="fcard">
            <div className="fhead">
              <Avatar color={card.color} initials={card.initials} photo={card.photo} big />
              <div style={{ minWidth: 0 }}>
                <b>{card.name}</b>
                <small>{card.spec || '—'}</small>
                <span className={`dbadge ${card.status}`} style={{ display: 'inline-block', marginTop: 6 }}>
                  {card.states[card.status]?.label ?? card.status}
                </span>
              </div>
            </div>
            <DoctorPhoto dk={dk} photo={card.photo} maxMb={card.max_photo_mb} onDone={onPhoto} onFail={fail} />
          </div>
          {g ? (
            /* ключ — состояние: новое проявляется заново, а смена строк опросом — на месте */
            <DoctorGoogle key={`${g.state}${g.waiting ? '.w' : ''}`} g={g} busy={gBusy} checking={checking}
              onConnect={() => { void connect() }}
              onCancel={() => { void gRun(() => gdoc.cancel(dk)) }}
              onCheck={() => { void checkNow() }}
              onDisconnect={() => { void disconnect() }} />
          ) : null}
          <div className="fcard">
            <h3>{T.contact}</h3>
            <DoctorProfileForm card={card} edits={draft.edits} onEdit={(p) => edit({ edits: { ...draft.edits, ...p } })}
              onProfile={onProfile} onSaved={onSaved} onFail={fail} />
            <p className="hint" style={{ margin: '8px 0 0' }}>
              {T.hintA}{T.hintB}<b>{card.future}</b>).
            </p>
          </div>
        </div>
        <div className="fcol-c">
          <DoctorWeek dk={dk} week={card.week} today={card.today}
            actions={card.actions} noteActions={card.note_actions}
            busy={busy || reloading} onStatus={onStatus} onHold={onHold} />
        </div>
        <div className="fcol-r">
          <div className="fcard">
            <h3>{T.services}</h3>
            <DoctorServices
              dk={dk}
              services={card.services}
              touched={draft.touched}
              onTouch={(id, on) => edit({ touched: { ...draft.touched, [id]: on } })}
              onSaved={onServices}
              onFail={fail}
            />
            <p className="hint" style={{ margin: '8px 0 0' }}>{T.servicesHint}</p>
          </div>
          <div className="fcard">
            <h3>{T.last30}</h3>
            <div className="frow"><span>{T.rows.n}</span><span className="v">{card.stats.n}</span></div>
            <div className="frow"><span>{T.rows.pct}</span><span className="v">{card.stats.pct}%</span></div>
            <div className="frow"><span>{T.rows.noshow}</span><span className="v">{card.stats.noshow}</span></div>
            <div className="frow"><span>{T.rows.future}</span><span className="v">{card.future}</span></div>
            <p className="hint" style={{ margin: '8px 0 0' }}>
              <AppLink href="/admin/stats">{T.statsLink} <Icon name="out" /></AppLink>
            </p>
          </div>
        </div>
      </div>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
