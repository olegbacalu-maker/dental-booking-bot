import { useCallback, useState, type FormEvent } from 'react'
import { AppLink, useAppNavigate } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { settings, type DoctorGroupsForm } from '../settings/settings'
import { DoctorGroups } from './DoctorGroups'
import { doctors, type DoctorsScreen, type DoctorSummary } from './doctors'
import { DoctorGoogleChip, DoctorGoogleLevel } from './DoctorGoogleLevel'
import { gdoc, type GdocLevelCode, type GdocList, type GdocListWords, type GdocRow } from './gdoc'

/* Смена состояния из карточки — тот же `doctors.save`, что у фиши врача, полным профилем:
   частичной записи у сервера нет, поэтому профиль сначала читается. */
const T = {
  settings: 'Setările clinicii',
  subA: 'activi',
  subB: 'statistici pe ultimele 30 de zile',
  sameColor:
    'Toți medicii au aceeași culoare, deci cardurile lor din programul zilei nu se disting.',
  autoColors: 'Culori automate',
  newDoctor: 'Adaugă medic',
  lblName: 'Nume și prenume',
  lblSpec: 'Specializare',
  phName: 'Dr. Nume Prenume',
  phSpec: 'ex. Terapie',
  add: 'Adaugă medic',
  hintA: 'Medicul nu se șterge niciodată: programările lui păstrează legătura cu el. ',
  hintB: 'În concediu',
  hintC: ' = pauză temporară. ',
  hintD: 'Arhivat',
  hintE: ' = a plecat (posibil doar fără programări viitoare).',
  room: 'Cabinetul',
  clinicHours: 'Programul clinicii',
  statN: 'programări',
  statPct: 'ocupare',
  statNoshow: 'neprezentări',
  status: 'Status',
  schedule: 'Program ›',
  card: 'Fișa medicului',
  empty: 'Niciun medic încă. Adăugați primul medic mai jos.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

/** Класс плашки по состоянию — цвет смысла, не темы. */
const CHIP: Record<string, string> = { activ: 'ok', concediu: 'warn', arhivat: 'mute' }

interface Props {
  navigate?: (url: string) => void
}

/** Календари врачей и группы — тем же кадром (свой запрос сдвинул бы карточки); их отказ список не роняет. */
export const loadDoctorsList: RouteLoad<DoctorsScreen> = async (signal) => {
  const [list, g, groups] = await Promise.all([
    doctors.list(signal),
    gdoc.list(signal).then((r) => r.data ?? null, () => null),
    settings.doctorGroups(signal).then((r) => r.data, () => null),
  ])
  return { ...list, data: { ...list.data, gdoc: g, groups } }
}

export function DoctorsListScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<DoctorsScreen>(navigate)
  const goTo = useAppNavigate(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [name, setName] = useState('')
  const [spec, setSpec] = useState('')
  const [busy, setBusy] = useState(false)
  const closeToast = useCallback(() => setToast(null), [])

  /* список перечитывается без блоков Google и групп: они не зависят от состояния и цвета врача */
  const relist = async (g: GdocList | null) => {
    const groups = state.status === 'ready' ? state.data.groups : null
    replace({ ...(await doctors.list()).data, gdoc: g, groups })
  }

  function fail(e: unknown) {
    const err = asApiError(e)
    if (leaveIfSignedOut(err)) return
    setToast({ tone: 'err', text: err.text || T.offline })
  }

  async function onAdd(e: FormEvent) {
    e.preventDefault()
    if (!name.trim()) return
    setBusy(true)
    try {
      const r = await doctors.add(name, spec)
      // в фишу нового врача с плашкой сервера (?msg=new_med): плашку несёт
      // адрес, рисует оболочка
      goTo(`/admin/doctor-card/${encodeURIComponent(r.data.id)}?msg=${r.code}`)
    } catch (err) {
      fail(err)
      setBusy(false)
    }
  }

  async function onColors() {
    setBusy(true)
    try {
      const r = await doctors.resetColors()
      await relist(gnow())
      setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  /* Состояние из карточки: профиль читается и записывается целиком — у
     сервера нет частичной записи, а пустое поле стёрло бы телефон или часы.
     Отказ («Arhivat» при будущих записях) приходит словом сервера. */
  async function onStatus(dk: string, status: string) {
    setBusy(true)
    try {
      const c = (await doctors.card(dk)).data
      const r = await doctors.save(dk, {
        name: c.name, spec: c.spec, room: c.room, phone: c.phone, email: c.email,
        color: c.color, auto_color: c.auto_color, work_from: c.work_from, work_to: c.work_to, status,
      })
      await relist(gnow())
      if (r.text) setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  const gnow = () => (state.status === 'ready' ? state.data.gdoc : null)

  async function onGroups(form: DoctorGroupsForm): Promise<boolean> {
    setBusy(true)
    try {
      const r = await settings.doctorGroupsSave(form)
      if (state.status === 'ready') replace({ ...state.data, groups: r.data })
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return true
    } catch (err) {
      fail(err)
      return false
    } finally {
      setBusy(false)
    }
  }

  /* Уровень подробности: ответ приносит новый выбор; отказ (нет галочки, второй ПК) — словами сервера. */
  async function onLevel(code: GdocLevelCode, ack: boolean): Promise<boolean> {
    if (state.status !== 'ready' || !state.data.gdoc) return false
    setBusy(true)
    try {
      const r = await gdoc.setLevel(code, ack)
      if (state.status === 'ready' && state.data.gdoc) {
        replace({ ...state.data, gdoc: { ...state.data.gdoc, level: r.data.level } })
      }
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return true
    } catch (err) {
      fail(err)
      return false
    } finally {
      setBusy(false)
    }
  }

  if (state.status === 'leaving') return null

  const nav = (
    <div className="nav">
      <AppLink href="/admin/settings"><Icon name="set" /> {T.settings}</AppLink>
    </div>
  )

  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        {nav}
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }

  const data = state.status === 'ready' ? state.data : null
  const live = data?.doctors.filter((d) => !d.archived) ?? []
  const arch = data?.doctors.filter((d) => d.archived) ?? []
  const states = data?.states ?? {}
  const active = live.filter((d) => d.status === 'activ').length
  /* клинике с двумя врачами группы ни к чему; заведённые видны всегда */
  const groups = data?.groups && (data.groups.groups.length > 0 || active >= 3) ? data.groups : null

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      {nav}
      {data && <div className="sub"><b>{active}</b> {T.subA} · {T.subB}</div>}
      {data?.same_color && (
        <div className="banner err">
          {T.sameColor}
          <button type="button" className="dp-inline-btn" onClick={onColors} disabled={busy}>
            <Icon name="palette" /> {T.autoColors}
          </button>
        </div>
      )}
      {data?.gdoc ? <DoctorGoogleLevel g={data.gdoc} busy={busy} onSet={onLevel} /> : null}
      {groups ? <DoctorGroups data={groups} doctors={live} busy={busy} onSave={onGroups} /> : null}
      <div className="dp-docs">
        {[...live, ...arch].map((d) => (
          /* архивного врача не подключить: плашка звала бы к невозможному */
          <DoctorCardTile key={d.id} d={d} states={states} busy={busy} onStatus={onStatus}
            gd={data?.gdoc && !d.archived ? { row: data.gdoc.doctors[d.id], words: data.gdoc.words } : null} />
        ))}
      </div>
      {data && data.doctors.length === 0 && <p className="hint">{T.empty}</p>}
      <section className="dp-card dp-doc-add">
        <h2>{T.newDoctor}</h2>
        <form className="dp-doc-form" onSubmit={onAdd}>
          <label className="dp-doc-f">
            <span>{T.lblName}</span>
            <input
              type="text"
              className="dp-fld"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={T.phName}
              required
              maxLength={60}
              disabled={busy || data === null}
            />
          </label>
          <label className="dp-doc-f">
            <span>{T.lblSpec}</span>
            <input
              type="text"
              className="dp-fld"
              value={spec}
              onChange={(e) => setSpec(e.target.value)}
              placeholder={T.phSpec}
              maxLength={60}
              disabled={busy || data === null}
            />
          </label>
          <button className="dp-btn pri dp-doc-addbtn" disabled={busy || data === null || !name.trim()}>
            <Icon name="plus" /> {T.add}
          </button>
        </form>
        <p className="dp-doc-hint">{T.hintA}<b>{T.hintB}</b>{T.hintC}<b>{T.hintD}</b>{T.hintE}</p>
      </section>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}

/** Карточка врача в сетке; кабинет и часы — словами сервера. */
function DoctorCardTile({ d, states, busy, onStatus, gd }: {
  d: DoctorSummary; states: Record<string, string>; busy: boolean
  onStatus: (dk: string, status: string) => void
  gd: { row: GdocRow | undefined; words: GdocListWords } | null
}) {
  /* слово сервера (layout.doctor_hours): «ca clinica» = часы клиники */
  const hours = d.hours === 'ca clinica' || d.hours === 'ca al clinicii' ? T.clinicHours : d.hours
  return (
    <article className={`dp-card dp-doc${d.archived ? ' off' : ''}`} data-dk={d.id}>
      <div className="dp-doc-head">
        <span className="dp-ring lg" style={{ borderColor: d.color }}>
          {d.photo ? <img src={d.photo} alt="" /> : d.initials}
        </span>
        <div className="dp-doc-who">
          <h2><AppLink href={`/admin/doctor-card/${encodeURIComponent(d.id)}`} title={T.card}>{d.name}</AppLink></h2>
          <small>{d.spec || '—'}</small>
        </div>
        <span className={`chip ${CHIP[d.status] ?? 'mute'} dbadge ${d.status}`}>{states[d.status] ?? d.status}</span>
      </div>
      <div className="dp-doc-meta">
        {d.room && <span><Icon name="door" /> {T.room} {d.room}</span>}
        <span><Icon name="clock" /> {hours}</span>
        {d.phone && <span><Icon name="phone" /> {d.phone}</span>}
        {gd ? <DoctorGoogleChip row={gd.row} words={gd.words} /> : null}
      </div>
      <div className="dp-doc-stats">
        <div><b>{d.stats.n}</b><span>{T.statN}</span></div>
        <div><b>{d.stats.pct}%</b><span>{T.statPct}</span></div>
        <div><b>{d.stats.noshow}</b><span>{T.statNoshow}</span></div>
      </div>
      <div className="dp-doc-foot">
        <label className="dp-doc-status">
          <span>{T.status}</span>
          <select className="dp-sel" value={d.status} disabled={busy}
            aria-label={`${T.status}: ${d.name}`}
            onChange={(e) => onStatus(d.id, e.target.value)}>
            {Object.entries(states).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <AppLink className="dp-doc-lnk" href={`/admin/doctor/${encodeURIComponent(d.id)}`}>{T.schedule}</AppLink>
      </div>
    </article>
  )
}
