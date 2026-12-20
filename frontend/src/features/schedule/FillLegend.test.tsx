import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'
import { FillChips, FillDots } from './FillLegend'
import { fillRows } from './tileFill'

const LEGEND: NonNullable<DashCanvasModel['fill']> = [
  { key: 'nec', label: 'programată' },
  { key: 'pb', label: 'nu răspunde / nu poate veni' },
  { key: 'conf', label: 'confirmată' },
  { key: 'ven', label: 'a venit' },
  { key: 'cab', label: 'în cabinet' },
  { key: 'fin', label: 'finalizată' },
  { key: 'nu', label: 'nu a venit' },
]

const appt = (id: number, fill: string): DashBlock => ({ kind: 'appt', id, fill } as unknown as DashBlock)
const note = (id: number): DashBlock => ({ kind: 'note', id } as unknown as DashBlock)
const col = (blocks: DashBlock[]): DashColumn => ({ blocks } as unknown as DashColumn)

const CANVAS = {
  fill: LEGEND,
  columns: [
    col([appt(1, 'conf'), appt(2, 'conf'), appt(3, 'cab'), note(4)]),
    col([appt(5, 'nec'), appt(6, 'pb'), appt(7, ''), appt(8, 'conf')]),
  ],
} as unknown as DashCanvasModel
/* прежний сервер: канва без легенды */
const OLD = { columns: CANVAS.columns } as unknown as DashCanvasModel

afterEach(() => {
  cleanup()
  document.documentElement.removeAttribute('data-fill')
})

describe('fillRows', () => {
  it('слова и порядок — сервера, число — визиты со стадией; заметки и визит без стадии не в счёт, нули остаются', () => {
    expect(fillRows(CANVAS).map((r) => [r.key, r.n])).toEqual(
      [['nec', 1], ['pb', 1], ['conf', 3], ['ven', 0], ['cab', 1], ['fin', 0], ['nu', 0]])
    expect(fillRows(CANVAS)[1]?.label).toBe('nu răspunde / nu poate veni')
  })

  it('прежний сервер без легенды и пустой день — строк нет', () => {
    expect(fillRows(OLD)).toEqual([])
    expect(fillRows({ columns: [] } as unknown as DashCanvasModel)).toEqual([])
  })
})

describe('легенда стадий', () => {
  it('по услуге (умолчание) — ни квадратов, ни строки', () => {
    render(<><FillDots canvas={CANVAS} /><FillChips canvas={CANVAS} /></>)
    expect(document.querySelector('.dp-fill-dots')).toBeNull()
    expect(document.querySelector('.dp-fill-lgd')).toBeNull()
  })

  it('главная: только квадраты всех семи стадий, слово и число — в подсказке', () => {
    document.documentElement.dataset.fill = 'status'
    render(<FillDots canvas={CANVAS} />)
    const sq = [...document.querySelectorAll<HTMLElement>('.dp-fill-dots .dp-fill-sq')]
    expect(sq.map((i) => i.className.split(' ')[1])).toEqual(['f-nec', 'f-pb', 'f-conf', 'f-ven', 'f-cab', 'f-fin', 'f-nu'])
    expect(sq[2]?.title).toBe('confirmată · 3')
    expect(sq[2]?.getAttribute('aria-label')).toBe('confirmată · 3')
    expect(document.querySelector('.dp-fill-dots')?.textContent).toBe('')
  })

  it('«Programări»: строка — квадрат, слово и число каждой стадии', () => {
    document.documentElement.dataset.fill = 'status'
    render(<FillChips canvas={CANVAS} />)
    const items = screen.getAllByRole('listitem')
    expect(items.map((i) => i.textContent)).toEqual([
      'programată 1', 'nu răspunde / nu poate veni 1', 'confirmată 3', 'a venit 0', 'în cabinet 1', 'finalizată 0',
      'nu a venit 0'])
    expect(items.every((i) => i.querySelector('.dp-fill-sq'))).toBe(true)
    expect(screen.getByRole('list').getAttribute('title')).toContain('Setări › Aspectul clinicii')
  })

  it('смена выбора в настройках показывает и прячет легенду без нового документа', async () => {
    render(<FillChips canvas={CANVAS} />)
    expect(document.querySelector('.dp-fill-lgd')).toBeNull()
    await act(async () => { document.documentElement.dataset.fill = 'status' })
    expect(document.querySelector('.dp-fill-lgd')).not.toBeNull()
    await act(async () => { document.documentElement.dataset.fill = 'service' })
    expect(document.querySelector('.dp-fill-lgd')).toBeNull()
  })

  it('прежний сервер без легенды — пусто и при «După stare»', () => {
    document.documentElement.dataset.fill = 'status'
    render(<><FillDots canvas={OLD} /><FillChips canvas={OLD} /></>)
    expect(document.querySelector('.dp-fill-dots, .dp-fill-lgd')).toBeNull()
  })
})
