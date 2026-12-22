import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { roCount } from '../../utils/plural'
import type { DashAppt, DashColumn } from './dash'
import { NO_HOVER } from './dashFx'
import { roomChip, splitName } from './docHead'
import { edgeStop, fitFaces, type DocRow as RowState } from './docScroll'
import { freeLabel } from './free'
import { hhmm } from './move'

/* Состояние ряда одно — у канвы (`useDocRow`), здесь только вид и прыжок. Ширину меряем по слоту, не по окну:
   соседи по строке заголовка появляются и пропадают. */

const T = {
  row: 'Medicii zilei',
  onScreen: 'pe ecran',
  offToday: 'nu lucrează azi',
  offDay: 'nu lucrează',
  offHeadToday: 'Nu lucrează azi',
  offHead: 'Nu lucrează',
  inChair: 'În cabinet acum:',
  nobody: 'Nimeni în cabinet acum',
  till: 'până la',
  outside: 'în afara listei',
  hintOn: 'Pe ecran · clic — arată coloana',
  hintGo: 'Clic — aduce coloana pe ecran',
  hintEnd: 'Clic — la capătul rândului',
} as const
const VISITS = { one: '{n} programare', few: '{n} programări', many: '{n} de programări' }
const MORE = { one: 'Încă {n} medic', few: 'Încă {n} medici', many: 'Încă {n} de medici' }

const TIP_W = 290
const LIST_W = 330

const range = (a: number, b: number) => Array.from({ length: Math.max(0, b - a) }, (_, i) => a + i)

/** Мышь у компьютера есть: карточку по фокусу показываем только там, на сенсоре касание — сразу прыжок. */
function canHover(): boolean {
  return typeof window.matchMedia !== 'function' || !window.matchMedia(NO_HOVER).matches
}

/** Часы приёма из открытых часов канвы — целыми часами, как их знает сетка. */
export function hoursOf(col: DashColumn, hours: number[]): string {
  const open = hours.filter((_, i) => col.cells[i])
  if (!open.length) return ''
  return `${hhmm(Math.min(...open) * 60)}–${hhmm((Math.max(...open) + 1) * 60)}`
}

/** Кто в кресле: последний «în cabinet» колонки и до скольки по записи. */
export function chairOf(col: DashColumn): string {
  let last: DashAppt | null = null
  for (const b of col.blocks) {
    if (b.kind === 'appt' && b.status === 'arrived' && (!last || b.min >= last.min)) last = b
  }
  return last ? `${last.name}, ${T.till} ${hhmm(last.min + last.dur)}` : ''
}

function Av({ col }: { col: DashColumn }) {
  return col.photo ? <img src={col.photo} alt="" /> : <>{col.initials}</>
}

interface Props {
  /** колонки канвы: работающие по порядку клиники, за ними неработающие */
  columns: DashColumn[]
  /** сколько из них работает */
  n: number
  docs: RowState
  /** слот строки заголовка: его ширина — место ряда */
  box: HTMLElement
  hours: number[]
  today: boolean
  /** минута, с которой ищется «liber» (`freeStart`) */
  from: number
  /** врача выбрали: канва подсвечивает его колонку */
  onLit: (i: number) => void
}

interface Spot { x: number; y: number }

function spotUnder(el: HTMLElement, w: number): Spot {
  const r = el.getBoundingClientRect()
  const x = Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2))
  return { x, y: r.bottom + 8 }
}

export function DocRow({ columns, n, docs, box, hours, today, from, onLit }: Props) {
  const tipId = useId()
  const [avail, setAvail] = useState(0)
  const [tip, setTip] = useState<{ i: number; at: Spot } | null>(null)
  const [list, setList] = useState<{ side: 'l' | 'r'; at: Spot; anchor: HTMLElement } | null>(null)

  useLayoutEffect(() => {
    const measure = () => setAvail(box.clientWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(box)
    return () => ro.disconnect()
  }, [box])

  /* страница уехала — карточка осталась бы висеть над пустым местом */
  useEffect(() => {
    if (!tip) return
    const off = () => setTip(null)
    window.addEventListener('scroll', off, { passive: true })
    return () => window.removeEventListener('scroll', off)
  }, [tip])

  const s = columns.length - n
  const k = docs.row.k
  const fit = fitFaces(avail, n, s, docs.first, k)
  const left = range(0, fit.from)
  const right = [...range(fit.to, n), ...range(n + fit.greys, n + s)]
  const shown = (i: number) => i >= docs.first && (i < n ? i < docs.first + k : docs.end)

  const pick = (i: number) => {
    docs.go(edgeStop(i, docs.at, k, n, docs.last, docs.whole))
    onLit(i)
  }
  const hide = (i: number) => setTip((t) => (t?.i === i ? null : t))

  const face = (i: number) => {
    const col = columns[i]!
    const off = i >= n
    const label = off ? `${col.name} · ${today ? T.offToday : T.offDay}` : shown(i) ? `${col.name} · ${T.onScreen}` : col.name
    return (
      <button key={col.key} type="button" className={`drow-av${off ? ' off' : ''}`} style={{ borderColor: col.hue }}
        aria-label={label} aria-describedby={tip?.i === i ? tipId : undefined} data-dk={col.id ?? undefined}
        onClick={() => pick(i)}
        onPointerEnter={(e) => {
          if (e.pointerType !== 'touch' && e.pointerType !== 'pen' && !list) setTip({ i, at: spotUnder(e.currentTarget, TIP_W) })
        }}
        onPointerLeave={() => hide(i)}
        onFocus={(e) => { if (canHover() && !list) setTip({ i, at: spotUnder(e.currentTarget, TIP_W) }) }}
        onBlur={() => hide(i)}>
        <Av col={col} />
      </button>
    )
  }

  const more = (side: 'l' | 'r', items: number[]) => (
    <button type="button" className="drow-more" aria-haspopup="menu" aria-expanded={list?.side === side}
      aria-label={roCount(items.length, MORE)}
      onClick={(e) => {
        setTip(null)
        const anchor = e.currentTarget
        const at = spotUnder(anchor, LIST_W)
        setList((l) => (l?.side === side ? null : { side, at, anchor }))
      }}>
      +{items.length}
    </button>
  )

  const tipCol = tip ? columns[tip.i] : undefined
  return (
    <div className="drow" role="group" aria-label={T.row}>
      {left.length > 0 && more('l', left)}
      <span className="drow-faces"
        style={{ '--fr': docs.first - fit.from, '--k': Math.max(0, Math.min(k, n - docs.first)) } as React.CSSProperties}>
        <i className="drow-frame" aria-hidden="true" hidden={docs.first >= n} />
        {range(fit.from, fit.to).map(face)}
      </span>
      {fit.greys > 0 && <i className="drow-sep" aria-hidden="true" />}
      {range(n, n + fit.greys).map(face)}
      {right.length > 0 && more('r', right)}
      {tip && tipCol && (
        <Tip id={tipId} col={tipCol} off={tip.i >= n} on={shown(tip.i)} at={tip.at} hours={hours} today={today} from={from} />
      )}
      {list && (
        <FaceList items={list.side === 'l' ? left : right} columns={columns} n={n} at={list.at} anchor={list.anchor}
          hours={hours} today={today} from={from}
          onPick={(i) => { setList(null); pick(i) }}
          onClose={(back) => {
            setList(null)
            if (back) list.anchor.focus()
          }} />
      )}
    </div>
  )
}

function Tip({ id, col, off, on, at, hours, today, from }: {
  id: string; col: DashColumn; off: boolean; on: boolean; at: Spot; hours: number[]; today: boolean; from: number
}) {
  const room = roomChip(col.rooms ?? [])
  const span = hoursOf(col, hours)
  const chair = today ? chairOf(col) : ''
  return (
    <div className="drow-tip" role="tooltip" id={id} style={{ left: at.x, top: at.y }}>
      <div className="dt-hd">
        <span className={`drow-av${off ? ' off' : ''}`} style={{ borderColor: col.hue }}><Av col={col} /></span>
        <div>
          <strong>{col.name}</strong>
          {col.spec && <small>{col.spec}</small>}
        </div>
      </div>
      {off ? (
        <p className="dt-off">{today ? T.offHeadToday : T.offHead}</p>
      ) : (
        <>
          {(room || span) && <p>{room && <span className="dt-room">{room}</span>}{span}</p>}
          <p>
            {roCount(col.count, VISITS)}
            {col.orphan ? ` · ${T.outside}` : ` · ${freeLabel(col, hours, from, today).text}`}
          </p>
          {today && !col.orphan && (chair
            ? <p className="dt-now">{T.inChair} <strong>{chair}</strong></p>
            : <p className="dt-now none">{T.nobody}</p>)}
        </>
      )}
      <p className="dt-ft">{off ? T.hintEnd : on ? T.hintOn : T.hintGo}</p>
    </div>
  )
}

function FaceList({ items, columns, n, at, anchor, hours, today, from, onPick, onClose }: {
  items: number[]; columns: DashColumn[]; n: number; at: Spot; anchor: HTMLElement | null
  hours: number[]; today: boolean; from: number
  onPick: (i: number) => void
  /** `true` — фокус вернуть на «+N» (Esc), `false` — человек ушёл щелчком в другое место */
  onClose: (back: boolean) => void
}) {
  const box = useRef<HTMLDivElement | null>(null)
  const close = useRef(onClose)
  useLayoutEffect(() => { close.current = onClose })

  useEffect(() => {
    box.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const out = (e: PointerEvent) => {
      const t = e.target as Node | null
      if (t && !box.current?.contains(t) && !anchor?.contains(t)) close.current(false)
    }
    const gone = () => close.current(false)
    document.addEventListener('pointerdown', out, true)
    window.addEventListener('scroll', gone, { passive: true })
    return () => {
      document.removeEventListener('pointerdown', out, true)
      window.removeEventListener('scroll', gone)
    }
  }, [anchor])

  const work = items.filter((i) => i < n)
  const off = items.filter((i) => i >= n)
  const row = (i: number) => {
    const col = columns[i]!
    const { last, first } = splitName(col.name)
    const line = i >= n ? (today ? T.offToday : T.offDay) : [
      roomChip(col.rooms ?? []),
      hoursOf(col, hours),
      col.orphan ? T.outside : freeLabel(col, hours, from, today).text,
    ].filter(Boolean).join(' · ')
    return (
      <button key={col.key} type="button" role="menuitem" className="drow-li" onClick={() => onPick(i)}>
        <span className={`drow-av${i >= n ? ' off' : ''}`} style={{ borderColor: col.hue }}><Av col={col} /></span>
        <span><strong>{last}</strong> {first}<small>{line}</small></span>
      </button>
    )
  }
  return (
    <div className="drow-list" role="menu" aria-label={roCount(items.length, MORE)} ref={box}
      style={{ left: at.x, top: at.y }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          e.stopPropagation()
          onClose(true)
          return
        }
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
        e.preventDefault()
        const all = Array.from(box.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
        const was = all.indexOf(document.activeElement as HTMLElement)
        all[(was + (e.key === 'ArrowDown' ? 1 : all.length - 1)) % all.length]?.focus()
      }}>
      {work.map(row)}
      {off.length > 0 && <div className="drow-lh" role="presentation">{today ? T.offHeadToday : T.offHead}</div>}
      {off.map(row)}
    </div>
  )
}
