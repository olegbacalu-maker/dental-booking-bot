import { useEffect, useRef, type CSSProperties, type KeyboardEvent } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { roCount } from '../../utils/plural'
import type { PickRowView, ShownGroup } from './docPick'

const T = {
  all: 'Toți medicii',
  of: 'din',
  docs: 'medici',
  pick: 'Alege medicii',
  clear: 'Arată toți medicii',
  title: 'Medici pe ecran',
  everyone: 'Toți',
  nobody: 'Niciunul',
  only: 'Doar',
  off: 'inactiv',
  idle: 'nu lucrează',
  kept: 'Alegerea rămâne pe acest calculator.',
  none: 'Bifați cel puțin un medic.',
  single: 'Un singur medic: la închidere se deschide ziua lui.',
  groups: 'Grupuri de medici',
  edit: 'Grupuri ›',
} as const
const APPTS = { one: '{n} programare', few: '{n} programări', many: '{n} de programări' }

/** Кнопка группы в окошке: число — её врачи в этом дне. */
export interface GroupChip {
  id: string
  name: string
  n: number
}

interface Props {
  /** Врачи окошка; `null` — закрыто. */
  rows: readonly PickRowView[] | null
  groups: readonly GroupChip[]
  /** Показана группа — её имя на кнопке вместо «N din M». */
  group: ShownGroup | null
  /** Куда ведёт «Grupuri ›»; пусто — правка не этому человеку. */
  edit: string
  ticked: readonly string[]
  /** Имя врача, чей это день; пусто — общий день. */
  one: string
  /** Имена показанных, когда показаны не все. */
  some: readonly string[]
  total: number
  /** Список врачей ещё в пути. */
  busy: boolean
  onOpen: () => void
  onClose: () => void
  onTick: (ids: string[]) => void
  onOnly: (id: string) => void
  onAll: () => void
  /** Показать группу: окошко закрывается. */
  onGroup: (id: string) => void
}

/** Кнопка шапки «Toți medicii» с окошком галочек: галочка показывает или прячет врача, «Doar» открывает его день. */
export function DoctorPick({ rows, groups, group, edit, ticked, one, some, total, busy, onOpen, onClose, onTick, onOnly, onAll,
  onGroup }: Props) {
  const open = rows !== null
  const box = useRef<HTMLSpanElement | null>(null)
  const main = useRef<HTMLButtonElement | null>(null)
  const list = useRef<HTMLDivElement | null>(null)
  const shut = useRef(onClose)
  useEffect(() => { shut.current = onClose })
  const boxes = () => [...list.current?.querySelectorAll('input') ?? []]
  const toMain = () => main.current?.focus({ preventScroll: true })

  useEffect(() => {
    if (!open) return
    const all = [...list.current?.querySelectorAll('input') ?? []]
    ;(all.find((x) => x.checked) ?? all[0])?.focus({ preventScroll: true })
    const off = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) shut.current() }
    /* на документе: щелчок по пустому месту окошка уводит фокус с его кнопок */
    const esc = (e: globalThis.KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      shut.current()
      main.current?.focus({ preventScroll: true })
    }
    document.addEventListener('pointerdown', off)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('pointerdown', off)
      document.removeEventListener('keydown', esc)
    }
  }, [open])

  const onKey = (e: KeyboardEvent) => {
    if (!open) return
    const all = boxes()
    const at = all.findIndex((x) => x.closest('.dp-med-r')?.contains(e.target as Node))
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key]
    if (at < 0 || to === undefined) return
    e.preventDefault()
    all[to]?.focus()
  }

  const part = some.length > 0
  const label = one || group?.name || (part ? `${some.length} ${T.of} ${total} ${T.docs}` : T.all)
  const tail = one ? '' : group ? (group.plus ? `+${group.plus}` : String(group.n)) : part ? '' : String(total)
  const foot = !ticked.length ? T.none : ticked.length === 1 && total > 1 && !one ? T.single : T.kept

  return (
    <span className="dp-med" ref={box} onKeyDown={onKey}
      onBlur={(e) => { if (open && e.relatedTarget && !box.current?.contains(e.relatedTarget)) onClose() }}>
      <span className={`dp-med-b${one || part ? ' part' : ''}${open ? ' open' : ''}`}>
        <button type="button" className="dp-med-m" ref={main} aria-haspopup="dialog" aria-expanded={open}
          aria-busy={busy || undefined} title={one || some.join(', ') || T.pick} onClick={open ? onClose : onOpen}>
          <Icon name="users" />
          <span className="t">{label}</span>
          {tail ? <span className="n">{tail}</span> : null}
          {one || part ? null : <Icon name="caret-d" />}
        </button>
        {one || part
          ? <button type="button" className="dp-med-x" aria-label={T.clear} title={T.clear}
              onClick={() => { onAll(); toMain() }}><Icon name="close" /></button>
          : null}
      </span>
      {rows && (
        <div className={`dp-med-pop${rows.length > 8 ? ' two' : ''}`} role="dialog" aria-label={T.title}>
          <div className="dp-med-h">
            <span>{T.title}</span>
            <button type="button" onClick={() => onTick(rows.map((r) => r.id))}>{T.everyone}</button>
            <button type="button" onClick={() => onTick([])}>{T.nobody}</button>
          </div>
          {groups.length ? (
            <div className="dp-med-g" role="group" aria-label={T.groups}>
              {groups.map((g) => (
                <button key={g.id} type="button" className={group?.id === g.id ? 'on' : undefined}
                  aria-pressed={group?.id === g.id} onClick={() => { onGroup(g.id); toMain() }}>
                  <span className="t">{g.name}</span><span className="n">{g.n}</span>
                </button>
              ))}
            </div>
          ) : null}
          <div className="dp-med-l" ref={list} style={{ '--rows': Math.ceil(rows.length / 2) } as CSSProperties}>
            {rows.map((r) => {
              const on = ticked.includes(r.id)
              return (
                <div key={r.id} className={`dp-med-r${on ? ' on' : ''}`}>
                  <label>
                    <input type="checkbox" checked={on}
                      onChange={() => onTick(on ? ticked.filter((x) => x !== r.id) : [...ticked, r.id])} />
                    <span className="av" style={r.hue ? { borderColor: r.hue } : undefined} aria-hidden="true">
                      {r.photo ? <img src={r.photo} alt="" /> : r.initials || <Icon name="users" />}
                    </span>
                    <span className="txt">
                      <span className="nm">{r.name}</span>
                      <small>
                        {r.room ? <><Icon name="door" />{r.room}</> : null}
                        {r.room && r.hours ? ' · ' : ''}{r.hours ? roCount(r.count, APPTS) : ''}
                        {r.off ? ` · ${T.off}` : ''}
                      </small>
                    </span>
                    <span className="hrs">{r.hours || T.idle}</span>
                  </label>
                  <button type="button" className="only" aria-label={`${T.only} ${r.name}`}
                    onClick={() => { onOnly(r.id); toMain() }}>{T.only}</button>
                </div>
              )
            })}
          </div>
          <div className="dp-med-f">
            <span role="status">{foot}</span>
            {edit ? <AppLink href={edit}>{T.edit}</AppLink> : null}
          </div>
        </div>
      )}
    </span>
  )
}
