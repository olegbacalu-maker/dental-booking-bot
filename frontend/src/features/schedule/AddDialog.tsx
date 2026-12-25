import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import { hideDialog, showDialog } from '../patients/card/dialog'
import { day, svcLabel, type DayForm, type NewAppt } from './day'
import { DurSelect, useDurPick } from './DurPick'
import { HourSelect, MinPick } from './MinPick'
import { AsControl, RoomSelect } from './RoomPick'
import { busyInfo, CONTROL, CONTROL_DUR, type BusyInfo } from './move'
import { PatientName, PhoneHit, personRow, usePatientPick, type PickRow } from './PatientPick'
import { SmsCheck, useSmsBox } from './SmsBox'
import { EarlierCheck } from './Earlier'
import { firstHour, nowOf, whenLine } from './when'
import { labRows, missLine, missRows, patientMarks, type MarkRow } from './marks'

/* «Programare nouă» окном. Врачи и часы — из `form` даты окна, не из колонок канвы: там стоит и выключенный
   врач с записями дня, и запись ему ответила бы `bad_off`. Закрывается только удачей. */
const T = {
  title: 'Programare nouă',
  date: 'Data',
  doctor: 'Medic',
  service: 'Serviciu',
  noPhone: 'fără telefon',
  birth: 'Data nașterii (opț.)',
  go: 'Adaugă programarea',
  phone: 'Telefon',
  close: 'Închide',
  // та же фраза, что у канвы закрытого дня (`DashCanvas`)
  closed: 'Zi liberă — clinica este închisă',
  // визит с бумаги: дата в прошлом
  pastWarn: 'Data este în trecut.',
  happened: 'Vizita a avut loc — intră direct ca finalizată',
  happenedHint: 'Pentru istoricul de pe hârtie: vizita contează pentru Rechemări de la această dată.',
  pickDoctor: 'Alegeți medicul…',
  people: 'Fișă existentă:',
  dosar: 'dosar',
} as const

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/

interface Props {
  open: boolean
  form: DayForm
  /** День экрана для поля даты; экран ставит окну `key` по дню — смена дня начинает запись заново. */
  date: string
  /** Врач экрана (`''` — «Toți medicii»): форма другого дня спрашивается в
   *  том же составе, что день экрана. */
  of: string
  busy: boolean
  onClose: () => void
  /** `fail` — слово отказа В ОКНО (как у `SlotDialog`): плашка экрана под
   *  открытым `<dialog>` не видна (top layer). Так у обоих хозяев окна — дня
   *  журнала и окна шапки (`NewApptHost`). */
  onAdd: (body: NewAppt & { pid?: number }, fail: (text: string, code?: string, data?: unknown) => void) => Promise<boolean>
  preset?: AddPreset | undefined
  /** Заголовок окна вместо «Programare nouă» — когда запись продолжает другую. */
  title?: string | undefined
  /** Строка над формой: откуда запись (событие календаря, прошлый визит). */
  note?: ReactNode | undefined
  /** Пациент известен заранее (следующий визит): окно открывается с выбранной
   *  фишей, без списка `people`; «Alt pacient» по-прежнему снимает выбор. */
  person?: PickRow | undefined
  /** Фиши, похожие на пациента записи: выбранная получает запись по номеру
   *  фиши, имя и телефон окна тогда не читаются. */
  people?: AddPerson[] | undefined
  /** Врача выбирает человек: без `preset.doctor` окно не ставит первого молча. */
  askDoctor?: boolean | undefined
  /** Фиша экрана под окном (окно шапки поверх фиши): первая строка «Recenți», не подстановка. */
  here?: number | undefined
  /** Полоса под строкой времени: чего просил пациент. */
  band?: string | undefined
  /** Строка под полем имени; место занято, пока окно открыто, — выбор фиши его не меняет. */
  about?: string | undefined
  /** Строка под кнопкой записи. */
  foot?: string | undefined
}

/** `file_no` — у фиш с одним номером телефона: различает их номер дела. */
export interface AddPerson { id: number; name: string; phone: string; file_no?: string }

export interface AddPreset {
  date?: string
  time?: string
  duration?: number
  doctor?: string
  service?: string
  name?: string
  phone?: string
  room?: string
  pid?: number
}

/** Форма записи на дату окна; `form: null` — не пришла. */
interface Got {
  at: string
  form: DayForm | null
}

export function AddDialog({
  open, form, date, of, busy, onClose, onAdd, preset, title, note, person: known, people, askDoctor, here, band, about, foot,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const formId = useId()
  const [at, setAt] = useState(preset?.date ?? date)
  const seedTime = preset?.time ?? form.time
  const [got, setGot] = useState<Got | null>(null)
  const [doctorPick, setDoctorPick] = useState(preset?.doctor ?? '')
  const [timePick, setTimePick] = useState(seedTime ? `${seedTime.split(':')[0]}:00` : '')
  const [minute, setMinute] = useState(Number(seedTime.split(':')[1] ?? 0) || 0)
  // момент открытия: с идущими часами нетронутый час перескочил бы под рукой человека
  const [now] = useState(() => nowOf(form))
  const [roomPick, setRoomPick] = useState(preset?.room ?? '')
  const [service, setService] = useState(
    form.services.find((x) => x.id === preset?.service)?.id ?? form.services[0]?.id ?? '')
  const [phone, setPhone] = useState(preset?.phone ?? '')
  const [noPhone, setNoPhone] = useState(false)
  const [early, setEarly] = useState(false)
  const [birth, setBirth] = useState('')
  const [fail, setFail] = useState('')
  const [failCode, setFailCode] = useState('')
  const [busyAt, setBusyAt] = useState<BusyInfo | null>(null)
  const [marks, setMarks] = useState<{ key: string; rows: MarkRow[] } | null>(null)
  const seed = people?.find((x) => x.id === preset?.pid)
  const pick = usePatientPick(phone, noPhone, known ?? (seed ? personRow(seed) : null), preset?.name ?? '')
  const person = pick.picked
  const pid = person?.id ?? null
  const sms = useSmsBox(form.sms, person ? person.phone : phone, person ? !person.phone : noPhone)
  const dur = useDurPick(form.services, service, form,
    preset?.duration ?? (preset?.room === CONTROL ? CONTROL_DUR : undefined))
  /* «сегодня» — `birth_max` формы (день клиники), не часы браузера. Галочка включена сразу: визит задним
     числом заводят ради бумажной истории, а забытая оставила бы его «programată» без часов отзыва */
  const past = ISO_DAY.test(at) && at < form.birth_max
  const [happened, setHappened] = useState(true)

  const other = at !== date && ISO_DAY.test(at)
  /* пока ответ в пути — последний пришедший список, а кнопка ждёт */
  const pending = other && got?.at !== at
  const f = (other && got?.form) || form
  /* список — именно этой даты (а не запасной): только тогда пустой список
     вправе сказать «клиника закрыта» */
  const sure = !other || (got?.at === at && got.form !== null)
  const doctor = f.times[doctorPick] ? doctorPick : f.doctor
  const noDoctor = !!askDoctor && f.doctors.length > 1 && !f.times[doctorPick]
  const times = f.times[doctor] ?? f.hours
  const hour = times.includes(timePick) ? timePick : firstHour(times, at, now)
  const hh = hour.split(':')[0] ?? ''
  const time = hour ? `${hh}:${String(minute).padStart(2, '0')}` : ''
  const rooms = f.doctors.find((x) => x.id === doctor)?.rooms ?? []
  const parallel = !!f.doctors.find((x) => x.id === doctor)?.parallel
  /* выбор держится, пока он есть у врача: другой врач — снова «первый свободный» */
  const room = rooms.length > 1 && rooms.some((r) => r.id === roomPick) ? roomPick : ''

  useEffect(() => {
    if (open) showDialog(ref.current)
    else hideDialog(ref.current)
  }, [open])

  /* счёт неявок, поздних отмен и заказы лаборатории — фиши, дня и врача записи; ответ для прежней тройки не
     показывается */
  const markDoc = noDoctor ? '' : doctor
  const markKey = pid !== null && ISO_DAY.test(at) ? `${pid}|${at}|${markDoc}` : ''
  useEffect(() => {
    if (!open || pid === null || !markKey) return
    const ctl = new AbortController()
    patientMarks(pid, at, markDoc, ctl.signal).then(
      // счёт — подсказка: ответ не того вида или отказ сети окно не трогают, запись идёт как шла
      (r) => {
        const x = r.data
        if (!ctl.signal.aborted && Array.isArray(x.noshow) && Array.isArray(x.late_cancel) && Array.isArray(x.lab)) {
          const lab = labRows(x.lab, at)
          // в клетке поля даты рождения две строки: с лабораторией неявки и поздние отмены сходятся в одну
          setMarks({ key: markKey, rows: [...(lab.length ? missLine(x, at) : missRows(x, at)), ...lab] })
        }
      },
      () => undefined,
    )
    return () => ctl.abort()
  }, [open, pid, at, markDoc, markKey])
  const markRows = person && marks?.key === markKey ? marks.rows : []

  useEffect(() => {
    if (!open || !other) return
    const ctl = new AbortController()
    day.get(at, of, '', ctl.signal).then(
      (r) => {
        if (!ctl.signal.aborted) {
          setGot({ at, form: r.data.date === at ? r.data.form : null })
        }
      },
      () => { if (!ctl.signal.aborted) setGot({ at, form: null }) },
    )
    return () => ctl.abort()
  }, [open, other, at, of])

  async function submit(e: FormEvent | null, asControl = false) {
    e?.preventDefault()
    setFail('')
    setFailCode('')
    const who = person
      ? { name: person.name, phone: person.phone, nophone: !person.phone, pid: person.id }
      : { name: pick.name, phone: noPhone ? '' : phone, nophone: noPhone }
    const lane = asControl ? CONTROL : room
    /* «ca control» с нетронутой длительностью — короткая, как в полосе */
    const durField = asControl && !dur.field.duration ? { duration: CONTROL_DUR } : dur.field
    const earlyField = early && !who.nophone ? { earlier: true } : {}
    const ok = await onAdd({ date: at, time, doctor, service, ...who, birth, ...sms.field, ...earlyField,
      ...durField, ...(lane ? { room: lane } : {}), ...(past ? { done: happened } : {}) },
    (text, code, data) => { setFail(text); setFailCode(code ?? ''); setBusyAt(busyInfo(data)) })
    if (ok) onClose()
  }

  /* «Alege HH:MM»: ближайшее свободное время основной колонки — в поля часа и минуты */
  const pickNext = (t: string) => {
    const [h, m] = t.split(':')
    setTimePick(`${h}:00`)
    setMinute(Number(m) || 0)
    setFail('')
    setFailCode('')
    setBusyAt(null)
  }

  const pickRoom = (id: string) => {
    setRoomPick(id)
    setFail('')
    setFailCode('')
    if (id === CONTROL && !dur.field.duration) dur.pick(CONTROL_DUR)
  }

  return (
    <dialog ref={ref} onClose={onClose} className="dp-adddlg">
      <div className="dp-addbox">
        <div className="dlg-head">
          <span><Icon name="plus" /> {title ?? T.title}</span>
          <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
        </div>
        <p className="dp-when" data-empty={hour ? undefined : ''}>
          <Icon name="clock" /> <span>{whenLine(at, hour, minute, dur.bad ? 0 : dur.value)}</span>
        </p>
        {band ? <p className="dp-when dp-when-req"><Icon name="tray" /> <span>{band}</span></p> : null}
        <form id={formId} className="dlg-form dp-addform" onSubmit={submit}>
          {note ? <p className="hint dp-m0 dp-addnote">{note}</p> : null}
          <div className="dp-addrow">
            <label className="dlab">{T.date}
              <input type="date" value={at} onChange={(e) => setAt(e.target.value)} required />
            </label>
            <HourSelect hours={times} value={hour} onPick={setTimePick} />
          </div>
          {times.length
            ? <MinPick hh={hh} value={minute} step={f.step ?? 5} onPick={setMinute} />
            : null}
          {/* пустой список значит одно: у клиники в этот день нет часов
              (`form_spec` подменяет пустое окно врача часами клиники) */}
          {sure && !times.length ? <p className="hint dp-m0">{T.closed}</p> : null}
          {f.doctors.length === 1
            ? <b className="dp-adddoc">{f.doctors[0]?.name}</b>
            : (
              <select value={noDoctor ? '' : doctor} onChange={(e) => setDoctorPick(e.target.value)}
                      aria-label={T.doctor} required={noDoctor}>
                {noDoctor ? <option value="">{T.pickDoctor}</option> : null}
                {f.doctors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            )}
          <div className="dp-addrow dp-svcrow">
            <select value={service} onChange={(e) => setService(e.target.value)}
                    aria-label={T.service}>
              {form.services.map((x) => <option key={x.id} value={x.id}>{svcLabel(x)}</option>)}
            </select>
            <DurSelect box={dur} />
          </div>
          {rooms.length > 1
            ? <RoomSelect rooms={rooms} value={room} onPick={pickRoom} auto /> : null}
          {people?.length ? (
            <div className="dp-addpeople">
              <span className="hint">{T.people}</span>
              {people.map((x) => (
                <button key={x.id} type="button" className={`dp-addperson${pid === x.id ? ' on' : ''}`}
                        aria-pressed={pid === x.id} onClick={() => pick.setPicked(pid === x.id ? null : personRow(x))}>
                  {x.name}{x.file_no ? ` · ${T.dosar} ${x.file_no}` : x.phone ? ` · ${x.phone}` : ''}
                </button>
              ))}
            </div>
          ) : null}
          <PatientName pick={pick} here={here} required onPhone={(p) => { if (!phone) setPhone(p) }} />
          {about ? <p className="hint dp-m0">{about}</p> : null}
          <span className={`dp-pick${pick.phoneHit && !person ? ' has-pill' : ''}`}>
            <input value={person ? person.phone : noPhone ? '' : phone}
                   onChange={(e) => setPhone(e.target.value)} aria-label={T.phone}
                   placeholder={T.phone} required={!noPhone && !person} disabled={noPhone || !!person} />
            <PhoneHit pick={pick} />
          </span>
          <div className="dp-addrow">
            <label className="nophone">
              <input type="checkbox" checked={noPhone} disabled={!!person}
                     onChange={(e) => setNoPhone(e.target.checked)} /> {T.noPhone}
            </label>
            <SmsCheck box={sms} />
            <EarlierCheck checked={early} disabled={person ? !person.phone : noPhone} onChange={setEarly} />
          </div>
          {/* дата рождения уже в выбранной фише: поле прячется, но место держит, и в его клетке встаёт счёт
              неявок и поздних отмен — окно не прыгает */}
          <div className="dp-addslot">
            <label className={`dlab${person ? ' dp-pick-off' : ''}`} aria-hidden={person ? true : undefined}>{T.birth}
              <input type="date" value={birth} max={form.birth_max}
                     onChange={(e) => setBirth(e.target.value)} />
            </label>
            {markRows.length ? (
              <ul className="dp-addmarks">
                {markRows.map((m) => (
                  <li key={m.key} className={m.cls} title={m.title}>
                    <Icon name={m.icon} /><span>{m.end ? m.full.slice(0, -m.end.length) : m.full}</span>
                    {m.end ? <span className="dp-mk-end">{m.end}</span> : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
          {past && (
            <div className="dp-past">
              <span className="dp-past-w"><Icon name="clock" /> {T.pastWarn}</span>
              <label className="nophone">
                <input type="checkbox" checked={happened} onChange={(e) => setHappened(e.target.checked)} /> <b>{T.happened}</b>
              </label>
              <small className="hint">{T.happenedHint}</small>
            </div>
          )}
        </form>
        {/* вне формы: поля прокручиваются, а кнопка и слово отказа видны на любой высоте экрана */}
        <div className="dlg-form dp-addgo">
          {fail ? <div className="banner err" role="alert">{fail}</div> : null}
          {/* отказ «врач занят» у врача с Control — та же запись в полосу, явным нажатием */}
          {fail && failCode === 'conflict' && parallel && room !== CONTROL
            ? <AsControl disabled={busy} onClick={() => { void submit(null, true) }}
                next={busyAt?.next ?? null} onNext={pickNext} /> : null}
          <button form={formId} disabled={busy || pending || !times.length || dur.bad || noDoctor}>{T.go}</button>
          {foot ? <p className="hint dp-m0">{foot}</p> : null}
        </div>
      </div>
    </dialog>
  )
}
