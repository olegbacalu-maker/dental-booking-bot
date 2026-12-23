import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Notice, NoticeInline } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { useAskOnLeave } from '../../hooks/useAskOnLeave'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { roCount } from '../../utils/plural'
import { isTouched, touched } from '../../utils/touched'
import {
  settings, type ClinicBy, type NewUserForm, type SecurityData, type SettingsChanges, type UserForm, type UserRow,
} from './settings'

const T = {
  pinTitle: 'Schimbă PIN',
  oldPin: 'PIN actual',
  /* диапазон — с сервера: минимум 6 при включённом доступе из сети */
  newPin: 'PIN nou ({min}–{max} cifre)',
  repeat: 'repetați',
  change: 'Schimbă',
  usersTitle: 'Utilizatori',
  cols: { person: 'Persoana', access: 'Acces' },
  idLabel: 'id: ',
  lastLogin: 'ultima intrare: ',
  noDoctor: '— nu e medic —',
  pinOptional: 'PIN nou (opțional)',
  save: 'Salvează',
  remove: 'Șterge',
  confirm: 'Ștergeți contul {name}?',
  addName: 'Nume și prenume',
  addPin: 'PIN {min}–{max} cifre',
  add: '+ Adaugă utilizator',
  hint:
    'Intrarea se face cu PIN-ul personal, fără nume de utilizator — de aceea PIN-ul trebuie ' +
    'să fie unic în clinică. ',
  hintRoles: ' vede banii și setările, ',
  hintRest: ' — tot restul; setările clinicii recepția le schimbă doar dacă directorul alege asta. ' +
    'Legătura cu un medic face ca jurnalul să scrie numele lui la ' +
    'fiecare deschidere de fișă. Pentru ',
  hintDirector: ' recomandăm un PIN de 6+ cifre — el vede banii și setările; intrările în ' +
    'program se văd în «Activitate recentă» (Statistici).',
  unavailable: 'Conturile există doar în ediția instalată pe calculatorul clinicii.',
  rightsTitle: 'Ce schimbă recepția',
  opens: 'Recepția deschide în Setări: ',
  stays: 'Rămân doar la director: ',
  changesTitle: 'Modificări în setări',
  changesSub: {
    one: 'Cine și ce a schimbat în datele clinicii, programul de lucru, servicii și drepturi — ultima zi.',
    few: 'Cine și ce a schimbat în datele clinicii, programul de lucru, servicii și drepturi — ultimele {n} zile.',
    many: 'Cine și ce a schimbat în datele clinicii, programul de lucru, servicii și drepturi — ultimele {n} de zile.',
  },
  changesCols: { at: 'Când', who: 'Cine', text: 'Ce s-a schimbat' },
  changesNone: {
    one: 'Nicio modificare în ultima zi',
    few: 'Nicio modificare în ultimele {n} zile',
    many: 'Nicio modificare în ultimele {n} de zile',
  },
  changesCut: {
    one: 'Se arată doar cea mai nouă modificare.',
    few: 'Se arată cele mai noi {n} modificări.',
    many: 'Se arată cele mai noi {n} de modificări.',
  },
  offline: 'Programul nu răspunde. Reîncercați.',
  unsaved: 'PIN-ul sau conturile au modificări nesalvate.',
} as const

/* id новой учётки выбирает сервер по имени: при входе его не спрашивают */
const NEW_USER: NewUserForm = { new: true, name: '', role: 'medic', doctor_id: '', pin: '' }

interface Props {
  navigate?: (url: string) => void
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadSecuritySettings: RouteLoad<SecurityData> = (signal) => settings.security(signal)

/**
 * Смена своего PIN и учётки сотрудников. Правила (уникальность PIN, последний
 * директор, своя учётка) — на сервере, те же, что у форм; здесь только ввод.
 */
export function SecuritySettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<SecurityData>(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  const [pins, setPins] = useState({ old_pin: '', new1: '', new2: '' })
  const [fresh, setFresh] = useState<NewUserForm>(NEW_USER)
  const closeToast = useCallback(() => setToast(null), [])
  /* строки с правкой: черновик живёт в самой строке, вопрос при уходе задаёт экран */
  const [dirty, setDirty] = useState<readonly string[]>([])
  const onDirty = useCallback((id: string, on: boolean) => setDirty((d) => {
    if (d.includes(id) === on) return d
    return on ? [...d, id] : d.filter((x) => x !== id)
  }), [])
  const typed = Boolean(pins.old_pin || pins.new1 || pins.new2 || fresh.name.trim() || fresh.doctor_id || fresh.pin)
  useAskOnLeave(typed || dirty.length > 0 ? T.unsaved : null)

  function fail(e: unknown) {
    const err = asApiError(e)
    if (leaveIfSignedOut(err)) return
    setToast({ tone: 'err', text: err.text || T.offline })
  }
  const said = (r: ApiResult<unknown>) => setToast({ tone: r.tone, text: r.text })

  async function changePin(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      const r = await settings.pinChange(pins.old_pin, pins.new1, pins.new2)
      setPins({ old_pin: '', new1: '', new2: '' })
      said(r)
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  /** Удалось ли: при отказе набранное остаётся на экране. */
  async function saveUser(form: UserForm | NewUserForm): Promise<boolean> {
    setBusy(true)
    try {
      const r = await settings.userSave(form)
      replace(r.data)
      said(r)
      return true
    } catch (err) {
      fail(err)
      return false
    } finally {
      setBusy(false)
    }
  }

  /* Ответ — свежая МОДЕЛЬ: отмечен вариант, записанный в файле, а не тот, по которому
     щёлкнули; отказ оставляет прежний. */
  async function chooseClinicBy(value: string) {
    setBusy(true)
    try {
      const r = await settings.clinicBy(value)
      replace(r.data)
      said(r)
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  async function removeUser(u: UserRow) {
    if (!await ask({ text: T.confirm.replace('{name}', u.name), danger: true })) return
    setBusy(true)
    try {
      const r = await settings.userDelete(u.id)
      replace(r.data)
      said(r)
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    const gone = state.error.failure.kind === 'server' && state.error.failure.status === 404
    return (
      <section className="dp-react-root">
        <h2><Icon name="key" /> {T.pinTitle}</h2>
        <LoadFailed error={state.error} onRetry={retry} {...(gone ? { text: T.unavailable } : {})} />
      </section>
    )
  }
  const data: SecurityData | null = state.status === 'ready' ? state.data : null
  const max = data?.pin.max ?? 8
  const range = (t: string) => t.replace('{min}', String(data?.pin.min ?? '')).replace('{max}', String(max))
  const newPin = range(T.newPin)
  // человек = врач: выбран врач — имя его и не правится; набранное
  // вручную ждёт в `fresh.name`, если выбор вернут на «— nu e medic —»
  const doctor = data?.doctors.find((d) => d.id === fresh.doctor_id)
  const freshName = doctor ? doctor.name : fresh.name

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      <h2><Icon name="key" /> {T.pinTitle}</h2>
      <form className="add" onSubmit={changePin}>
        <input type="password" value={pins.old_pin} placeholder={T.oldPin} aria-label={T.oldPin}
          inputMode="numeric" maxLength={max} required style={{ width: 140 }} disabled={busy || !data}
          onChange={(e) => setPins({ ...pins, old_pin: e.target.value })} />
        <input type="password" value={pins.new1} placeholder={newPin} aria-label={newPin}
          inputMode="numeric" maxLength={max} required style={{ width: 140 }} disabled={busy || !data}
          onChange={(e) => setPins({ ...pins, new1: e.target.value })} />
        <input type="password" value={pins.new2} placeholder={T.repeat} aria-label={T.repeat}
          inputMode="numeric" maxLength={max} required style={{ width: 140 }} disabled={busy || !data}
          onChange={(e) => setPins({ ...pins, new2: e.target.value })} />
        <button disabled={busy || !data}>{T.change}</button>
      </form>

      <h2><Icon name="users" /> {T.usersTitle}</h2>
      {/* учётки правятся только с ПК программы (`auth.LOCAL_ONLY`): из
          сети — список без форм и слова сервера вместо кнопок, которые упадут */}
      <Notice n={data?.remote} />
      <table className="set">
        <thead><tr><th style={{ width: 220 }}>{T.cols.person}</th><th>{T.cols.access}</th><th /></tr></thead>
        <tbody>
          {data?.users.map((u) => (
            <UserRowForm key={u.id} user={u} data={data} busy={busy} locked={Boolean(data.remote)}
              onSave={saveUser} onDirty={onDirty} onRemove={() => removeUser(u)} />
          ))}
        </tbody>
      </table>
      {!data?.remote && <form className="add" onSubmit={(e) => { e.preventDefault(); void saveUser({ ...fresh, name: freshName }).then((yes) => { if (yes) setFresh(NEW_USER) }) }}>
        <select value={fresh.doctor_id} aria-label="medic" disabled={busy || !data}
          onChange={(e) => setFresh({ ...fresh, doctor_id: e.target.value })}>
          <option value="">{T.noDoctor}</option>
          {data?.doctors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
        <input value={freshName} placeholder={T.addName} aria-label={T.addName} maxLength={60} required
          style={{ width: 200 }} disabled={busy || !data || doctor !== undefined}
          onChange={(e) => setFresh({ ...fresh, name: e.target.value })} />
        <select value={fresh.role} aria-label="rol" disabled={busy || !data}
          onChange={(e) => setFresh({ ...fresh, role: e.target.value })}>
          {Object.entries(data?.roles ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input type="password" value={fresh.pin} inputMode="numeric" maxLength={max} required
          placeholder={range(T.addPin)}
          aria-label={range(T.addPin)}
          style={{ width: 150 }} disabled={busy || !data} onChange={(e) => setFresh({ ...fresh, pin: e.target.value })} />
        <button disabled={busy || !data}>{T.add}</button>
      </form>}
      <p className="hint">
        {T.hint}<b>Director</b>{T.hintRoles}<b>Recepție</b> și <b>Medic</b>{T.hintRest}<b>director</b>{T.hintDirector}
      </p>
      {data?.clinic_by && <ClinicByBlock c={data.clinic_by} busy={busy} onChoose={chooseClinicBy} />}
      {data?.changes && <ChangesBlock c={data.changes} />}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}

type UserAccess = Pick<UserRow, 'role' | 'doctor_id'>

interface RowProps {
  user: UserRow
  data: SecurityData
  busy: boolean
  /** Открыто не с ПК программы: строка только читается. */
  locked: boolean
  onSave: (form: UserForm) => Promise<boolean>
  onDirty: (id: string, on: boolean) => void
  onRemove: () => void
}

/** Строка сотрудника: роль, врач, новый PIN (не обязателен) и сохранение. */
function UserRowForm({ user, data, busy, locked, onSave, onDirty, onRemove }: RowProps) {
  /* только правка поверх свежей строки: `base` — роль и врач, какими их видели, начиная правку */
  const [draft, setDraft] = useState<{ base: UserAccess; form: UserAccess & { pin: string } } | null>(null)
  const base = draft?.base ?? { role: user.role, doctor_id: user.doctor_id }
  const form = draft?.form ?? { ...base, pin: '' }
  const set = (patch: Partial<typeof form>) => setDraft({ base, form: { ...form, ...patch } })
  const { pin, ...access } = form
  const t = touched(base, access)
  const dirty = isTouched(t) || pin !== ''
  useEffect(() => {
    onDirty(user.id, dirty)
    return () => onDirty(user.id, false)
  }, [onDirty, user.id, dirty])
  const save = async () => {
    if (await onSave({ uid: user.id, ...t.now, ...(pin ? { pin } : {}), was: t.was })) setDraft(null)
  }
  return (
    <tr>
      <td>
        <b>{user.name}</b><br />
        <small className="dp-muted">{T.idLabel}{user.id}</small><br />
        <small className="dp-muted">{T.lastLogin}{user.last_login || '—'}</small>
      </td>
      {locked ? <><td>{data.roles[user.role] ?? user.role}</td><td /></> : <><td>
        <form className="dp-user-row" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <select value={form.role} aria-label={`rol ${user.id}`} disabled={busy}
            onChange={(e) => set({ role: e.target.value })}>
            {Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select value={form.doctor_id} aria-label={`medic ${user.id}`} disabled={busy}
            onChange={(e) => set({ doctor_id: e.target.value })}>
            <option value="">{T.noDoctor}</option>
            {data.doctors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <input type="password" value={form.pin} placeholder={T.pinOptional} aria-label={`PIN ${user.id}`}
            inputMode="numeric" maxLength={data.pin.max} style={{ width: 150 }} disabled={busy}
            onChange={(e) => set({ pin: e.target.value })} />
          <button disabled={busy}>{T.save}</button>
        </form>
      </td>
      <td>
        <button type="button" className="rowdel" disabled={busy} onClick={onRemove}>{T.remove}</button>
      </td></>}
    </tr>
  )
}

interface ClinicByProps {
  c: ClinicBy
  busy: boolean
  onChoose: (value: string) => void
}

/** Выбор директора «Setările clinicii le schimbă»: варианты и оба перечня — с сервера,
 *  из таблицы прав плиток; из сети — только чтение, словами сервера. */
function ClinicByBlock({ c, busy, onChoose }: ClinicByProps) {
  return (
    <>
      <h2><Icon name="set" /> {T.rightsTitle}</h2>
      <table className="set">
        <tbody>
          <tr>
            <th style={{ width: 220 }}>{c.title}</th>
            <td>
              <div className="dp-upd-who" role="radiogroup" aria-label={c.title}>
                {c.options.map((o) => (
                  <label key={o.value}>
                    <input type="radio" name="dp-clinic-by" value={o.value} checked={c.value === o.value}
                      disabled={busy || !!c.remote}
                      onChange={() => { if (c.value !== o.value) onChoose(o.value) }} />
                    {' '}{o.label}
                  </label>
                ))}
              </div>
              <span className="dp-hs-sub">{T.opens}{c.opens.join(', ')}.</span><br />
              <span className="dp-hs-sub">{T.stays}{c.stays.join(', ')}. {c.note}</span>
              {c.remote && <><br /><NoticeInline n={c.remote} /></>}
            </td>
          </tr>
        </tbody>
      </table>
    </>
  )
}

/** «Modificări în setări» — правки профиля и выборы директора: в «Activitate recentă» они
 *  тонут среди событий всей клиники. Только чтение; ответ любой команды экрана несёт
 *  свежий список, поэтому выбор выше появляется в нём сразу. */
function ChangesBlock({ c }: { c: SettingsChanges }) {
  return (
    <>
      <h2><Icon name="clock" /> {T.changesTitle}</h2>
      <p className="hint">{roCount(c.days, T.changesSub)}</p>
      {c.rows.length === 0 ? <p className="dp-muted">{roCount(c.days, T.changesNone)}</p> : (
        <table className="set">
          <thead>
            <tr>
              <th style={{ width: 130 }}>{T.changesCols.at}</th>
              <th style={{ width: 170 }}>{T.changesCols.who}</th>
              <th>{T.changesCols.text}</th>
            </tr>
          </thead>
          <tbody>
            {c.rows.map((r) => (
              <tr key={r.id}><td>{r.at}</td><td>{r.who}</td><td>{r.text}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {c.cut && <p className="hint">{roCount(c.rows.length, T.changesCut)}</p>}
    </>
  )
}
