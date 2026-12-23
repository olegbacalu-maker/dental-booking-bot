import { useCallback, useState, type FormEvent } from 'react'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { useAskOnLeave } from '../../hooks/useAskOnLeave'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { isTouched, touched } from '../../utils/touched'
import { settings, type DayHours, type HoursData } from './settings'

const T = {
  title: 'Program de lucru',
  cols: ['Ziua', 'Închis', 'De la', 'Până la', 'Pauză de la', 'Pauză până la'],
  closed: 'închis',
  hint:
    'Pauza (ex. prânz 13:00–14:00) dispare din calendarul zilei și din registru. ' +
    '«—» = fără pauză. Medicul își poate îngusta orele în fișa lui, dar nu le poate lărgi ' +
    'peste programul clinicii.',
  save: 'Salvează programul',
  offline: 'Programul nu răspunde. Reîncercați.',
  breakEnd: '{day}: alegeți și ora de sfârșit a pauzei',
  breakStart: '{day}: alegeți și ora de început a pauzei',
  unsaved: 'Programul de lucru are modificări nesalvate.',
} as const

/** Строка редактора: закрытый день помнит 9–18. */
interface Row {
  closed: boolean
  f: number
  t: number
  bf: number | null
  bt: number | null
}

function rowsOf(d: HoursData): Record<string, Row> {
  const out: Record<string, Row> = {}
  for (const { key } of d.days) {
    const h = d.hours[key] ?? null
    out[key] = h === null
      ? { closed: true, f: 9, t: 18, bf: null, bt: null }
      : { closed: false, f: h[0], t: h[1], bf: h.length === 4 ? h[2] : null, bt: h.length === 4 ? h[3] : null }
  }
  return out
}

/** Задан один край паузы: в теле запроса места ему нет, и пауза пропала бы молча. Один край прежней паузы
 *  стёрт, второй не тронут — её снимают. */
function halfBreak(r: Row, old: Row): boolean {
  if (r.closed || (r.bf === null) === (r.bt === null)) return false
  return old.bf === null || (r.bf ?? old.bf) !== old.bf || (r.bt ?? old.bt) !== old.bt
}

function payloadOf(rows: Record<string, Row>): Record<string, DayHours> {
  const out: Record<string, DayHours> = {}
  for (const [k, r] of Object.entries(rows)) {
    if (r.closed) out[k] = null
    else if (r.bf !== null && r.bt !== null) out[k] = [r.f, r.t, r.bf, r.bt]
    else out[k] = [r.f, r.t]
  }
  return out
}

function range(from: number, to: number): number[] {
  const out: number[] = []
  for (let h = from; h <= to; h += 1) out.push(h)
  return out
}

interface Props {
  navigate?: (url: string) => void
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadHoursSettings: RouteLoad<HoursData> = (signal) => settings.hours(signal)

export function HoursSettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<HoursData>(navigate)
  const [draft, setDraft] = useState<{ base: Record<string, Row>; rows: Record<string, Row> } | null>(null)
  const [saving, setSaving] = useState(false)
  const [half, setHalf] = useState(false)
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])

  const data = state.status === 'ready' ? state.data : null
  const base = draft?.base ?? (data ? rowsOf(data) : null)
  const table = draft?.rows ?? base
  useAskOnLeave(base && table && isTouched(touched(base, table)) ? T.unsaved : null)
  const set = (key: string, patch: Partial<Row>) =>
    setDraft({ base: base ?? {}, rows: { ...(table ?? {}), [key]: { ...(table?.[key] as Row), ...patch } } })

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!table || !base || !data) return
    const day = data.days.find(({ key }) => halfBreak(table[key] as Row, base[key] as Row))
    setHalf(day !== undefined)
    if (day) {
      const text = (table[day.key] as Row).bf === null ? T.breakStart : T.breakEnd
      setToast({ tone: 'err', text: text.replace('{day}', day.label) })
      return
    }
    const t = touched(payloadOf(base), payloadOf(table))
    setSaving(true)
    try {
      const r = await settings.hoursSave(t.now as Record<string, DayHours>, t.was as Record<string, DayHours>)
      replace(r.data)
      setDraft(null)
      setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      const apiErr = asApiError(err)
      if (leaveIfSignedOut(apiErr)) return
      setToast({ tone: 'err', text: apiErr.text || T.offline })
    } finally {
      setSaving(false)
    }
  }

  if (state.status === 'leaving') return null
  const head = <h2><Icon name="clock" /> {T.title}</h2>
  if (state.status === 'failed') {
    return <section className="dp-react-root">{head}<LoadFailed error={state.error} onRetry={retry} /></section>
  }

  const min = data?.range.min ?? 7
  const max = data?.range.max ?? 21
  const opt = (h: number) => <option key={h} value={h}>{h}:00</option>

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      {head}
      <form onSubmit={onSubmit}>
        <table className="set">
          <thead><tr>{T.cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {data && table && data.days.map(({ key, label }) => {
              const r = table[key] as Row
              const dis = saving || r.closed
              const lacks = half && halfBreak(r, base?.[key] as Row)
              return (
                <tr key={key}>
                  <td>{label}</td>
                  <td>
                    <label>
                      <input type="checkbox" checked={r.closed} disabled={saving}
                        onChange={(e) => set(key, { closed: e.target.checked })} />{' '}
                      {T.closed}
                    </label>
                  </td>
                  <td>
                    <select aria-label={`${label}: ${T.cols[2]}`} value={r.f} disabled={dis}
                      onChange={(e) => set(key, { f: Number(e.target.value) })}>
                      {range(min, max).map(opt)}
                    </select>
                  </td>
                  <td>
                    <select aria-label={`${label}: ${T.cols[3]}`} value={r.t} disabled={dis}
                      onChange={(e) => set(key, { t: Number(e.target.value) })}>
                      {range(min + 1, max).map(opt)}
                    </select>
                  </td>
                  <td>
                    <select aria-label={`${label}: ${T.cols[4]}`} value={r.bf ?? ''} disabled={dis}
                      aria-invalid={(lacks && r.bf === null) || undefined}
                      onChange={(e) => set(key, { bf: e.target.value === '' ? null : Number(e.target.value) })}>
                      <option value="">—</option>
                      {range(min, max).map(opt)}
                    </select>
                  </td>
                  <td>
                    <select aria-label={`${label}: ${T.cols[5]}`} value={r.bt ?? ''} disabled={dis}
                      aria-invalid={(lacks && r.bt === null) || undefined}
                      onChange={(e) => set(key, { bt: e.target.value === '' ? null : Number(e.target.value) })}>
                      <option value="">—</option>
                      {range(min, max).map(opt)}
                    </select>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <p className="hint">{T.hint}</p>
        <button className="savebtn" disabled={saving || data === null}>
          <Icon name="save" /> {T.save}
        </button>
      </form>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
