import { useEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { roCount } from '../../utils/plural'
import { AddDialog, type AddPreset } from './AddDialog'
import { canvasDrag, dash, type TelAct, type TelDone, type TelInboxModel, type TelRow, type TelWindowData } from './dash'
import { clinicNow, clinicTz } from './dashFx'
import { day, type DayForm, type DayModel, type NewAppt } from './day'
import type { Drag } from './move'
import { Reschedule, type MoveBody } from './Reschedule'
import { clockOf, dayOf, whenWall } from './telWhen'

/* Пришедшее с телефонов сотрудников: спорное раскрыто и ждёт человека, вошедшее — одной строкой.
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

interface Props {
  m: TelInboxModel | undefined
  busy: boolean
  onAct: (a: TelAct, r: TelRow) => void
}

export function TelInbox({ m, busy, onAct }: Props) {
  const [more, setMore] = useState(false)
  if (!m || (!m.n_open && !m.n_done)) return null
  const today = clinicNow(clinicTz(), new Date()).day
  const wait = m.n_open > 0
  const span = m.from && m.to ? T.span(whenWall(m.from, today), whenWall(m.to, today)) : ''
  const title = span ? T.offlineTitle : T.title
  const names = m.done.map((x) => x.name).filter(Boolean).join(', ')
  return (
    <section className={`tel-in${wait ? ' wait' : ''}`} aria-label={title}>
      {wait && (
        <header className="tel-h">
          <Icon name="mobile" />
          <span className="tel-t"><b>{title}</b>{span && <small>{span}</small>}</span>
          <span className="tel-n">{roCount(m.n_open, OPEN)}</span>
        </header>
      )}
      {wait && (
        <ul className="tel-l">
          {m.open.map((r) => {
            const asked = askedLine(r, today)
            const why = whyLine(r, asked, today)
            return (
              <li key={r.id} data-tel-id={r.id}>
                <div className="tel-b">
                  <span className="tel-w"><b>{r.who?.name || r.by || T.title}</b>
                    {r.who?.nou && <> · {T.fresh}</>}{r.who?.phone && <> · {r.who.phone}</>}</span>
                  {asked && <span className="tel-a">{asked}</span>}
                  {why && <span className="tel-y">{why}</span>}
                </div>
                <div className="tel-g">
                  {r.acts.map((a) => (
                    <button key={a} type="button" className={`tel-btn${a === 'alege' ? ' go' : ''}`} disabled={busy}
                      onClick={() => onAct(a, r)}>{actWord(a, r)}</button>
                  ))}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {m.n_done > 0 && (
        <>
          <button type="button" className="tel-d" aria-expanded={more} title={wait ? undefined : span || undefined}
            onClick={() => setMore((x) => !x)}>
            <Icon name="check" />
            <span className="tel-dn">{!wait && `${T.title} · `}<b>{roCount(m.n_done, ENTERED)}</b>{names && ` · ${names}`}</span>
            <Icon name="chev-r" />
          </button>
          {more && <ul className="tel-e">{m.done.map((x) => <li key={x.id}><DoneRow x={x} today={today} /></li>)}</ul>}
        </>
      )}
    </section>
  )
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
