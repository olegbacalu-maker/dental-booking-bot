import { useState } from 'react'
import { Icon } from '../../../components/Icon'
import { AppLink } from '../../../components/AppLink'
import type { PatientCard, Visit } from './card'

/* «Следующий», «последний» и правило ссылки на дневник (заполнен / состоявшийся пустой / будущий) решает сервер. */
const T = {
  next: 'Următoarea vizită',
  title: 'Istoric vizite',
  last: 'ultimele',
  count: 'în total',
  empty: '— încă fără vizite —',
  consult: 'Consultație',
  invite: '+ Consultație',
  all: 'Vezi tot istoricul',
} as const

/** Тон чипа состояния визита — цвет смысла (слово — с сервера). */
const TONE: Record<string, string> = {
  done: 'ok', arrived: 'info', waiting: 'info', confirmed: 'info', scheduled: 'info',
  noshow: 'bad', cancelled: 'mute',
}

interface Props {
  card: PatientCard
  /** адрес дневника визита; без него — адрес сервера (страница из журнала) */
  hrefOf?: (v: Visit) => string
  /** Строка-итог под заголовком (Rezumat): сколько визитов, последний, сколько сделано. */
  summary?: string | undefined
}

export function NextVisitCard({ card }: Props) {
  const n = card.hero.next
  if (!n) return null
  return (
    <div className="fcard dp-next">
      <h3>{T.next}</h3>
      <div className="dp-next-when">{n.date} · {n.time}</div>
      <div className="dp-next-what">{n.service} · {n.doctor}</div>
    </div>
  )
}

export function VisitsCard({ card, hrefOf, summary }: Props) {
  const [all, setAll] = useState(false)
  const { history, shown } = card.visits
  const full = all || history.length <= shown
  const hist = full ? history : history.slice(0, shown)
  const href = (v: Visit) => (hrefOf ? hrefOf(v) : v.url)
  return (
    <div className="fcard">
      <h3>{T.title} <small>· {full ? T.count : T.last} {hist.length}</small></h3>
      {summary && <p className="dp-vsum">{summary}</p>}
      {hist.length ? (
        <div className="dp-vlist">
          {hist.map((v) => (
            <div key={v.id} className={`tline${v.is_next ? ' next' : ''}`}>
              <div className="tl-h">
                <span className="num">{v.when}</span>
                <span className={`chip ${TONE[v.status] ?? 'mute'}`}>{v.status_label}</span>
              </div>
              <b className="dp-tb-svc">{v.service}</b>
              <small>{v.doctor}</small>
              {v.consult === 'rec' && (
                <small className="dp-consult">
                  <Icon name="med" /> <AppLink href={href(v)}>{T.consult}</AppLink>{v.diag ? `: ${v.diag}` : ''}
                </small>
              )}
              {v.consult === 'invite' && <small><AppLink href={href(v)}>{T.invite}</AppLink></small>}
            </div>
          ))}
        </div>
      ) : <p className="hint dp-m0">{T.empty}</p>}
      {!full && (
        <button type="button" className="actmore" onClick={() => setAll(true)}>{T.all} ({history.length})</button>
      )}
    </div>
  )
}
