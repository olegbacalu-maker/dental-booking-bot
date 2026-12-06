/** Входные анимации экрана: считающая цифра — одна у панели и статистики, вторая копия разошлась бы молча. */
import { useEffect, useRef, useState } from 'react'

/** Длительность счёта от нуля, мс. */
export const COUNT_MS = 620

/** Счёт от нуля при первом показе; истина — `value`: новое значение — сразу, `value < 2` не считается (мигание). */
export function useCountUp(value: number, active: boolean): number {
  const [shown, setShown] = useState(() => (active && value >= 2 ? 0 : value))
  const done = useRef(!active || value < 2)
  useEffect(() => {
    if (done.current) {
      setShown(value)                    // данные победили: показываем их
      return
    }
    done.current = true
    let raf = 0
    const t0 = performance.now()
    /* время — у `performance.now()` в обеих точках, не из аргумента `requestAnimationFrame`: часы у них
       разные (в jsdom — заметно), разность двух шкал даёт бессмысленную долю */
    const step = () => {
      const p = Math.min((performance.now() - t0) / COUNT_MS, 1)
      /* cubic ease-out */
      setShown(Math.round(value * (1 - Math.pow(1 - p, 3))))
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [value])
  return shown
}


/** Разделитель тысяч — обычный пробел, как у сервера: счётчик пишет текст каждый кадр, совпадение проверяется. */
export function groupThousands(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
}
