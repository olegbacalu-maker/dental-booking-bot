import { describe, expect, it } from 'vitest'
import type { VisitLab } from './day'
import { labOrder, labRows, missLine } from './marks'

const o = (nr: number, state: VisitLab['state'], due: string | null, work = ''): VisitLab =>
  ({ nr, state, due, work, lab: '' })

describe('строка лаборатории окна записи', () => {
  it('главный заказ — работа, что придёт позже всех; затем просроченный, затем готовый; остальные — «+N»', () => {
    const [r] = labRows([o(3, 'gata', null, 'Gutieră'), o(4, 'neprimita', '2026-12-01', 'Punte'),
      o(5, 'vine', '2026-12-16', 'Coroană'), o(6, 'vine', '2026-12-20', 'Proteză')], '2026-12-14')
    expect(r?.full).toBe('Laborator: Proteză — vine abia pe 20.12 · +3')
    expect(r?.end).toBe(' — vine abia pe 20.12 · +3')
    expect(r?.title.split('\n')).toEqual(['Laborator:', 'comanda nr. 6 (Proteză) — vine abia pe 20.12',
      'comanda nr. 5 (Coroană) — vine abia pe 16.12', 'comanda nr. 4 (Punte) — neprimită · termen 01.12',
      'comanda nr. 3 (Gutieră) — gata, de ridicat'])
  })

  it('без работы — номер заказа; срок другого года — с годом; без заказов — без строки', () => {
    expect(labRows([o(7, 'vine', '2027-01-08')], '2026-12-30')[0]?.full)
      .toBe('Laborator: comanda nr. 7 — vine abia pe 08.01.2027')
    expect(labRows([], '2026-12-30')).toEqual([])
    expect(labOrder(o(8, 'neprimita', null, 'Inlay'), '2026-12-30')).toBe('comanda nr. 8 (Inlay) — neprimită')
  })
})

describe('неявки и поздние отмены одной строкой', () => {
  it('обе — одна строка и обе подсказки; одна — её строка; ни одной — пусто', () => {
    const both = missLine({ noshow: ['2026-10-01'], late_cancel: ['2026-11-02', '2026-06-05'] }, '2026-12-14')
    expect(both.map((r) => [r.key, r.cls, r.full])).toEqual([
      ['miss', 'vf-ns vf-lc', '1 neprezentare · 2 anulări târzii în 12 luni']])
    expect(both[0]?.title.split('\n')).toHaveLength(2)
    expect(missLine({ noshow: [], late_cancel: ['2026-11-02'] }, '2026-12-14').map((r) => r.full))
      .toEqual(['1 anulare târzie în 12 luni'])
    expect(missLine({ noshow: [], late_cancel: [] }, '2026-12-14')).toEqual([])
  })
})
