import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Icon } from '../../components/Icon'
import { useDialogFromOrigin } from '../patients/card/dialog'
import { focusHour } from './dashFx'
import { whenAct } from '../../components/confirm'
import { holdWas, type HoldSlot } from './dash'
import { svcLabel, type NewAppt, type NewNote } from './day'
import { DurSelect, useDurPick } from './DurPick'
import { MinPick } from './MinPick'
import { CONTROL, CONTROL_DUR, freeRoom, hasControl, laneOf, lanesOf, mainLanes, roomShared, type Occupies,
  type Room } from './move'
import { AsControl, RoomSelect, sharedWarn } from './RoomPick'
import { hourMinutes, slotTimes, takenMinutes, type Slot, type SlotFormView } from './slot'
import { PatientName, PhoneHit, usePatientPick } from './PatientPick'
import { SmsCheck, useSmsBox } from './SmsBox'
import { EarlierCheck } from './Earlier'
import { whenLine } from './when'

/* Окно пустого часа: записать пациента или заблокировать часы заметкой. Новая ячейка — новое окно (ключ
   «врач|час»); закрывается только удачей — отказ оставляет набранное и печатается в окне. */
const T = {
  appt: 'Programare',
  note: 'Notiță / blocare',
  service: 'Serviciu',
  phone: 'Telefon',
  noPhone: 'fără telefon',
  birth: 'Data nașterii (opț.)',
  go: 'Adaugă programarea',
  text: 'ex.: pauză de masă, ședință, rezervat telefonic…',
  until: 'până la ora',
  goNote: 'Salvează notița (blochează orele)',
  close: 'Închide',
  held: 'Rezervat de pe telefon, fără pacient',
  keep: (by: string, at: string) =>
    `${[by, at].filter(Boolean).join(' · ')}. Ora este păstrată — completați pacientul și salvați.`,
  noStart: (hh: string, dur: number) =>
    `Medicul nu are niciun început liber în ora ${hh}:00 pentru ${dur} min.`,
  noStartRoom: (hh: string, dur: number) =>
    `Cabinetul ales nu are niciun început liber în ora ${hh}:00 pentru ${dur} min.`,
  noFit: (at: string, dur: number) =>
    `De la ${at} nu încap ${dur} min până la următoarea programare — alegeți o durată mai scurtă sau alt început.`,
} as const

/** Слово отказа — колбэком в окно, не плашкой экрана; `code` — код сервера (`conflict`…). */
export type Fail = (text: string, code?: string) => void

interface Props {
  open: boolean
  slot: Slot
  date: string
  form: SlotFormView
  noteEnds: number[]
  taken: Occupies[]
  rooms?: readonly Room[]
  others?: Occupies[]
  /** Команда в пути — кнопки заперты: второй щелчок дал бы отказ `dup` вторым ответом на одно действие. */
  busy: boolean
  onClose: () => void
  onAdd: (body: NewAppt, fail: Fail) => Promise<boolean>
  onNote: (body: NewNote, fail: Fail) => Promise<boolean>
  /** Окно открыто на брони с телефона: запись займёт её час, заметки здесь нет. */
  hold?: HoldSlot['hold'] | undefined
  /** Кнопка брони: освободить час. */
  onFree?: ((id: number, to: string, fail: Fail) => Promise<boolean>) | undefined
}

const NO_ROOMS: readonly Room[] = []
const NO_BLOCKS: Occupies[] = []

/** Кто держал фокус с рамкой клавиатуры, когда окно попросили: открывшему мышью возвращать нечего (`components/dialog`). */
function keyboardOpener(): HTMLElement | null {
  const a = document.activeElement
  if (!(a instanceof HTMLElement) || a === document.body) return null
  try {
    return a.matches(':focus-visible') ? a : null
  } catch {
    return a
  }
}

export function SlotDialog({ open, slot, date, form, noteEnds, taken, rooms = NO_ROOMS,
  others = NO_BLOCKS, busy, onClose, onAdd, onNote, hold, onFree }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [back] = useState(keyboardOpener)
  const [tab, setTab] = useState<'a' | 'n'>('a')
  const [fail, setFail] = useState('')
  const [failCode, setFailCode] = useState('')
  const [service, setService] = useState(form.services[0]?.id ?? '')
  /* щелчок по полосе Control — окно сразу с короткой длительностью */
  const dur = useDurPick(form.services, service, form,
    hold?.dur ?? (slot.room === CONTROL ? CONTROL_DUR : undefined))
  const self = hold?.id ?? -1
  const hh = slot.hour.split(':')[0] ?? ''
  const step = form.step ?? 5
  /* с длиной не по правилу считать нечего — меряем кратчайшим визитом */
  const span = dur.bad || !dur.value ? step : dur.value
  const many = rooms.length > 1
  /* кабинет выбран руками — занятость считается только по нему */
  const [roomPick, setRoomPick] = useState(many ? slot.room ?? '' : '')
  const ctl = hasControl(rooms)
  /* без выбора — только основные дорожки: в Control сервер сам не кладёт */
  const scope = roomPick ? [laneOf(taken, roomPick)] : lanesOf(taken, mainLanes(rooms))
  const off = takenMinutes(scope, Number(hh), span, step, self)
  const firstFree = hourMinutes(step).find((m) => !off.has(m))
  const none = firstFree === undefined
  /* Минута щелчка держится, даже когда услуга по умолчанию в неё не влезает: окно
     говорит, что не влезло, а не уводит запись на другой конец часа. */
  const [aimed, setAimed] = useState(slot.minute !== undefined)
  const [minute, setMinute] = useState(slot.minute ?? firstFree ?? 0)
  const tight = aimed && off.has(minute)
  /* выбранный старт стал занят (новая канва, другая длительность) — на первый свободный */
  if (!aimed && !none && off.has(minute)) setMinute(firstFree)
  const [phone, setPhone] = useState('')
  const [noPhone, setNoPhone] = useState(false)
  const [early, setEarly] = useState(false)
  const [birth, setBirth] = useState('')
  const pp = usePatientPick(phone, noPhone)
  const person = pp.picked
  const name = person ? person.name : pp.name
  const sms = useSmsBox(form.sms, person ? person.phone : phone, person ? !person.phone : noPhone)
  const who = person
    ? { name: person.name, phone: person.phone, nophone: !person.phone, pid: person.id }
    : { name, phone: noPhone ? '' : phone, nophone: noPhone }
  const [text, setText] = useState('')
  const [until, setUntil] = useState(0)

  const { atime, ntime, ends } = slotTimes(slot.hour, minute, noteEnds)
  const start = Number(hh) * 60 + minute
  const room = roomPick || freeRoom(taken, mainLanes(rooms), start, span, self) || rooms[0]?.id || ''
  const shared = !none && !tight && roomShared(others, room, start, span)

  useDialogFromOrigin(ref, open)
  /* Кнопка записи на время запроса выключена, и браузер уводит с неё фокус в документ: закрытое окно его уже не
     возвращает. Пришедшему с клавиатуры фокус возвращается на час, с которого он открыл окно. */
  const settled = useRef(false)
  useEffect(() => {
    if (open || !back) return
    /* плитку брони новая канва снимет вместе с фокусом: он уходит на её час */
    const cell = settled.current
      ? document.querySelector<HTMLElement>(`.gcol[data-dk="${CSS.escape(slot.dk)}"] .gcell[data-h="${Number(hh)}"]`) : null
    if (cell) { focusHour(cell); return }
    if (!back.isConnected) return
    const a = document.activeElement
    if (!a || a === document.body) focusHour(back)
  }, [open, back, slot.dk, hh])

  const failWith: Fail = (text, code) => { setFail(text); setFailCode(code ?? '') }

  async function submitAppt(e: FormEvent | null, asControl = false) {
    e?.preventDefault()
    setFail('')
    setFailCode('')
    const lane = asControl ? CONTROL : roomPick
    /* «ca control» с нетронутой длительностью — короткая, как в полосе */
    const durField = asControl && !dur.field.duration ? { duration: CONTROL_DUR } : dur.field
    const earlyField = early && !who.nophone ? { earlier: true } : {}
    const ok = await onAdd({ date, time: atime, doctor: slot.dk, service, ...who, birth, ...sms.field, ...earlyField, ...durField,
      ...(lane ? { room: lane } : {}), ...(hold ? { hold: hold.id, was: holdWas(date, slot) } : {}) }, failWith)
    settled.current = ok && !!hold
    if (ok) onClose()
  }

  const pickRoom = (id: string) => {
    setRoomPick(id)
    setFail('')
    setFailCode('')
    if (id === CONTROL && !dur.field.duration) dur.pick(CONTROL_DUR)
  }

  async function submitNote(e: FormEvent) {
    e.preventDefault()
    setFail('')
    const ok = await onNote({ date, time: ntime, doctor: slot.dk, text,
      until: until || ends[0] || Number(hh) + 1 }, setFail)
    if (ok) onClose()
  }

  async function free(to: string) {
    if (!hold || !onFree) return
    failWith('')
    settled.current = await onFree(hold.id, to, failWith)
    if (settled.current) onClose()
  }

  const pick = (m: number) => { setMinute(m); setAimed(false); setFail(''); setFailCode('') }
  const warn = fail || (tight ? T.noFit(atime, span)
    : none ? (roomPick ? T.noStartRoom : T.noStart)(hh, span) : '')
  const warnNode = warn ? <div className="banner err" role="alert">{warn}</div> : null

  return (
    <dialog ref={ref} onClose={onClose}>
      <div className="dlg-head">
        <span>{slot.name} — {atime}</span>
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      {tab === 'a' ? (
        <p className="dp-when"><Icon name="clock" /> <span>{whenLine(date, slot.hour, minute, dur.bad ? 0 : dur.value)}</span></p>
      ) : null}
      {hold ? null : (
      <div className="dlg-tabs">
        <button type="button" className={`tabbtn${tab === 'a' ? ' on' : ''}`}
                onClick={() => setTab('a')}><Icon name="user" /> {T.appt}</button>
        <button type="button" className={`tabbtn${tab === 'n' ? ' on' : ''}`}
                onClick={() => setTab('n')}><Icon name="note" /> {T.note}</button>
      </div>
      )}
      {tab === 'a' ? (
        <form className="dlg-form" onSubmit={submitAppt}>
          {hold ? (
            <div className="dp-holdband">
              <Icon name="mobile" />
              <span><b>{T.held}</b><small>{T.keep(hold.by, hold.at)}</small></span>
            </div>
          ) : null}
          <MinPick hh={hh} value={minute} step={step} taken={off} onPick={pick} />
          <div className="dp-addrow dp-svcrow">
            <select value={service} onChange={(e) => setService(e.target.value)}
                    aria-label={T.service}>
              {form.services.map((x) => <option key={x.id} value={x.id}>{svcLabel(x)}</option>)}
            </select>
            <DurSelect box={dur} />
          </div>
          {many ? <RoomSelect rooms={rooms} value={room} onPick={pickRoom} /> : null}
          <PatientName pick={pp} required onPhone={(p) => { if (!phone) setPhone(p) }} />
          <span className={`dp-pick${pp.phoneHit && !person ? ' has-pill' : ''}`}>
            <input value={person ? person.phone : noPhone ? '' : phone} onChange={(e) => setPhone(e.target.value)}
                   aria-label={T.phone} placeholder={T.phone} required={!noPhone && !person} disabled={noPhone || !!person} />
            <PhoneHit pick={pp} />
          </span>
          <div className="dp-addrow">
            <label className="nophone">
              <input type="checkbox" checked={noPhone} disabled={!!person}
                     onChange={(e) => setNoPhone(e.target.checked)} /> {T.noPhone}
            </label>
            <SmsCheck box={sms} />
            <EarlierCheck checked={early} disabled={person ? !person.phone : noPhone} onChange={setEarly} />
          </div>
          {/* дата рождения уже в выбранной фише: поле прячется, но место держит — окно не прыгает */}
          <label className={`dlab${person ? ' dp-pick-off' : ''}`} aria-hidden={person ? true : undefined}>{T.birth}
            <input type="date" value={birth} max={form.birth_max}
                   onChange={(e) => setBirth(e.target.value)} />
          </label>
          {warnNode}
          {/* основная занята (подсказка канвы или отказ сервера) — выход явным действием */}
          {ctl && roomPick !== CONTROL && warn && (none || tight || failCode === 'conflict')
            ? <AsControl disabled={busy || !name || (!person && !noPhone && !phone)}
                onClick={() => { void submitAppt(null, true) }} /> : null}
          {shared && !warn ? <div className="banner warn" role="status">{sharedWarn(rooms, room)}</div> : null}
          <button disabled={busy || none || tight || dur.bad}>{T.go}</button>
          {hold?.actions.length ? (
            <div className="dp-card-neg dp-holdfree">
              {hold.actions.map((a) => (
                <button key={a.to} type="button" className={`dp-card-quiet ${a.cls}`} disabled={busy}
                        onClick={() => { void whenAct(a, (to) => { void free(to) }) }}>{a.label}</button>
              ))}
            </div>
          ) : null}
        </form>
      ) : (
        <form className="dlg-form" onSubmit={submitNote}>
          <input value={text} onChange={(e) => setText(e.target.value)}
                 placeholder={T.text} maxLength={120} required />
          <label className="dlab">{T.until}
            <select value={until || ends[0] || ''}
                    onChange={(e) => setUntil(Number(e.target.value))}>
              {ends.map((e) => <option key={e} value={e}>{e}:00</option>)}
            </select>
          </label>
          {fail ? <div className="banner err" role="alert">{fail}</div> : null}
          <button disabled={busy || !ends.length}>{T.goNote}</button>
        </form>
      )}
    </dialog>
  )
}
