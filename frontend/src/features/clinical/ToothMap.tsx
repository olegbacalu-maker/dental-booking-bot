import type { Odontogram, ToothInfo } from './chart'
import { useLongPress } from './touch'

/* Карта решает то, чего не решает 3D: номера 14/15/16 на дуге наезжают, а здесь каждый зуб — кнопка.
   Рисунок — ТОТ ЖЕ SVG сервера, что в «2D» (второго рисовальщика нет); поверхности здесь не выбираются. */
const T = {
  title: 'Harta dinților',
  right: 'Dreapta pacientului',
  left: 'Stânga pacientului',
  upper: 'Maxilar',
  lower: 'Mandibular',
  milk: 'Dinți de lapte',
} as const

interface Props {
  model: Odontogram
  selected: number | null
  /** набранные для моста (режим «Punte nouă») */
  picked: ReadonlySet<number>
  dirty: ReadonlySet<number>
  dim: ReadonlySet<number>
  onSelect: (n: number) => void
  onMenu?: ((n: number, x: number, y: number) => void) | undefined
}

function MapButton({ n, info, upper, sel, picked, dirty, dim, onSelect, onMenu }: {
  n: number; info: ToothInfo; upper: boolean; sel: boolean; picked: boolean; dirty: boolean; dim: boolean
  onSelect: (n: number) => void
  onMenu?: ((n: number, x: number, y: number) => void) | undefined
}) {
  const press = useLongPress(onMenu ? (x, y) => onMenu(n, x, y) : undefined)
  const cls = `dp-tm-btn${upper ? ' up' : ' low'}${sel ? ' sel' : ''}${picked ? ' pick' : ''}`
    + `${dirty ? ' dirty' : ''}${dim ? ' dim' : ''}${info.state === 'lipsa' ? ' miss' : ''}`
  return (
    <button type="button" className={cls} data-n={n} aria-pressed={sel} aria-label={info.title} title={info.title}
      onClick={() => onSelect(n)}
      onContextMenu={onMenu ? (e) => { e.preventDefault(); onMenu(n, e.clientX, e.clientY) } : undefined}
      {...press}>
      <span className="num">{n}</span>
      {/* рисунок сервера — константа движка, не данные пользователя (заметка в нём не живёт);
          подпись несёт кнопка, у рисунка своя aria-label повторила бы номер */}
      <span className="pic" aria-hidden="true" dangerouslySetInnerHTML={{ __html: info.svg.occlusal }} />
    </button>
  )
}

export function ToothMap({ model, selected, picked, dirty, dim, onSelect, onMenu }: Props) {
  const a = model.arches
  const row = (teeth: number[], upper: boolean, milk = false) => {
    const cut = Math.ceil(teeth.length / 2)
    const jaw = milk ? T.milk : upper ? T.upper : T.lower
    const half = (xs: number[], side: string) => (
      <div className="dp-tm-q" title={`${side} · ${jaw}`} style={{ gridTemplateColumns: `repeat(${xs.length}, minmax(0, 1fr))` }}>
        {xs.map((n) => {
          const info = model.teeth[String(n)]
          if (!info) return null
          return (
            <MapButton key={n} n={n} info={info} upper={upper} sel={selected === n} picked={picked.has(n)}
              dirty={dirty.has(n)} dim={dim.has(n)} onSelect={onSelect} onMenu={onMenu} />
          )
        })}
      </div>
    )
    return (
      <div className={`dp-tm-row${milk ? ' milk' : ''}`}>
        {half(teeth.slice(0, cut), T.right)}
        <i className="dp-tm-mid" />
        {half(teeth.slice(cut), T.left)}
      </div>
    )
  }
  return (
    <div className="dp-card dp-tm" role="group" aria-label={T.title}>
      <div className="dp-tm-scroll">
        <div className="dp-tm-rows">
          {row(a.upper, true)}
          {model.milk_open && (
            <>
              {row(a.milk_upper, true, true)}
              {row(a.milk_lower, false, true)}
            </>
          )}
          {row(a.lower, false)}
        </div>
      </div>
    </div>
  )
}
