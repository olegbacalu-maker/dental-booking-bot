import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { defaultNavigate } from '../../hooks/useLoad'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { roCount } from '../../utils/plural'
import { earlierApi, type PlacesKind, type PlacesList, type PlacesRow } from './waitlist'

/* «Locuri eliberate» — свой экран для всех тарифов (у Basic модуля SMS нет, врачу экран SMS
   закрыт), не пунктом меню: ссылкой из раздела главной и с экрана «SMS pacienți». Места за период с исходами и
   переносы на них — «Mutări». Директор и регистратура видят всё, врач — свои места
   (режет сервер). Отбор — адресом: F5 и «Înapoi» возвращают тот же вид; загрузчик
   маршрута перечитывает список. Экран не живой поверхности: исходы и так меняются
   только записями мест. */
const T = {
  title: 'Locuri eliberate',
  lead: 'Locurile care s-au eliberat la medici când un pacient voia să vină mai devreme, și ce s-a întâmplat cu ele.',
  kinds: { all: 'Toate', won: 'Mutate', open: 'Neocupate' } as Record<PlacesKind, string>,
  days: { 7: '7 zile', 30: '30 de zile', 90: '90 de zile' } as Record<number, string>,
  doctorAll: 'Toți medicii',
  cols: ['Locul eliberat', 'Ce s-a întâmplat', 'Pacient', 'Cine a mutat', 'Jurnal'],
  total: 'locuri eliberate cu doritori',
  word: { filled: 'mutate', open: 'deschise', taken: 'ocupate manual', passed: 'au trecut',
    dropped: 'închise de recepție' },
  wantOpen: { one: '{n} pacient vrea mai devreme', few: '{n} pacienți vor mai devreme',
    many: '{n} de pacienți vor mai devreme' },
  queue: 'rândul este în „La recepție”',
  taken: 'locul a fost dat altui pacient',
  passed: 'nimeni nu a fost mutat',
  dropped: 'Nu mai arăta',
  from: 'de pe',
  want: { one: 'era {n} doritor', few: 'erau {n} doritori', many: 'erau {n} de doritori' },
  open: 'Deschide ziua',
  empty: 'Niciun loc eliberat în această perioadă.',
  emptyHint: 'Un loc apare aici când se anulează sau se mută o vizită la un medic, iar un pacient al '
    + 'aceluiași medic are bifa „Vrea mai devreme”.',
  keep: 'Lista păstrează ultimele {n} de zile. Fiecare mutare rămâne și în istoricul pacientului.',
  min: 'min',
} as const

const DAYS = [7, 30, 90] as const
const KINDS: PlacesKind[] = ['all', 'won', 'open']

export const loadPlaces: RouteLoad<PlacesList> = (signal, _p, q) => {
  const d = Number(queryParam(q, 'days'))
  const k = queryParam(q, 'kind') as PlacesKind
  return earlierApi.list(DAYS.includes(d as 7) ? d : 30, queryParam(q, 'doctor'),
    KINDS.includes(k) ? k : 'all', signal)
}

function url(days: number, doctor: string, kind: PlacesKind): string {
  const q = new URLSearchParams({ days: String(days), kind })
  if (doctor) q.set('doctor', doctor)
  return `/admin/locuri?${q.toString()}`
}

export function PlacesScreen({ navigate = defaultNavigate }: { navigate?: (url: string) => void }) {
  const { state, retry } = useRouteLoad<PlacesList>(navigate)
  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return <section className="dp-react-root"><LoadFailed error={state.error} onRetry={retry} /></section>
  }
  if (state.status === 'loading') {
    return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  }
  const d = state.data
  const total = d.rows.length
  return (
    <section className="dp-react-root dp-places-scr">
      <div className="dp-pls-sum">
        <span className="dp-pls-chip"><b>{total}</b> {T.total}</span>
        {(['filled', 'open', 'taken', 'passed', 'dropped'] as const).filter((s) => d.sums[s]).map((s) => (
          <span key={s} className="dp-pls-chip"><b>{d.sums[s]}</b> {T.word[s]}</span>
        ))}
      </div>
      <div className="dp-pls-bar">
        <span className="dp-pls-tabs" role="group" aria-label={T.title}>
          {KINDS.map((k) => (
            <AppLink key={k} className={d.kind === k ? 'on' : ''} aria-current={d.kind === k || undefined}
              href={url(d.days, d.doctor, k)}>{T.kinds[k]}</AppLink>
          ))}
        </span>
        <select aria-label="Perioada" value={d.days}
          onChange={(e) => navigate(url(Number(e.target.value), d.doctor, d.kind))}>
          {DAYS.map((n) => <option key={n} value={n}>{T.days[n]}</option>)}
        </select>
        {d.doctors.length > 1 && (
          <select aria-label={T.doctorAll} value={d.doctor}
            onChange={(e) => navigate(url(d.days, e.target.value, d.kind))}>
            <option value="">{T.doctorAll}</option>
            {d.doctors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        )}
      </div>
      {total === 0 ? (
        <div className="fcard dp-pl-none"><p><Icon name="alarm" /> <b>{T.empty}</b></p><small>{T.emptyHint}</small></div>
      ) : (
        <div className="fcard dp-pls-tab">
          <table>
            <thead><tr>{T.cols.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
            <tbody>{d.rows.map((r) => <Row key={r.id} r={r} />)}</tbody>
          </table>
        </div>
      )}
      <p className="hint">{T.keep.replace('{n}', String(d.keep_days))}</p>
    </section>
  )
}

/** Строка места: что было, чем кончилось, кто и откуда перенесён. Слова исхода — сервера
 *  (`outcome`); строка про неперенесённое место собрана из его полей. */
function Row({ r }: { r: PlacesRow }) {
  const want = roCount(r.n, T.want)
  const what = r.state === 'open' ? `${roCount(r.n, T.wantOpen)} — ${T.queue}`
    : r.state === 'taken' ? `${T.taken}${r.closed_at ? ` — ${r.closed_at}` : ''} · ${want}`
      : r.state === 'passed' ? `${T.passed} · ${want}`
        : r.state === 'dropped' ? `„${T.dropped}” — ${r.by}${r.closed_at ? `, ${r.closed_at}` : ''} · ${want}` : ''
  return (
    <tr data-place={r.id}>
      <td><b>{r.when}</b><small>{r.doctor} · {r.minutes} {T.min}</small></td>
      <td><span className={`dp-pls-st st-${r.state}`}>{r.outcome}</span><small>{r.cause_label}</small></td>
      {r.moved ? (
        <>
          <td>
            <AppLink href={`/admin/patient/${r.moved.pid}`}><b>{r.moved.name}</b></AppLink>
            <small>{T.from} {r.moved.from}</small>
          </td>
          <td>{r.moved.by}<small>{r.moved.at}</small></td>
        </>
      ) : <td colSpan={2} className="dp-pls-what">{what}</td>}
      <td><AppLink className="dk-lnk" href={`/admin/all?date=${r.date}`} title={T.open}>
        <Icon name="cal" /> {r.date.slice(8, 10)}.{r.date.slice(5, 7)} ›</AppLink></td>
    </tr>
  )
}
