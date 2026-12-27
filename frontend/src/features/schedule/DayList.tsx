import { Icon } from '../../components/Icon'
import { AppLink } from '../../components/AppLink'
import { whenAct } from '../../components/confirm'
import type { DayListRow, DayModel, StatusAction } from './day'
import { holdTip } from './HoldTile'

/* «Lista zilei» — не сетка: здесь и отменённые записи, и заметки стойки (убрать и вернуть — только отсюда);
   кнопки — с сервера. Строка печатает обрезок комментария, правят полный — в окне визита. */
const T = {
  title: 'Lista zilei',
  empty: 'Nicio programare în această zi.',
  all: 'arată tot',
  head: ['Ora', 'Pacient', 'Telefon', 'Serviciu', 'Medic', 'Status', 'Acțiuni'],
  more: 'Mai multe acțiuni',
  reminded: 'Reminder trimis',
  remindedSms: 'SMS trimis',
  rec: 'Consultație completată',
  urgent: 'Urgent',
  noPhone: 'Fără telefon',
  years: 'ani',
  one: 'programare',
  many: 'programări',
} as const

interface Props {
  model: DayModel
  busy: boolean
  /** Открыть карточку визита (у заметки её нет). */
  onCard: (id: number) => void
  onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
  onStatus: (id: number, to: string, by?: string) => void
  /** Бронь с телефона: окно «Completează pacientul» и её кнопка. */
  onHold: (id: number) => void
  onHoldStatus: (id: number, to: string) => void
  /** Выйти из отбора плитки. */
  onAll: () => void
}

export function DayList({ model, busy, onCard, onCardMenu, onStatus, onHold, onHoldStatus, onAll }: Props) {
  const f = model.filter
  const title = f
    ? `${f.label} — ${model.date.split('-').reverse().join('.')}`
    : T.title
  const head = T.head
  const n = model.list.filter((r) => !r.is_note).length

  return (
    <>
      {f ? (
        <div className="banner ok">
          Filtru: <b>{f.label}</b> — {f.count} programări{' · '}
          <AppLink href={`/admin/all?date=${model.date}`}
             onClick={(e) => { e.preventDefault(); onAll() }}>
            {T.all} <Icon name="close" />
          </AppLink>
        </div>
      ) : null}
      <section className="dp-card dp-dl">
        <div className="dp-dl-h">
          <h2>{title}</h2>
          <span className="dp-dl-n">{n} {n === 1 ? T.one : T.many}</span>
        </div>
        <div className="dp-dl-scroll">
          <table className="list">
            <tbody>
              <tr>{head.map((h) => <th key={h} className={h === 'Acțiuni' ? 'dp-dl-acts' : undefined}>{h}</th>)}</tr>
              {model.list.length === 0 ? (
                <tr><td colSpan={head.length} className="dp-empty">{T.empty}</td></tr>
              ) : model.list.map((row) => (
                <Row key={row.id} row={row} busy={busy}
                     actions={row.hold ? row.hold.actions : (row.is_note ? model.note_actions : model.actions)[row.status] ?? []}
                     clickable={!row.is_note && !!model.cards[String(row.id)]}
                     onCard={onCard} onCardMenu={onCardMenu} onHold={onHold}
                     onStatus={row.hold ? onHoldStatus : onStatus} />
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

interface RowProps {
  row: DayListRow
  actions: StatusAction[]
  clickable: boolean
  busy: boolean
  onCard: (id: number) => void
  onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
  onHold: (id: number) => void
  onStatus: (id: number, to: string, by?: string) => void
}

function Row({ row, actions, clickable, busy, onCard, onCardMenu, onHold, onStatus }: RowProps) {
  /* У визита с карточкой — следующий шаг и «⋯»; у заметки (и у строки без
     карточки, которой быть не должно) — её кнопки как есть: у заметки их одна. */
  const compact = clickable && !!onCardMenu
  const shown = compact ? actions.slice(0, 1) : actions
  return (
    <tr className={row.status}>
      <td className="dp-dl-time">{row.time}</td>
      <td>
        {clickable ? (
          <AppLink className="plink" href="#addform"
             onClick={(e) => { e.preventDefault(); onCard(row.id) }}
             onContextMenu={(e) => { e.preventDefault(); onCardMenu?.(row.id, e.clientX, e.clientY) }}>{row.name}</AppLink>
        ) : row.hold && row.status === 'confirmed' ? (
          <AppLink className="plink" href="#addform" title={holdTip(row.hold)}
             onClick={(e) => { e.preventDefault(); onHold(row.id) }}>{row.name}</AppLink>
        ) : row.name}
        {row.age ? <small className="dp-age"> {row.age} {T.years}</small> : null}
      </td>
      <td className="dp-dl-phone">{row.phone || (row.hold ? null : <i className="dp-nophone">{T.noPhone}</i>)}</td>
      <td>
        <span className="dp-dl-svc">
          {row.is_note ? <Icon name={row.hold ? 'mobile' : 'note'} /> : null}
          {row.hold ? row.source_label : null}
          {row.urgent ? <span className="chip urg"><Icon name="excl" />{T.urgent}</span> : null}
          {row.service}
        </span>
        {row.comment_cut ? (
          <small className="dp-cmt"><Icon name="chat" /> {row.comment_cut}</small>
        ) : null}
      </td>
      <td>{row.doctor}</td>
      <td>
        {/* вид, а не код: «confirmată» даёт звонок-подтверждение */}
        <span className={`stat s-${row.status_view}`}>{row.status_label}</span>
        {row.reminded ? (
          <span className="rem-mark" title={row.reminded_sms ? T.remindedSms : T.reminded}><Icon name="bell" /></span>
        ) : null}
        {row.rec ? (
          <span className="rec-mark" title={T.rec}><Icon name="med" /></span>
        ) : null}
      </td>
      <td className="dp-acts dp-dl-acts">
        {shown.map((a) => (
          <form key={a.to} className="act" onSubmit={(e) => {
            e.preventDefault()
            void whenAct(a, (to, by) => onStatus(row.id, to, by))
          }}>
            <button className={`${a.cls} dp-next`} disabled={busy}>
              {a.cls === 'b-reopen' ? <><Icon name="undo" /> </> : null}{a.label}
            </button>
          </form>
        ))}
        {compact ? (
          /* то же меню, что по правой кнопке (`CardMenu` экрана), — место под кнопкой */
          <button type="button" className="dp-more dp-ibtn" title={T.more} aria-label={T.more}
                  aria-haspopup="menu" disabled={busy}
                  onClick={(e) => {
                    const r = e.currentTarget.getBoundingClientRect()
                    onCardMenu?.(row.id, r.left, r.bottom + 4)
                  }}>
            <Icon name="more" />
          </button>
        ) : null}
      </td>
    </tr>
  )
}
