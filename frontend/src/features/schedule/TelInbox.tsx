import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent, type RefObject } from 'react'
import { layerOpen } from '../../app/layer'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { roCount } from '../../utils/plural'
import { AddDialog, type AddPreset } from './AddDialog'
import { canvasDrag, dash, type TelAct, type TelDone, type TelInboxModel, type TelRow, type TelWindowData } from './dash'
import { clinicNow, clinicTz } from './dashFx'
import { DayMark } from './DayMarks'
import { day, type DayForm, type DayModel, type NewAppt } from './day'
import type { Drag } from './move'
import { Reschedule, type MoveBody } from './Reschedule'
import { clockOf, dayOf, whenWall } from './telWhen'

/* Пришедшее с телефонов сотрудников: значок у заголовка дня и список справа — спорное ждёт человека, вошедшее одной строкой.
   Состояние — конвертом живого канала, без «сейчас»; «azi / ieri» считает экран. */
const T = {
  offlineTitle: 'De pe telefon, cât programul nu a avut legătură',
  title: 'De pe telefon',
  span: (a: string, b: string) => `de ${a}, până ${b}`,
  fresh: 'pacient nou',
  asked: 'Cerut:',
  move: (zi: string, ora: string) => `mutare ${zi} la ${ora}`,
  cancel: 'anulare',
  marked: (what: string) => `„${what}”`,
  forVisit: (at: string) => ` pentru ${at}`,
  notMarked: 'Nu s-a marcat.',
  busy: (who: string, at: string) => `Ora este ocupată: ${who}${at ? `, scrisă aici ${at}` : ''}`,
  free: 'Ora era ocupată, acum este liberă',
  movedHere: (ora: string) => `Mutat între timp aici, la ${ora}`,
  movedDay: (at: string) => `Mutat între timp aici: ${at}`,
  alege: 'Alege altă oră',
  renunta: 'Renunță',
  inteles: 'Am înțeles',
  muta: (ora: string) => `Mută la ${ora}`,
  ramane: (ora: string) => `Rămâne ${ora}`,
  anuleaza: (ora: string) => `Anulează vizita de la ${ora}`,
  cancelled: 'anulată',
  offline: 'Programul nu răspunde. Reîncercați.',
  close: 'Închide',
} as const

const OPEN = { one: 'una de rezolvat', few: '{n} de rezolvat', many: '{n} de rezolvat' } as const
const ENTERED = {
  one: 'una a intrat singură în jurnal', few: '{n} au intrat singure în jurnal', many: '{n} au intrat singure în jurnal',
} as const

/** Почему не вошло — теми же словами, что на телефоне автора; код без строки говорит как `eroare`. */
const WHY: Record<string, string> = {
  ocupat: 'Ora este ocupată', schimbat: 'Vizita a fost mutată la clinică', anulat: 'Anulată aici', inchis_viz: 'Vizita s-a încheiat',
  a_venit: 'Pacientul a venit deja', disparut: 'Vizita sau fișa nu mai este în program', trecut: 'Ora a trecut',
  nu_azi: 'Vizita nu este astăzi', inchis_ora: 'Medicul nu lucrează la această oră', fara_medic: 'Medicul nu primește acum programări',
  durata: 'Durata nu se potrivește', serviciu: 'Serviciul nu mai este în listă', cerere_alta: 'Cererea a fost rezolvată la clinică',
  depinde: 'Depinde de altă modificare', mai_nou: 'La clinică este un răspuns mai nou', fara_drept: 'Nu aveți acest drept',
  expirat: 'Nu a ajuns la clinică', readonly: 'Programul este în modul „doar citire”', old_program: 'Programul trebuie actualizat',
  eroare: 'Programul nu a putut scrie', telefon_oprit: 'Trimis de pe un telefon oprit între timp. Nu s-a scris nimic.',
}

const MARKS = new Set(['stare', 'suna', 'nota', 'cerere'])
const list = (...x: string[]) => x.filter(Boolean).join(', ')

/** Чего просили; у состояния «не за тот день» это и есть вся строка. */
function askedLine(r: TelRow, today: string): string {
  const { la, med, serv, mark } = r.ask
  if (r.op === 'programeaza') return `${T.asked} ${list(la && whenWall(la, today), med, serv)}`
  if (r.op === 'muta') return la ? `${T.asked} ${list(T.move(dayOf(la, today), clockOf(la)), med)}` : ''
  if (r.op === 'anuleaza') return `${T.asked} ${T.cancel}`
  if (!MARKS.has(r.op) || !mark) return ''
  const line = `${T.asked} ${T.marked(mark)}${r.viz ? T.forVisit(whenWall(r.viz.la, today)) : ''}`
  return r.why.cod === 'nu_azi' ? `${line}. ${T.notMarked}` : line
}

function whyLine(r: TelRow, asked: string, today: string): string {
  const { cod, who, at, free } = r.why
  if (cod === 'nu_azi' && asked) return ''
  if (cod === 'ocupat' && free) return T.free
  if (cod === 'ocupat' && who) return T.busy(who, at ? whenWall(at, today) : '')
  if (cod === 'schimbat' && r.viz) {
    const { la } = r.viz
    return la.slice(0, 10) === (r.ask.la || la).slice(0, 10) && dayOf(la, today) === 'azi'
      ? T.movedHere(clockOf(la)) : T.movedDay(whenWall(la, today))
  }
  return WHY[cod] ?? WHY.eroare ?? ''
}

function actWord(a: TelAct, r: TelRow): string {
  if (a === 'alege') return T.alege
  if (a === 'renunta') return T.renunta
  if (a === 'muta') return T.muta(clockOf(r.ask.la))
  if (a === 'ramane') return T.ramane(clockOf(r.viz?.la ?? ''))
  if (a === 'anuleaza') return T.anuleaza(clockOf(r.viz?.la ?? ''))
  return T.inteles
}

/** Якорь строки колокольчика: щелчок по ней открывает список. */
export const TEL_HASH = '#de-pe-telefon'
const LIST_ID = 'dp-tel-list'

/** Значок в строке заголовка дня; ничего не приходило — его нет. */
export function TelBadge({ m, open, onToggle }: { m: TelInboxModel | undefined; open: boolean; onToggle: () => void }) {
  if (!hasTel(m)) return null
  const n = m.n_open
  return <DayMark icon="mobile" text={T.title} n={n} tip={n ? `${T.title}: ${roCount(n, OPEN)}` : `${T.title}: ${roCount(m.n_done, ENTERED)}`}
    open={open} controls={LIST_ID} onToggle={onToggle} />
}

export const hasTel = (m: TelInboxModel | undefined): m is TelInboxModel => !!m && m.n_open + m.n_done > 0

interface Props {
  m: TelInboxModel
  busy: boolean
  /** Правая колонка главной: список встаёт поверх неё, а без неё — справа под значком. */
  rail: RefObject<HTMLElement | null>
  onAct: (a: TelAct, r: TelRow) => void
  onClose: () => void
}

/** Список справа. Не слой: сетка и клавиши дня при нём живы — с ней сверяют час. */
export function TelInbox({ m, busy, rail, onAct, onClose }: Props) {
  const box = useBeside(rail)
  useEscClose(onClose)
  const [more, setMore] = useState(false)
  const today = clinicNow(clinicTz(), new Date()).day
  const wait = m.n_open > 0
  const span = m.from && m.to ? T.span(whenWall(m.from, today), whenWall(m.to, today)) : ''
  const title = span ? T.offlineTitle : T.title
  const names = m.done.map((x) => x.name).filter(Boolean).join(', ')
  return (
    <section ref={box} id={LIST_ID} className={`tel-in${wait ? ' wait' : ''}`} aria-label={T.title}>
      <header className="tel-h">
        <span className="tel-t"><b>{title}</b>{span && <small>{span}</small>}</span>
        {wait && <span className="tel-n">{roCount(m.n_open, OPEN)}</span>}
        <button type="button" className="tel-x" aria-label={T.close} title={T.close} onClick={() => { onClose(); toMark() }}><Icon name="close" /></button>
      </header>
      <Rows open={m.open} busy={busy} today={today} onAct={onAct} />
      {m.n_done > 0 && (
        <div className="tel-f">
          <button type="button" className="tel-d" aria-expanded={more} onClick={() => setMore((x) => !x)}>
            <Icon name="check" />
            <span className="tel-dn"><b>{roCount(m.n_done, ENTERED)}</b>{names && ` · ${names}`}</span>
            <Icon name="chev-r" />
          </button>
          {more && <ul className="tel-e">{m.done.map((x) => <li key={x.id}><DoneRow x={x} today={today} /></li>)}</ul>}
        </div>
      )}
    </section>
  )
}

interface Line { r: TelRow; gone: boolean }

/** Порядок открытого списка держится: новое встаёт в конец, а решённое под мышью ждёт на своём месте, пока она не уйдёт. */
function steady(was: Line[], open: TelRow[], over: boolean): Line[] {
  const now = new Map(open.map((r) => [r.id, r]))
  const kept = was.flatMap((l): Line[] => {
    const r = now.get(l.r.id)
    return r ? [{ r, gone: false }] : over ? [{ r: l.r, gone: true }] : []
  })
  const had = new Set(was.map((l) => l.r.id))
  return [...kept, ...open.filter((r) => !had.has(r.id)).map((r) => ({ r, gone: false }))]
}

function Rows({ open, busy, today, onAct }: { open: TelRow[]; busy: boolean; today: string; onAct: Props['onAct'] }) {
  const [over, setOver] = useState(false)
  const [seen, setSeen] = useState({ open, over })
  const [lines, setLines] = useState(() => steady([], open, false))
  if (seen.open !== open || seen.over !== over) {
    setSeen({ open, over })
    setLines(steady(lines, open, over))
  }
  const ul = useRef<HTMLUListElement>(null)
  const aim = useRef<{ id: string; top: number } | null>(null)
  /* строка выше или шапка списка сменила высоту — прокрутка уезжает на столько же, и строка под мышью стоит */
  useLayoutEffect(() => {
    const at = aim.current
    const li = at && rowOf(ul.current, at.id)
    if (!at || !li || !ul.current) return
    const top = ul.current.offsetTop + li.offsetTop
    if (top !== at.top) ul.current.scrollTop += top - at.top
    at.top = top
  })
  const point = (e: PointerEvent) => {
    const li = (e.target as HTMLElement).closest<HTMLElement>('[data-tel-id]')
    aim.current = li && ul.current ? { id: li.dataset.telId ?? '', top: ul.current.offsetTop + li.offsetTop } : null
  }
  if (!lines.length) return null
  return (
    <ul ref={ul} className="tel-l" onPointerEnter={() => setOver(true)} onPointerMove={point}
      onPointerLeave={() => { aim.current = null; setOver(false) }}>
      {lines.map(({ r, gone }) => {
        const asked = askedLine(r, today)
        const why = whyLine(r, asked, today)
        return (
          <li key={r.id} data-tel-id={r.id} className={gone ? 'gone' : undefined}>
            <div className="tel-b">
              <span className="tel-w"><b>{r.who?.name || r.by || T.title}</b>
                {r.who?.nou && <> · {T.fresh}</>}{r.who?.phone && <> · {r.who.phone}</>}</span>
              {asked && <span className="tel-a">{asked}</span>}
              {why && <span className="tel-y">{why}</span>}
            </div>
            <div className="tel-g">
              {r.acts.map((a) => (
                <button key={a} type="button" className={`tel-btn${a === 'alege' ? ' go' : ''}`} disabled={busy || gone}
                  onClick={() => onAct(a, r)}>{actWord(a, r)}</button>
              ))}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

const rowOf = (ul: HTMLElement | null, id: string): HTMLElement | null =>
  [...(ul?.children ?? [])].find((x): x is HTMLElement => x instanceof HTMLElement && x.dataset.telId === id) ?? null

const GAP = 8
const EDGE = 16

/** Место списка: поверх правой колонки и её шириной; колонка ушла под сетку — справа, как панель колокольчика. */
function placeBeside(el: HTMLElement, col: HTMLElement): void {
  const dash = col.parentElement
  if (!dash) return
  const r = col.getBoundingClientRect()
  const d = dash.getBoundingClientRect()
  const low = (document.querySelector('.top')?.getBoundingClientRect().bottom ?? 0) + GAP
  const top = Math.round(Math.max(low, d.top))
  el.style.top = `${top}px`
  el.style.right = `${Math.max(12, Math.round(document.documentElement.clientWidth - d.right))}px`
  el.style.width = r.left > d.left ? `${Math.round(r.width)}px` : ''
  el.style.maxHeight = `${Math.max(240, window.innerHeight - top - EDGE)}px`
}

function useBeside(rail: RefObject<HTMLElement | null>): RefObject<HTMLElement | null> {
  const box = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    const place = () => { if (box.current && rail.current) placeBeside(box.current, rail.current) }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, { passive: true })
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(place)
    const dash = rail.current?.parentElement
    if (dash) ro?.observe(dash)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place)
      ro?.disconnect()
    }
  }, [rail])
  return box
}

/** Закрыли сами — фокус на значке, а не в начале страницы. */
function toMark(): void {
  document.querySelector<HTMLElement>(`[aria-controls="${LIST_ID}"]`)?.focus()
}

/** Esc — последним слоем: окно, меню и поле ввода забирают его себе; захват — чтобы спросить о них, пока они открыты. */
function useEscClose(onClose: () => void): void {
  const close = useRef(onClose)
  useEffect(() => { close.current = onClose })
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target
      if (e.key !== 'Escape' || e.defaultPrevented || layerOpen()) return
      if (t instanceof HTMLElement && t.matches('input, textarea, select, [contenteditable="true"]')) return
      e.preventDefault()
      close.current()
      toMark()
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [])
}

function DoneRow({ x, today }: { x: TelDone; today: string }) {
  if (!x.name) return <span>{x.by || T.title}</span>
  const where = list(whenWall(x.la, today), x.med, x.serv)
  if (x.op === 'anuleaza') return <span><b>{x.name}</b> · {T.cancelled} · {where}</span>
  return <AppLink href={`/admin/all?date=${x.la.slice(0, 10)}#vizita-${x.viz}`}><b>{x.name}</b> · {where}</AppLink>
}

/** Что нужно окну «Alege altă oră»: запись взамен невошедшей или перенос стоящего визита. */
type Ready =
  | { kind: 'add'; win: TelWindowData; form: DayForm; date: string }
  | { kind: 'move'; model: DayModel; drag: Drag }

interface WindowProps {
  open: boolean
  row: TelRow
  busy: boolean
  /** «Сегодня» клиники и шаг минут — из формы экрана. */
  today: string
  step?: number | undefined
  onClose: () => void
  onFail: (text: string) => void
  onAdd: (body: NewAppt, fail: (text: string, code?: string, data?: unknown) => void) => Promise<boolean>
  onMove: (drag: Drag, from: string, body: MoveBody, fail: (text: string) => void) => Promise<boolean>
}

async function load(r: TelRow, signal: AbortSignal): Promise<Ready | null> {
  if (r.op === 'muta' && r.viz?.st === 'confirmed') {
    const at = r.viz.la.slice(0, 10)
    const model = (await day.get(at, '', '', signal)).data
    const drag = model.date === at ? canvasDrag(model.canvas, r.viz.id) : null
    return drag ? { kind: 'move', model, drag } : null
  }
  const win = (await dash.telWindow(r.id, signal)).data
  const model = (await day.opening(signal, win.preset.date ?? '')).data
  return model.form ? { kind: 'add', win, form: model.form, date: model.date } : null
}

export function TelWindow({ open, row, busy, today, step, onClose, onFail, onAdd, onMove }: WindowProps) {
  const [got, setGot] = useState<Ready | null>(null)
  /* экран даёт новые функции на каждый рендер, а вопрос о форме — один на окно */
  const cb = useRef({ onClose, onFail })
  const ask = useRef(row)
  useEffect(() => { cb.current = { onClose, onFail } })
  useEffect(() => {
    const ctl = new AbortController()
    const giveUp = (text: string) => { cb.current.onFail(text); cb.current.onClose() }
    load(ask.current, ctl.signal).then(
      (x) => { if (!ctl.signal.aborted) { if (x) setGot(x); else giveUp(WHY.schimbat ?? '') } },
      (e: unknown) => { if (!ctl.signal.aborted) giveUp(asApiError(e).text || T.offline) },
    )
    return () => ctl.abort()
  }, [])

  if (!got) return null
  if (got.kind === 'move') {
    const { canvas } = got.model
    return canvas ? <Reschedule open={open} drag={got.drag} canvas={canvas} step={step} today={today} busy={busy} onClose={onClose}
      onMove={(b, fail) => onMove(got.drag, canvas.date, b, fail)} /> : null
  }
  const { preset, cerere, people } = got.win
  const person = people[0]
  const init: AddPreset = { ...preset, date: preset.date ?? got.date, ...(person ? { pid: person.id } : {}) }
  return (
    <AddDialog open={open} form={got.form} date={got.date} of="" busy={busy} onClose={onClose} preset={init} person={person}
      askDoctor={!preset.doctor} band={askedLine(row, today) || undefined}
      onAdd={(b, fail) => onAdd({ ...b, por: row.id, ...(cerere ? { cerere } : {}) }, fail)} />
  )
}
