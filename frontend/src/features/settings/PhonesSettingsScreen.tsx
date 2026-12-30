import { useCallback, useEffect, useState } from 'react'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Notice, type ServerNotice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { CopyStop, CopySwitch } from './CopySwitch'
import { PhoneLinkDialog } from './PhoneLinkDialog'
import { copyReady, hasPhone, IN_ACCOUNT, isOff, phonesApi, type PhonePerson, type PhoneRow, type PhonesData } from './phones'

const T = {
  title: 'Acces de pe telefon',
  sub: 'programările și fișele pe telefoanele echipei',
  who: 'Cine intră de pe telefon',
  places: '{n} din {max} persoane',
  counted: 'Se numără oamenii, nu telefoanele.',
  none: 'Niciun telefon legat.',
  add: 'Leagă un telefon',
  linked: 'legat la {d}',
  over: 'nu deschide nimic: abonamentul permite mai puține persoane',
  staff: 'nu se poate folosi acum',
  offWait: 'oprit · se oprește pe server când revine internetul',
  offPaid: 'oprit · pe server ajunge după plata abonamentului',
  readonly: 'Programul este în regim de citire: aici puteți doar opri accesul și copia. Pe server schimbările ajung după plata abonamentului.',
  off: 'oprit la {d}. Datele se șterg de pe el când se deschide cu internet.',
  relink: 'trebuie legat din nou',
  remove: 'Oprește telefonul',
  removeAsk: 'Opriți telefonul „{t}”? Nu mai deschide nimic{k}.',
  person: 'Oprește accesul',
  personAsk: 'Opriți accesul pentru {n}? Telefoanele acestei persoane nu mai deschid nimic{k}.',
  keysToo: ', iar programul schimbă cheile copiei',
  lost: 'Pierdut sau furat',
  lostAsk: 'Schimbați cheile copiei? Telefonul „{t}” nu va mai putea deschide nimic din ce se trimite de acum.',
  lostOk: 'Schimbă cheile',
  all: 'Oprește toate telefoanele',
  allAsk: 'Opriți toate telefoanele? Datele se șterg de pe ele când se deschid cu internet, iar ce nu s-a trimis încă se pierde. '
    + 'Fiecare telefon se leagă din nou.',
  limit: '{n} a descărcat astăzi neobișnuit de multe fișe pe telefon. Descărcarea s-a oprit până mâine.',
  choose: 'Abonamentul permite acum {max} persoane. Alegeți cine rămâne până la {d}; după aceea rămâne doar accesul directorilor.',
  stays: 'rămâne',
  save: 'Salvează',
  hint: 'Ați pierdut telefonul sau a plecat un angajat? Opriți accesul aici, imediat, sau din contul clinicii, fila „Telefon”.',
  here: 'Mută pe acest calculator',
  hereAsk: 'Mutați copia pe acest calculator? Celălalt calculator nu o va mai trimite. Telefoanele se leagă din nou.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

const FAST_MS = 3000
const SLOW_MS = 20_000

/** Строка о телефоне словами. */
function mark(p: PhoneRow, readonly: boolean): string {
  switch (p.state) {
    case 'on': return T.linked.replace('{d}', p.linked)
    case 'over': return T.over
    case 'staff': return T.staff
    case 'relink': return T.relink
    case 'off_wait': return readonly ? T.offPaid : T.offWait
    case 'off': return T.off.replace('{d}', p.off)
  }
}

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join('')

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadPhonesSettings: RouteLoad<PhonesData> = (signal) => phonesApi.list(signal)

/** «Acces de pe telefon»: копия на сервере, люди и их телефоны. */
export function PhonesSettingsScreen({ navigate = defaultNavigate }: { navigate?: (url: string) => void }) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<PhonesData>(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [refusal, setRefusal] = useState<ServerNotice | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  /** Кого директор отметил остаться; `null` — ещё не трогали, стоит выбор программы. */
  const [keep, setKeep] = useState<string[] | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  const data = state.status === 'ready' ? state.data : null
  const moving = data !== null && (data.copy.stare === 'prima' || data.copy.stare === 'se_sterge' || data.copy.stare === 'ramane')

  /* пока едет действие, не спрашивать: опоздавший ответ положил бы прежнее состояние поверх нового */
  useEffect(() => {
    if (!data || busy || adding) return
    const ctl = new AbortController()
    const timer = window.setTimeout(() => {
      phonesApi.list(ctl.signal).then((r) => { if (!ctl.signal.aborted) replace(r.data) }, (e: unknown) => {
        if (!ctl.signal.aborted && !leaveIfSignedOut(asApiError(e))) replace({ ...data })
      })
    }, moving ? FAST_MS : SLOW_MS)
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [data, busy, adding, moving, replace, leaveIfSignedOut])

  const done = useCallback((r: ApiResult<PhonesData>) => {
    replace(r.data)
    setRefusal(null)
    setToast({ tone: r.tone, text: r.text })
  }, [replace])

  async function run(go: () => Promise<ApiResult<PhonesData>>): Promise<boolean> {
    setBusy(true)
    try {
      done(await go())
      return true
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return false
      if (IN_ACCOUNT.includes(err.code)) setRefusal({ code: err.code, tone: 'warn', text: err.text })
      else setToast({ tone: 'err', text: err.text || T.offline })
      return false
    } finally {
      setBusy(false)
    }
  }

  async function sure(text: string, ok: string, go: () => Promise<ApiResult<PhonesData>>) {
    if (await ask({ text, ok, danger: true })) await run(go)
  }

  async function takeHere() {
    if (!await ask({ text: T.hereAsk, ok: T.here })) return
    await run(async () => {
      const said = await phonesApi.here()
      return { ...said, data: (await phonesApi.list()).data }
    })
  }

  if (state.status === 'leaving') return null
  const head = <h2><Icon name="phone" /> {T.title}</h2>
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        {head}
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }
  if (!data) return <section className="dp-react-root" aria-busy="true">{head}<p className="hint">{T.sub}</p></section>

  const remote = data.remote !== null
  const locked = busy || remote || data.elsewhere !== null
  /** В режиме чтения открыты только отключения. */
  const closed = locked || data.readonly
  const keysToo = data.readonly ? '' : T.keysToo
  const shown = data.people.filter((p) => p.phones.length > 0)
  const chosen = keep ?? data.people.filter((p) => p.ramane && p.role !== 'director' && hasPhone(p)).map((p) => p.om)

  const phone = (p: PhoneRow, whose = '') => (
    <div key={p.id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '6px 0' }}>
      <Icon name={isOff(p) ? 'phone-off' : 'mobile'} />
      <span style={{ flex: '1 1 auto', minWidth: 0, opacity: isOff(p) ? 0.7 : 1 }}>
        {p.label}{whose && <> · {whose}</>}<br /><small className="dp-muted" data-state={p.state}>{mark(p, data.readonly)}</small>
      </span>
      {!remote && (isOff(p) ? (
        <button type="button" className="dp-btn ghost" style={{ width: 'auto' }} disabled={busy} aria-label={`${T.lost}: ${p.label}`}
          onClick={() => { void sure(T.lostAsk.replace('{t}', p.label), T.lostOk, () => phonesApi.lost(p.id)) }}>{T.lost}</button>
      ) : (
        <button type="button" className="dp-btn" style={{ width: 'auto' }} disabled={busy} aria-label={`${T.remove}: ${p.label}`}
          onClick={() => { void sure(T.removeAsk.replace('{t}', p.label).replace('{k}', keysToo), T.remove, () => phonesApi.off(p.id)) }}>{T.remove}</button>
      ))}
    </div>
  )

  const person = (p: PhonePerson) => (
    <div key={p.uid} role="group" aria-label={p.name} style={{ borderTop: '1px solid var(--line)', padding: '12px 0 6px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <span className="avatar" aria-hidden="true" style={{ background: 'var(--teal-soft)', color: 'var(--teal-d)' }}>{initials(p.name)}</span>
        <span style={{ flex: '1 1 auto', minWidth: 0 }}>
          <b>{p.name}</b><br /><small className="dp-muted">{p.role_label.toLowerCase()} · {p.sees}</small>
        </span>
        {data.until && hasPhone(p) && (
          <label className="dp-check">
            <input type="checkbox" aria-label={`${T.stays}: ${p.name}`} disabled={closed || p.role === 'director'}
              checked={p.role === 'director' || chosen.includes(p.om)}
              onChange={(e) => setKeep(e.target.checked ? [...chosen, p.om] : chosen.filter((x) => x !== p.om))} /> {T.stays}
          </label>
        )}
        {!remote && hasPhone(p) && (
          <button type="button" className="dp-btn" style={{ width: 'auto' }} disabled={busy} aria-label={`${T.person}: ${p.name}`}
            onClick={() => { void sure(T.personAsk.replace('{n}', p.name).replace('{k}', keysToo), T.person, () => phonesApi.personOff(p.om)) }}>{T.person}</button>
        )}
      </div>
      {p.limita && <div className="banner warn" role="status" style={{ margin: '10px 0 0' }}>{T.limit.replace('{n}', p.name)}</div>}
      <div style={{ paddingLeft: 64 }}>{p.phones.map((t) => phone(t))}</div>
    </div>
  )

  return (
    <section className="dp-react-root" aria-busy={busy}>
      {head}
      <p className="hint">{T.sub}</p>
      <Notice n={data.remote} />
      <Notice n={data.elsewhere} />
      {data.readonly && <div className="banner warn" role="status">{T.readonly}</div>}
      {data.elsewhere && !remote && (
        <p className="dp-actions"><button type="button" className="savebtn" disabled={busy || data.readonly} onClick={() => { void takeHere() }}>{T.here}</button></p>
      )}
      <CopySwitch copy={data.copy} locked={locked} readonly={data.readonly} refusal={refusal} account={data.account}
        onSwitch={(on) => { void run(() => phonesApi.copy(on)) }}
        onCheck={() => { void run(() => phonesApi.check()) }}
        onKeys={() => { void run(() => phonesApi.keys()) }} />

      <div className="pcard dp-bk-top">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 12 }}>
          <span style={{ flex: '1 1 260px' }}>
            <b>{T.who} · {T.places.replace('{n}', String(data.n)).replace('{max}', String(data.max))}</b>
            <br /><small className="dp-muted">{T.counted}</small>
          </span>
          {!remote && (
            <button type="button" className="dp-btn pri" style={{ width: 'auto' }} disabled={closed || !copyReady(data.copy)} onClick={() => setAdding(true)}>
              <Icon name="plus" /> {T.add}
            </button>
          )}
        </div>
        {data.until && (
          <div className="banner warn" role="status">{T.choose.replace('{max}', String(data.max)).replace('{d}', data.until)}</div>
        )}
        {shown.length === 0 && data.others.length === 0 && <p className="dp-muted">{T.none}</p>}
        {shown.map(person)}
        {data.others.length > 0 && (
          <div style={{ borderTop: '1px solid var(--line)', paddingTop: 6 }}>{data.others.map((p) => phone(p, p.name))}</div>
        )}
        {data.until && !remote && (
          <p className="dp-actions">
            <button type="button" className="savebtn" disabled={closed || keep === null}
              onClick={() => { void run(() => phonesApi.keep(chosen)).then((ok) => { if (ok) setKeep(null) }) }}>{T.save}</button>
          </p>
        )}
        <p className="hint">{T.hint}</p>
        {!remote && data.n > 0 && (
          <button type="button" className="dp-btn" style={{ width: 'auto', color: 'var(--red-t)' }} disabled={busy} onClick={() => { void sure(T.allAsk, T.all, () => phonesApi.allOff()) }}>{T.all}</button>
        )}
      </div>

      {(data.copy.on || data.copy.left) && !remote && <CopyStop locked={locked} readonly={data.readonly} onStop={() => { void run(() => phonesApi.copy(false)) }} />}
      {adding && (
        <PhoneLinkDialog data={data} onDone={done} onClose={() => setAdding(false)} onSignedOut={leaveIfSignedOut} />
      )}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
