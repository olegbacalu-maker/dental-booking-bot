import type { LegendItem } from './chart'

/* Нажатый чип гасит на карте, дуге и в сцене все зубы не про него, повтор снимает; цвет — палитра
   сервера, та же, что у 2D, 3D и 043/e. Счётчик — зубы на экране про пункт, ноль не печатается. */
const T = { filter: 'Arată doar dinții cu', all: 'toți dinții' } as const

interface Props {
  items: LegendItem[]
  palette?: Record<string, string> | undefined
  /** ключ нажатого пункта; null — фильтра нет */
  active: string | null
  counts: Record<string, number>
  onPick: (key: string) => void
}

export function LegendFilter({ items, palette, active, counts, onPick }: Props) {
  return (
    <>
      {items.map((it) => {
        const n = counts[it.key] ?? 0
        const on = active === it.key
        return (
          <button key={it.key} type="button" className={`lg dp-leg${on ? ' on' : ''}`} aria-pressed={on}
            title={on ? T.all : `${T.filter} „${it.label}"`} onClick={() => onPick(it.key)}>
            <i className="sw" style={{ background: palette?.[it.key] ?? 'currentColor' }} />
            <span className="lg-l">{it.label}</span>
            {n > 0 && <i className="lg-n">{n}</i>}
          </button>
        )
      })}
    </>
  )
}
