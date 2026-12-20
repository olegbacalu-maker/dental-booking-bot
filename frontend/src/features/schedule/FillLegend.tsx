import type { DashCanvasModel } from './dash'
import { fillRows, useTileFill } from './tileFill'

const T = {
  label: 'Culoarea programării arată starea vizitei',
  where: 'Culoarea programării arată starea vizitei · Setări › Aspectul clinicii',
} as const

/** «Programări»: строка над сеткой — квадрат стадии, слово и число; только при заливке «După stare». */
export function FillChips({ canvas }: { canvas: DashCanvasModel }) {
  const mode = useTileFill()
  const rows = fillRows(canvas)
  if (mode !== 'status' || !rows.length) return null
  return (
    <div className="dp-fill-lgd" role="list" aria-label={T.label} title={T.where}>
      {rows.map((r) => (
        <span key={r.key} className="lg" role="listitem">
          <i className={`dp-fill-sq f-${r.key}`} aria-hidden="true" />
          {r.label} <b>{r.n}</b>
        </span>
      ))}
    </div>
  )
}

/** Главная: только квадраты после «Zi · Săptămâna» — строка слов опустила бы сетку ниже календаря; слово и число —
 *  в подсказке. */
export function FillDots({ canvas }: { canvas: DashCanvasModel }) {
  const mode = useTileFill()
  const rows = fillRows(canvas)
  if (mode !== 'status' || !rows.length) return null
  return (
    <span className="dp-fill-dots" role="group" aria-label={T.label}>
      {rows.map((r) => (
        <i key={r.key} className={`dp-fill-sq f-${r.key}`} role="img"
          title={`${r.label} · ${r.n}`} aria-label={`${r.label} · ${r.n}`} />
      ))}
    </span>
  )
}
