import { useEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { roCount } from '../../utils/plural'
import { earlierApi, EARLIER_WORDS as W, type DeskEarlier, type EarlierGone, type EarlierMark,
  type Place, type PlacePerson } from './waitlist'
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
   сервера на месте строки «acum: …», высота строки та же. */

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
} as const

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

export function PlacesSection({ earlier, busy, onDone, hash = '' }: {
  earlier: DeskEarlier | undefined
  busy: boolean
  /** После команды — спросить живой канал. */
  onDone: () => void
  /** Якорь адреса; `#locuri-eliberate` (повод колокольчика) раскрывает раздел. */
  hash?: string
}) {
  const [step, setStep] = useState<Step | null>(null)
  /* раскрыть по якорю — это выбор человека, запомненный как щелчок по заголовку; новый ключ
     пересоздаёт секцию с открытым состоянием */
  const asked = hash === `#${PLACES_ANCHOR}`
  const [opened, setOpened] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!asked) return
    try { localStorage.setItem('dp_fold:places', '1') } catch { /* без памяти */ }
    setOpened((n) => n + 1)
  }, [asked])
  useEffect(() => {
    if (opened) box.current?.scrollIntoView({ block: 'nearest' })
  }, [opened])
  const [refused, setRefused] = useState<Record<string, string>>({})
  const places = earlier?.places ?? []
  const ghosts = useGhosts(places)
  if (!earlier || (earlier.n_wait === 0 && !places.length && !earlier.moved.length && !ghosts.length)) return null
  const key = (p: number, a: number) => `${p}:${a}`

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
          <span className={`dk-cnt ${earlier.n ? 'teal' : 'muted'}`}>{roCount(earlier.n, T.places)}</span>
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
              {!gone.has(p.id) && p.people.map((x) => {
                const k = key(p.id, x.appt)
                const st = step && step.place === p.id && step.appt === x.appt ? step.stage : null
                const no = refused[k]
                return (
                  <div key={x.appt} className={`dk-row dp-pl-p${st === 'confirm' ? ' ask' : ''}`} data-appt={x.appt}>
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
                      <button type="button" className={`dp-pl-move${st === 'confirm' || st === 'move' ? ' strong' : ''}`}
                        disabled={busy || !!no || st === 'probe' || st === 'move' || (!!step && !st)}
                        aria-label={`${T.move}: ${x.name}`}
                        onClick={() => { void press(p, x) }}>
                        {st === 'confirm' || st === 'move'
                          ? <><Icon name="check" /> {T.confirm}: {short(p)}</>
                          : <><Icon name="cal" /> {T.move}</>}
                      </button>
                    </span>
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
                  <AppLink href={`/admin/all?date=${m.date}`}><b>{m.name}</b></AppLink>
                  <small>{m.to} · {T.movedFrom} {m.from} · {m.by}</small>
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

/** «joi 14:00» — день недели места и час, для кнопки подтверждения. */
function short(p: Place): string {
  return `${p.when.split(' ')[0]} ${p.time}`
}

/** Слово сервера из отказа; сеть — общая фраза клиента. */
function textOf(e: unknown): string {
  const f = asApiError(e).failure
  return 'text' in f && f.text ? f.text : 'Nu s-a putut — încercați din nou'
}
