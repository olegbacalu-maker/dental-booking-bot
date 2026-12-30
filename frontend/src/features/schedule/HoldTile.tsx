import type { CSSProperties, KeyboardEvent } from 'react'
import { noteOrigin } from '../../components/dialog'
import { Icon } from '../../components/Icon'
import type { DashNote } from './dash'
import type { HoldView } from './day'

export const FILL = 'Completează pacientul'

const T = {
  word: 'Rezervat',
  from: 'de pe telefon',
} as const

/** «Ana Probă, de pe telefon». */
export function holdWho(h: HoldView): string {
  return h.by ? `${h.by}, ${T.from}` : T.from
}

export function holdTip(h: HoldView): string {
  return `Rezervat ${T.from}${h.by ? ` de ${h.by}` : ''}, fără pacient. Apăsați pentru a completa pacientul.`
}

interface Props {
  block: DashNote & { hold: HoldView }
  pos: CSSProperties
  /** Пометки `fresh` и `moved` классами. */
  fx: string
  grab: Record<string, unknown>
  onOpen: (id: number) => void
}

/** Час занят с телефона, пациента ещё нет. */
export function HoldTile({ block, pos, fx, grab, onOpen }: Props) {
  const open = (el: HTMLElement) => { noteOrigin(el); onOpen(block.id) }
  const key = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key !== 'Enter' && e.key !== ' ') return
    e.preventDefault()
    open(e.currentTarget)
  }
  return (
    <div className={`gappt gnote ghold${fx}`} data-appt={block.id} style={pos} title={block.title}
      role="button" tabIndex={0} aria-label={`${block.label}. ${block.title}`}
      onClick={(e) => open(e.currentTarget)} onKeyDown={key} {...grab}>
      <span className="gh-l">
        <b><Icon name="mobile" /> {T.word}<span className="gh-t"> · {block.hold.interval}</span></b>
        <small>{holdWho(block.hold)}</small>
      </span>
      {/* вид кнопки: нажимается вся плитка, вложенная кнопка дала бы вторую остановку Tab */}
      <span className="gh-go"><Icon name="user" /> {FILL}</span>
    </div>
  )
}
