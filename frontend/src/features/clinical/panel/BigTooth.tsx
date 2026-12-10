import type { CSSProperties, MouseEvent } from 'react'
import { surfaceLetter, type Odontogram, type ToothInfo } from '../chart'

/* Рисунок — СОХРАНЁННОЕ, кисть правит ЧЕРНОВИК: разошедшееся поле красится поверх (`--bt-M`…). Рисунок
   скрыт от чтеца экрана: клавиатура идёт списком поверхностей рядом, с теми же действиями. */
const T = {
  stale: 'Desenul arată starea salvată. După „Salvează”: {s}',
} as const

interface Props {
  model: Odontogram
  n: number
  info: ToothInfo
  /** выбранная поверхность — состояние рабочего стола (её выбирают и в сцене) */
  sel: string
  /** состояния поверхностей из черновика */
  sfst: Record<string, string>
  /** состояние зуба в черновике — если оно не то, что нарисовано, рисунок гаснет */
  state: string
  onSurface: (n: number, letter: string) => void
}

export function BigTooth({ model, n, info, sel, sfst, state, onSurface }: Props) {
  const vTop = info.jaw === 'sus'
  const mLeft = info.mez === 'left'
  const side: Record<string, string> = {
    V: vTop ? 't' : 'b', L: vTop ? 'b' : 't', M: mLeft ? 'l' : 'r', D: mLeft ? 'r' : 'l',
  }
  /* поле, где черновик разошёлся с записью: цвет состояния или «стёрто» */
  const vars: Record<string, string> = {}
  for (const k of Object.keys(model.surfaces)) {
    const now = sfst[k] ?? ''
    if (now === (info.sfst[k] ?? '')) continue
    vars[`--bt-${k}`] = now ? (model.palette?.[now] ?? 'currentColor') : 'var(--bt-clear)'
    vars[`--bt-${k}-o`] = now ? 'var(--bt-paint-o)' : 'var(--bt-clear-o)'
  }
  const stale = state !== info.state
  const onPick = (e: MouseEvent<HTMLDivElement>) => {
    const t = e.target as Element
    const letter = typeof t.closest === 'function' ? t.closest('[data-s]')?.getAttribute('data-s') : null
    if (letter) onSurface(n, letter)
  }
  return (
    <div className={`dp-bt${stale ? ' stale' : ''}`} data-sel={sel} data-n={n} style={vars as CSSProperties}>
      {(['V', 'L', 'M', 'D'] as const).map((k) => (
        <span key={k} className={`dp-bt-l ${side[k]}`} aria-hidden="true">{surfaceLetter(k, info.jaw)}</span>
      ))}
      {/* рисунок сервера — константа движка, не данные пользователя (как у карты зубов) */}
      <div className="dp-bt-pic" aria-hidden="true" onClick={onPick} dangerouslySetInnerHTML={{ __html: info.svg.occlusal }} />
      {stale && <span className="dp-bt-stale">{T.stale.replace('{s}', model.states[state] ?? state)}</span>}
    </div>
  )
}
