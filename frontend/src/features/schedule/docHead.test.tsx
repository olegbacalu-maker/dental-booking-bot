import { createRef } from 'react'
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashCanvas } from './DashCanvas'
import { clinicNow } from './dashFx'
import { roomChip, splitName } from './docHead'
import { freeSlots, freeStart } from './free'
import { CONTROL } from './move'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'

describe('splitName: фамилия первой, без «Dr.»', () => {
  it('«Dr. Имя Фамилия» — как у засева и шаблона клиники', () => {
    expect(splitName('Dr. Elena Rusu')).toEqual({ last: 'Rusu', first: 'Elena' })
    expect(splitName('Dr. Victor Țurcanu')).toEqual({ last: 'Țurcanu', first: 'Victor' })
  })
  it('«Dr. Фамилия Имя» — как в подсказке поля', () => {
    expect(splitName('Dr. Rusu Elena')).toEqual({ last: 'Rusu', first: 'Elena' })
  })
  it('имя с диакритикой и без «Dr.»', () => {
    expect(splitName('Dr. Ştefan Lungu')).toEqual({ last: 'Lungu', first: 'Ştefan' })
    expect(splitName('Irina Sârbu')).toEqual({ last: 'Sârbu', first: 'Irina' })
  })
  it('незнакомые слова — первое слово фамилия; одно слово — только фамилия', () => {
    expect(splitName('Dr. Xulescu Yan')).toEqual({ last: 'Xulescu', first: 'Yan' })
    expect(splitName('Dr Popescu')).toEqual({ last: 'Popescu', first: '' })
  })
})

describe('roomChip', () => {
  it('«Cabinet 1» → «C1», название — три буквы, Control не кабинет', () => {
    expect(roomChip([{ id: 'r1', name: 'Cabinet 1' }])).toBe('C1')
    expect(roomChip([{ id: 'a', name: 'Chirurgie' }, { id: 'b', name: 'Implant' }])).toBe('Chi · Imp')
    expect(roomChip([{ id: 'r1', name: 'Cabinet 3' }, { id: CONTROL, name: 'Control', control: true }])).toBe('C3')
    expect(roomChip([])).toBe('')
  })
  it('врач с Control и без кабинетов: основная дорожка «Principal» без id — не кабинет', () => {
    expect(roomChip([{ id: '', name: 'Principal' }, { id: CONTROL, name: 'Control', control: true }])).toBe('')
  })
})

/* Шапка колонки на канве: что видно в 52 px и что уходит в подсказку. Сейчас 11:30. */
const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const TODAY = clinicNow('', new Date(NOW)).day

function appt(at: string, dur: number, room_id?: string): Extract<DashBlock, { kind: 'appt' }> {
  const [h, m] = at.split(':').map(Number)
  return {
    kind: 'appt', id: h! * 100 + m!, time: at, min: h! * 60 + m!, dur, busy: true, movable: true,
    top: h! - 9 + m! / 60, height: dur / 60, col: 0, of: 1, title: '', name: 'Ion Popa', service: 'Consultație',
    phone: '', status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual', comment: '',
    comment_cut: '', age: null, doctor: 'Dr. Elena Rusu', pid: 17, rec: false, call: '', callable: true, clickable: true,
    service_id: 'consult', service_edit: true, bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
    ...(room_id ? { room_id } : {}),
  }
}

function column(over: Partial<DashColumn> = {}): DashColumn {
  return {
    key: 'k:d1', id: 'd1', name: 'Dr. Elena Rusu', orphan: false, spec: 'Terapie', off: false, hue: '#2e8b57',
    photo: '', initials: 'ER', rooms: [{ id: 'r-cabinet-1', name: 'Cabinet 1' }], room: 'Cabinet 1', count: 3,
    free: null, occupancy: { busy: 120, cap: 240, pct: 50 }, title: '', cells: [true, true, true, true],
    blocks: [appt('11:00', 60)], relink: null, ...over,
  }
}

const model = (columns: DashColumn[], date = TODAY): DashCanvasModel => ({
  date, empty: false, base_min: 540, tight: false, bands: { top: null, bottom: null }, columns,
  hours: [9, 10, 11, 12].map((h) => ({ h, label: `${String(h).padStart(2, '0')}:00`, now: h === 11 })),
})

const show = (m: DashCanvasModel) => render(
  <DashCanvas model={m} rail={createRef<HTMLDivElement>()} waitTick={NOW} lineTick={NOW}
    onCard={vi.fn()} onSlot={vi.fn()} onNote={vi.fn()} drag={null} hover="" onDrag={vi.fn()}
    onHover={vi.fn()} onDrop={vi.fn()} fresh={new Set()} />)

const head = () => document.querySelector('.gridhead .gh-doc') as HTMLElement

afterEach(cleanup)

describe('шапка колонки врача', () => {
  it('фамилия — первой строкой без «Dr.», кабинет чипом и имя — второй, число и «liber» — третьей', () => {
    show(model([column()]))
    expect(head().querySelector('.nm a')?.textContent).toBe('Rusu')
    expect(head().querySelector('.dc-sub')?.textContent).toBe('C1Elena')
    expect(head().querySelector('.dc-room')?.textContent).toBe('C1')
    expect(head().querySelector('.mt')?.textContent).toBe('3')
    expect(head().querySelector('.dc-free')?.textContent).toBe('liber 12:00')
    expect((head().querySelector('.track i') as HTMLElement).style.background).toBe('rgb(46, 139, 87)')
  })

  it('«Dr. …», кабинет и телефон сервера, специальность и число записей — в подсказке шапки', () => {
    show(model([column({ title: 'Dr. Elena Rusu · Cabinet 1 · 069111111' })]))
    expect(head().getAttribute('title')).toBe('Dr. Elena Rusu · Cabinet 1 · 069111111 · Terapie · 3 programări')
  })

  it('шапка и «Primul loc liber» говорят одно время: одна функция на одной канве', () => {
    const m = model([column({ blocks: [appt('11:00', 45), appt('12:30', 30)] })])
    show(m)
    const [row] = freeSlots(m, freeStart(m.date, clinicNow('', new Date(NOW))))
    expect(row?.hour).toBe('11:45')
    expect(head().querySelector('.dc-free')?.textContent).toBe(`liber ${row?.hour}`)
  })

  it('врач с Control: запись полосы окна не занимает, строки подписей дорожек в шапке нет', () => {
    const rooms = [{ id: 'r-cabinet-1', name: 'Cabinet 1' }, { id: CONTROL, name: 'Control', control: true }]
    show(model([column({ rooms, blocks: [appt('11:30', 15, CONTROL)] })]))
    expect(head().querySelector('.dc-free')?.textContent).toBe('liber acum')
    expect(head().querySelector('.dc-room')?.textContent).toBe('C1')
    expect(head().querySelector('.dc-lanes')).toBeNull()
  })

  it('пациент в кабинете дольше своей записи — «în cabinet», а не «liber acum»; «Primul loc liber» — по расписанию', () => {
    const m = model([column({ blocks: [{ ...appt('11:00', 15), status: 'arrived' }] })])
    show(m)
    expect(head().querySelector('.dc-free')?.textContent).toBe('în cabinet')
    expect(freeSlots(m, freeStart(m.date, clinicNow('', new Date(NOW))))[0]?.hour).toBe('11:30')
  })

  it('не работает в этот день — полоса с подписью; выключенный с записями — полная колонка', () => {
    const popa = column({ key: 'k:d7', id: 'd7', name: 'Dr. Sergiu Popa', cells: [false, false, false, false], blocks: [] })
    show(model([column(), popa]))
    const strip = document.querySelector('.gridhead .gh-doc.strip') as HTMLElement
    expect(strip.getAttribute('title')).toBe('Dr. Sergiu Popa · nu lucrează azi')
    expect(document.querySelector('.gridbody .gcol.strip .gc-strip')?.textContent).toBe('Popa Sergiu · nu lucrează azi')
    cleanup()
    show(model([popa], '2026-09-21'))
    expect(document.querySelector('.gc-strip')?.textContent).toBe('Popa Sergiu · nu lucrează')
    cleanup()
    show(model([column({ off: true, cells: [false, false, false, false] })]))
    expect(document.querySelector('.strip')).toBeNull()
    expect(head().querySelector('.dc-free')?.textContent).toBe('inactiv')
  })
})
