import type { ReactNode } from 'react'
import { Icon } from '../../components/Icon'
import type { IconName } from '../../components/icons'

/** Значки в строке заголовка дня: стоят в её пустом месте, высоты строке не добавляют. */
export function DayMarks({ children }: { children: ReactNode }) {
  return <div className="dp-dmarks">{children}</div>
}

interface Props {
  icon: IconName
  text: string
  /** Сколько ждёт человека; 0 — значок спокойный и без числа. */
  n: number
  tip: string
  open: boolean
  /** `id` списка. Без `aria-haspopup`: он не слой, клавиши дня при нём живы (`app/layer.ts`). */
  controls: string
  onToggle: () => void
}

export function DayMark({ icon, text, n, tip, open, controls, onToggle }: Props) {
  return (
    <button type="button" className={`dp-dmark${n ? ' warn' : ''}`} aria-label={tip} title={tip} aria-expanded={open}
      aria-controls={controls} onClick={onToggle}>
      <Icon name={icon} /><span className="dp-dmark-t">{text}</span>{n > 0 && <b>{n > 99 ? '99+' : n}</b>}
    </button>
  )
}
