import { describe, expect, it } from 'vitest'
import {
  CONTROL_EDGE_PX, CONTROL_MIN_PX, CONTROL_SPLIT, controlLanes, edgeLanes, laneAtX, reach, spanAt, splitLanes,
  TILE_GAP_PX, tileBox, type LaneBox, type LaneModel, type LaneTile,
} from './controlLanes'
import { CELL_MAX, CELL_MIN, GRID_ZOOMS } from './dashFx'
import { CONTROL, type Room } from './move'

/* Модель дорожки Control по времени: колонка делится 52/48 только там, где плитки совпали; иначе Control — кромка. */

const ONE: Room[] = [{ id: 'r-1', name: 'Cabinet 1' }, { id: CONTROL, name: 'Control', control: true }]
const TWO: Room[] = [{ id: 'r-1', name: 'Cabinet 1' }, { id: 'r-2', name: 'Cabinet 2' },
  { id: CONTROL, name: 'Control', control: true }]
const DAY = { from: 8 * 60, to: 18 * 60 }

const at = (t: string): number => {
  const [h = 0, m = 0] = t.split(':').map(Number)
  return h * 60 + m
}

/** Плитка, как её отдаёт сервер: высота — не ниже 15 минут (`canvas.FLOOR_MIN`). */
const tile = (id: number, t: string, dur: number, room = 'r-1', extra: Partial<LaneTile> = {}): LaneTile => ({
  id, min: at(t), dur, height: Math.max(dur, 15) / 60, kind: 'appt', room_id: room, ...extra,
})
const ctl = (id: number, t: string, dur: number, extra: Partial<LaneTile> = {}) => tile(id, t, dur, CONTROL, extra)

/** Разбиение дня без дыр и нахлёстов, два деления подряд не стоят, каждая плитка — целиком в своём отрезке. */
function whole(m: LaneModel, day = DAY): void {
  expect(m.spans[0]?.from).toBe(day.from)
  expect(m.spans[m.spans.length - 1]?.to).toBe(day.to)
  m.spans.forEach((s, i) => {
    expect(s.to).toBeGreaterThan(s.from)
    const next = m.spans[i + 1]
    if (next) {
      expect(next.from).toBe(s.to)
      expect(next.split).not.toBe(s.split)
    }
  })
  for (const [, p] of m.tiles) {
    const s = m.spans[p.span]!
    expect(p.from).toBeGreaterThanOrEqual(s.from)
    expect(p.to).toBeLessThanOrEqual(s.to)
    expect(spanAt(m.spans, p.from)).toBe(p.span)
  }
}

const hm = (x: number) => `${String(Math.floor(x / 60)).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`
/** Отрезки как «HH:MM–HH:MM:деление|кромка» — читается в отказе теста. */
const spans = (m: LaneModel) => m.spans.map((s) => `${hm(s.from)}–${hm(s.to)}:${s.split ? 'split' : 'edge'}`)

/** Края дорожек одной строкой на дорожку, дроби до четырёх знаков: `[кабинет, f от, px от, f до, px до]`. */
const geo = (lanes: readonly LaneBox[]) => lanes.map((l) => [l.room, ...[l.from.f, l.from.px, l.to.f, l.to.px]
  .map((v) => +v.toFixed(4))])

/** Видимая высота плитки в пикселях при высоте часа `cell`. */
const seen = (m: LaneModel, id: number, cell: number) => {
  const p = m.tiles.get(id)!
  return ((p.to - p.from) / 60) * cell - TILE_GAP_PX
}

describe('края дорожек: деление и кромка', () => {
  it('одна основная и Control: в делении 52/48, на кромке основная — до неё', () => {
    expect(geo(splitLanes(ONE))).toEqual([['r-1', 0, 0, 1 - CONTROL_SPLIT, 0], [CONTROL, 1 - CONTROL_SPLIT, 0, 1, 0]])
    expect(geo(edgeLanes(ONE))).toEqual([['r-1', 0, 0, 1, -CONTROL_EDGE_PX], [CONTROL, 1, -CONTROL_EDGE_PX, 1, 0]])
  })

  it('врач без Control — дорожки поровну во всю ширину, кромки нет', () => {
    expect(geo(edgeLanes([]))).toEqual([['', 0, 0, 1, 0]])
    const two = TWO.slice(0, 2)
    expect(geo(splitLanes(two))).toEqual([['r-1', 0, 0, 0.5, 0], ['r-2', 0.5, 0, 1, 0]])
    expect(geo(edgeLanes(two))).toEqual(geo(splitLanes(two)))
    const m = controlLanes([tile(1, '09:00', 60), tile(2, '09:30', 30, 'r-2')], two, CELL_MIN, DAY)
    expect(spans(m)).toEqual(['08:00–18:00:edge'])
    whole(m)
  })
})

describe('отрезки по времени', () => {
  it('нет совпадений: весь день — кромка, плитки во всю основную дорожку', () => {
    const m = controlLanes([tile(1, '09:00', 60), tile(2, '11:00', 30)], ONE, CELL_MIN, DAY)
    expect(spans(m)).toEqual(['08:00–18:00:edge'])
    expect(geo(m.spans[0]!.lanes)).toEqual(geo(edgeLanes(ONE)))
    expect(m.tiles.get(2)).toEqual({ from: at('11:00'), to: at('11:30'), span: 0 })
    whole(m)
  })

  it('одно совпадение: делится от начала основной до конца НАРИСОВАННОЙ плитки Control', () => {
    /* 64 px на час: 10 минут Control — 38 минут сетки (34 px плитки и 6 px зазоров) */
    const m = controlLanes([tile(1, '10:05', 60), ctl(2, '11:00', 10), tile(3, '12:35', 60)], ONE, 64, DAY)
    expect(spans(m)).toEqual(['08:00–10:05:edge', '10:05–11:38:split', '11:38–18:00:edge'])
    expect(geo(m.spans[1]!.lanes)).toEqual(geo(splitLanes(ONE)))
    expect([1, 2, 3].map((id) => m.tiles.get(id)!.span)).toEqual([1, 1, 2])
    whole(m)
  })

  it('совпадение — по нарисованной длине: Control 09:45 на 15 минут задевает визит 10:05', () => {
    /* как в кадре 12g у Ciobanu: по минутам 09:45–10:00 и 10:05 не пересекаются, на экране — да */
    const tiles = [tile(1, '09:05', 60), ctl(2, '09:45', 15), tile(3, '10:05', 60), tile(4, '11:05', 60)]
    const m = controlLanes(tiles, ONE, 64, DAY)
    expect(spans(m)).toEqual(['08:00–09:05:edge', '09:05–11:05:split', '11:05–18:00:edge'])
    /* встык — не совпадение: визит 11:05 снова во всю основную дорожку */
    expect(m.tiles.get(4)!.span).toBe(2)
    whole(m)
  })

  it('цепочка: одно деление на всю цепочку, и через одновременные визиты основной дорожки', () => {
    const tiles = [
      tile(1, '09:00', 60, 'r-1', { busy: false, status: 'done' } as Partial<LaneTile>),
      tile(2, '09:30', 60),
      ctl(3, '10:15', 10),
      tile(4, '10:30', 60),
      ctl(5, '11:20', 10),
      tile(6, '14:00', 30),
    ]
    const m = controlLanes(tiles, ONE, 96, DAY)
    /* 96 px на час: 10 минут Control — 25 минут сетки; 10:15–10:40 и 11:20–11:45 */
    expect(spans(m)).toEqual(['08:00–09:00:edge', '09:00–11:45:split', '11:45–18:00:edge'])
    expect([1, 2, 3, 4, 5, 6].map((id) => m.tiles.get(id)!.span)).toEqual([1, 1, 1, 1, 1, 2])
    whole(m)
  })

  it('два деления встык сливаются в одно: штриховки нулевой высоты нет', () => {
    const m = controlLanes([tile(1, '09:00', 60), ctl(2, '09:00', 60), tile(3, '10:00', 60), ctl(4, '10:00', 60)],
      ONE, CELL_MIN, DAY)
    expect(spans(m)).toEqual(['08:00–09:00:edge', '09:00–11:00:split', '11:00–18:00:edge'])
    whole(m)
  })

  it('неявка на Control делит так же: зачёркнутую фамилию тоже читают', () => {
    const noshow = ctl(2, '11:00', 15, { busy: false, status: 'noshow' } as Partial<LaneTile>)
    const m = controlLanes([tile(1, '10:30', 60), noshow], ONE, CELL_MIN, DAY)
    expect(m.tiles.get(2)!.span).toBe(1)
    expect(m.spans[1]!.split).toBe(true)
    whole(m)
  })

  it('Control без основного визита рядом — деление: основная пустая слева, Control на своём месте', () => {
    /* только кромка спрятала бы пациента; во всю ширину Control выглядел бы основным визитом */
    const m = controlLanes([ctl(1, '14:00', 15)], ONE, CELL_MIN, DAY)
    expect(spans(m)).toEqual(['08:00–14:00:edge', '14:00–14:38:split', '14:38–18:00:edge'])
    expect(geo(m.spans[1]!.lanes)).toEqual(geo(splitLanes(ONE)))
    whole(m)
  })

  it('заметка стойки — на основной стороне: с Control рядом делится, сама по себе — нет', () => {
    const note: LaneTile = { id: 9, min: at('12:00'), dur: 60, height: 1, kind: 'note' }
    expect(spans(controlLanes([note], ONE, CELL_MIN, DAY))).toEqual(['08:00–18:00:edge'])
    const m = controlLanes([note, ctl(2, '12:30', 15)], ONE, CELL_MIN, DAY)
    expect(spans(m)).toEqual(['08:00–12:00:edge', '12:00–13:08:split', '13:08–18:00:edge'])
    whole(m)
  })

  it('день без записей и колонка без часов', () => {
    expect(spans(controlLanes([], ONE, CELL_MIN, DAY))).toEqual(['08:00–18:00:edge'])
    expect(controlLanes([], ONE, CELL_MIN, { from: 600, to: 600 }).spans).toEqual([])
  })
})

describe('высота плитки Control', () => {
  const cells = [...new Set([CELL_MIN, CELL_MAX, ...Array.from({ length: CELL_MAX - CELL_MIN + 1 },
    (_, i) => CELL_MIN + i), ...GRID_ZOOMS.map((z) => z.cell).filter((c) => c > 0)])]

  it('Control на 10 минут — не ниже 34 px при любой высоте часа из GRID_ZOOMS, и не выше нужного', () => {
    expect(cells).toEqual(expect.arrayContaining([64, 96, 132, 204]))
    for (const cell of cells) {
      const m = controlLanes([ctl(1, '12:30', 10)], ONE, cell, DAY)
      expect(seen(m, 1, cell), `час ${cell} px`).toBeGreaterThanOrEqual(CONTROL_MIN_PX)
      /* лишнее — не больше минуты (целая минута вверх) или пол сервера в 15 минут, если он уже выше */
      expect(seen(m, 1, cell), `час ${cell} px`)
        .toBeLessThanOrEqual(Math.max(CONTROL_MIN_PX + cell / 60, (15 * cell) / 60 - TILE_GAP_PX))
    }
  })

  it('длинный Control не дотягивается, пол сервера не отнимается', () => {
    expect(controlLanes([ctl(1, '12:30', 60)], ONE, 64, DAY).tiles.get(1)).toMatchObject({ to: at('13:30') })
    /* 204 px на час: 34 px — 12 минут, а сервер уже нарисовал 15 */
    expect(controlLanes([ctl(1, '12:30', 10)], ONE, 204, DAY).tiles.get(1)).toMatchObject({ to: at('12:45') })
  })

  it('основные плитки не дотягиваются: их высота — сервера', () => {
    const m = controlLanes([tile(1, '12:30', 10), ctl(2, '12:30', 10)], ONE, 64, DAY)
    expect(m.tiles.get(1)).toMatchObject({ from: at('12:30'), to: at('12:45') })
  })

  it('два Control подряд ближе 34 px: первая — до начала второй, как пол сервера; 34 px тут НАМЕРЕННО нет', () => {
    const m = controlLanes([ctl(1, '10:00', 15), ctl(2, '10:15', 15)], ONE, 64, DAY)
    expect(m.tiles.get(1)).toMatchObject({ to: at('10:15') })
    expect(m.tiles.get(2)).toMatchObject({ to: at('10:53') })
    /* рядом по 24 % ширины — ~38 px на 1366, фамилия не читается; короче, но целиком — лучше */
    expect(seen(m, 1, 64)).toBeLessThan(CONTROL_MIN_PX)
    whole(m)
  })

  it('у конца сетки Control не тянется за последний час; 34 px тут НАМЕРЕННО нет', () => {
    const m = controlLanes([ctl(1, '17:50', 10)], ONE, 64, DAY)
    expect(m.tiles.get(1)).toMatchObject({ to: at('18:00') })
    expect(seen(m, 1, 64)).toBeLessThan(CONTROL_MIN_PX)
    whole(m)
  })
})

describe('два кабинета и Control', () => {
  const tiles = [tile(1, '09:00', 60), tile(2, '09:00', 60, 'r-2'), ctl(3, '09:30', 15), tile(4, '11:00', 60, 'r-2')]
  const m = controlLanes(tiles, TWO, CELL_MIN, DAY)

  it('в делении кабинеты и Control — 52 : 52 : 48; на кромке кабинеты делят ширину без неё', () => {
    expect(spans(m)).toEqual(['08:00–09:00:edge', '09:00–10:08:split', '10:08–18:00:edge'])
    expect(geo(m.spans[1]!.lanes)).toEqual([['r-1', 0, 0, 0.3421, 0], ['r-2', 0.3421, 0, 0.6842, 0],
      [CONTROL, 0.6842, 0, 1, 0]])
    expect(geo(m.spans[2]!.lanes)).toEqual([['r-1', 0, 0, 0.5, -CONTROL_EDGE_PX / 2], ['r-2', 0.5, -CONTROL_EDGE_PX / 2, 1, -CONTROL_EDGE_PX],
      [CONTROL, 1, -CONTROL_EDGE_PX, 1, 0]])
    whole(m)
  })

  it('дорожка под курсором — по краям отрезка: кромка — Control', () => {
    const W = 300
    const edge = m.spans[2]!
    const mid = (W - CONTROL_EDGE_PX) / 2, end = W - CONTROL_EDGE_PX
    expect([0, mid - 1, mid + 1, end - 1, end + 1, 299, 400].map((x) => laneAtX(edge, x, W))).toEqual([0, 0, 1, 1, 2, 2, 2])
    const split = m.spans[1]!
    /* 52/152 · 300 = 102.6; 104/152 · 300 = 205.3 */
    expect([-5, 102, 103, 205, 206].map((x) => laneAtX(split, x, W))).toEqual([0, 0, 1, 1, 2])
  })
})

describe('место плитки в отрезке', () => {
  it('по `col`/`of` сервера, как `unequal` канвы: дорожка, затем доля одновременных в ней', () => {
    const box = (b: { from: LaneBox['from']; to: LaneBox['to'] }) => geo([{ room: '', ...b }])[0]!.slice(1)
    const split = { from: 0, to: 60, split: true, lanes: splitLanes(ONE) }
    expect(box(tileBox(split, 0, 2))).toEqual([0, 0, 0.52, 0])
    expect(box(tileBox(split, 1, 2))).toEqual([0.52, 0, 1, 0])
    /* завершённый и новый в основной дорожке: of = 2 дорожки × 2 одновременных */
    expect(box(tileBox(split, 1, 4))).toEqual([0.26, 0, 0.52, 0])
    const edge = { from: 0, to: 60, split: false, lanes: edgeLanes(ONE) }
    expect(box(tileBox(edge, 0, 2))).toEqual([0, 0, 1, -CONTROL_EDGE_PX])
    expect(box(tileBox(edge, 1, 4))).toEqual([0.5, -CONTROL_EDGE_PX / 2, 1, -CONTROL_EDGE_PX])
  })

  it('минута вне дня — не в отрезке', () => {
    const m = controlLanes([ctl(1, '10:00', 10)], ONE, CELL_MIN, DAY)
    expect([at('07:59'), at('08:00'), at('10:00'), at('17:59'), at('18:00')].map((x) => spanAt(m.spans, x)))
      .toEqual([-1, 0, 1, 2, -1])
  })
})

describe('докуда по времени тянется место дорожки', () => {
  const m = controlLanes([tile(1, '10:05', 60), ctl(2, '11:00', 10)], ONE, 64, DAY)
  const span = (i: number, lane: number) => { const r = reach(m.spans, i, lane); return [hm(r.from), hm(r.to)] }

  it('кромка и половина основной есть и в соседних отрезках — место тянется через них', () => {
    expect(spans(m)).toEqual(['08:00–10:05:edge', '10:05–11:38:split', '11:38–18:00:edge'])
    expect(span(2, 1)).toEqual(['08:00', '18:00'])
    expect(span(1, 0)).toEqual(['08:00', '18:00'])
  })

  it('половина Control и вся ширина основной — только в своём отрезке', () => {
    expect(span(1, 1)).toEqual(['10:05', '11:38'])
    expect(span(2, 0)).toEqual(['11:38', '18:00'])
  })
})
