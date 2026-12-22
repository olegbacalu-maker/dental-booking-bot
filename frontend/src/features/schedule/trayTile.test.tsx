import { createRef } from 'react'
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { DashCanvas } from './DashCanvas'
import type { DashBlock, DashCanvasModel } from './dash'

/* Плитка сетки, пока визит ждёт места в лотке «De mutat», и место кнопки свёрнутого лотка. */
const TODAY = '2026-12-22'

afterEach(cleanup)

describe('плитка визита, ждущего места', () => {
  const appt = (id: number, over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {}): Extract<DashBlock, { kind: 'appt' }> => ({
    kind: 'appt', id, time: '09:00', min: 540, dur: 60, busy: true, movable: true, top: 0, height: 1, col: 0, of: 1,
    title: '09:00 · 60′ · Consultație · Ion Popa', name: 'Ion Popa', service: 'Consultație', phone: '069000000',
    status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual', comment: '', comment_cut: '', age: null,
    doctor: 'Dr. Ion', pid: 17, rec: false, call: '', callable: true, clickable: true, service_id: 'consult',
    service_edit: true, bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  })
  const MODEL: DashCanvasModel = {
    date: TODAY, empty: false, base_min: 540, tight: false,
    hours: [{ h: 9, label: '09:00', now: false }, { h: 10, label: '10:00', now: false }],
    bands: { top: null, bottom: null },
    columns: [{
      key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: 'Terapeut', off: false, hue: 'var(--teal)', photo: '',
      initials: 'DI', count: 2, free: '11:00', occupancy: { busy: 120, cap: 480, pct: 25 }, title: 'Dr. Ion',
      cells: [true, true], blocks: [appt(1, { comment: 'sună mama' }), appt(2, { time: '10:00', min: 600, top: 1, name: 'Maria Rusu' })],
      relink: null,
    }],
  }
  const rail = createRef<HTMLDivElement>()
  const draw = (held?: ReadonlySet<number>, tray: React.ReactNode = null) =>
    render(<DashCanvas model={MODEL} rail={rail} waitTick={0} lineTick={0} onCard={() => {}} onSlot={() => {}}
      onNote={() => {}} drag={null} hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}} fresh={new Set()}
      held={held} tray={tray} />)
  const tile = (id: number) => document.querySelector<HTMLElement>(`[data-appt="${id}"]`)!

  it('состояние — атрибутом и меткой, класс плитки прежний: ступени замера не стираются', () => {
    draw()
    const plain = tile(1).className
    expect(tile(1).hasAttribute('data-tray')).toBe(false)
    cleanup()
    draw(new Set([1]))
    expect(tile(1).hasAttribute('data-tray')).toBe(true)
    expect(tile(1).className).toBe(plain)
    expect(tile(1).querySelector('.gtray')?.textContent).toBe('de mutat')
    expect(tile(1).title).toBe('09:00 · 60′ · Consultație · Ion Popa\nComentariu: sună mama\n'
      + 'De mutat — programarea rămâne la ora ei până o puneți în altă zi')
    /* визит на своём времени и по-прежнему тащится; соседняя плитка — как была */
    expect(tile(1).getAttribute('draggable')).toBe('true')
    expect(tile(2).hasAttribute('data-tray')).toBe(false)
    expect(tile(2).querySelector('.gtray')).toBeNull()
  })

  it('кнопка свёрнутого лотка без полосы ряда — в углу сетки; в закрытый день — тоже', () => {
    draw(undefined, <button type="button" className="dp-tray-chip">De mutat</button>)
    expect(document.querySelector('.gridcard > .gtray-foot > .dp-tray-chip')).toBeTruthy()
    cleanup()
    render(<DashCanvas model={{ ...MODEL, empty: true }} rail={rail} waitTick={0} lineTick={0} onCard={() => {}} onSlot={() => {}}
      onNote={() => {}} drag={null} hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}} fresh={new Set()}
      tray={<button type="button" className="dp-tray-chip">De mutat</button>} />)
    expect(document.querySelector('.gridcard.dp-freeday > .gtray-foot > .dp-tray-chip')).toBeTruthy()
    cleanup()
    draw()
    expect(document.querySelector('.gtray-foot')).toBeNull()
  })
})
