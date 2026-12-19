import { useEffect, useRef, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { noteOrigin } from '../../components/dialog'
import { Icon } from '../../components/Icon'
import { api } from '../../services/api'
import { useLingering } from '../../utils/motion'
import { roCount } from '../../utils/plural'
import { useDialogFromOrigin } from '../patients/card/dialog'
import type { DashBlock } from './dash'
import { LATE_STEPS, lateList, lateNow, lateReach, lateStep, type LateSlot } from './flow'
import { copyText, type WaText } from './next'

const T = {
  title: 'Anunță întârzierea',
  close: 'Închide',
  how: 'Cu cât întârzie medicul?',
  howNow: 'Medicul începe peste:',
  now: (m: number) => `acum +${m} min`,
  empty: 'nimeni în cabinet',
  rows: 'De anunțat',
  copy: 'Copiază',
  copied: 'Copiat',
  failed: 'Nu s-a copiat',
  here: 'e în clinică — spuneți-i',
  nobody: 'Nimeni de anunțat: întârzierea se recuperează până la următorul pacient.',
  rest: { one: 'Încă {n} pacient de azi nu e afectat: întârzierea se recuperează în pauză.',
    few: 'Alți {n} pacienți de azi nu sunt afectați: întârzierea se recuperează în pauză.',
    many: 'Alți {n} de pacienți de azi nu sunt afectați: întârzierea se recuperează în pauză.' },
  keep: 'Ora programărilor în jurnal nu se schimbă.',
  sample: 'Mesajul',
  noPid: 'fără fișă — sunați',
  noText: 'fără mesaj — sunați',
  lateTip: (m: number) => `Medicul întârzie cu ${m} min — anunțați pacienții următori`,
  ask: 'Anunță întârzierea pacienților următori',
} as const

const MIN = 60_000

/** Визиты колонки канвы в мерах опоздания: минута дня × 60 000, дорожка — кабинет. */
export function slotsOf(blocks: readonly DashBlock[]): LateSlot[] {
  const out: LateSlot[] = []
  for (const b of blocks) {
    if (b.kind !== 'appt') continue
    out.push({ id: b.id, lane: b.room_id ?? '', start: b.min * MIN, end: (b.min + b.dur) * MIN, status: b.status,
      name: b.name, time: b.time, phone: b.phone, pid: b.pid })
  }
  return out
}

/* врач колонки на экране → как открыть его окно; врача могли скрыть выбором колонок — тогда и кнопки нет */
const hosts = new Map<string, () => void>()
const subs = new Set<() => void>()
const tell = () => { for (const f of subs) f() }

function useLateHost(dk: string, on: boolean, open: () => void): void {
  const run = useRef(open)
  useEffect(() => { run.current = open })
  useEffect(() => {
    if (!on) return
    const f = () => run.current()
    hosts.set(dk, f)
    tell()
    return () => {
      if (hosts.get(dk) === f) hosts.delete(dk)
      tell()
    }
  }, [dk, on])
}

/** Есть ли на экране колонка врача `dk`, которая откроет окно опоздания. */
export function useLateHere(dk: string): boolean {
  return useSyncExternalStore((cb) => {
    subs.add(cb)
    return () => { subs.delete(cb) }
  }, () => hosts.has(dk))
}

/** Открыть окно опоздания врача `dk` из другой части экрана (вкладка «În cabinet»). */
export function askLate(dk: string): void {
  hosts.get(dk)?.()
}

interface MarkProps {
  dk: string
  /** фамилия врача — заголовок окна */
  who: string
  blocks: readonly DashBlock[]
  /** «сейчас» — минута дня клиники */
  now: number
}

/** «+N min» в шапке врача, пока приём затянулся; без опоздания — значок под мышью («врач ещё не пришёл»); некого
 *  предупредить — ничего. */
export function LateMark({ dk, who, blocks, now }: MarkProps) {
  const [open, setOpen] = useState(false)
  const slots = slotsOf(blocks)
  const over = lateNow(slots, now * MIN)
  const reach = lateReach(slots, now * MIN)
  /* окно уходит ступенью и сворачивается в метку: снятое тем же кадром пропало бы рывком */
  const { shown } = useLingering(open ? true : null)
  useLateHost(dk, reach, () => setOpen(true))
  const show = (e: MouseEvent<HTMLElement>) => { noteOrigin(e.currentTarget); setOpen(true) }
  return (
    <>
      {reach && (over > 0
        ? (
          <button type="button" className="dc-late" title={T.lateTip(over)} aria-label={T.lateTip(over)}
            onClick={show}>
            <Icon name="clock" />+{over}<span className="dc-late-u"> min</span>
          </button>
        )
        : (
          <button type="button" className="dc-late-ask" title={T.ask} aria-label={T.ask} onClick={show}>
            <Icon name="clock" />
          </button>
        ))}
      {/* окно — вне шапки: её `title` и кегль строки достались бы окну; стили окон живут под `.dp-react-root` */}
      {shown && createPortal(
        <div className="dp-react-root">
          <LateDialog open={open} who={who} slots={slots} now={now * MIN} over={over} onClose={() => setOpen(false)} />
        </div>, document.body)}
    </>
  )
}

type Said = 'ok' | 'fail'

function LateDialog({ open, who, slots, now, over, onClose }: {
  open: boolean; who: string; slots: LateSlot[]; now: number; over: number; onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const [delay, setDelay] = useState(() => lateStep(over || 15))
  /* текст — заранее, по ключу «визит:минуты»: запись в буфер после ожидания сети браузер может не пустить */
  const [texts, setTexts] = useState<Record<string, string | false>>({})
  const asked = useRef(new Set<string>())
  const alive = useRef(true)
  const [said, setSaid] = useState<Record<string, Said>>({})
  useDialogFromOrigin(ref, open)
  const list = lateList(slots, delay, now)
  const rows = [...list.rows.map((r) => ({ ...r, here: false })),
    ...list.here.map((s) => ({ slot: s, lag: 0, at: '', here: true }))]
    .sort((a, b) => a.slot.start - b.slot.start || a.slot.id - b.slot.id)
  const keyOf = (id: number, lag: number) => `${id}:${lag}`
  const want = list.rows.filter((r) => r.slot.pid !== null).map((r) => keyOf(r.slot.id, r.lag))
  const wantKey = want.join(',')

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])
  useEffect(() => {
    for (const k of wantKey ? wantKey.split(',') : []) {
      if (asked.current.has(k)) continue
      asked.current.add(k)
      const [id, lag] = k.split(':')
      api.get<WaText>(`/schedule/appointments/${id}/wa?late=${lag}`).then(
        (r) => { if (alive.current) setTexts((t) => ({ ...t, [k]: r.data?.text || false })) },
        () => { if (alive.current) setTexts((t) => ({ ...t, [k]: false })) },
      )
    }
  }, [wantKey])

  const copy = async (k: string) => {
    const text = texts[k]
    const ok = !!text && await copyText(text, ref.current ?? document.body)
    setSaid((s) => ({ ...s, [k]: ok ? 'ok' : 'fail' }))
  }
  const first = list.rows.find((r) => r.slot.pid !== null)
  const sample = first ? texts[keyOf(first.slot.id, first.lag)] : undefined
  return (
    <dialog ref={ref} className="dp-late" onClose={onClose}>
      <div className="dlg-head">
        <span><Icon name="clock" /> {T.title} · {who}</span>
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <div className="dlg-form">
        <div className="lt-how">
          <span>{list.from === 'now' ? T.howNow : T.how}</span>
          <small>{list.from === 'now' ? T.empty : over > 0 ? T.now(over) : ''}</small>
        </div>
        <div className="lt-steps" role="group" aria-label={list.from === 'now' ? T.howNow : T.how}>
          {LATE_STEPS.map((m) => (
            <button key={m} type="button" aria-pressed={delay === m} onClick={() => setDelay(m)}>{m} min</button>
          ))}
        </div>
        <p className="lt-h">{T.rows} <b>{rows.length}</b></p>
        <div className="lt-list">
          {rows.length
            ? rows.map((r) => {
              const k = keyOf(r.slot.id, r.lag)
              const st = said[k]
              return (
                <div key={r.slot.id} className={`lt-row${r.here ? ' here' : ''}`}>
                  <span className="lt-t">{r.slot.time}</span>
                  <span className="lt-b">
                    <b>{r.slot.name}</b>
                    <small>{r.slot.phone || T.noPid}</small>
                  </span>
                  {r.here
                    ? <small className="lt-here">{T.here}</small>
                    : (
                      <>
                        <span className="lt-at">~{r.at}</span>
                        {r.slot.pid === null || texts[k] === false
                          /* текста нет — сервер отказал (задержка длиннее самого долгого визита) или сеть */
                          ? <small className="lt-nopid">{r.slot.pid === null ? T.noPid : T.noText}</small>
                          : (
                            <button type="button" className={`lt-copy${st ? ` ${st}` : ''}`}
                              disabled={texts[k] === undefined} onClick={() => { void copy(k) }}>
                              <span className={st ? '' : 'on'}><Icon name="clipboard" />{T.copy}</span>
                              <span className={st === 'ok' ? 'on' : ''}><Icon name="check" />{T.copied}</span>
                              <span className={st === 'fail' ? 'on' : ''}>{T.failed}</span>
                            </button>
                          )}
                      </>
                    )}
                </div>
              )
            })
            : <p className="lt-empty">{T.nobody}</p>}
        </div>
        <p className="lt-note">{list.rest > 0 ? roCount(list.rest, T.rest) : ''}</p>
        <div className={`lt-msg${first ? '' : ' off'}`} aria-hidden={!first}>
          <small>{T.sample}{first ? ` · ${first.slot.time}` : ''}</small>
          <p>{sample || ''}</p>
        </div>
        <p className="lt-keep">{T.keep}</p>
      </div>
    </dialog>
  )
}
