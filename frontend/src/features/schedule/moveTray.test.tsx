import { cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MoveDialog } from './MoveDialog'
import type { Drag, Occupies } from './move'

/* Окно переноса, когда визит несут с лотка «De mutat»: день «откуда» и «куда», копия. */
afterEach(cleanup)

describe('окно переноса с полки', () => {
  const b = (id: number, min: number, dur: number): Occupies => ({ id, min, dur, busy: true })
  const open = (drag: Drag, taken: Occupies[] = [], onMove = vi.fn()) => {
    render(<MoveDialog open drag={drag} target={{ dk: 'd2', min: 600 }} day="2026-12-23" fromName="Dr. Vlad Ciobanu"
      toName="Dr. Ana Lungu" taken={taken} hours={['09:00', '10:00']} busy={false} onClose={() => {}} onMove={onMove} />)
    return onMove
  }
  const lines = () => Array.from(document.querySelectorAll('dialog .mv-rows b')).map((x) => x.textContent)
  const yes = () => document.querySelector<HTMLButtonElement>('dialog .mv-act button:last-child')!
  const DRAG: Drag = { id: 1, dk: 'd3', min: 540, dur: 30, nm: 'Ion Popa', date: '2026-12-21' }

  it('визит несут из другого дня: день назван и в «De la», и в «La»', () => {
    const onMove = open(DRAG)
    expect(lines()).toEqual(['Ion Popa', 'luni, 21.12 · 09:00 · Dr. Vlad Ciobanu', 'miercuri, 23.12 · 10:00 · Dr. Ana Lungu'])
    expect(document.querySelector('dialog .dlg-head span')?.textContent).toBe('Mutare programare')
    fireEvent.click(yes())
    expect(onMove).toHaveBeenCalledWith(600, undefined)
  })

  it('то же время у того же врача в другой день — перенос, кнопка открыта', () => {
    open({ ...DRAG, dk: 'd2', min: 600 })
    expect(yes().disabled).toBe(false)
  })

  it('копия: свой заголовок, кнопка и слово о том, что оригинал остаётся', () => {
    open({ ...DRAG, copy: true })
    expect(document.querySelector('dialog .dlg-head span')?.textContent).toBe('Copiere programare')
    expect(yes().textContent?.trim()).toBe('Da, copiază')
    expect(document.querySelector('dialog .mv-copy')?.textContent).toContain('Programarea de la 09:00 rămâne pe loc')
  })

  it('копии мешает и её оригинал, переносу свой же визит не мешает', () => {
    open({ ...DRAG, copy: true }, [b(1, 600, 30)])
    expect(yes().disabled).toBe(true)
    cleanup()
    open(DRAG, [b(1, 600, 30)])
    expect(yes().disabled).toBe(false)
  })
})
