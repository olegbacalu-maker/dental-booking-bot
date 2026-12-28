import { useCallback, useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import type { IconName } from '../../components/icons'
import { motionOk, stepMs } from '../../utils/motion'
import { ANSWER_MS, isPlacePlate, shortWhen, type Plate, type PlacePlate } from './answers'
import { CALL_WORDS, type DeskAnswer } from './desk'

const T = {
  ok: 'a confirmat',
  cant: 'nu poate veni',
  late: 'întârzie ~{n} min',
  open: 'Deschide vizita',
  want: 'vrea locul de {when} (SMS)',
  auto: 'programare mutată automat pe {when}',
  places: 'Deschide locurile',
  close: 'Închide',
} as const

interface Props {
  plates: readonly Plate[]
  /** Нажатие на плашку: открыть окно визита (плашка уходит). */
  onOpen: (a: DeskAnswer) => void
  /** Нажатие на плашку о месте: «vrea locul» — раздел мест, «mutată automat» — окно визита. */
  onPlace?: (p: PlacePlate) => void
  /** Крестик на «Întârzie» — это «Am văzut»: опоздание закрывается и в журнале. */
  onSeen?: (a: DeskAnswer, minutes: number) => void
  /** Плашка ушла: сама («Vin» через `ANSWER_MS`) или крестиком. */
  onGone: (key: string) => void
}

/** Стопка плашек «пациент ответил» внизу справа, новая снизу; рядом с плашкой действия (`Toast`), не вместо неё. */
export function AnswerToasts({ plates, onOpen, onPlace, onSeen, onGone }: Props) {
  if (!plates.length) return null
  return (
    <div className="toastbox dp-ans" role="status" aria-live="polite">
      {plates.map((p) => <Toast key={p.key} plate={p} onOpen={onOpen} onPlace={onPlace} onSeen={onSeen} onGone={onGone} />)}
    </div>
  )
}

/** Вид плашки: значок, кромка, слова, кто открывается. Просьба места висит до крестика, как
 *  «Nu poate veni» (её надо решить), — янтарная кромка и будильник; автоперенос уходит сам. */
function look(plate: Plate): { stays: boolean; cls: string; icon: IconName; name: string; act: string; title: string; appt?: number | undefined } {
  if (isPlacePlate(plate)) {
    const { p } = plate
    const when = shortWhen(p.when)
    return p.kind === 'want'
      ? { stays: true, cls: ' cant want', icon: 'alarm', name: p.name, act: `· ${T.want.replace('{when}', when)}`, title: T.places }
      : { stays: false, cls: ' auto', icon: 'check', name: p.name, act: `· ${T.auto.replace('{when}', when)}`, title: T.open, appt: p.appt }
  }
  const { a } = plate
  if (a.late) {
    return { stays: true, cls: ' late', icon: 'clock', name: `${a.name} · ${a.when}`,
      act: `— ${T.late.replace('{n}', String(a.late))}`, title: T.open, appt: a.id }
  }
  const cant = a.call === 'cant'
  return {
    stays: cant, cls: cant ? ' cant' : '', icon: cant ? 'phone-off' : 'check', name: `${a.name} · ${a.when}`,
    act: `— ${cant ? T.cant : T.ok}`, title: T.open, appt: a.id,
  }
}

function Toast({ plate, onOpen, onPlace, onSeen, onGone }: {
  plate: Plate; onOpen: Props['onOpen']; onPlace: Props['onPlace']; onSeen: Props['onSeen']; onGone: Props['onGone']
}) {
  const { key } = plate
  const v = look(plate)
  const stays = v.stays
  const [out, setOut] = useState(false)
  const going = useRef<number | null>(null)
  /* уход — как у плашки действия: сперва гаснет (класс `out`), потом просит хозяина её снять;
     без движения — сразу */
  const leave = useCallback(() => {
    if (!motionOk()) { onGone(key); return }
    setOut(true)
    if (going.current !== null) window.clearTimeout(going.current)
    going.current = window.setTimeout(() => onGone(key), stepMs('--dur'))
  }, [key, onGone])
  useEffect(() => () => { if (going.current !== null) window.clearTimeout(going.current) }, [])
  useEffect(() => {
    if (stays) return
    const t = window.setTimeout(leave, ANSWER_MS)
    return () => window.clearTimeout(t)
  }, [stays, leave])
  const open = () => {
    if (isPlacePlate(plate)) onPlace?.(plate)
    else onOpen(plate.a)
    leave()
  }
  const late = isPlacePlate(plate) ? 0 : plate.a.late ?? 0
  const shut = () => {
    if (!isPlacePlate(plate) && late) onSeen?.(plate.a, late)
    leave()
  }
  /* гаснет обёртка, не плашка: у `.toastbox .banner` въезд — анимация с заполнением, и переход
     прозрачности на ней самой не играл бы */
  return (
    <div className={`dp-ans-w${out ? ' out' : ''}`}>
      <div className={`banner dp-ans-t${v.cls}`} data-appt={v.appt}>
        <button type="button" className="dp-ans-open" title={v.title} onClick={open}>
          <Icon name={v.icon} />
          <span><b>{v.name}</b> <span className="dp-ans-act">{v.act}</span></span>
        </button>
        <button className="t-x" type="button" aria-label={late ? CALL_WORDS.lateSeen : T.close} onClick={shut}>
          <Icon name="close" />
        </button>
      </div>
    </div>
  )
}
