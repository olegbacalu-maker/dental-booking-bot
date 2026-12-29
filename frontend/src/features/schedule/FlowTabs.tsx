import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { noteOrigin } from '../../components/dialog'
import { Icon } from '../../components/Icon'
import type { IconName } from '../../components/icons'
import { useFlip } from '../../utils/flip'
import { motionOk, stepMs } from '../../utils/motion'
import type { DashActions } from './dash'
import { CALL_WORDS } from './desk'
import { dur, JUST_CAME_MIN, LATE_AFTER_MIN, type Flow, type FlowKind, type FlowRow } from './flow'
import { askLate, useLateHere } from './Late'

/* Поток пациента над «Agenda zilei»: строка — человек и одно следующее действие. Слова статусов — из
   матрицы `actions` сервера («Toate», «Întârzie» — слова вида); цвета — смысла, не темы. */

export type FlowTo = 'waiting' | 'arrived' | 'done'
export type FlowTab = 'all' | FlowKind

const W = {
  all: 'Toate',
  late: 'Întârzie',
  now: 'acum',
  left: (m: number) => (m > 0 ? `încă ${dur(m)}` : 'se termină'),
  over: (m: number) => `+${dur(m)}`,
  until: (t: string) => `până la ${t}`,
  free: 'medicul e liber',
  busy: (t: string) => `medicul e ocupat până la ${t}`,
  busyOver: (m: number) => `medicul depășește cu ${dur(m)}`,
  nextWaits: (n: string, t: string, m: number) => `${n} (${t}) așteaptă deja ${dur(m)}`,
  nextWill: (n: string, t: string) => `${n} (${t}) va aștepta`,
  noNext: 'nu mai are pacienți azi',
  announce: 'Anunță',
  announceTip: 'Anunță întârzierea pacienților următori ai medicului',
  empty: { late: 'Nimeni nu întârzie', waiting: 'Nimeni nu așteaptă', incab: 'Nimeni în cabinet' },
} as const

const TO_ICON: Record<FlowTo, IconName> = { waiting: 'checkin', arrived: 'door', done: 'check' }

/** Следующий шаг вкладки — та же стрелка, что у кнопок карточки. */
const NEXT: Record<FlowKind, FlowTo> = { late: 'waiting', waiting: 'arrived', incab: 'done' }

export type FlowLabels = Record<FlowTo, string>

/** Подпись статуса — подпись кнопки, ведущей в него; запасное — код статуса: пустая вкладка хуже кода. */
export function flowLabels(actions: DashActions): FlowLabels {
  const find = (to: FlowTo) => {
    for (const btns of Object.values(actions)) {
      const b = btns.find((x) => x.to === to)
      if (b) return b.label
    }
    return to
  }
  return { waiting: find('waiting'), arrived: find('arrived'), done: find('done') }
}

interface BarProps {
  tab: FlowTab
  onTab: (t: FlowTab) => void
  flow: Flow
  /** Сколько записей у дня — цифра вкладки «Toate». */
  total: number
  labels: FlowLabels
}

export function FlowBar({ tab, onTab, flow, total, labels }: BarProps) {
  const tone = (rows: FlowRow[], base: string, alarm: (r: FlowRow) => boolean, hot: string) =>
    rows.some(alarm) ? hot : rows.length ? base : ''
  const tabs: { id: FlowTab; label: string; n: number; tone: string }[] = [
    { id: 'all', label: W.all, n: total, tone: '' },
    { id: 'late', label: W.late, n: flow.late.length, tone: tone(flow.late, flow.late.some((r) => r.min > 0) ? 'amber' : 'blue', (r) => r.long, 'red') },
    { id: 'waiting', label: labels.waiting, n: flow.waiting.length,
      tone: tone(flow.waiting, 'violet', (r) => r.long, 'red') },
    { id: 'incab', label: labels.arrived, n: flow.incab.length,
      tone: tone(flow.incab, 'blue', (r) => r.min > 0, 'amber') },
  ]
  return (
    <div className="fl-tabs" role="tablist">
      {tabs.map((t) => (
        /* плитка: число крупно над подписью */
        <button key={t.id} type="button" role="tab" aria-selected={tab === t.id}
          aria-label={`${t.label} ${t.n}`}
          className={`fl-tab${tab === t.id ? ' on' : ''}`} onClick={() => onTab(t.id)}>
          <b className={t.tone}>{t.n}</b>
          <span>{t.label}</span>
        </button>
      ))}
    </div>
  )
}

interface ListProps {
  kind: FlowKind
  rows: FlowRow[]
  labels: FlowLabels
  busy: boolean
  onCard: (id: number) => void
  onFlow: (id: number, to: FlowTo) => void
  /** Сменившие статус в последнем конверте: строка, только что пришедшая на вкладку, подсвечена. */
  moved?: ReadonlySet<number> | undefined
}

export function FlowList({ kind, rows, labels, busy, onCard, onFlow, moved }: ListProps) {
  const box = useRef<HTMLDivElement>(null)
  /* ушедшая строка оставляет «призрак» на прежнем месте — он гаснет за ступень и не нажимается; состав
     сверяется по номерам: поток пересчитывается на каждом тике, и ссылки сняли бы призрака сразу */
  const [prev, setPrev] = useState({ key: rows.map((r) => r.it.id).join(','), rows })
  const [ghosts, setGhosts] = useState<FlowRow[]>([])
  const tops = useRef(new Map<number, number>())
  const key = rows.map((r) => r.it.id).join(',')
  if (key !== prev.key) {
    setPrev({ key, rows })
    const ids = new Set(rows.map((r) => r.it.id))
    const gone = prev.rows.filter((r) => !ids.has(r.it.id))
    if (gone.length && motionOk()) setGhosts(gone)
  }
  /* место призрака — где строка стояла, по последнему замеру; ставится до
     первого кадра (layout-эффект), ref на рендере не читается */
  useLayoutEffect(() => {
    const el = box.current
    if (!el || !ghosts.length) return
    for (const g of el.querySelectorAll<HTMLElement>('.fl-row.leaving')) {
      g.style.top = `${tops.current.get(Number(g.dataset.gone)) ?? 0}px`
    }
  }, [ghosts])
  useEffect(() => {
    if (!ghosts.length) return
    const t = window.setTimeout(() => setGhosts([]), stepMs('--dur-fast'))
    return () => window.clearTimeout(t)
  }, [ghosts])
  useFlip(box, rows, '.fl-row')
  /* в кабинете — последний заведённый: ранний `arrived` того же кабинета — забытое «Finalizează», окну опоздания он не в счёт */
  const stale = (r: FlowRow) => kind === 'incab' && rows.some((x) => x.it.doctor_id === r.it.doctor_id
    && (x.it.room_id ?? '') === (r.it.room_id ?? '') && x.it.start_ms > r.it.start_ms)
  if (!rows.length && !ghosts.length) return <p className="fl-empty">{W.empty[kind]}</p>
  return (
    <div className="fl-list" ref={box}>
      {rows.map((r) => (
        <Row key={r.it.id} kind={kind} r={r} labels={labels} busy={busy} onCard={onCard} onFlow={onFlow}
          moved={moved?.has(r.it.id) ?? false} tops={tops} stale={stale(r)} />
      ))}
      {!rows.length && <p className="fl-empty">{W.empty[kind]}</p>}
      {ghosts.map((g) => (
        <Row key={`gone-${g.it.id}`} kind={kind} r={g} labels={labels} busy onCard={onCard} onFlow={onFlow}
          moved={false} leaving />
      ))}
    </div>
  )
}

function Row({ kind, r, labels, busy, onCard, onFlow, moved, tops, leaving, stale }:
  { kind: FlowKind; r: FlowRow; moved: boolean
    /** в том же кабинете заведён пациент позже: этот — забытое «Finalizează» */
    stale?: boolean
    /** куда строка записывает своё место (для призрака после ухода) */
    tops?: React.RefObject<Map<number, number>>
    /** призрак ушедшей строки (место ставит список по `data-gone`) */
    leaving?: boolean | undefined
  } & Omit<ListProps, 'kind' | 'rows' | 'moved'>) {
  const { it } = r
  const self = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const m = tops?.current
    const el = self.current
    if (!m || !el || leaving) return
    m.set(it.id, el.offsetTop)
  })
  const to = NEXT[kind]
  let chip: { text: string; cls: string; tip?: string }
  let sub: string
  let note: { text: string; cls: string; icon?: IconName } | null = null
  if (kind === 'late') {
    // слово «întârzie» уже на вкладке — на плашке только минуты
    const said = r.said === undefined ? '' : CALL_WORDS.lateDone.replace('{n}', String(r.said))
    chip = r.min > 0 ? { text: dur(r.min), cls: r.long ? 'red' : 'amber' }
      : { text: CALL_WORDS.lateMin.replace('{n}', String(r.said)), cls: 'blue', tip: said }
    sub = [it.doctor, it.phone].filter(Boolean).join(' · ')
    if (r.min > 0 && said) note = { text: said, cls: 'said', icon: 'clock' }
  } else if (kind === 'waiting') {
    chip = r.min < JUST_CAME_MIN ? { text: W.now, cls: 'violet' } : { text: dur(r.min), cls: r.long ? 'red' : 'violet' }
    sub = it.doctor
    note = !r.busy ? { text: W.free, cls: 'free' }
      : r.busy.over > 0 ? { text: W.busyOver(r.busy.over), cls: 'warn', icon: 'alarm' }
        : { text: W.busy(r.busy.until), cls: '' }
  } else {
    chip = r.min > 0 ? { text: W.over(r.min), cls: 'amber' } : { text: W.left(r.left), cls: 'blue' }
    sub = [it.doctor, it.in_at ? `${it.in_at}–${it.end}` : W.until(it.end)].join(' · ')
    if (r.min > 0) {
      note = {
        cls: 'warn', icon: 'alarm',
        text: r.next
          ? (r.next.waiting !== null ? W.nextWaits(r.next.name, r.next.time, r.next.waiting)
            : W.nextWill(r.next.name, r.next.time))
          : W.noNext,
      }
    }
  }
  const over = kind === 'incab' && r.min > 0
  const here = useLateHere(it.doctor_id)
  const late = over && r.min >= LATE_AFTER_MIN && here && !leaving && !stale
  return (
    <div ref={self} className={`fl-row${over ? ' over' : ''}${moved ? ' moved' : ''}${leaving ? ' leaving' : ''}`}
      data-appt={leaving ? undefined : it.id} data-gone={leaving ? it.id : undefined}
      aria-hidden={leaving || undefined} onClick={(e) => { noteOrigin(e.currentTarget); onCard(it.id) }}>
      <span className="dk-t">{it.time}</span>
      <div className="fl-b">
        <div className="fl-l1">
          {it.patient_id !== null
            ? <AppLink href={`/admin/patient/${it.patient_id}`} onClick={(e) => e.stopPropagation()}>
                <b>{it.name}</b></AppLink>
            : <b>{it.name}</b>}
          <span className={`fl-chip ${chip.cls}`} title={chip.tip}>{chip.text}</span>
        </div>
        <small>{sub}</small>
        {note && (
          <small className={`fl-note ${note.cls}`}>
            {note.icon && <><Icon name={note.icon} />{' '}</>}{note.text}
            {late && (
              <button type="button" className="fl-late" title={W.announceTip}
                onClick={(e) => { e.stopPropagation(); noteOrigin(e.currentTarget); askLate(it.doctor_id) }}>
                {W.announce}
              </button>
            )}
          </small>
        )}
      </div>
      <span className="dk-act">
        <button type="button" className={`dk-btn fl-${to}`} title={labels[to]}
          aria-label={`${labels[to]}: ${it.name}`} disabled={busy}
          onClick={(e) => { e.stopPropagation(); onFlow(it.id, to) }}>
          <Icon name={TO_ICON[to]} />
        </button>
      </span>
    </div>
  )
}
