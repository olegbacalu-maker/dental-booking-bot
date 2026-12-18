import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { SideMenu, type SideItem } from '../../components/SideMenu'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { queryParam, useRouteLoad, type ScreenData } from '../../hooks/useRouteLoad'
import { api } from '../../services/api'
import { roCount } from '../../utils/plural'
import { useLabHost } from './host'
import { COMENZI, isOpen, labApi, money, type Filter, type ListData } from './lab'
import { Appt, Due, RowActs, StatusPill, teethText, UrgentTag } from './parts'

const FILTERS: [Filter, string, SideItem<Filter>['icon']][] = [
  ['lucru', 'În lucru', 'flask'], ['intarziate', 'Întârziate', 'sos'], ['vizita', 'Programare fără lucrare', 'cal'],
  ['ridicat', 'De ridicat', 'door'], ['primite', 'Primite / la probă', 'tooth'], ['finalizate', 'Finalizate', 'check'],
  ['anulate', 'Anulate', 'ban'], ['toate', 'Toate', 'clipboard'],
]
const isFilter = (s: string | null): s is Filter => FILTERS.some(([k]) => k === s)
const RED: Filter[] = ['intarziate', 'vizita']

/** Фильтр, лаборатория и поиск — из адреса; один разбор на загрузчик и экран. */
function listQuery(q: URLSearchParams): { f: Filter; lab: number; q: string } {
  const f = queryParam(q, 'f')
  return { f: isFilter(f) ? f : 'lucru', lab: Number(queryParam(q, 'lab')) || 0, q: queryParam(q, 'q') }
}

/** Список грузит роутер: экран встаёт одним кадром с таблицей и счётчиками меню, смена фильтра держит прежний. */
export const loadLabList: ScreenData = (signal, _params, q) => labApi.list(listQuery(q), signal)

/** Общий список заказов клиники: что у техника, что опаздывает, что забирать, у кого визит без работы. */
export function LabListScreen({ navigate = defaultNavigate }: { navigate?: (url: string) => void }) {
  const [q, setQ] = useSearchParams()
  const { f, lab: labF, q: find } = listQuery(q)
  const [typed, setTyped] = useState(find)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [picking, setPicking] = useState(false)
  /* команды раздела состояния не возвращают: повтор держит прежний список, а не гасит меню и таблицу */
  const { state, reloading, retry } = useRouteLoad<ListData>(navigate, { keep: true })
  const host = useLabHost(retry, (text, tone) => setToast({ text, tone }), navigate)
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(q)
    if (v) p.set(k, v)
    else p.delete(k)
    setQ(p, { replace: true })
  }

  if (state.status === 'leaving') return null
  if (state.status === 'failed') return <section className="dp-react-root"><LoadFailed error={state.error} onRetry={retry} /></section>
  const data = state.status === 'ready' ? state.data : null
  const rows = data?.orders ?? []
  const withMoney = data?.can.money ?? false
  const sum = rows.reduce((s, o) => s + (o.total_bani ?? 0), 0)
  const empty = data !== null && data.counts.toate === 0

  return (
    <section className="dp-react-root rg lb" aria-busy={state.status === 'loading' || reloading || undefined}>
      <SideMenu label="Comenzi laborator" value={f} onPick={(k) => set('f', k === 'lucru' ? '' : k)}
        items={FILTERS.filter(([k]) => k !== 'anulate' || k === f || (data?.counts.anulate ?? 0) > 0)
          .map(([k, label, icon]) => ({ key: k, label, icon, count: data?.counts[k], tone: RED.includes(k) ? 'bad' : '' }))}>
      <div className="fcard rg-head lb-head">
        <b className="lb-ttl">{FILTERS.find(([k]) => k === f)![1]}</b>
        <form className="rg-tools" role="search" onSubmit={(e) => { e.preventDefault(); set('q', typed.trim()) }}>
          <input className="dp-fld lb-find" placeholder="Pacient, nr. fișei, lucrare" value={typed} onChange={(e) => setTyped(e.target.value)}
            onBlur={() => { if (typed.trim() !== find) set('q', typed.trim()) }} aria-label="Caută" />
          {(data?.labs.length ?? 0) > 1 && (
            <select className="dp-sel" value={labF} onChange={(e) => set('lab', e.target.value === '0' ? '' : e.target.value)} aria-label="Laborator">
              <option value={0}>Toate laboratoarele</option>
              {data!.labs.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          )}
          <button type="button" className="rg-btn pri" onClick={() => setPicking(true)}><Icon name="plus" /> Comandă nouă</button>
        </form>
      </div>

      {empty ? (
        <div className="fcard rg-empty">
          <span className="rg-empty-ico"><Icon name="flask" /></span>
          <b>Încă nu e nicio comandă la laborator</b>
          <p className="hint">Comanda se face din fișa pacientului, de la poziția din plan (coroană, punte, proteză, alignere):
            dinții, lucrarea și medicul se completează singure, iar fișa de comandă se tipărește pentru tehnician.
            Aici se vede apoi tot ce e la laborator, ce întârzie și ce e de ridicat.</p>
          {data.labs.length === 0 && (data.can.labs
            ? <p className="hint">Laboratoarele cu care lucrați se adaugă în <AppLink href="/admin/settings/lab">Setări › Laboratoare</AppLink>
                {' '}— sau direct în prima comandă.</p>
            : <p className="hint">Laboratoarele le adaugă recepția în Setări › Laboratoare.</p>)}
          <button type="button" className="rg-btn pri" onClick={() => setPicking(true)}><Icon name="plus" /> Prima comandă</button>
        </div>
      ) : (
        <div className="fcard rg-body">
          <div className="rg-scroll">
            <table className="rg-tbl lb-tbl">
              <thead>
                <tr><th>Pacient</th><th>Lucrarea</th><th>Termen</th>
                  <th>Programare</th><th>Stare</th>{withMoney && <th className="num">Preț lab.</th>}<th /></tr>
              </thead>
              <tbody>
                {rows.map((o) => (
                  <tr key={o.id} className={`${o.late ? 'lb-late-r' : o.visit_wait ? 'lb-warn-r' : ''}${isOpen(o) ? '' : ' lb-done-r'}`} data-st={o.status}>
                    <td className="lb-pat"><AppLink href={`/admin/patient/${o.pid}?tab=plan`}><b>{o.patient}</b></AppLink>
                      <small>nr. {o.nr}{o.doctor ? ` · ${o.doctor}` : ''}</small></td>
                    <td className="lb-work">{o.work}{o.urgent && <UrgentTag />}<small>{o.teeth.length ? `${teethText(o.teeth)} · ` : ''}{o.lab}</small></td>
                    <td><Due o={o} /></td>
                    <td><Appt a={isOpen(o) ? o.next_appt : null} warn={o.visit_wait} /></td>
                    <td><StatusPill o={o} /></td>
                    {withMoney && <td className="num">{o.total_bani != null ? money(o.total_bani) : '—'}</td>}
                    <td className="lb-act-c"><RowActs o={o} host={host} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && rows.length === 0 && <p className="hint rg-none">Nimic în acest filtru.</p>}
          {rows.length > 0 && (
            <p className="hint rg-foot"><Icon name="info" /> {roCount(rows.length, COMENZI)}
              {withMoney && sum ? ` · preț laborator ${money(sum)} MDL` : ''}. Întârziatele sunt primele.</p>
          )}
        </div>
      )}
      </SideMenu>
      {picking && <PatientPick onClose={() => setPicking(false)} onPick={(pid) => { setPicking(false); host.create(pid) }} />}
      {host.node}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={() => setToast(null)} />}
    </section>
  )
}

interface Row { id: number; name: string; phone: string }

/** «Comandă nouă» из списка: сначала пациент (поиск картотеки), позиции его плана — уже в окне заказа. */
function PatientPick({ onClose, onPick }: { onClose: () => void; onPick: (pid: number) => void }) {
  const [find, setFind] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const search = async (s: string) => {
    setFind(s)
    if (s.trim().length < 2) { setRows([]); return }
    try {
      const r = await api.get<{ rows: Row[] }>(`/patients?q=${encodeURIComponent(s.trim())}`)
      setRows(r.data.rows)
    } catch { setRows([]) }
  }
  return (
    <div className="lb-pickpane fcard" role="dialog" aria-label="Comandă nouă — alegeți pacientul">
      <div className="rg-card-h"><b>Pentru ce pacient?</b>
        <button type="button" className="rg-ib" onClick={onClose} aria-label="Închide"><Icon name="close" /></button></div>
      <input className="dp-fld" autoFocus placeholder="Numele sau telefonul pacientului" value={find}
        onChange={(e) => { void search(e.target.value) }} aria-label="Pacient" />
      <div className="rg-chips">
        {rows.slice(0, 12).map((r) => (
          <button key={r.id} type="button" className="rg-chip" onClick={() => onPick(r.id)}>{r.name} <small>{r.phone}</small></button>
        ))}
      </div>
      {find.trim().length >= 2 && rows.length === 0 && <small className="hint">Niciun pacient găsit.</small>}
    </div>
  )
}
