import type { ChangeEvent } from 'react'
import { Tooth } from './Tooth'
import type { PerioEdit, PerioLimits, PerioModel, PerioTooth as ToothMeta } from './perio'
import type { Grade, Kind } from './usePerio'

/* Порядок строк — порядок диктовки и чисел в базе (имён точек там нет): переставлять нельзя. Ноль —
   ПУСТЫМ полем: это «не измеряли». Точка кровоточивости — только у глубины: у рецессии удвоила бы BOP. */
interface Props {
  n: number
  row: PerioEdit
  meta: ToothMeta
  limits: PerioLimits
  sites: PerioModel['sites']
  grades: PerioModel['grades']
  /** Нижняя дуга: рисунок зуба идёт ПЕРЕД цифрами (к средней линии). */
  lower?: boolean
  onCell: (n: number, kind: Kind, i: number, raw: string, el: HTMLInputElement) => void
  onBop: (n: number, i: number) => void
  onGrade: (n: number, kind: Grade, value: number) => void
  /** Клик по рисунку зуба — фокус на первую точку этой колонки. */
  onPick: (n: number) => void
}

const WHAT: Record<Kind, string> = { pd: 'adâncime', rec: 'recesiune' }

export function PerioTooth({
  n, row, meta, limits, sites, grades, lower, onCell, onBop, onGrade, onPick,
}: Props) {
  const cell = (kind: Kind, i: number) => {
    const value = row[kind][i] ?? 0
    const site = sites[i]?.label ?? ''
    const deep = kind === 'pd' && value >= limits.deep
    const change = (e: ChangeEvent<HTMLInputElement>) =>
      onCell(n, kind, i, e.target.value, e.currentTarget)
    return (
      <div className={`pcell${deep ? ' deep' : ''}`} key={`${kind}${i}`}>
        <input
          type="text"
          inputMode="numeric"
          maxLength={2}
          value={value ? String(value) : ''}
          data-k={kind}
          data-i={i}
          data-n={n}
          title={`${WHAT[kind]} · ${site}`}
          aria-label={`${n} ${WHAT[kind]} ${site}`}
          onChange={change}
        />
        {kind === 'pd' && (
          <button
            type="button"
            className={`pdot${row.bop[i] === '1' ? ' on' : ''}`}
            data-i={i}
            aria-pressed={row.bop[i] === '1'}
            title={`Sângerare la sondare (${site})`}
            onClick={() => onBop(n, i)}
          />
        )}
      </div>
    )
  }

  const line = (kind: Kind, from: number) => (
    <div className={`prow${kind === 'rec' ? ' rec' : ''}`}>
      {[0, 1, 2].map((k) => cell(kind, from + k))}
    </div>
  )

  const pick = (kind: Grade) => {
    const top = kind === 'mob' ? limits.mob_max : limits.furc_max
    const labels = grades[kind]
    return (
      <select
        value={String(row[kind])}
        data-k={kind}
        title={kind === 'mob' ? 'Mobilitate (Miller)' : 'Furcație (Hamp)'}
        aria-label={`${n} ${kind === 'mob' ? 'mobilitate' : 'furcație'}`}
        onChange={(e) => onGrade(n, kind, Number(e.target.value))}
      >
        {Array.from({ length: top + 1 }, (_, i) => (
          <option key={i} value={String(i)}>{i ? (labels[String(i)] ?? i) : '—'}</option>
        ))}
      </select>
    )
  }

  const pic = (
    <div className="ptpic">
      <Tooth n={n} info={meta} view="frontal" {...(lower ? { lower: true } : {})} onSelect={onPick} />
    </div>
  )

  return (
    <div
      className={`ptooth${meta.absent ? ' absent' : ''}`}
      data-tooth={n}
      {...(meta.absent ? { title: 'Dinte marcat absent în odontogramă' } : {})}
    >
      {lower ? pic : null}
      {line('pd', 0)}
      {line('rec', 0)}
      <b className="pnum">{n}</b>
      {line('rec', 3)}
      {line('pd', 3)}
      <div className="pmf">{pick('mob')}{pick('furc')}</div>
      {lower ? null : pic}
    </div>
  )
}
