import { useNavigate } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Notice } from '../../components/Notice'
import { defaultNavigate } from '../../hooks/useLoad'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { CalButton } from './MiniCal'
import { holdWho } from './HoldTile'
import { week, type WeekDay, type WeekItem, type WeekModel } from './week'

/* Неделя: колонки рабочих дней и компактные чипы. Экран не живой — свежесть даёт загрузка по переходу;
   дни — списком сервера, не по дню недели: закрытый день выпадает. */
const T = {
  title: 'Săptămâna',
  day: 'Zi',
  week: 'săpt.',
  today: 'Azi',
  free: '— liber —',
  counted: 'programări',
  hint: 'Click pe ziua din antet — deschide programul zilei.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

interface Props {
  navigate?: (url: string) => void
}

/** Какая неделя — решает только `?date=` адреса; пусто — текущая, её день считает сервер в поясе клиники. */
export const loadWeek: RouteLoad<WeekModel> = (signal, _p, q) => week.get(queryParam(q, 'date'), signal)

export function WeekScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry } = useRouteLoad<WeekModel>(navigate)
  const to = useNavigate()

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <LoadFailed error={state.error} onRetry={retry} text={T.offline} />
      </section>
    )
  }
  if (state.status === 'loading') {
    return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  }

  const m = state.data
  /** Переход — через роутер с `replace`: F5 вернёт ту же неделю, а листание не копит шаги «Назад». */
  const go = (iso: string) => {
    void to(iso ? `/admin/week?date=${iso}` : '/admin/week', { replace: true })
  }

  return (
    <section className="dp-react-root">
      <div className="nav">
        {m.minical
          ? <><CalButton label={m.span} cal={m.minical} /><span className="dp-weekcount">{m.total} {T.counted}</span></>
          : <b>{m.span} · {m.total} {T.counted}</b>}
        <AppLink href={`/admin/week?date=${m.prev}`}
           onClick={(e) => { e.preventDefault(); go(m.prev) }}>
          <Icon name="chev-l" /> {T.week}
        </AppLink>
        <AppLink href="/admin/week" onClick={(e) => { e.preventDefault(); go('') }}>{T.today}</AppLink>
        <AppLink href={`/admin/week?date=${m.next}`}
           onClick={(e) => { e.preventDefault(); go(m.next) }}>
          {T.week} <Icon name="chev-r" />
        </AppLink>
        {/* «Zi» ведёт в день раздела «Programări», не на панель */}
        <AppLink href={`/admin/all?date=${m.day}`}>{T.day}</AppLink>
        <AppLink className="primary" href={`/admin/week?date=${m.day}`}>{T.title}</AppLink>
      </div>
      {/* учётка врача без привязки: пустая неделя и слова сервера */}
      <Notice n={m.notice} />
      <div className="week">
        {m.days.map((d) => <WeekColumn key={d.date} day={d} />)}
      </div>
      <p className="hint">{T.hint}</p>
    </section>
  )
}

function WeekColumn({ day }: { day: WeekDay }) {
  return (
    <div className="wcol">
      <div className={`wh${day.today ? ' tdy' : ''}`}>
        <AppLink href={`/admin/all?date=${day.date}`}>{day.label} {day.dm}</AppLink>
        <small>{day.count} {T.counted}</small>
      </div>
      <div className="wb">
        {day.items.length
          ? day.items.map((x, i) => <Chip key={x.kind === 'appt' ? x.id : `n${i}`} item={x} />)
          : <div className="dp-wfree">{T.free}</div>}
      </div>
    </div>
  )
}

function Chip({ item }: { item: WeekItem }) {
  if (item.kind === 'note' && item.hold) {
    return (
      <div className="wchip gnote dp-whold" title={holdWho(item.hold)}>
        <Icon name="mobile" /> <b>{item.time}</b> {item.text_cut}
      </div>
    )
  }
  if (item.kind === 'note') {
    return (
      <div className="wchip gnote dp-wnote">
        <Icon name="note" /> {item.time} {item.text_cut}
      </div>
    )
  }
  return (
    <div
      className={`wchip${item.noshow ? ' noshow' : ''}`}
      style={{ background: item.bg, borderLeft: `5px solid ${item.bar}` }}
    >
      <b>{item.time}</b> {item.name}
      <small>{item.service}</small>
    </div>
  )
}
