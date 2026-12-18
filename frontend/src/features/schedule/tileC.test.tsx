import { createRef } from 'react'
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashCanvas } from './DashCanvas'
import { STAT_W, TIME_W, checkLost, clinicNow, statCut, timeEndYields, toothCovers } from './dashFx'
import type { DashBlock, DashCanvasModel } from './dash'

/* Плитка визита вида C: палочка категории внутри, фамилия отдельно от имени, галочка вместо «finalizată»,
   слово статуса — целиком или точкой, конец интервала уходит раньше фамилии. */

const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const TODAY = clinicNow('', new Date(NOW)).day

function appt(over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {})
  : Extract<DashBlock, { kind: 'appt' }> {
  return {
    kind: 'appt', id: 1, time: '09:00', min: 540, dur: 60, busy: true, movable: true,
    top: 0, height: 1, col: 0, of: 1, title: '09:00 · 60′ · Consultație · Popa Ion',
    name: 'Popa Ion Mihai', service: 'Consultație', phone: '069000000',
    status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual',
    comment: '', comment_cut: '', age: null,
    doctor: 'Dr. Ion', pid: 17, rec: false, call: '', callable: true, clickable: true,
    service_id: 'consult', service_edit: true,
    bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  }
}

function model(blocks: DashBlock[]): DashCanvasModel {
  return {
    date: TODAY, empty: false, base_min: 9 * 60, tight: false,
    hours: [{ h: 9, label: '09:00', now: false }, { h: 10, label: '10:00', now: false }],
    bands: { top: null, bottom: null },
    columns: [{
      key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: '', off: false, hue: 'var(--teal)', photo: '',
      initials: 'DI', room: '12', phone: '', count: blocks.length, free: null, occupancy: null, title: '',
      cells: [true, true], blocks, relink: null,
    }],
  } as unknown as DashCanvasModel
}

const show = (blocks: DashBlock[]) => render(
  <DashCanvas model={model(blocks)} rail={createRef<HTMLDivElement>()} waitTick={NOW} lineTick={NOW}
    onCard={vi.fn()} onSlot={vi.fn()} onNote={vi.fn()} drag={null} hover="" onDrag={vi.fn()} onHover={vi.fn()}
    onDrop={vi.fn()} fresh={new Set()} />)

const tile = (id: number) => document.querySelector(`[data-appt="${id}"]`) as HTMLElement

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('плитка C — разметка', () => {
  it('категория — палочкой внутри: рамки слева нет, цвет едет переменной', () => {
    show([appt()])
    const a = tile(1)
    expect(a.style.borderLeft).toBe('')
    expect(a.style.getPropertyValue('--bar')).toBe('var(--green)')
  })

  it('фамилия — первое слово отдельным узлом, имя — остаток; одно слово — без деления', () => {
    show([appt(), appt({ id: 2, top: 1, name: 'Ionescu' })])
    expect(tile(1).querySelector('b .gsn')?.textContent).toBe('Popa')
    expect(tile(1).querySelector('b .gfn')?.textContent).toBe(' Ion Mihai')
    expect(tile(1).querySelector('b')?.textContent).toBe('Popa Ion Mihai')
    expect(tile(2).querySelector('b .gsn')).toBeNull()
    expect(tile(2).querySelector('b')?.textContent).toBe('Ionescu')
  })

  it('конец интервала — своим узлом: на узкой плитке его прячет CSS, текст интервала прежний', () => {
    show([appt()])
    expect(tile(1).querySelector('.gtm')?.textContent).toBe('09:00–10:00')
    expect(tile(1).querySelector('.gtm .gte')?.textContent).toBe('–10:00')
  })

  it('завершённый: галочка с названием статуса после времени, слова нет, цвет категории снят', () => {
    show([appt({ status: 'done', status_label: 'finalizată' })])
    const a = tile(1)
    expect(a.querySelector('.stat')).toBeNull()
    const marks = [...a.querySelectorAll('.gck')]
    expect(marks).toHaveLength(2)
    for (const m of marks) {
      expect(m.getAttribute('role')).toBe('img')
      expect(m.getAttribute('aria-label')).toBe('finalizată')
      expect(m.querySelector('svg')).toBeTruthy()
    }
    expect(a.querySelector('.gl1 .gtm + .gck')).toBeTruthy()
    expect(a.querySelector('small .gt .gck')).toBeTruthy()
    expect(a.style.getPropertyValue('--bar')).toBe('var(--grey)')
    expect(a.style.background).toBe('var(--line2)')
  })

  it('«a venit», «în cabinet» и «nu a venit» — словом в разметке: точку из него делает CSS, слово остаётся читалке', () => {
    show([
      appt({ status: 'waiting', status_label: 'a venit' }),
      appt({ id: 2, top: 1, status: 'arrived', status_label: 'în cabinet' }),
    ])
    expect(tile(1).querySelector('.gl1 .stat')?.textContent).toBe('a venit')
    expect(tile(2).querySelector('.gl1 .stat')?.textContent).toBe('în cabinet')
    expect(tile(1).querySelector('.gck')).toBeNull()
  })
})

/* jsdom геометрию не считает: края узлов — `data-r` «левый,правый[,верх,низ]», ширины — `data-w`/`data-sw`. */
function geometry() {
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function r(this: Element) {
    const [l = 0, rr = 0, t = 0, bt = 16] = (this.getAttribute('data-r') ?? '').split(',').filter(Boolean).map(Number)
    return { left: l, right: rr, top: t, bottom: bt, width: rr - l, height: bt - t, x: l, y: t, toJSON: () => ({}) }
  })
  for (const k of ['offsetWidth', 'clientWidth'] as const) {
    vi.spyOn(HTMLElement.prototype, k, 'get').mockImplementation(function w(this: HTMLElement) {
      return Number(this.dataset.w ?? 0)
    })
  }
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function w(this: HTMLElement) {
    return Number(this.dataset.sw ?? this.dataset.w ?? 0)
  })
}

function el(html: string): HTMLElement {
  const host = document.createElement('div')
  host.innerHTML = html.trim()
  document.body.append(host)
  return host.firstElementChild as HTMLElement
}

describe('плитка C — замер', () => {
  it('пороги: слово статуса шире точки до 150 px, интервал целиком до 130 px', () => {
    expect(STAT_W).toBe(150)
    expect(TIME_W).toBe(130)
    expect(TIME_W).toBeLessThan(STAT_W)
  })

  it('слово урезано, вытеснено за край или во вторую строку — точкой; целое — словом', () => {
    geometry()
    const word = (st: string) => el(`<div class="gappt" data-w="200"><span class="gl1" data-w="180" data-r="10,190,0,16">
      <span class="gtm" data-w="80">09:00</span><span class="stat" ${st}>a venit</span></span></div>`)
    expect(statCut(word('data-w="50" data-r="96,146,0,16"'))).toBe(false)
    expect(statCut(word('data-w="20" data-sw="50" data-r="96,116,0,16"'))).toBe(true)
    expect(statCut(word('data-w="50" data-r="160,210,0,16"'))).toBe(true)
    expect(statCut(word('data-w="50" data-r="10,60,16,32"'))).toBe(true)
    const dot = word('data-w="8" data-sw="50" data-r="96,104,0,16"')
    dot.classList.add('st-dot')
    expect(statCut(dot)).toBe(false)
  })

  it('у одной строки (slim) рамки нет: решает только урезанное слово', () => {
    geometry()
    const a = el(`<div class="gappt slim" data-w="140"><span class="gl1" data-r="0,0,0,0">
      <span class="stat" data-w="4" data-sw="50" data-r="120,124,0,16">a venit</span></span></div>`)
    expect(statCut(a)).toBe(true)
  })

  it('конец интервала уходит, когда фамилии почти не осталось или знак статуса за краем', () => {
    geometry()
    const tile = (name: string, sign: string) => el(`<div class="gappt st-dot" data-w="140" data-r="0,140">
      <span class="gl1" data-w="110" data-r="13,123,0,16"><span class="gtm" data-w="85">12:05<span class="gte"
      data-w="40">–12:35</span></span>${sign}</span><b ${name}>Grosu Roman</b></div>`)
    const ok = 'data-w="60" data-sw="60"'
    expect(timeEndYields(tile(ok, ''))).toBe(false)
    expect(timeEndYields(tile('data-w="6" data-sw="90"', ''))).toBe(true)
    expect(timeEndYields(tile(ok, '<span class="stat" data-w="8" data-r="104,112,0,16">a venit</span>'))).toBe(false)
    expect(timeEndYields(tile(ok, '<span class="stat" data-w="8" data-r="136,144,0,16">a venit</span>'))).toBe(true)
    expect(timeEndYields(tile(ok, '<span class="gck" data-w="12" data-r="20,32,16,32"></span>'))).toBe(true)
  })

  it('конца интервала нет (уже ушёл или вид «имя впереди») — нечего отдавать', () => {
    geometry()
    const a = el(`<div class="gappt st-dot" data-w="140"><span class="gl1" data-w="110" data-r="13,123,0,16">
      <span class="gtm" data-w="40">12:05<span class="gte" data-w="0">–12:35</span></span></span>
      <b data-w="6" data-sw="90">Grosu Roman</b></div>`)
    expect(timeEndYields(a)).toBe(false)
  })

  it('jsdom без ширин — ни точки, ни короткого времени', () => {
    const a = el(`<div class="gappt"><span class="gl1"><span class="gtm">09:00<span class="gte">–10:00</span></span>
      <span class="stat">a venit</span></span><b>Popa Ion</b></div>`)
    expect(statCut(a)).toBe(false)
    expect(timeEndYields(a)).toBe(false)
  })

  it('галочку после начала съело многоточие строки услуги — она потеряна; влезла с местом под «…» — нет', () => {
    geometry()
    const svc = (ck: string, sw = 120) => el(`<div class="gappt done" data-w="70"><small data-w="60" data-sw="${sw}"
      data-r="0,60,16,32" style="text-overflow:ellipsis;font-size:13px"><span class="gt">08:00<span class="gck"
      data-w="10" ${ck}></span> · 60′ · </span>Igienizare</small></div>`)
    expect(checkLost(svc('data-r="40,50,16,32"'))).toBe(true)
    expect(checkLost(svc('data-r="30,40,16,32"'))).toBe(false)
    expect(checkLost(svc('data-r="40,50,16,32"', 60))).toBe(false)
  })

  it('многоточие прячет значок по его полю: правое поле галочки — в счёт', () => {
    geometry()
    const svc = (mr: string) => el(`<div class="gappt done" data-w="70"><small data-w="60" data-sw="120"
      data-r="0,60,16,32" style="text-overflow:ellipsis;font-size:13px"><span class="gt">08:00<span class="gck"
      data-w="10" data-r="36,46,16,32" style="margin-right:${mr}"></span> · 60′ · </span>Igienizare</small></div>`)
    expect(checkLost(svc('4px'))).toBe(true)
    expect(checkLost(svc('0px'))).toBe(false)
  })

  it('галочку унёс перенос строки интервала или она за краем строки — потеряна', () => {
    geometry()
    const head = (ck: string) => el(`<div class="gappt done" data-w="70"><span class="gl1" data-w="52"
      data-r="12,64,0,16"><span class="gtm" data-w="40">08:00</span><span class="gck" data-w="10" ${ck}></span></span></div>`)
    expect(checkLost(head('data-r="56,66,0,16"'))).toBe(true)
    expect(checkLost(head('data-r="12,22,16,32"'))).toBe(true)
    expect(checkLost(head('data-r="52,62,0,16"'))).toBe(false)
  })

  it('без галочки, у одной строки (slim) и в jsdom без ширин — нечего переносить', () => {
    geometry()
    expect(checkLost(el('<div class="gappt" data-w="70"><span class="gl1" data-w="52" data-r="12,64,0,16"></span></div>')))
      .toBe(false)
    expect(checkLost(el(`<div class="gappt done slim" data-w="70"><span class="gl1" data-r="0,0,0,0"><span class="gck"
      data-w="10" data-r="80,90,0,16"></span></span></div>`))).toBe(false)
    vi.restoreAllMocks()
    expect(checkLost(el('<div class="gappt done"><span class="gl1"><span class="gck"></span></span></div>'))).toBe(false)
  })

  /* галочка за краем строки, пока плитка не в `ck-low` (`below` — и в ней); `tall` — в `ck-low` блок переполнен */
  function ckGeometry(o: { lost: boolean, below?: boolean, tall?: boolean }) {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function r(this: Element) {
      const ck = this.classList.contains('gck')
      const off = o.lost && (o.below || !this.closest('.ck-low'))
      const right = ck ? (off ? 70 : 40) : this.matches('.gappt > .gl1, .gappt > small') ? 60 : 0
      return { left: ck ? right - 10 : 0, right, top: 0, bottom: 16, width: ck ? 10 : right, height: 16, x: 0, y: 0,
        toJSON: () => ({}) }
    })
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function w(this: HTMLElement) {
      return this.classList.contains('gck') ? 10 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      const c = this.classList
      return o.tall && c.contains('gappt') && c.contains('ck-low') && !c.contains('slim') ? 70 : 0
    })
  }
  const done = () => show([appt({ status: 'done', status_label: 'finalizată' })])
  const low = () => tile(1).classList.contains('ck-low')

  it('потерянная галочка уводит плитку в `ck-low`, найденная — нет', () => {
    ckGeometry({ lost: true })
    done()
    expect(low()).toBe(true)
    cleanup()
    vi.restoreAllMocks()
    ckGeometry({ lost: false })
    done()
    expect(low()).toBe(false)
  })

  it('`ck-low` не держится, если внизу галочки тоже не видно или плитка из-за неё ушла на ступень ниже', () => {
    ckGeometry({ lost: true, below: true })
    done()
    expect(low()).toBe(false)
    cleanup()
    vi.restoreAllMocks()
    ckGeometry({ lost: true, tall: true })
    done()
    expect(low()).toBe(false)
    expect(tile(1).classList.contains('slim')).toBe(false)
  })

  it('галочку завершённого всплывший зуб не накрывает, как и слово статуса', () => {
    geometry()
    const a = el(`<div class="gappt" data-w="140"><span class="gl1"><span class="gck" data-w="12"
      data-r="100,112,0,16"></span></span><span class="apact" data-w="36" data-r="98,134,0,36"></span></div>`)
    expect(toothCovers(a)).toBe(true)
  })
})
