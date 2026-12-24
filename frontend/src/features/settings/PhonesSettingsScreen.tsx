import { useCallback, useState } from 'react'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Notice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError, type ApiResult } from '../../services/api'
import { PhoneLinkDialog } from './PhoneLinkDialog'
import { phonesApi, type PhoneRow, type PhonesData } from './phones'

const T = {
  title: 'Telefoane pentru rezervări',
  sub: 'rezervă ore în jurnalul clinicii, fără numele pacientului',
  none: 'Niciun telefon legat. Apăsați „Adaugă un telefon” și țineți telefonul lângă calculator.',
  add: 'Adaugă un telefon',
  linked: 'legat la {d}',
  used: 'ultima rezervare: {d}',
  only: 'doar rezervări',
  over: 'nu poate rezerva: abonamentul permite mai puține telefoane',
  staff: 'nu poate rezerva: disponibil în Plus și Premium',
  offWait: 'scos · se oprește pe server când revine internetul',
  off: 'scos la {d}',
  relink: 'trebuie legat din nou',
  remove: 'Scoate telefonul',
  removeAsk: 'Scoateți telefonul „{t}”? Nu va mai putea rezerva ore. Rezervările făcute rămân în jurnal.',
  lost: 'Ați pierdut telefonul? Scoateți-l de aici și deconectați-l și din contul clinicii, fila „Telefon”.',
  staffGone: 'Telefoanele recepției nu mai pot rezerva ore: această funcție face parte din DentPilot Plus și Premium. '
    + 'Rezervările făcute rămân în jurnal.',
  here: 'Acest calculator le primește',
  hereAsk: 'Mutați aici primirea cererilor și a rezervărilor? Celălalt calculator nu le va mai primi, '
    + 'iar telefoanele trebuie legate din nou.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

/** Метка строки: рабочая — пусто. */
function mark(p: PhoneRow): string {
  switch (p.state) {
    case 'on': return ''
    case 'over': return T.over
    case 'staff': return T.staff
    case 'relink': return T.relink
    case 'off_wait': return T.offWait
    case 'off': return T.off.replace('{d}', p.off)
  }
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadPhonesSettings: RouteLoad<PhonesData> = (signal) => phonesApi.list(signal)

/** Телефоны, с которых бронируют часы: кто может, список, подключение. */
export function PhonesSettingsScreen({ navigate = defaultNavigate }: { navigate?: (url: string) => void }) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<PhonesData>(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const closeToast = useCallback(() => setToast(null), [])

  function done(r: ApiResult<PhonesData>) {
    replace(r.data)
    setToast({ tone: r.tone, text: r.text })
  }

  async function run(go: () => Promise<ApiResult<PhonesData>>) {
    setBusy(true)
    try {
      done(await go())
    } catch (e) {
      const err = asApiError(e)
      if (!leaveIfSignedOut(err)) setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  async function remove(p: PhoneRow) {
    if (await ask({ text: T.removeAsk.replace('{t}', p.label), ok: T.remove, danger: true })) await run(() => phonesApi.off(p.id))
  }

  async function takeHere() {
    if (!await ask({ text: T.hereAsk, ok: T.here })) return
    await run(async () => {
      const said = await phonesApi.here()
      return { ...said, data: (await phonesApi.list()).data }
    })
  }

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <h2><Icon name="phone" /> {T.title}</h2>
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }
  const data = state.status === 'ready' ? state.data : null
  const locked = busy || !data || data.remote !== null

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      <h2><Icon name="phone" /> {T.title}</h2>
      <p className="hint">{T.sub}</p>
      <Notice n={data?.remote} />
      <Notice n={data?.elsewhere} />
      {data?.elsewhere && !data.remote && (
        <p className="dp-actions"><button type="button" className="savebtn" disabled={busy} onClick={() => { void takeHere() }}>{T.here}</button></p>
      )}
      {data?.phones.some((p) => p.state === 'staff') && <div className="banner warn" role="status">{T.staffGone}</div>}
      {data && (
        <table className="set">
          <tbody>
            <tr>
              <th style={{ width: 220 }}>{data.rez_by.title}</th>
              <td>
                <div className="dp-upd-who" role="radiogroup" aria-label={data.rez_by.title}>
                  {data.rez_by.options.map((o) => (
                    <label key={o.value}>
                      <input type="radio" name="dp-rez-by" value={o.value} checked={data.rez_by.value === o.value} disabled={locked}
                        onChange={() => { void run(() => phonesApi.rezBy(o.value)) }} />
                      {' '}{o.label}
                    </label>
                  ))}
                </div>
                {!data.staff && <span className="dp-hs-sub">{data.staff_note}</span>}
              </td>
            </tr>
          </tbody>
        </table>
      )}
      {data && data.phones.length === 0 && <p className="dp-muted">{T.none}</p>}
      {data && data.phones.length > 0 && (
        <table className="set">
          <tbody>
            {data.phones.map((p) => (
              <tr key={p.id}>
                <td>
                  <b>{p.label}</b> · {p.name} · {T.linked.replace('{d}', p.linked)}
                  {p.role !== 'director' && <> · {T.only}</>}
                  {p.used && <><br /><small className="dp-muted">{T.used.replace('{d}', p.used)}</small></>}
                  {mark(p) && <><br /><small className="dp-muted" data-state={p.state}>{mark(p)}</small></>}
                </td>
                <td style={{ textAlign: 'right' }}>
                  {!data.remote && p.state !== 'off' && p.state !== 'off_wait' && (
                    <button type="button" className="rowdel" disabled={busy} aria-label={`${T.remove}: ${p.label}`}
                      onClick={() => { void remove(p) }}>{T.remove}</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!data?.remote && (
        <p className="dp-actions">
          <button type="button" className="savebtn" disabled={locked || !data?.on || data.elsewhere !== null} onClick={() => setAdding(true)}>
            <Icon name="plus" /> {T.add}
          </button>
        </p>
      )}
      <p className="hint">{T.lost}</p>
      {adding && data && (
        <PhoneLinkDialog data={data} onDone={done} onClose={() => setAdding(false)} onSignedOut={leaveIfSignedOut} />
      )}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
