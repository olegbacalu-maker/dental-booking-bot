import { useCallback, useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import type { IconName } from '../../components/icons'
import { motionOk, stepMs } from '../../utils/motion'
import { ANSWER_MS, isPlacePlate, shortWhen, type Plate, type PlacePlate } from './answers'
import type { DeskAnswer } from './desk'

const T = {
  ok: 'a confirmat prin SMS',
  cant: 'nu poate veni (SMS)',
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
  /** Плашка ушла: сама («Vin» через `ANSWER_MS`) или крестиком. */
  onGone: (key: string) => void
}

/**
 * Стопка плашек «пациент ответил» — вид нынешней плашки ответа программы (`.toastbox .banner`:
 * тёмный фон темы, кромка слева, крестик), внизу справа; новая снизу. «Vin» — галочка и кромка
 * фирменного цвета, уходит сама; «Nu poate veni» — трубка и кромка `--amber`, висит до крестика.
 * ⛔ Стоит рядом с плашкой действия экрана (`Toast`), а не вместо неё: если обе на экране, стопка
 * поднимается над ней (panel.css › `.toastbox ~ .dp-ans`).
 */
export function AnswerToasts({ plates, onOpen, onPlace, onGone }: Props) {
  if (!plates.length) return null
  return (
    <div className="toastbox dp-ans" role="status" aria-live="polite">
      {plates.map((p) => <Toast key={p.key} plate={p} onOpen={onOpen} onPlace={onPlace} onGone={onGone} />)}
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
  const cant = a.call === 'cant'
  return {
    stays: cant, cls: cant ? ' cant' : '', icon: cant ? 'phone-off' : 'check', name: `${a.name} · ${a.when}`,
    act: `— ${cant ? T.cant : T.ok}`, title: T.open, appt: a.id,
  }
}

function Toast({ plate, onOpen, onPlace, onGone }: {
  plate: Plate; onOpen: Props['onOpen']; onPlace: Props['onPlace']; onGone: Props['onGone']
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
  /* ⛔ Гаснет ОБЁРТКА, не плашка: у `.toastbox .banner` въезд — анимация с заполнением, и переход
     прозрачности на ней самой не играл бы (panel.css › «плавающий ответ въезжает»). */
  return (
    <div className={`dp-ans-w${out ? ' out' : ''}`}>
      <div className={`banner dp-ans-t${v.cls}`} data-appt={v.appt}>
        <button type="button" className="dp-ans-open" title={v.title} onClick={open}>
          <Icon name={v.icon} />
          <span><b>{v.name}</b> <span className="dp-ans-act">{v.act}</span></span>
        </button>
        <button className="t-x" type="button" aria-label={T.close} onClick={leave}>
          <Icon name="close" />
        </button>
      </div>
    </div>
  )
}
