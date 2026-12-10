import { useEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import type { DashMiniCal } from './dash'

/* Мини-календарь месяца — один на все экраны: вторая копия разошлась бы в метках молча. Месяц, точки
   и ссылки строит сервер (`panel.minical`); стрелки — знаки ‹ › из вшитого Inter, не иконки. */

const T = {
  prev: '‹',
  next: '›',
  prevMonth: 'Luna precedentă',
  nextMonth: 'Luna următoare',
  withAppts: 'are programări',
  pick: 'Alege data',
} as const

/** Месяц полными неделями Пн–Вс; метки дня независимы и складываются: `oth tdy` — сегодня в хвосте прошлого месяца. */
export function MiniCal({ cal, busyWord = T.withAppts }: { cal: DashMiniCal; busyWord?: string }) {
  return (
    <div className="mcal">
      <div className="mhead">
        <AppLink href={cal.prev.href} aria-label={T.prevMonth}>{T.prev}</AppLink>
        <b>{cal.title}</b>
        <AppLink href={cal.next.href} aria-label={T.nextMonth}>{T.next}</AppLink>
      </div>
      <table>
        <tbody>
          <tr>{cal.weekdays.map((w) => <th key={w}>{w}</th>)}</tr>
          {cal.weeks.map((week) => (
            <tr key={week[0]!.date}>
              {week.map((c) => (
                <td key={c.date}>
                  <AppLink className={[c.other && 'oth', c.today && 'tdy', c.selected && 'seld']
                    .filter(Boolean).join(' ')} href={c.href}
                    aria-current={c.selected ? 'date' : undefined}
                    title={c.busy ? `${c.date} · ${busyWord}` : c.date}>
                    {c.day}{c.busy && <i className="dot" />}
                  </AppLink>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Дата в подзаголовке — кнопка с `MiniCal` вида; фокус в окно не переводится, чтобы страница не прыгала. */
export function CalButton({ label, cal, busyWord }: { label: string; cal: DashMiniCal; busyWord?: string }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLSpanElement | null>(null)
  useEffect(() => {
    if (!open) return
    const off = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape'
        : !box.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', off)
    document.addEventListener('keydown', off)
    return () => {
      document.removeEventListener('pointerdown', off)
      document.removeEventListener('keydown', off)
    }
  }, [open])
  return (
    <span className="dp-calbtn" ref={box}>
      <button type="button" aria-expanded={open} aria-haspopup="dialog" title={T.pick}
        onClick={() => setOpen((v) => !v)}>
        <Icon name="cal" /><b className="dp-daysub-date">{label}</b><Icon name="caret-d" />
      </button>
      {open && (
        <span className="dp-calpop" role="dialog" aria-label={T.pick}
          onClick={(e) => { if ((e.target as HTMLElement).closest('td a')) setOpen(false) }}>
          <MiniCal cal={cal} {...(busyWord ? { busyWord } : {})} />
        </span>
      )}
    </span>
  )
}
