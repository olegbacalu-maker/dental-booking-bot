import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { hideDialog, showDialog } from '../patients/card/dialog'
import { svcLabel, type FormService } from './day'
import { HourSelect, MinPick } from './MinPick'
import { clashLanes, CONTROL, freeRoom, hhmm, laneOf, lanesOf, mainLanes, roomShared, sameSlot, type Drag, type Occupies,
  type Room, type Target } from './move'
import { AsControl, RoomSelect, sharedWarn } from './RoomPick'
import { takenMinutes } from './slot'
import { dayShort } from './when'

/* Подтверждение переноса: перетащить мышью легко случайно, а визиту уже назвали время; «De la» — чтобы
   вернуть уехавший блок. Занятость — подсказка: правду говорит сервер под замком. */
const T = {
  title: 'Mutare programare',
  who: 'Pacient',
  from: 'De la',
  to: 'La',
  no: 'Anulează',
  yes: 'Da, mută',
  close: 'Închide',
  date: 'Data',
  doctor: 'Medic',
  room: 'Cabinet',
  noRoom: '—',
  busyDoc: (at: string) => `Medicul are deja o programare la ${at}.`,
  busyRoom: (at: string) => `Cabinetul ales este ocupat de la ${at}.`,
  asControl: 'Mută în Control',
  // та же фраза, что у канвы закрытого дня (`DashCanvas`) и окна записи
  closed: 'Zi liberă — clinica este închisă',
  noHours: 'Medicul nu are program în ziua aleasă.',
  offHour: (at: string) => `Medicul nu are program la ora ${at}.`,
  past: 'Atenție: data aleasă este în trecut.',
  copyTitle: 'Copiere programare',
  copyYes: 'Da, copiază',
  svc: 'Procedură',
  svcPick: 'alegeți procedura',
  svcGone: (was: string) => (was ? `Procedura „${was}” nu mai este în lista de programări — alegeți alta pentru copie.`
    : 'Programarea nu are o procedură din listă — alegeți una pentru copie.'),
  copyNote: (at: string) => `Programarea de la ${at} rămâne pe loc. Copia este o programare nouă: neconfirmată, fără SMS trimis.`,
} as const

const NO_ROOMS: readonly Room[] = []
const NO_BLOCKS: Occupies[] = []

/** День и врач, которые выбирают в окне (вход из окна визита). */
export interface MovePick {
  /** День окна и день, на котором запись стоит сейчас. */
  date: string
  from: string
  /** «Сегодня» клиники — его даёт сервер; пусто — о прошедшем дне окно молчит. */
  today: string
  doctors: readonly { id: string; name: string }[]
  /** Канвы дня окна нет: подсказки молчат, кнопка ждёт. */
  pending: boolean
  /** В выбранный день у клиники нет часов вовсе. */
  closed: boolean
  /** Отказ сервера — его словами, в окне: плашка экрана под окном не видна. */
  fail: string
  /** Хоть у одного врача, которого можно выбрать, кабинетов несколько: место под поле
   *  «Cabinet» занято у любого врача, иначе окно меняло бы высоту при смене врача. */
  roomSpace: boolean
  onDate: (iso: string) => void
  onDoctor: (dk: string) => void
  /** Выбрали другой час, минуту или кабинет: слово прежнего отказа больше не про это место. */
  onPlace: () => void
}

interface Props {
  open: boolean
  drag: Drag
  /** `dk` читается на каждом рендере (в окне визита врача меняют), `min` и
   *  `room` — начальные значения полей. */
  target: Target
  /** Имя колонки, ИЗ которой тащат, и той, КУДА. */
  fromName: string
  toName: string
  taken: Occupies[]
  rooms?: readonly Room[]
  others?: Occupies[]
  /** Рабочие часы врача-цели («HH:00»); час броска есть в списке всегда. */
  hours: string[]
  step?: number | undefined
  busy: boolean
  pick?: MovePick | undefined
  /** День экрана: карточку принесли с лотка, и строки «De la» и «La» называют день. */
  day?: string | undefined
  onClose: () => void
  /** Копии нужна другая услуга: услугу оригинала (`was`) дверь записи не возьмёт. */
  service?: { was: string; list: readonly FormService[] } | undefined
  /** Минута от полуночи, кабинет, если его выбрали (без него ставит сервер), и услуга, если её выбирали. */
  onMove: (min: number, room?: string, service?: string) => void
}

export function MoveDialog({ open, drag, target, fromName, toName, taken, rooms = NO_ROOMS,
  others = NO_BLOCKS, hours, step = 5, busy, pick, day = '', service, onClose, onMove }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [svc, setSvc] = useState('')
  const dropped = `${String(Math.floor(target.min / 60)).padStart(2, '0')}:00`
  const [hourPick, setHourPick] = useState(dropped)
  const [minute, setMinute] = useState(target.min % 60)
  /* у броска в списке всегда его час; у окна с датой — выбранный: в другой
     день его может не быть, и это говорится словом, а час сам не меняется */
  const shownHour = pick ? hourPick : dropped
  const list = hours.includes(shownHour) ? hours : [shownHour, ...hours].sort()
  const hh = hourPick.split(':')[0] ?? ''
  const hour = Number(hh)
  const min = hour * 60 + minute
  const many = rooms.length > 1
  const [roomChoice, setRoomChoice] = useState(target.room ?? '')
  /* выбор держится, пока он есть у врача: другой врач — снова как решит сервер */
  const roomPick = many && rooms.some((r) => r.id === roomChoice) ? roomChoice : ''
  const scope = roomPick ? [laneOf(taken, roomPick)] : lanesOf(taken, mainLanes(rooms))
  /* копия своему оригиналу мешает, как любой другой визит: себя исключает только перенос */
  const self = drag.copy ? 0 : drag.id
  const off = takenMinutes(scope, hour, drag.dur, step, self)
  const busyAt = clashLanes(scope, min, drag.dur, self)
  /* без выбора — как решит сервер: у того же врача запись остаётся в своём
     кабинете, пока он свободен, иначе первый свободный */
  const own = target.dk === drag.dk && drag.room && rooms.some((r) => r.id === drag.room)
    && clashLanes([laneOf(taken, drag.room)], min, drag.dur, self) < 0 ? drag.room : ''
  const room = roomPick || (own === CONTROL ? '' : own) || freeRoom(taken, mainLanes(rooms), min, drag.dur, self)
    || rooms[0]?.id || ''
  const shared = busyAt < 0
    && roomShared(others.filter((it) => it.id !== self), room, min, drag.dur)
  const nameOf = (id?: string) => {
    const name = rooms.find((r) => r.id === id)?.name
    return name ? ` · ${name}` : ''
  }
  /* основная занята, а полоса Control врача-цели свободна — выход явным нажатием */
  const ctlFree = busyAt >= 0 && roomPick !== CONTROL && rooms.some((r) => r.control)
    && clashLanes([laneOf(taken, CONTROL)], min, drag.dur, self) < 0
  const otherDay = !!pick && pick.date !== pick.from
  /* своё же место: сервер такой перенос принял бы и записал в летопись */
  const same = !otherDay && sameSlot(drag, { dk: target.dk, min, ...(many ? { room } : {}) }, day)
  /* часы дня известны, а выбранного среди них нет — сервер ответил бы отказом */
  const noHour = !!pick && !pick.pending && !hours.includes(hourPick)
  const wait = !!pick && (pick.pending || noHour)
  /* граница дневная, как у предупреждения сервера: прошедший час сегодня — обычная работа */
  const past = otherDay && !!pick.today && pick.date < pick.today
  const pickHour = (h: string) => { setHourPick(h); pick?.onPlace() }
  const pickMinute = (m: number) => { setMinute(m); pick?.onPlace() }
  const pickRoom = (id: string) => { setRoomChoice(id); pick?.onPlace() }
  /* у окна с датой строка одна и режется с хвоста: день и час стоят первыми, имя врача и
     кабинет — после (они же видны в полях ниже) */
  const place = (iso: string, at: number, who: string, lane: string) =>
    [dayShort(iso), hhmm(at), who].filter(Boolean).join(' · ') + lane
  /* с лотка визит несут из другого дня: день называется в обеих строках, иначе «De la 10:00» читалось бы про сегодня */
  const carried = !pick && !!drag.date && !!day
  const fromLine = pick ? place(pick.from, drag.min, fromName, many ? nameOf(drag.room) : '')
    : carried ? place(drag.date ?? '', drag.min, fromName, many ? nameOf(drag.room) : '')
      : `${fromName} · ${hhmm(drag.min)}${many ? nameOf(drag.room) : ''}`
  const toLine = pick ? place(pick.date, min, toName, many ? nameOf(room) : '')
    : carried ? place(day, min, toName, many ? nameOf(room) : '')
      : `${toName} · ${hhmm(min)}${many ? nameOf(room) : ''}`
  /* что окно говорит, по важности: сперва то, что запирает кнопку */
  const says: { tone: 'err' | 'warn'; text: string }[] = []
  if (pick?.fail) says.push({ tone: 'err', text: pick.fail })
  if (noHour) says.push({ tone: 'err', text: pick?.closed ? T.closed : hours.length ? T.offHour(hhmm(hour * 60)) : T.noHours })
  else if (busyAt >= 0) says.push({ tone: 'err', text: (roomPick ? T.busyRoom : T.busyDoc)(hhmm(busyAt)) })
  if (past) says.push({ tone: 'warn', text: T.past })
  if (shared) says.push({ tone: 'warn', text: sharedWarn(rooms, room) })
  const say = (m: { tone: 'err' | 'warn'; text: string }) => (
    <div key={m.text} className={`banner ${m.tone}`} role={m.tone === 'err' ? 'alert' : 'status'}>{m.text}</div>
  )

  useEffect(() => {
    if (open) showDialog(ref.current)
    else hideDialog(ref.current)
  }, [open])


  return (
    <dialog ref={ref} onClose={onClose}>
      <div className="dlg-head">
        <span>{drag.copy ? T.copyTitle : T.title}</span>
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <div className="dlg-form" aria-busy={pick?.pending || undefined}>
        <div className={pick ? 'mv-rows mv-fix' : 'mv-rows'}>
          <div><span>{T.who}</span><b title={pick ? drag.nm : undefined}>{drag.nm}</b></div>
          <div><span>{T.from}</span><b title={pick ? fromLine : undefined}>{fromLine}</b></div>
          <div><span>{T.to}</span><b title={pick ? toLine : undefined}>{toLine}</b></div>
        </div>
        {pick ? (
          <div className="dp-addrow">
            <label className="dlab">{T.date}
              <input type="date" value={pick.date} required onChange={(e) => pick.onDate(e.target.value)} />
            </label>
            <HourSelect hours={list} value={hourPick} onPick={pickHour} />
          </div>
        ) : <HourSelect hours={list} value={hourPick} onPick={pickHour} />}
        <MinPick hh={hh} value={minute} step={step} taken={off} onPick={pickMinute} />
        {/* список врачей приходит с канвой дня: поле стоит с первого кадра, чтобы окно не росло */}
        {pick ? (
          <select value={target.dk} aria-label={T.doctor} disabled={pick.doctors.length < 2}
                  onChange={(e) => pick.onDoctor(e.target.value)}>
            {pick.doctors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        ) : null}
        {many ? <RoomSelect rooms={rooms} value={room} onPick={pickRoom} /> : null}
        {/* у врача без выбора кабинета поле стоит выключенным и называет его кабинет */}
        {!many && pick?.roomSpace ? (
          <label className="dlab dp-hourpick dp-roompick mv-idle">{T.room}
            <select disabled><option>{rooms[0]?.name || T.noRoom}</option></select>
          </label>
        ) : null}
        {/* день и час здесь меняют по многу раз: место под слово — всегда две строки, слово
            одно, самое важное, длинное листается внутри; у броска слова стоят как стояли */}
        {pick ? (
          <div className="mv-say">
            <div className="banner mv-say-room" aria-hidden="true">&nbsp;<br />&nbsp;</div>
            {says[0] ? say(says[0]) : null}
          </div>
        ) : says.map(say)}
        {service ? (
          <label className="dlab mv-svc">{T.svc}
            <select value={svc} required onChange={(e) => setSvc(e.target.value)}>
              <option value="">{T.svcPick}</option>
              {service.list.map((x) => <option key={x.id} value={x.id}>{svcLabel(x)}</option>)}
            </select>
          </label>
        ) : null}
        {service ? <p className="hint mv-copy mv-svc-why">{T.svcGone(service.was)}</p> : null}
        {drag.copy ? <p className="hint mv-copy">{T.copyNote(hhmm(drag.min))}</p> : null}
        {/* в окне с датой отдельной кнопки нет: Control выбирают в поле кабинета */}
        {ctlFree && !pick ? <AsControl label={T.asControl} disabled={busy} onClick={() => onMove(min, CONTROL)} /> : null}
        <div className="mv-act">
          <button type="button" className="mv-no" onClick={onClose}>{T.no}</button>
          <button type="button"
                  onClick={() => (service ? onMove(min, roomPick || undefined, svc) : onMove(min, roomPick || undefined))}
                  disabled={busy || busyAt >= 0 || same || wait || (!!service && !svc)}>
            {drag.copy ? T.copyYes : T.yes}
          </button>
        </div>
      </div>
    </dialog>
  )
}
