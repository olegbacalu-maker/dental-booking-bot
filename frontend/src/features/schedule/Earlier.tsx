import { useEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { roCount } from '../../utils/plural'
import { clinicNow, clinicTz } from './dashFx'
import { earlierApi, EARLIER_WORDS as W, type DeskEarlier, type EarlierGone, type EarlierMark,
  type Place, type PlaceMoved, type PlacePerson } from './waitlist'
import { Fold } from './Fold'

/* «Vrea mai devreme»: галочка в окнах записи и визита, раздел «Locuri eliberate» главной.

   Окна записи — третья галочка в ряду «fără telefon» / «SMS reminder»: высота окна та
   же (правило окон записи). Окно визита — строка под «Confirmare telefonică» с днём и
   автором; подстрочник одной строкой в обоих состояниях — щелчок высоты не меняет.
   Главная — сворачиваемый раздел правой колонки под мини-календарём (календарь
   регистратуре нужнее), свёрнут по умолчанию, в заголовке число мест —
   заголовок одной высоты при любом числе. Раздел стоит, пока у кого-то стоит галочка:
   появляется он только от действия человека (первая галочка), а не каналом.
   «Mută» — два нажатия: проба сервером, потом «Confirmă: joi 14:00». Отказ — словом
   сервера на месте строки «acum: …», высота строки та же.

   SMS о месте (Premium, у места есть `sms`): под местом строка SMS — когда уйдёт первая
   («Trimite acum» снимает паузу), сколько ушло и сколько попросили, или почему SMS нет;
   у человека — слово отдельной строкой во всю ширину строки. Место под строку и под слово
   занято всегда, пустое — невидимым: ушедшая SMS высоту строки не меняет. Пока кто-то
   просит место, заголовок говорит «N cereri» вместо числа мест. Слова причин — сервера. */

const T = {
  title: 'Locuri eliberate',
  hint: 'sunați și mutați',
  places: { one: '{n} loc', few: '{n} locuri', many: '{n} de locuri' },
  free: 'Loc liber',
  want: { one: '{n} pacient vrea mai devreme — în ordinea cererii',
    few: '{n} pacienți vor mai devreme — în ordinea cererii',
    many: '{n} de pacienți vor mai devreme — în ordinea cererii' },
  more: 'încă',
  now: 'acum',
  move: 'Mută',
  confirm: 'Confirmă',
  cancel: 'Renunță',
  drop: 'Nu mai arăta acest loc',
  call: 'Sună',
  none: 'Niciun loc liber acum.',
  noneHint: 'Rândul apare aici singur, când se anulează sau se mută o vizită la medicul lor.',
  waiting: { one: '{n} vrea mai devreme', few: '{n} vor mai devreme', many: '{n} de vor mai devreme' },
  list: 'lista',
  who: 'Vor mai devreme',
  moved: 'Mutări azi',
  movedFrom: 'de pe',
  gone: 'Locul nu mai este liber — rândul pleacă singur.',
  min: 'min',
  cereri: { one: '{n} cerere', few: '{n} cereri', many: '{n} de cereri' },
  smsAt: 'SMS pleacă',
  smsAtHour: 'la',
  send: 'Trimite acum',
  sendHint: 'Trimite SMS-urile acum, fără să mai așteptați 10 minute',
  sms: 'SMS:',
  sent: { one: '{n} trimis', few: '{n} trimise', many: '{n} trimise' },
  asked: { one: '{n} a cerut', few: '{n} au cerut', many: '{n} au cerut' },
  wSent: 'SMS trimis',
  wWant: 'Vrea locul',
  wNo: 'A refuzat',
  wNoHint: 'A apăsat „Nu”',
  wCall: 'Sunați',
  auto: 'automat',
} as const

/** Значок и слово человека по состоянию SMS о месте; `wait` — невидимое место под слово. */
const WORD_ICON = { sent: 'chat', want: 'alarm', no: 'close', call: 'phone', wait: 'chat' } as const

/** Галочка окна записи. Тронутое уходит в тело записи (`earlier: true`); без телефона
 *  звонить о месте некому — галочка выключена. */
export function EarlierCheck({ checked, disabled, onChange }: {
  checked: boolean; disabled: boolean; onChange: (v: boolean) => void
}) {
  return (
    <label className="nophone">
      <input type="checkbox" checked={checked && !disabled} disabled={disabled}
             onChange={(e) => onChange(e.target.checked)} /> {W.check}
    </label>
  )
}

/** Строка окна визита под «Confirmare telefonică»: слово слева, сегмент справа,
 *  подстрочник — кто и с какого дня, или что будет. Нет галочки у записи, но есть
 *  слово сервера («снялась сама», «в паузе») — строка становится этим словом. */
export function EarlierRow({ mark, gone, busy, onSet }: {
  mark: EarlierMark | null | undefined; gone: EarlierGone | null | undefined; busy: boolean
  onSet?: ((on: boolean) => void) | undefined
}) {
  if (!mark) {
    return gone ? <div className="dp-card-early off" role="status"><Icon name="alarm" /> {gone.text}</div> : null
  }
  return (
    <div className="dp-card-early" role="group" aria-label={W.label}>
      <span className="dp-card-call-l"><Icon name="alarm" /> {W.label}</span>
      <span className="dp-card-seg">
        <button type="button" className={`dp-card-seg-b ok${mark.on ? ' on' : ''}`} aria-pressed={mark.on}
          disabled={busy || !onSet} title={mark.on ? W.undo : W.set}
          onClick={() => onSet?.(!mark.on)}>
          {mark.on ? <><Icon name="check" /> {W.on}</> : W.set}
        </button>
      </span>
      {/* одна строка в любом состоянии — длинное слово «снялась сама» целиком в подсказке:
          иначе «Bifează» после него поменял бы высоту окна */}
      <small className="dp-card-early-s" title={!mark.on && gone?.kind === 'moved' ? gone.text : undefined}>
        {mark.on ? W.since.replace('{since}', mark.since).replace('{by}', mark.by) : gone?.kind === 'moved' ? gone.text : W.hint}
      </small>
    </div>
  )
}

type Step = { place: number; appt: number; stage: 'probe' | 'confirm' | 'move' }

/** Призрак места, ушедшего из конверта: строка стоит ещё немного, перечёркнутая, и
 *  уходит сама — по составу НОМЕРОВ, а не ссылке массива (каждый опрос — новый). */
function useGhosts(places: Place[], ms = 4000): Place[] {
  const prev = useRef<Place[]>(places)
  const [ghosts, setGhosts] = useState<Place[]>([])
  useEffect(() => {
    const now = new Set(places.map((p) => p.id))
    const left = prev.current.filter((p) => !now.has(p.id))
    prev.current = places
    if (!left.length) return
    setGhosts((g) => [...g.filter((x) => !now.has(x.id)), ...left])
    const t = window.setTimeout(() => setGhosts((g) => g.filter((x) => !left.includes(x))), ms)
    return () => window.clearTimeout(t)
  }, [places, ms])
  return ghosts
}

/** Раздел «Locuri eliberate» правой колонки главной. */
export const PLACES_ANCHOR = 'locuri-eliberate'

export function PlacesSection({ earlier, busy, onDone, hash = '', ask = 0 }: {
  earlier: DeskEarlier | undefined
  busy: boolean
  /** После команды — спросить живой канал. */
  onDone: () => void
  /** Якорь адреса; `#locuri-eliberate` (повод колокольчика) раскрывает раздел. */
  hash?: string
  /** Счётчик щелчков «Deschide locurile» плашки на главной: каждый раскрывает раздел. */
  ask?: number
}) {
  const [step, setStep] = useState<Step | null>(null)
  /* раскрыть по якорю — это выбор человека, запомненный как щелчок по заголовку; новый ключ
     пересоздаёт секцию с открытым состоянием */
  const asked = hash === `#${PLACES_ANCHOR}`
  const [opened, setOpened] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!asked && !ask) return
    try { localStorage.setItem('dp_fold:places', '1') } catch { /* без памяти */ }
    setOpened((n) => n + 1)
  }, [asked, ask])
  useEffect(() => {
    if (opened) box.current?.scrollIntoView({ block: 'nearest' })
  }, [opened])
  const [refused, setRefused] = useState<Record<string, string>>({})
  const [sendNo, setSendNo] = useState<Record<number, string>>({})
  const places = earlier?.places ?? []
  const ghosts = useGhosts(places)
  if (!earlier || (earlier.n_wait === 0 && !places.length && !earlier.moved.length && !ghosts.length)) return null
  const key = (p: number, a: number) => `${p}:${a}`
  const asks = places.reduce((n, p) => n + p.people.filter((x) => x.sms?.state === 'want').length, 0)
  const today = clinicNow(clinicTz(), new Date()).day

  async function sendNow(p: Place): Promise<void> {
    try {
      await earlierApi.send(p.id)
      setSendNo((r) => Object.fromEntries(Object.entries(r).filter(([k]) => Number(k) !== p.id)))
    } catch (e) {
      setSendNo((r) => ({ ...r, [p.id]: textOf(e) }))
    } finally {
      onDone()
    }
  }

  async function press(p: Place, x: PlacePerson): Promise<void> {
    const k = key(p.id, x.appt)
    if (step?.stage === 'confirm' && step.place === p.id && step.appt === x.appt) {
      setStep({ place: p.id, appt: x.appt, stage: 'move' })
      try {
        await earlierApi.move(p.id, x.appt)
        setStep(null)
        onDone()
      } catch (e) {
        setStep(null)
        setRefused((r) => ({ ...r, [k]: textOf(e) }))
      }
      return
    }
    setStep({ place: p.id, appt: x.appt, stage: 'probe' })
    try {
      await earlierApi.probe(p.id, x.appt)
      setStep({ place: p.id, appt: x.appt, stage: 'confirm' })
    } catch (e) {
      setStep(null)
      setRefused((r) => ({ ...r, [k]: textOf(e) }))
    }
  }

  async function drop(p: Place): Promise<void> {
    try {
      await earlierApi.drop(p.id)
    } finally {
      onDone()
    }
  }

  const shown = [...places, ...ghosts.filter((g) => !places.some((p) => p.id === g.id))]
    .sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time) || a.id - b.id)
  const gone = new Set(ghosts.map((g) => g.id))
  return (
    <div className="desk dp-places" id={PLACES_ANCHOR} ref={box}>
      <Fold key={opened} id="places" className="dk-sec" defaultOpen={false} head={
        <>
          <span className="dk-ico teal"><Icon name="alarm" /></span>
          <span className="dk-st">{T.title}<small>{T.hint}</small></span>
          {asks
            ? <span className="dk-cnt amber"><Icon name="alarm" /> {roCount(asks, T.cereri)}</span>
            : <span className={`dk-cnt ${earlier.n ? 'teal' : 'muted'}`}>{roCount(earlier.n, T.places)}</span>}
        </>
      }>
        <div className="dk-list dp-pl-list">
          {!shown.length && (
            <div className="dp-pl-none">
              <p><Icon name="info" /> <b>{T.none}</b> {T.noneHint}</p>
              {earlier.waiting.length > 0 && <small>{T.who}:</small>}
              {earlier.waiting.map((x) => (
                <small key={x.appt}><AppLink href={`/admin/patient/${x.pid}`}><b>{x.name}</b></AppLink> · {x.doctor}</small>
              ))}
            </div>
          )}
          {shown.map((p) => (
            <div key={p.id} className={`dp-pl${gone.has(p.id) ? ' gone' : ''}`} data-place={p.id}>
              <div className="dp-pl-h">
                <span className="dp-pl-t">{T.free} <b>{p.when}</b></span>
                {!gone.has(p.id) && (
                  <button type="button" className="dk-btn dp-pl-x" title={T.drop} aria-label={`${T.drop}: ${p.when}`}
                    disabled={busy} onClick={() => { void drop(p) }}><Icon name="close" /></button>
                )}
              </div>
              <small className="dp-pl-s">{p.doctor} · {p.minutes} {T.min}</small>
              {gone.has(p.id)
                ? <small className="dp-pl-s">{T.gone}</small>
                : <small className="dp-pl-s">{roCount(p.n, T.want)}</small>}
              {!gone.has(p.id) && p.sms && (
                <PlaceSmsLine p={p} today={today} no={sendNo[p.id]} busy={busy}
                  onSend={earlier.send === false ? undefined : () => { void sendNow(p) }} />
              )}
              {!gone.has(p.id) && p.people.map((x) => {
                const k = key(p.id, x.appt)
                const st = step && step.place === p.id && step.appt === x.appt ? step.stage : null
                const no = refused[k]
                const want = x.sms?.state === 'want'
                return (
                  <div key={x.appt} className={`dk-row dp-pl-p${st === 'confirm' ? ' ask' : ''}${want ? ' want' : ''}`}
                    data-appt={x.appt}>
                    <span className="dk-t dp-pl-q">{x.q}.</span>
                    <div className="dk-b">
                      <AppLink href={`/admin/patient/${x.pid}`}><b>{x.name}</b></AppLink>
                      {x.phone ? (
                        <AppLink className="dp-pl-tel" href={`tel:${x.phone}`} aria-label={`${T.call}: ${x.name}`}>
                          <Icon name="phone" /> {x.phone}</AppLink>
                      ) : <small>—</small>}
                      {/* третья строка — всегда одна: «acum», отказ сервера или «Renunță» */}
                      {no
                        ? <small className="dp-pl-no" role="alert"><Icon name="excl" /> {no}</small>
                        : st === 'confirm'
                          ? <small><button type="button" className="dp-pl-cancel" onClick={() => setStep(null)}>{T.cancel}</button></small>
                          : <small>{T.now}: {x.now}</small>}
                    </div>
                    <span className="dk-act">
                      <button type="button" className={`dp-pl-move${st === 'confirm' || st === 'move' || want ? ' strong' : ''}`}
                        disabled={busy || !!no || st === 'probe' || st === 'move' || (!!step && !st)}
                        aria-label={`${T.move}: ${x.name}`}
                        onClick={() => { void press(p, x) }}>
                        {st === 'confirm' || st === 'move'
                          ? <><Icon name="check" /> {T.confirm}: {short(p)}</>
                          : <><Icon name="cal" /> {T.move}</>}
                      </button>
                    </span>
                    {x.sms && <PersonWord x={x} />}
                  </div>
                )
              })}
              {!gone.has(p.id) && p.n > p.people.length && (
                <span className="dk-more">{T.more} {p.n - p.people.length}</span>
              )}
            </div>
          ))}
          <div className="dp-pl-moved">
            <b>{T.moved}: {earlier.moved.length}</b>
            {earlier.moved.map((m) => (
              <div key={m.id} className="dk-row dp-pl-m">
                <div className="dk-b">
                  <span className="dp-pl-mn">
                    <AppLink href={`/admin/all?date=${m.date}`}><b>{m.name}</b></AppLink>
                    {m.by === T.auto && <span className="dp-pl-w auto"><Icon name="check" />{T.auto}</span>}
                  </span>
                  <small>{m.to} · {T.movedFrom} {m.from}{m.by === T.auto ? '' : ` · ${m.by}`}</small>
                  {m.sms_text ? <small className={`dp-pl-ms ${movedTone(m)}`}>{m.sms_text}</small> : null}
                </div>
              </div>
            ))}
          </div>
          <div className="dp-pl-foot">
            <span>{roCount(earlier.n_wait, T.waiting)}</span>
            <AppLink className="dk-lnk" href="/admin/locuri">{T.list} ›</AppLink>
          </div>
        </div>
      </Fold>
    </div>
  )
}

/** Строка SMS места: пауза или часы клиники — когда уйдёт первая SMS; волна ушла — сколько ушло
 *  и сколько попросили; иначе — почему SMS нет, словом сервера. Пустая — невидимая той же высоты. */
function PlaceSmsLine({ p, today, no, busy, onSend }: {
  p: Place; today: string; no: string | undefined; busy: boolean
  /** Нет — у вошедшего нет права мест: строка часа без кнопки. */
  onSend: (() => void) | undefined
}) {
  const s = p.sms
  if (!s) return null
  if (no) return <div className="dp-pl-sms bad" role="alert"><Icon name="excl" /><span>{no}</span></div>
  if (s.wave === 0 && s.send_hm) {
    const day = s.send_day === today ? '' : sendDay(s.send_at, s.send_day, today)
    return (
      <div className="dp-pl-sms" title={s.hold === 'quiet' ? s.hold_text : undefined}>
        <Icon name="clock" />
        <span>{T.smsAt} {day ? `${day} ` : ''}{T.smsAtHour} <b>{s.send_hm}</b></span>
        {s.hold === '' && onSend && (
          <button type="button" className="dp-pl-send" title={T.sendHint} disabled={busy} onClick={onSend}>
            <Icon name="chat" /> {T.send}</button>
        )}
      </div>
    )
  }
  if (s.wave > 0) {
    return (
      <div className="dp-pl-sms">
        <Icon name="chat" />
        <span>{T.sms} <b>{roCount(s.sent, T.sent)}</b>{s.asked ? <> · <b>{roCount(s.asked, T.asked)}</b></> : null}</span>
      </div>
    )
  }
  if (s.hold_text) {
    return (
      <div className={`dp-pl-sms${s.hold === 'stop' ? ' stop' : ''}`}>
        <Icon name={s.hold === 'stop' ? 'excl' : 'info'} /><span>{s.hold_text}</span>
      </div>
    )
  }
  return <div className="dp-pl-sms" aria-hidden="true" />
}

/** День первой SMS словом: «joi» на этой неделе, «joi 11.12» дальше. */
function sendDay(when: string, day: string, today: string): string {
  const [wd = '', dm = ''] = when.split(' ')
  const days = (Date.parse(day) - Date.parse(today)) / 86_400_000
  return days > 0 && days < 7 ? wd : `${wd} ${dm.replace(/,$/, '')}`
}

/** Слово человека отдельной строкой: SMS ушла, просит место, отказался, звонить; `wait` —
 *  невидимое место под слово. Подробности — подсказкой. */
function PersonWord({ x }: { x: PlacePerson }) {
  const s = x.sms
  if (!s) return null
  const [text, hint] = s.state === 'sent'
    ? [`${T.wSent} · ${s.at}`, `${T.wSent} ${s.day ?? ''}${s.dlr ? ` · ${s.dlr}` : ''}`.trim()]
    : s.state === 'want' ? [`${T.wWant} · ${s.at}`, '']
      : s.state === 'no' ? [T.wNo, `${T.wNoHint} · ${s.at}`]
        : s.state === 'call' ? [T.wCall, s.why_text]
          : ['', '']
  return (
    <small className="dp-pl-wl" aria-hidden={s.state === 'wait' ? true : undefined}>
      <span className={`dp-pl-w ${s.state}`} title={hint || undefined}>
        <Icon name={WORD_ICON[s.state]} />{text}
      </span>
    </small>
  )
}

/** Тон судьбы SMS «mutată»: недоставленная и неушедшая — звонить. */
function movedTone(m: PlaceMoved): string {
  return m.sms === 'undelivered' || m.sms === 'none' ? 'bad' : m.sms === 'delivered' ? 'ok' : ''
}

/** «joi 14:00» — день недели места и час, для кнопки подтверждения. */
function short(p: Place): string {
  return `${p.when.split(' ')[0]} ${p.time}`
}

/** Слово сервера из отказа; сеть — общая фраза клиента. */
function textOf(e: unknown): string {
  const f = asApiError(e).failure
  return 'text' in f && f.text ? f.text : 'Nu s-a putut — încercați din nou'
}
