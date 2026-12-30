import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashRail } from './DashRail'
import { Spark } from '../../components/Spark'
import { sparkPoints } from '../../utils/chart'
import type { DashActions, DashAgenda, DashAgendaItem, DashCanvasModel, DashMiniCal } from './dash'
import type { Desk } from './desk'

/* Правая колонка панели. Фикстуры ТОЛЬКО этих проверок. */

const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const SERIES = [0, 1, 2, 3, 2, 4, 5, 3, 2, 6, 4, 3, 7, 5]

function cell(day: number, over: Partial<DashMiniCal['weeks'][0][0]> = {}) {
  const date = `2026-09-${String(day).padStart(2, '0')}`
  return { date, day, other: false, today: false, selected: false, busy: false,
    href: `/admin?date=${date}`, ...over }
}

const MINICAL: DashMiniCal = {
  title: 'Septembrie 2026',
  weekdays: ['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'],
  weeks: [
    [
      /* хвост прошлого месяца и он же СЕГОДНЯ: две метки складываются */
      { ...cell(31), date: '2026-08-31', other: true, today: true },
      cell(1), cell(2), cell(3), cell(4), cell(5), cell(6),
    ],
    [cell(7), cell(8), cell(9), cell(10), cell(11), cell(12), cell(13, { selected: true })],
  ],
  prev: { date: '2026-08-01', href: '/admin?date=2026-08-01' },
  next: { date: '2026-10-01', href: '/admin?date=2026-10-01' },
}

function item(over: Partial<DashAgendaItem> = {}): DashAgendaItem {
  return {
    id: 1, time: '09:00', dur: 60, name: 'Ion Popa', service: 'Consultație',
    status: 'confirmed', badge: { cls: 'act', label: 'Confirmată' }, urgent: false,
    bar: 'var(--green)', state: 'future', clickable: true, patient_id: 17,
    wait_since: null, comment: '',
    doctor: 'Dr. Ion', doctor_id: 'd2', phone: '069 123 456', start_ms: 0, end_ms: 0, end: '10:00', in_at: '', ...over,
  }
}

const AGENDA: DashAgenda = {
  count: 3,
  today: true,
  items: [
    item({ id: 1, state: 'past', badge: { cls: 'off', label: 'Finalizată' } }),
    item({
      id: 2, time: '10:00', name: 'Maria Rusu', status: 'waiting',
      badge: { cls: 'wai', label: 'Așteaptă' }, wait_since: NOW - 20 * 60_000,
      state: 'current',
    }),
    /* строка без пациента: кнопки одонтограммы у неё быть не должно */
    item({ id: 3, time: '11:00', name: 'Vasile Lupu', patient_id: null, urgent: true,
      badge: { cls: 'bad', label: 'Urgent' } }),
  ],
}

/* Канва дня — для «Primul loc liber». Сейчас 11:30 (NOW): у Dr. Ion
   заметка стойки в 11:00, свободен с 12:00; Dr. Ana заблокирована весь день. */
function note(id: number, top: number, height: number) {
  return { id, kind: 'note' as const, time: '11:00', min: 660, dur: 60 * height, busy: true,
    movable: false, top, height, col: 0, of: 1, title: 'Pauză', text: 'Pauză', label: 'Pauză',
    status: 'confirmed' }
}

const CANVAS: DashCanvasModel = {
  date: '2026-09-19', empty: false, base_min: 540, tight: false,
  hours: [9, 10, 11, 12].map((h) => ({ h, label: `${String(h).padStart(2, '0')}:00`, now: h === 11 })),
  bands: { top: null, bottom: null },
  columns: [
    { key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: 'Terapie', off: false,
      hue: 'var(--teal)', photo: '', initials: 'DI', count: 1, free: '12:00', occupancy: null,
      title: 'Dr. Ion', cells: [true, true, true, true], relink: null, blocks: [note(1, 2, 1)] },
    { key: 'k:d3', id: 'd3', name: 'Dr. Ana', orphan: false, spec: 'Chirurgie', off: false,
      hue: 'var(--blue)', photo: '', initials: 'DA', count: 0, free: null, occupancy: null,
      title: 'Dr. Ana', cells: [true, true, true, true], relink: null, blocks: [note(2, 0, 4)] },
  ],
}

/* «La recepție»: списки стойки из того же конверта */
const DESK: Desk = {
  confirm_today: { day: 'azi', date: '2026-09-20', n: 0, n_ok: 0, n_left: 0, items: [] },
  confirm: {
    day: 'mâine', date: '2026-09-21', n: 3, n_ok: 1, n_left: 1,
    items: [
      { id: 11, pid: 17, time: '09:00', name: 'Ana Suna', phone: '069111222', doctor: 'Dr. Ion', service: 'Consultație', call: '', call_at: '', call_by: '' },
      { id: 12, pid: 18, time: '10:00', name: 'Nu Raspunde', phone: '069111333', doctor: 'Dr. Ion', service: 'Consultație', call: 'noanswer', call_at: '09:41', call_by: 'Recepție' },
      { id: 13, pid: 19, time: '11:00', name: 'Gata Confirmat', phone: '', doctor: 'Dr. Ana', service: 'Igienizare', call: 'ok', call_at: '09:30', call_by: 'Recepție' },
    ],
  },
  unscheduled: { items: [{ pid: 20, name: 'Plan Fara', phone: '069111444', n: 2, total: 9000, total_s: '9 000', days: 12 }], n: 9, sum_s: '41 300' },
  unclosed: { items: [], n: 0 },
  lost: { items: [], n: 0 },
  collect: {
    items: [{ pid: 21, name: 'Datornic', time: '08:30', status: 'done', status_label: 'finalizată', debt: 300, debt_s: '300' }],
    n: 1, sum_s: '300',
    cash: { total_s: '1 700', parts: [{ method: 'numerar', sum_s: '1 200' }, { method: 'card', sum_s: '500' }] },
    casa_href: '/admin/casa?d=2026-09-19',
  },
  recall: null,
  free: [
    { dk: 'd2', name: 'Dr. Ion', when: 'azi 11:00', today: true, href: '/admin?date=2026-09-19' },
    { dk: 'd3', name: 'Dr. Ana', when: 'mâine 09:00', today: false, href: '/admin?date=2026-09-21' },
  ],
}

/* Матрица кнопок исхода — как у сервера (`core/visits._ACT_BUTTONS`): из неё
   и только из неё — слова статусов на вкладках потока и на их кнопках. */
const ACTIONS: DashActions = {
  confirmed: [
    { to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
    { to: 'arrived', cls: 'b-arrived', label: 'În cabinet', confirm: '' },
    { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' },
  ],
  waiting: [{ to: 'arrived', cls: 'b-arrived', label: 'În cabinet', confirm: '' }],
  arrived: [{ to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' }],
}

const show = (over: Partial<Parameters<typeof DashRail>[0]> = {}) => render(
  <DashRail minical={MINICAL} agenda={AGENDA} canvas={CANVAS} desk={DESK}
    date="2026-09-19" waitTick={NOW} busy={false} onCard={onCard} onCall={onCall} fresh={NO_FRESH}
    onFlow={onFlow} actions={ACTIONS} onSlot={onSlot} {...over} />)

/** Пустая пометка: подсветка приехавшего — дело экрана, рельс её получает. */

const NO_FRESH: ReadonlySet<number> = new Set()

const onCard = vi.fn()
const onCall = vi.fn()
const onFlow = vi.fn()
const onSlot = vi.fn()

afterEach(() => { cleanup(); onCall.mockClear(); onCard.mockClear(); onFlow.mockClear(); onSlot.mockClear(); localStorage.clear() })

describe('мини-календарь', () => {
  it('три метки НЕЗАВИСИМЫ и складываются', () => {
    /* Склей их в одно поле — и сегодняшний день в хвосте прошлого месяца
       перестанет подсвечиваться как сегодняшний. */
    show()
    const first = document.querySelector('.mcal td a') as HTMLElement
    expect(first.className).toBe('oth tdy')
    expect(document.querySelector('.mcal .seld')?.textContent).toBe('13')
  })

  it('недель столько, сколько прислал сервер, и шапка из его же слов', () => {
    /* недель бывает пять или шесть — это не константа */
    show()
    expect(document.querySelectorAll('.mcal tr').length).toBe(1 + MINICAL.weeks.length)
    expect(Array.from(document.querySelectorAll('.mcal th')).map((t) => t.textContent))
      .toEqual(['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'])
    expect(document.querySelector('.mhead b')?.textContent).toBe('Septembrie 2026')
  })

  it('соседние месяцы ведут на ПЕРВОЕ число', () => {
    /* «31 марта минус месяц» не существует: адрес на «31 февраля» открыл бы не тот месяц или отказ */
    show()
    const links = document.querySelectorAll('.mhead a')
    expect(links[0]?.getAttribute('href')).toBe('/admin?date=2026-08-01')
    expect(links[1]?.getAttribute('href')).toBe('/admin?date=2026-10-01')
  })
})

describe('повестка дня', () => {
  it('пустой день — ДРУГОЕ дерево, а не пустой список', () => {
    show({ agenda: { count: 0, today: true, items: [] } })
    expect(document.querySelector('.agenda .hint')?.textContent).toBe('— nicio programare —')
    expect(document.querySelector('.ag-l')).toBeNull()
    expect(document.querySelector('.ag-all')).toBeNull()
    expect(document.querySelector('.ag-h span')).toBeNull()
  })

  it('счётчик, порядок строк и ссылка в список ЭТОГО дня', () => {
    /* счётчик в шапке всегда; у СЕГОДНЯ он же — цифра вкладки «Toate» */
    show()
    expect(document.querySelector('.ag-h span')?.textContent).toBe('3 programări')
    expect(document.querySelector('.fl-tab.on span')?.textContent).toBe('Toate')
    expect(document.querySelector('.fl-tab.on b')?.textContent).toBe('3')
    cleanup()
    show({ agenda: { ...AGENDA, today: false } })
    expect(document.querySelector('.ag-h span')?.textContent).toBe('3 programări')
    expect(Array.from(document.querySelectorAll('.ag-t')).map((t) => t.textContent))
      .toEqual(['09:00', '10:00', '11:00'])
    expect(document.querySelector('.ag-all')?.getAttribute('href'))
      .toBe('/admin/all?date=2026-09-19')
  })

  it('приглушается только ПРОШЕДШЕЕ, и бейдж приходит с сервера', () => {
    show()
    const rows = Array.from(document.querySelectorAll('.ag-i'))
    expect(rows.map((r) => r.className)).toEqual(['ag-i past', 'ag-i', 'ag-i'])
    /* срочность — чипом со значком, остальное — плашкой сервера */
    expect(rows.map((r) => r.querySelector('.pl-badge, .chip')?.className))
      .toEqual(['pl-badge off', 'pl-badge wai', 'chip urg'])
    expect(rows.map((r) => r.querySelector('.pl-badge, .chip')?.textContent))
      .toEqual(['Finalizată', 'Așteaptă', 'Urgent'])
  })

  it('кнопка следующего шага на каждой строке — только СЕГОДНЯ, словом из матрицы', () => {
    /* записан → «A venit», пришёл → «În cabinet»; клик — команда, не карточка */
    show()
    expect(Array.from(document.querySelectorAll('.ag-i .ag-next')).map((b) => b.textContent))
      .toEqual(['A venit', 'În cabinet', 'A venit'])
    fireEvent.click(screen.getByRole('button', { name: 'În cabinet: Maria Rusu' }))
    expect(onFlow).toHaveBeenCalledWith(2, 'arrived')
    expect(onCard).not.toHaveBeenCalled()
    cleanup()
    show({ agenda: { ...AGENDA, today: false } })
    expect(document.querySelector('.ag-next')).toBeNull()
    expect(document.querySelectorAll('.ag-odo').length).toBe(2)
  })

  it('значок «есть комментарий» — только у визита с комментарием, текст в подсказке', () => {
    show({ agenda: { count: 2, today: true, items: [
      item({ id: 1, comment: 'alergie la penicilină' }),
      item({ id: 2, time: '10:00' }),
    ] } })
    const rows = Array.from(document.querySelectorAll('.ag-i'))
    expect(rows[0]?.querySelector('.ag-cmt')?.getAttribute('title'))
      .toBe('Comentariu: alergie la penicilină')
    expect(rows[0]?.querySelector('.ag-cmt svg')).toBeTruthy()
    expect(rows[1]?.querySelector('.ag-cmt')).toBeNull()
  })

  it('кнопка «Consultație» — ТОЛЬКО у визита с пациентом; ведёт в запись приёма ЭТОГО визита, «Înapoi» — в этот день', () => {
    /* зуб уже на блоке сетки, повестке нужнее запись приёма; у строки без пациента приёму некуда писаться */
    show()
    const rows = Array.from(document.querySelectorAll('.ag-i'))
    expect(rows.map((r) => r.querySelector('.ag-odo')?.getAttribute('href') ?? null)).toEqual([
      '/admin/visit/1?back=%2Fadmin%3Fdate%3D2026-09-19', '/admin/visit/2?back=%2Fadmin%3Fdate%3D2026-09-19', null,
    ])
    expect(rows[0]?.querySelector('.ag-odo')?.textContent).toBe('Consultație')
    /* «Anamneză» — фиша на «Date pacient» с раскрытым опросником; тоже только с пациентом */
    expect(rows.map((r) => r.querySelector('.ag-anam')?.getAttribute('href') ?? null)).toEqual([
      '/admin/patient/17?tab=date&anamneza=1', '/admin/patient/17?tab=date&anamneza=1', null,
    ])
  })

  it('минуты ожидания считает браузер, и только там, где есть отметка', () => {
    show()
    const waits = Array.from(document.querySelectorAll('.ag-i'))
      .map((r) => r.querySelector('.wait-min')?.textContent ?? null)
    expect(waits).toEqual([null, 'așteaptă 20 min', null])
    expect(document.querySelector('.wait-min')?.className).toBe('wait-min long')
  })
})

describe('поток пациента — вкладки над повесткой', () => {
  /* Сейчас 11:30. Отметки — как шлёт сервер: начало/конец и пришёл — числами,
     часы — готовыми строками. Минуты считает браузер по тику. */
  const T = (h: number, m: number) => new Date(2026, 8, 19, h, m).getTime()
  const appt = (over: Partial<DashAgendaItem>) => item({ end: '', in_at: '', ...over })
  const FLOW: DashAgenda = {
    count: 8, today: true,
    items: [
      appt({ id: 42, time: '10:00', name: 'Over Run', status: 'arrived', doctor: 'Dr. Ana', doctor_id: 'd1',
        start_ms: T(10, 0), end_ms: T(11, 0), end: '11:00', in_at: '10:05' }),
      appt({ id: 21, time: '11:00', name: 'Late Long', status: 'confirmed', doctor: 'Dr. Dan', doctor_id: 'd4',
        phone: '069 000 021', start_ms: T(11, 0), end_ms: T(11, 30) }),
      appt({ id: 32, time: '11:00', name: 'Long Wait', status: 'waiting', wait_since: T(11, 10),
        doctor: 'Dr. Ana', doctor_id: 'd1', start_ms: T(11, 0), end_ms: T(11, 30) }),
      appt({ id: 41, time: '11:00', name: 'On Time', status: 'arrived', doctor: 'Dr. Ion', doctor_id: 'd2',
        start_ms: T(11, 0), end_ms: T(12, 0), end: '12:00', in_at: '11:02' }),
      appt({ id: 23, time: '11:22', name: 'Late Short', status: 'confirmed', doctor: 'Dr. Vlad', doctor_id: 'd3',
        phone: '', start_ms: T(11, 22), end_ms: T(11, 52) }),
      appt({ id: 22, time: '11:27', name: 'Not Yet', status: 'confirmed', doctor: 'Dr. Dan', doctor_id: 'd4',
        start_ms: T(11, 27), end_ms: T(11, 57) }),
      appt({ id: 33, time: '11:45', name: 'Free Doc', status: 'waiting', wait_since: T(11, 22),
        doctor: 'Dr. Vlad', doctor_id: 'd3', start_ms: T(11, 45), end_ms: T(12, 15) }),
      appt({ id: 31, time: '12:00', name: 'Just Came', status: 'waiting', wait_since: T(11, 28),
        doctor: 'Dr. Ion', doctor_id: 'd2', start_ms: T(12, 0), end_ms: T(12, 30) }),
    ],
  }
  const tabs = () => Array.from(document.querySelectorAll('.fl-tab')).map((t) => {
    const b = t.querySelector('b')
    return `${t.querySelector('span')?.textContent} ${b?.textContent}${b?.className ? ` ${b.className}` : ''}`
  })
  const open = (word: string) => fireEvent.click(screen.getByRole('tab', { name: new RegExp(`^${word}`) }))
  const rows = () => Array.from(document.querySelectorAll('.fl-row')).map((r) => ({
    id: r.getAttribute('data-appt'),
    name: r.querySelector('.fl-l1 b')?.textContent,
    chip: `${r.querySelector('.fl-chip')?.textContent} ${r.querySelector('.fl-chip')?.className.replace('fl-chip ', '')}`,
    sub: r.querySelector('.fl-b > small')?.textContent,
    note: r.querySelector('.fl-note')?.textContent?.trim() ?? null,
    over: r.classList.contains('over'),
  }))

  it('вкладки — только у СЕГОДНЯ, с цифрами и цветом: красное ждёт/опаздывает 15+, янтарное — сверх плана', () => {
    show({ agenda: FLOW })
    expect(tabs()).toEqual(['Toate 8', 'Întârzie 2 red', 'A venit 3 red', 'În cabinet 2 amber'])
    expect(screen.getByRole('tab', { name: /^Toate/ }).getAttribute('aria-selected')).toBe('true')
    cleanup()
    show({ agenda: { ...FLOW, today: false } })
    expect(document.querySelector('.fl-tabs')).toBeNull()
  })

  it('слова статусов — из матрицы сервера, не свои: вкладки и кнопка', () => {
    const other: DashActions = {
      confirmed: [{ to: 'waiting', cls: 'b', label: 'Sosit', confirm: '' }],
      waiting: [{ to: 'arrived', cls: 'b', label: 'La medic', confirm: '' }],
      arrived: [{ to: 'done', cls: 'b', label: 'Gata', confirm: '' }],
    }
    show({ agenda: FLOW, actions: other })
    expect(Array.from(document.querySelectorAll('.fl-tab span')).map((t) => t.textContent))
      .toEqual(['Toate', 'Întârzie', 'Sosit', 'La medic'])
    open('La medic')
    expect(screen.getByRole('button', { name: 'Gata: Over Run' })).toBeTruthy()
  })

  it('Întârzie: с 5-й минуты, красное с 15, врач и телефон; одна кнопка — «A venit»', () => {
    show({ agenda: FLOW })
    open('Întârzie')
    expect(rows()).toEqual([
      { id: '21', name: 'Late Long', chip: '30 min red', sub: 'Dr. Dan · 069 000 021', note: null, over: false },
      { id: '23', name: 'Late Short', chip: '8 min amber', sub: 'Dr. Vlad', note: null, over: false },
    ])
    fireEvent.click(screen.getByRole('button', { name: 'A venit: Late Long' }))
    expect(onFlow).toHaveBeenCalledWith(21, 'waiting')
    expect(onCard).not.toHaveBeenCalled()
    expect(document.querySelectorAll('.fl-row .dk-btn').length).toBe(2)
  })

  it('Întârzie: предупредившие считаются и стоят в списке; после «Am văzut» — нет; один человек — одна строка', () => {
    const late = { min: 20, at: '20.09, 11:05' }
    const [a, b] = [appt({ id: 51, time: '12:30', name: 'Said Early', status: 'confirmed', doctor: 'Dr. Ana', doctor_id: 'd1',
      phone: '', start_ms: T(12, 30), end_ms: T(13, 0) }), appt({ id: 52, time: '11:22', name: 'Said Late', status: 'confirmed',
      doctor: 'Dr. Ana', doctor_id: 'd1', phone: '', start_ms: T(11, 22), end_ms: T(11, 52) })]
    const day = (items: DashAgenda['items']) => ({ agenda: { count: items.length, today: true, items } })
    show(day([{ ...a, late }]))
    expect(tabs()[1]).toBe('Întârzie 1 blue')
    open('Întârzie')
    expect(rows()).toEqual([{ id: '51', name: 'Said Early', chip: '~20 min blue', sub: 'Dr. Ana', note: null, over: false }])
    expect(document.querySelector('.fl-chip')!.getAttribute('title')).toBe('întârzie ~20 min · pacient')
    cleanup()
    show(day([{ ...b, late }, { ...a, late }]))
    expect(tabs()[1]).toBe('Întârzie 2 amber')
    open('Întârzie')
    expect(rows().map((r) => [r.id, r.chip, r.note])).toEqual([['52', '8 min amber', 'întârzie ~20 min · pacient'], ['51', '~20 min blue', null]])
    cleanup()
    show(day([b, a]))
    open('Întârzie')
    expect([tabs()[1], rows().map((r) => [r.id, r.note])]).toEqual(['Întârzie 1 amber', [['52', null]]])
  })

  it('A venit: «acum» до 5 минут, красное с 15; врач свободен / занят до / сверх плана', () => {
    show({ agenda: FLOW })
    open('A venit')
    expect(rows()).toEqual([
      { id: '32', name: 'Long Wait', chip: '20 min red', sub: 'Dr. Ana', note: 'medicul depășește cu 30 min', over: false },
      { id: '33', name: 'Free Doc', chip: '8 min violet', sub: 'Dr. Vlad', note: 'medicul e liber', over: false },
      { id: '31', name: 'Just Came', chip: 'acum violet', sub: 'Dr. Ion', note: 'medicul e ocupat până la 12:00', over: false },
    ])
    fireEvent.click(screen.getByRole('button', { name: 'În cabinet: Long Wait' }))
    expect(onFlow).toHaveBeenCalledWith(32, 'arrived')
  })

  it('În cabinet: сверх плана — первым и янтарным, с тем, кого задержит; в срок — «încă N min»', () => {
    show({ agenda: FLOW })
    open('În cabinet')
    expect(rows()).toEqual([
      { id: '42', name: 'Over Run', chip: '+30 min amber', sub: 'Dr. Ana · 10:05–11:00',
        note: 'Long Wait (11:00) așteaptă deja 20 min', over: true },
      { id: '41', name: 'On Time', chip: 'încă 30 min blue', sub: 'Dr. Ion · 11:02–12:00', note: null, over: false },
    ])
    fireEvent.click(screen.getByRole('button', { name: 'Finalizat: Over Run' }))
    expect(onFlow).toHaveBeenCalledWith(42, 'done')
  })

  it('кого задержит затянувшийся приём: ещё не пришёл — «va aștepta», никого — так и сказано', () => {
    show({ agenda: { count: 3, today: true, items: [
      appt({ id: 1, time: '10:00', name: 'A', status: 'arrived', doctor: 'Dr. Ana', doctor_id: 'd1',
        start_ms: T(10, 0), end_ms: T(11, 0), end: '11:00', in_at: '10:00' }),
      appt({ id: 2, time: '11:15', name: 'B', status: 'confirmed', doctor: 'Dr. Ana', doctor_id: 'd1',
        start_ms: T(11, 15), end_ms: T(11, 45) }),
      appt({ id: 3, time: '10:30', name: 'C', status: 'arrived', doctor: 'Dr. Ion', doctor_id: 'd2',
        start_ms: T(10, 30), end_ms: T(11, 10), end: '11:10', in_at: '10:31' }),
    ] } })
    open('În cabinet')
    expect(rows().map((r) => r.note)).toEqual(['B (11:15) va aștepta', 'nu mai are pacienți azi'])
  })

  it('клик по строке — карточка визита; «Toate» возвращает ТОТ ЖЕ узел списка', () => {
    show({ agenda: FLOW })
    const list = document.querySelector('.ag-l')
    open('A venit')
    // список НЕ снимается и не `hidden`: невидим в своей клетке стека, высота блока стоит
    expect(document.querySelector('.ag-l')!.classList.contains('off')).toBe(true)
    expect(document.querySelector('.ag-stack > .fl-list')).not.toBeNull()
    fireEvent.click(document.querySelector('.fl-row[data-appt="33"]')!)
    expect(onCard).toHaveBeenCalledWith(33)
    expect(onFlow).not.toHaveBeenCalled()
    open('Toate')
    expect(document.querySelector('.ag-l')).toBe(list)
    expect(list!.classList.contains('off')).toBe(false)
    expect(document.querySelector('.fl-list')).toBeNull()
  })

  it('пустая вкладка говорит словами, а не пустотой', () => {
    show({ agenda: { count: 1, today: true, items: [appt({ id: 9, start_ms: T(12, 0), end_ms: T(13, 0) })] } })
    open('Întârzie')
    expect(document.querySelector('.fl-empty')?.textContent).toBe('Nimeni nu întârzie')
    open('În cabinet')
    expect(document.querySelector('.fl-empty')?.textContent).toBe('Nimeni în cabinet')
  })
})

describe('«Rechemări» в «La recepție» — последним', () => {
  const RC = { n: 5, items: [
    { pid: 31, name: 'Maria Ceban', phone: '069 123 456', email: 'maria@example.md', lang: 'ro', service_id: 'hygiene',
      service: 'Igienizare', months: 6, last_at: '2026-03-20', doctor: 'Dr. Ion', due: '2026-09-20', late_days: -1,
      late: 'mâine', booked: null, mark: null, tab: 'due' as const },
    { pid: 32, name: 'Elena Rotari', phone: '', email: '', lang: 'ro', service_id: 'hygiene',
      service: 'Igienizare', months: 6, last_at: '2026-02-10', doctor: 'Dr. Ion', due: '2026-08-10', late_days: 40,
      late: 'întârziere 5 săpt.', booked: { date: '03.11', service: 'Plombă' }, mark: null, tab: 'due' as const },
    { pid: 33, name: 'Victor Bodiu', phone: '069 000 001', email: '', lang: 'ro', service_id: 'hygiene',
      service: 'Igienizare', months: 6, last_at: '2026-02-01', doctor: 'Dr. Ion', due: '2026-08-01', late_days: 49,
      late: 'întârziere 7 săpt.', booked: null,
      mark: { result: 'noanswer' as const, word: 'nu răspunde', until: '', n_noanswer: 2, at: '18.09', actor: 'Ana' }, tab: 'due' as const },
  ] }

  it('раздел последним в карточке стойки: счётчик, три строки, телефон и конверт, «încă N · toată lista»', () => {
    show({ desk: { ...DESK, recall: RC } })
    const secs = Array.from(document.querySelectorAll('.desk .dk-sec')).map((s) => s.getAttribute('data-fold'))
    expect(secs[secs.length - 1]).toBe('desk:recall')
    const sec = screen.getByText('Rechemări').closest('.dk-sec') as HTMLElement
    expect(sec.querySelector('.dk-cnt')?.textContent).toBe('5')
    expect(sec.querySelector('.dk-ico')?.className).toContain('teal')
    const rows = Array.from(sec.querySelectorAll('.dk-row'))
    expect(rows.map((r) => r.querySelector('b')?.textContent)).toEqual(['Maria Ceban', 'Elena Rotari', 'Victor Bodiu'])
    expect(rows[0]?.querySelector('a')?.getAttribute('href')).toBe('/admin/patient/31')
    expect(rows[0]?.querySelector('small')?.textContent).toBe('Igienizare · mâine')
    expect(rows[1]?.querySelector('small')?.textContent).toBe('Igienizare · întârziere 5 săpt. · programat 03.11')
    expect(rows[2]?.querySelector('.dk-no')?.textContent).toContain('nu răspunde ×2 18.09')
    expect(within(rows[0] as HTMLElement).getByRole('link', { name: 'Sună: Maria Ceban' }).getAttribute('href')).toBe('tel:069 123 456')
    expect(within(rows[0] as HTMLElement).getByRole('link', { name: 'E-mail: Maria Ceban' }).getAttribute('href')).toBe('/admin/rechemari?mail=31')
    expect(within(rows[1] as HTMLElement).queryByRole('link', { name: /Sună/ })).toBeNull()
    const more = sec.querySelector('.dk-more') as HTMLAnchorElement
    expect(more.textContent).toBe('încă 2 · toată lista ›')
    expect(more.getAttribute('href')).toBe('/admin/rechemari')
  })

  it('null (нет права) или пусто — раздела нет; один раздел держит карточку', () => {
    show()
    expect(screen.queryByText('Rechemări')).toBeNull()
    cleanup()
    show({ desk: { ...DESK, recall: { n: 0, items: [] } } })
    expect(screen.queryByText('Rechemări')).toBeNull()
    cleanup()
    show({ desk: { ...DESK, collect: null, unscheduled: { items: [], n: 0, sum_s: '0' },
      confirm: { ...DESK.confirm, n: 0, items: [] }, recall: { n: 1, items: [RC.items[0]!] } } })
    expect(document.querySelector('.desk')).toBeTruthy()
    expect(screen.getByText('Rechemări').closest('.dk-sec')?.querySelector('.dk-more')?.textContent).toBe('toată lista ›')
  })
})

describe('«La recepție» — списки стойки', () => {
  it('порядок колонки: календарь, повестка, списки', () => {
    const { container } = show()
    // первый класс блока: повестка ещё и `dp-fold` (сворачивается)
    expect(Array.from(container.children).map((e) => e.classList[0]))
      .toEqual(['mcal', 'agenda', 'dp-free', 'desk'])
  })

  it('строки цифр дня и плиток «Azi» нет — цифры в подзаголовке страницы', () => {
    show()
    expect(document.querySelector('.dk-h')).toBeNull()
    expect(document.querySelector('.rk-i')).toBeNull()
    /* тихий день: ни одного списка — карточки стойки нет вовсе */
    cleanup()
    show({ desk: { ...DESK, collect: null, unscheduled: { items: [], n: 0, sum_s: '0' },
      confirm: { ...DESK.confirm, n: 0, items: [] } } })
    expect(document.querySelector('.desk')).toBeNull()
  })

  it('De încasat azi и касса — только когда сервер их дал (PERM_MONEY); регистратура без них', () => {
    show()
    expect(screen.getByText('De încasat azi')).toBeTruthy()
    const cash = document.querySelector('.dk-cash') as HTMLElement
    expect(cash.textContent).toContain('1 700 MDL')
    expect(cash.textContent).toContain('numerar 1 200 · card 500')
    expect((cash.querySelector('a') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/casa?d=2026-09-19')
    cleanup()
    show({ desk: { ...DESK, collect: null } })
    expect(screen.queryByText('De încasat azi')).toBeNull()
    expect(document.querySelector('.dk-cash')).toBeNull()
  })

  it('De confirmat: «осталось из», отметки словами, кнопки по состоянию, команда с id и результатом', () => {
    show()
    const sec = screen.getByText(/De confirmat mâine/).closest('.dk-sec') as HTMLElement
    expect(sec.querySelector('.dk-cnt')?.textContent).toBe('1 din 3')
    const rows = Array.from(sec.querySelectorAll('.dk-row')) as HTMLElement[]
    expect(rows.map((r) => r.className)).toEqual(['dk-row', 'dk-row', 'dk-row done'])
    fireEvent.click(within(rows[0]!).getByRole('button', { name: 'Confirmat: Ana Suna' }))
    expect(onCall).toHaveBeenCalledWith(11, 'ok')
    fireEvent.click(within(rows[0]!).getByRole('button', { name: 'Nu răspunde: Ana Suna' }))
    expect(onCall).toHaveBeenCalledWith(11, 'noanswer')
    /* не ответил: отметка словами; снять можно, подтвердить — тоже */
    expect(rows[1]!.textContent).toContain('nu răspunde 09:41')
    expect(within(rows[1]!).getByRole('button', { name: 'Anulează bifa: Nu Raspunde' })).toBeTruthy()
    expect(within(rows[1]!).getByRole('button', { name: 'Confirmat: Nu Raspunde' })).toBeTruthy()
    /* подтверждён: только снять */
    expect(within(rows[2]!).getAllByRole('button').map((b) => b.getAttribute('aria-label')))
      .toEqual(['Anulează bifa: Gata Confirmat'])
    fireEvent.click(within(rows[2]!).getByRole('button', { name: /Anulează bifa/ }))
    expect(onCall).toHaveBeenCalledWith(13, '')
    cleanup()
    show({ desk: { ...DESK, confirm: { ...DESK.confirm, n_left: 0 } } })
    expect(document.querySelector('.dk-cnt.green')?.textContent).toBe('toți 3')
    cleanup()
    show({ busy: true })
    expect(screen.getByRole('button', { name: 'Confirmat: Ana Suna' })).toHaveProperty('disabled', true)
  })

  it('Primul loc liber: по канве, сегодня от «сейчас»; «Programează» — диалог часа с минутой', () => {
    /* сейчас 11:30: Dr. Ion занят в 11, свободен с 12; Dr. Ana занята весь день */
    show()
    const rows = Array.from(document.querySelectorAll('.dp-free-row')) as HTMLElement[]
    expect(rows.map((r) => [r.querySelector('b')?.textContent, r.querySelector('small')?.textContent,
      (r.querySelector('button') as HTMLButtonElement).disabled]))
      .toEqual([['Dr. Ion', 'azi 12:00', false], ['Dr. Ana', 'Fără intervale libere', true]])
    fireEvent.click(within(rows[0]!).getByRole('button', { name: 'Programează Dr. Ion 12:00' }))
    expect(onSlot).toHaveBeenCalledWith('d2', 'Dr. Ion', '12:00', 0)
    /* чужой день — с начала рабочего дня, дата вместо «azi» */
    cleanup()
    show({ agenda: { ...AGENDA, today: false }, date: '2026-09-20' })
    expect(document.querySelector('.dp-free-row small')?.textContent).toBe('20.09 09:00')
  })

  it('Plan fără programare — «încă N», и пустые списки не рисуются', () => {
    show()
    const plan = screen.getByText('Plan fără programare').closest('.dk-sec') as HTMLElement
    expect(plan.textContent).toContain('9 000 MDL')
    expect(plan.textContent).toContain('2 proc. · de 12 zile')
    expect(plan.querySelector('.dk-more')?.textContent).toBe('încă 8 ›')
    expect(plan.querySelector('.dk-cnt')?.textContent).toBe('9')
    cleanup()
    show({ desk: { ...DESK, unscheduled: { items: [], n: 0, sum_s: '0' },
      confirm: { ...DESK.confirm, n: 0, items: [] } } })
    expect(screen.queryByText('Plan fără programare')).toBeNull()
    expect(screen.queryByText(/De confirmat/)).toBeNull()
  })

  it('«De confirmat azi» — над списком на завтра, те же кнопки и та же команда', () => {
    const today = { ...DESK.confirm, day: 'azi', date: '2026-09-20', n: 1, n_ok: 0, n_left: 1,
      items: [{ id: 21, pid: 30, time: '15:00', name: 'Azi Nesunat', phone: '069111999', doctor: 'Dr. Ion',
        service: 'Consultație', call: '' as const, call_at: '', call_by: '' }] }
    show({ desk: { ...DESK, confirm_today: today } })
    const secs = Array.from(document.querySelectorAll('.dk-sec')).map((s) => s.getAttribute('data-fold'))
    expect(secs.indexOf('desk:confirm_today')).toBeLessThan(secs.indexOf('desk:confirm'))
    const sec = screen.getByText(/De confirmat azi/).closest('.dk-sec') as HTMLElement
    expect(sec.querySelector('.dk-cnt')?.textContent).toBe('1 din 1')
    fireEvent.click(within(sec).getByRole('button', { name: 'Confirmat: Azi Nesunat' }))
    expect(onCall).toHaveBeenCalledWith(21, 'ok')
  })
})

describe('блоки колонки сворачиваются и помнят это на компьютере', () => {
  it('Agenda zilei, Primul loc liber и разделы стойки — заголовком; выбор помнит компьютер', () => {
    localStorage.setItem('dp_fold:agenda', '1')
    show()
    const folds = Array.from(document.querySelectorAll('details.dp-fold')).map((d) => d.getAttribute('data-fold'))
    expect(folds).toEqual(expect.arrayContaining(['agenda', 'free', 'desk:collect', 'desk:confirm', 'desk:unsched']))
    const agenda = document.querySelector('details[data-fold="agenda"]') as HTMLDetailsElement
    expect(agenda.open).toBe(true)
    // свёрнутая повестка держит счётчик дня в заголовке
    expect(agenda.querySelector('summary')?.textContent).toContain('3 programări')
    agenda.open = false
    fireEvent(agenda, new Event('toggle'))
    expect(localStorage.getItem('dp_fold:agenda')).toBe('0')
    cleanup()
    show()
    expect((document.querySelector('details[data-fold="agenda"]') as HTMLDetailsElement).open).toBe(false)
    const again = document.querySelector('details[data-fold="agenda"]') as HTMLDetailsElement
    again.open = true
    fireEvent(again, new Event('toggle'))
    expect(localStorage.getItem('dp_fold:agenda')).toBe('1')
  })

  it('повестка, «Primul loc liber» и списки стойки свёрнуты, пока их не открыли; открытое — запомнено', () => {
    show()
    const open = (id: string) => (document.querySelector(`details[data-fold="${id}"]`) as HTMLDetailsElement).open
    for (const id of ['agenda', 'free', 'desk:collect', 'desk:confirm', 'desk:unsched']) expect(open(id)).toBe(false)
    // свёрнутая повестка держит счётчик дня в заголовке
    expect(document.querySelector('details[data-fold="agenda"] > summary')?.textContent).toContain('3 programări')
    // число в шапке свёрнутого раздела видно: колонка читается оглавлением
    expect(document.querySelector('details[data-fold="desk:unsched"] > summary')?.textContent).toContain('9')
    const free = document.querySelector('details[data-fold="free"]') as HTMLDetailsElement
    free.open = true
    fireEvent(free, new Event('toggle'))
    expect(localStorage.getItem('dp_fold:free')).toBe('1')
    cleanup()
    show()
    expect(open('free')).toBe(true)
    expect(open('desk:confirm')).toBe(false)
  })

  it('прежняя память «свёрнуто» читается как раньше', () => {
    localStorage.setItem('dp_fold:agenda', '0')
    show()
    expect((document.querySelector('details[data-fold="agenda"]') as HTMLDetailsElement).open).toBe(false)
  })

  it('касса под «Primul loc liber» не сворачивается вместе с врачами', () => {
    show()
    const free = document.querySelector('details[data-fold="free"]') as HTMLElement
    expect(free.querySelector('.dk-cash')).toBeNull()
    expect(document.querySelector('.dp-free > .dk-cash')).toBeTruthy()
  })

  it('сворачивание держит высоту колонки (без прыжка у низа страницы), открытие — нет', () => {
    localStorage.setItem('dp_fold:desk:confirm', '1')
    render(<div className="dash"><div className="dashmain" /><div className="rail">
      <DashRail minical={MINICAL} agenda={AGENDA} canvas={CANVAS} desk={DESK}
        date="2026-09-19" waitTick={NOW} busy={false} onCard={onCard} onCall={onCall} fresh={NO_FRESH}
        onFlow={onFlow} actions={ACTIONS} onSlot={onSlot} />
    </div></div>)
    const rail = document.querySelector('.rail') as HTMLElement
    Object.defineProperty(rail, 'offsetHeight', { configurable: true, value: 1900 })
    const head = document.querySelector('details[data-fold="desk:confirm"] > summary') as HTMLElement
    fireEvent.click(head)
    expect(rail.style.minHeight).toBe('1900px')
  })
})

describe('спарклайн', () => {
  it('четырнадцать точек, нормировка по СВОЕМУ максимуму', () => {
    const pts = sparkPoints(SERIES).split(' ')
    expect(pts.length).toBe(14)
    expect(pts[0]).toBe('0.0,23.0')          // ноль — по полу
    expect(pts[12]).toBe('92.3,3.0')         // максимум ряда — под потолком
  })

  it('две недели нулей — РОВНАЯ ЛИНИЯ ПО ПОЛУ, а не пустое место', () => {
    /* Две недели без единой записи говорят ровно столько же, сколько две
       недели с записями, и график обязан это сказать. */
    const pts = sparkPoints([0, 0, 0, 0]).split(' ')
    expect(pts.every((p) => p.endsWith(',23.0'))).toBe(true)
  })

  it('пустой ряд — это другое: графика нет вовсе', () => {
    expect(sparkPoints([])).toBe('')
    render(<Spark series={[]} tone="var(--teal)" />)
    expect(document.querySelector('.spark')).toBeNull()
  })

  it('заливка замкнута снизу, а линия не масштабирует штрих', () => {
    /* без `vector-effect` `preserveAspectRatio="none"` размазал бы штрих вместе с координатами */
    render(<Spark series={SERIES} tone="var(--teal)" />)
    const svg = document.querySelector('.spark')!
    expect(svg.getAttribute('viewBox')).toBe('0 0 100 26')
    expect(svg.querySelector('.sp-a')?.getAttribute('points')).toMatch(/^0,26 .* 100,26$/)
    expect(svg.querySelector('.sp-l')?.getAttribute('vector-effect')).toBe('non-scaling-stroke')
  })
})

describe('повестка: закрытые визиты в конце, вид «compactă / detaliată»', () => {
  const MIXED: DashAgenda = {
    count: 4, today: true,
    items: [
      item({ id: 11, time: '08:00', name: 'A Finalizat', status: 'done', badge: { cls: 'off', label: 'Finalizată' } }),
      item({ id: 12, time: '09:00', name: 'B Programat' }),
      item({ id: 13, time: '09:30', name: 'C Nu a venit', status: 'noshow', badge: { cls: 'bad', label: 'Nu a venit' } }),
      item({ id: 14, time: '10:00', name: 'D Asteapta', status: 'waiting', badge: { cls: 'wai', label: 'Așteaptă' } }),
    ],
  }
  const order = () => Array.from(document.querySelectorAll('.ag-l .ag-i')).map((e) => e.getAttribute('data-appt'))

  it('«Toate»: сперва с кем ещё есть дело, закрытые — в конце, каждая группа по времени', () => {
    show({ agenda: MIXED })
    expect(order()).toEqual(['12', '14', '11', '13'])
  })

  it('чужой день целиком из закрытых — порядок времени не меняется', () => {
    const done = { ...MIXED, today: false, items: MIXED.items.map((it) => ({ ...it, status: 'done' })) }
    show({ agenda: done })
    expect(order()).toEqual(['11', '12', '13', '14'])
  })

  it('по умолчанию компактная; «detaliată» запоминается на компьютере, «compactă» — возвращает', () => {
    show()
    const box = () => document.querySelector('details[data-fold="agenda"]')!
    expect(box().classList.contains('cmp')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'detaliată' }))
    expect(box().classList.contains('cmp')).toBe(false)
    expect(localStorage.getItem('dp_ag_view')).toBe('full')
    cleanup()
    show()
    expect(box().classList.contains('cmp')).toBe(false)
    expect(screen.getByRole('button', { name: 'detaliată' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'compactă' }))
    expect(box().classList.contains('cmp')).toBe(true)
    expect(localStorage.getItem('dp_ag_view')).toBeNull()
  })

  it('переключатель вида стоит в шапке блока, над списком: при переключении он тот же узел на том же месте', () => {
    show()
    const head = document.querySelector('details[data-fold="agenda"] > summary')!
    const group = screen.getByRole('group', { name: 'Vedere' })
    expect(group.parentElement).toBe(head)
    /* под списком его больше нет: там он уезжал из-под курсора на высоту списка */
    expect(document.querySelector('.ag-foot .ag-view')).toBeNull()
    expect(document.querySelector('.ag-foot button')).toBeNull()
    const list = document.querySelector('.ag-l')!
    expect(group.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const full = screen.getByRole('button', { name: 'detaliată' })
    const compact = screen.getByRole('button', { name: 'compactă' })
    fireEvent.click(full)
    expect(screen.getByRole('button', { name: 'detaliată' })).toBe(full)
    expect(screen.getByRole('button', { name: 'compactă' })).toBe(compact)
    expect(full.parentElement).toBe(group)
    expect(group.parentElement).toBe(head)
    /* место под жирную подпись нажатой кнопки занято заранее (panel.css берёт её из data-t) */
    expect([compact.dataset.t, full.dataset.t]).toEqual(['compactă', 'detaliată'])
  })

  it('ответ пациента: в компактной строке одна плашка, чтобы осталось имя; в подробной — обе и кто ответил', () => {
    const by = { cls: 'act', label: 'Confirmată', by: 'pacient' }
    const late = { min: 20, at: '13.01, 13:38' }
    show({ agenda: { count: 3, today: true, items: [
      item({ id: 21, status: 'confirmed', badge: by, late }), item({ id: 22, status: 'confirmed', badge: by }),
      item({ id: 23, status: 'confirmed', badge: { cls: 'bad', label: 'Urgent' }, late }),
    ] } })
    const chips = () => [21, 22, 23].map((id) => Array.from(document.querySelectorAll(`.ag-l .ag-i[data-appt="${id}"] .ag-chips > *`))
      .map((e) => e.textContent))
    expect(chips()).toEqual([['întârzie ~20 min'], ['Confirmată'], ['Urgent', 'întârzie ~20 min']])
    expect(document.querySelector('.ag-i[data-appt="22"] .pl-badge')!.getAttribute('title')).toBe('Confirmată · pacient')
    fireEvent.click(screen.getByRole('button', { name: 'detaliată' }))
    expect(chips()).toEqual([['Confirmată · pacient', 'întârzie ~20 min'], ['Confirmată · pacient'], ['Urgent', 'întârzie ~20 min']])
  })

  it('щелчок по переключателю блок не сворачивает и до заголовка не доходит', () => {
    /* заголовок, сворачивая блок, держит высоту колонки (`Fold.holdColumn` пишет её в `.rail`) */
    localStorage.setItem('dp_fold:agenda', '1')
    const { container } = show()
    container.classList.add('rail')
    const box = document.querySelector<HTMLDetailsElement>('details[data-fold="agenda"]')!
    expect(box.open).toBe(true)
    /* `fireEvent` отвечает false, когда действие по умолчанию отменено: у summary это сворачивание */
    expect(fireEvent.click(screen.getByRole('button', { name: 'detaliată' }))).toBe(false)
    expect(fireEvent.click(screen.getByRole('group', { name: 'Vedere' }))).toBe(false)
    expect(container.style.minHeight).toBe('')
    expect(box.open).toBe(true)
    expect(localStorage.getItem('dp_fold:agenda')).toBe('1')
    /* а сам заголовок — держит: проверка выше не слепа */
    fireEvent.click(box.querySelector('summary b')!)
    expect(container.style.minHeight).not.toBe('')
  })

  it('компактная строка несёт услугу и комментарий подсказкой; «Consultație» в разметке есть (вид прячет CSS)', () => {
    show({ agenda: { ...AGENDA, items: [item({ comment: 'alergic la penicilină' })] } })
    const row = document.querySelector('.ag-i') as HTMLElement
    expect(row.getAttribute('title')).toBe('Consultație · Comentariu: alergic la penicilină')
    expect(within(row).getByRole('link', { name: 'Consultație' })).toBeTruthy()
  })
})

describe('стойка: «Nefinalizate» и «Anulate fără reprogramare»', () => {
  const past = (over: Partial<Desk['unclosed']['items'][0]>) => ({
    id: 1, pid: 1, date: '18.09', time: '09:00', iso: '2026-09-18', name: 'X', phone: '',
    doctor: 'Dr. Ion', status: 'confirmed', status_label: 'programată', ...over,
  })
  const onStatus = vi.fn()
  afterEach(() => onStatus.mockClear())

  it('пустые списки не рисуются', () => {
    show()
    expect(document.querySelector('details[data-fold="desk:unclosed"]')).toBeNull()
    expect(document.querySelector('details[data-fold="desk:lost"]')).toBeNull()
  })

  it('Nefinalizate: число в шапке, имя ведёт в день визита; «Finalizat» — всем, «Nu a venit» — только programată', () => {
    show({ onStatus, desk: { ...DESK, unclosed: { n: 11, items: [
      past({ id: 51, name: 'Uitat Programat' }),
      past({ id: 52, name: 'Uitat Asteapta', status: 'waiting', status_label: 'a venit', iso: '2026-09-17', date: '17.09' }),
    ] } } })
    const sec = document.querySelector('details[data-fold="desk:unclosed"]') as HTMLElement
    expect(sec.querySelector('summary')?.textContent).toContain('Nefinalizate')
    expect(sec.querySelector('.dk-cnt')?.textContent).toBe('11')
    expect(within(sec).getByRole('link', { name: 'Uitat Asteapta' }).getAttribute('href')).toBe('/admin/all?date=2026-09-17')
    fireEvent.click(within(sec).getByRole('button', { name: 'Finalizat: Uitat Asteapta' }))
    expect(onStatus).toHaveBeenCalledWith(52, 'done')
    fireEvent.click(within(sec).getByRole('button', { name: 'Nu a venit: Uitat Programat' }))
    expect(onStatus).toHaveBeenCalledWith(51, 'noshow')
    expect(within(sec).queryByRole('button', { name: 'Nu a venit: Uitat Asteapta' })).toBeNull()
    expect(sec.querySelector('.dk-more')?.textContent).toBe('încă 9')
  })

  it('Nefinalizate: кнопки выключены, пока идёт команда', () => {
    show({ onStatus, busy: true, desk: { ...DESK, unclosed: { n: 1, items: [past({ id: 51, name: 'U' })] } } })
    expect((screen.getByRole('button', { name: 'Finalizat: U' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('Anulate: имя ведёт в фишу, слово исхода и день; звонок — только у кого есть телефон', () => {
    show({ desk: { ...DESK, lost: { n: 2, items: [
      past({ id: 61, pid: 31, name: 'Nu A Venit', status: 'noshow', status_label: 'nu a venit', phone: '069 111 222' }),
      past({ id: 62, pid: 32, name: 'Anulat', status: 'cancelled', status_label: 'anulată' }),
    ] } } })
    const sec = document.querySelector('details[data-fold="desk:lost"]') as HTMLElement
    expect(within(sec).getByRole('link', { name: 'Nu A Venit' }).getAttribute('href')).toBe('/admin/patient/31')
    expect(sec.textContent).toContain('nu a venit 18.09 · Dr. Ion')
    expect(within(sec).getByRole('link', { name: 'Sună: Nu A Venit' }).getAttribute('href')).toBe('tel:069 111 222')
    expect(within(sec).queryByRole('link', { name: 'Sună: Anulat' })).toBeNull()
  })
})

describe('повестка: бронь с телефона', () => {
  const held = (id: number, time: string, start_ms: number) => ({ id, time, end: '12:00', dur: 45, name: 'Rezervat, fără pacient',
    state: 'future' as const, doctor: 'Dr. Ion', doctor_id: 'd2', start_ms, end_ms: start_ms + 1,
    hold: { id, by: 'Ana Probă', interval: '', at: '', actions: [] } })
  const times = () => Array.from(document.querySelectorAll('.ag-t')).map((t) => t.textContent)

  it('на своём часу среди незакрытых, вне счётчика и вкладок', () => {
    const items = [item({ id: 1, start_ms: 10 }), item({ id: 2, time: '11:00', start_ms: 30 }),
      item({ id: 3, time: '08:00', start_ms: 5, status: 'done' })]
    show({ agenda: { count: 3, today: true, items, holds: [held(40, '10:15', 20), held(41, '13:00', 40)] } })
    expect(times()).toEqual(['09:00', '10:15', '11:00', '13:00', '08:00'])
    expect(document.querySelector('.ag-h span')?.textContent).toBe('3 programări')
    expect(document.querySelector('.fl-tab.on b')?.textContent).toBe('3')
    expect(document.querySelector('.dp-aghold')?.textContent).toContain('Ana Probă, de pe telefon')
  })

  it('без броней — та же разметка, что у ответа прежнего сервера без `holds`', () => {
    const agenda = { count: 1, today: true, items: [item({ id: 1, start_ms: 10 })] }
    show({ agenda })
    const was = document.querySelector('.agenda')?.innerHTML
    cleanup()
    show({ agenda: { ...agenda, holds: [] } })
    expect(document.querySelector('.agenda')?.innerHTML).toBe(was)
    expect(document.querySelector('.dp-aghold')).toBeNull()
  })

  it('визитов нет, бронь есть — строка, а не «— nicio programare —»', () => {
    show({ agenda: { count: 0, today: true, items: [], holds: [held(40, '10:15', 20)] } })
    expect(times()).toEqual(['10:15'])
    expect(document.querySelector('.agenda .hint')).toBeNull()
  })
})
