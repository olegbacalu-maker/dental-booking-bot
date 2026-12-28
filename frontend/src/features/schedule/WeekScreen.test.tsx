import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { openScreen } from '../../test/openScreen'
import { loadWeek, WeekScreen } from './WeekScreen'
import type { WeekModel } from './week'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

/* Суббота ЕСТЬ (в ней запись), воскресенья НЕТ (пустой выходной скрыт): ровно тот случай, где
   раскладка по weekday() поставила бы субботу под воскресенье и выглядела бы правдоподобно. */
const MODEL: WeekModel = {
  monday: '2026-09-21',
  sunday: '2026-09-27',
  prev: '2026-09-14',
  next: '2026-09-28',
  span: '21.09 – 27.09.2026',
  total: 3,
  day: '2026-09-22',
  days: [
    { date: '2026-09-21', dm: '21.09', label: 'Lu', count: 0, today: false, open: true, items: [] },
    {
      date: '2026-09-22', dm: '22.09', label: 'Ma', count: 2, today: true, open: true,
      items: [
        { kind: 'appt', id: 1, time: '09:00', name: 'Ion Popa', service: 'Consultație', noshow: false, bg: 'var(--green-soft)', bar: 'var(--green)' },
        { kind: 'appt', id: 2, time: '10:30', name: 'Maria Rusu', service: 'Durere acută', noshow: true, bg: 'var(--red-soft)', bar: 'var(--red)' },
        { kind: 'note', time: '12:00', text_cut: 'Livrare materiale' },
      ],
    },
    { date: '2026-09-23', dm: '23.09', label: 'Mi', count: 0, today: false, open: true, items: [] },
    { date: '2026-09-24', dm: '24.09', label: 'Jo', count: 0, today: false, open: true, items: [] },
    { date: '2026-09-25', dm: '25.09', label: 'Vi', count: 0, today: false, open: true, items: [] },
    {
      date: '2026-09-26', dm: '26.09', label: 'Sâ', count: 1, today: false, open: false,
      items: [{ kind: 'appt', id: 3, time: '11:00', name: 'Vasile Lupu', service: 'Igienizare', noshow: false, bg: 'var(--blue-soft)', bar: 'var(--blue)' }],
    },
  ],
}

const ok = <T,>(data: T): ApiResult<T> => ({ data, code: '', text: '', tone: 'ok' })
const cols = () => Array.from(document.querySelectorAll('.wcol'))
const head = (i: number) => cols()[i]?.querySelector('.wh a')?.textContent ?? ''

beforeEach(() => { get.mockResolvedValue(ok(MODEL)) })
afterEach(() => { cleanup(); get.mockReset(); post.mockReset() })

const show = async (date = '') => {
  const r = openScreen('/admin/week', date ? `/admin/week?date=${date}` : '/admin/week',
    <WeekScreen navigate={() => {}} />, loadWeek)
  await waitFor(() => expect(cols().length).toBeGreaterThan(0))
  return r
}

describe('недельный календарь', () => {
  it('рисует ровно те дни, что прислал сервер, и в его порядке', async () => {
    await show()
    /* день из шапки недели — день журнала, а не панель */
    expect(cols().map((c) => c.querySelector('.wh a')?.getAttribute('href')))
      .toEqual(MODEL.days.map((d) => `/admin/all?date=${d.date}`))
  })

  it('даты шапки — кнопка календаря: день месяца открывает свою неделю', async () => {
    const cell = (n: number) => ({ date: `2026-09-${n}`, day: n, other: false, today: n === 22,
      selected: n === 22, busy: n === 26, href: `/admin/week?date=2026-09-${n}` })
    get.mockResolvedValue(ok({ ...MODEL, minical: {
      title: 'Septembrie 2026', weekdays: ['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'],
      weeks: [[21, 22, 23, 24, 25, 26, 27].map(cell)],
      prev: { date: '2026-08-01', href: '/admin/week?date=2026-08-01' },
      next: { date: '2026-10-01', href: '/admin/week?date=2026-10-01' } } }))
    await show()
    const btn = document.querySelector('.nav .dp-calbtn > button') as HTMLButtonElement
    expect(btn.textContent).toBe('21.09 – 27.09.2026')
    expect(document.querySelector('.dp-weekcount')?.textContent).toBe('3 programări')
    fireEvent.click(btn)
    const pop = document.querySelector('.dp-calpop')!
    expect(pop.querySelector('a.seld.tdy')?.textContent).toBe('22')
    expect(pop.querySelector('a[href="/admin/week?date=2026-09-26"] .dot')).not.toBeNull()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(document.querySelector('.dp-calpop')).toBeNull()
  })

  it('скрытое воскресенье не сдвигает субботу', async () => {
    await show()
    expect(cols()).toHaveLength(6)
    expect(head(5)).toBe('Sâ 26.09')          // а не «Du»
    // `27.09` встречается в диапазоне шапки, поэтому ищем именно КОЛОНКУ
    expect(cols().some((c) => c.textContent?.includes('27.09'))).toBe(false)
  })

  it('счётчик дня и итог недели — числа сервера', async () => {
    await show()
    expect(cols()[1]?.querySelector('.wh small')?.textContent).toBe('2 programări')
    expect(screen.getByText(/21\.09 – 27\.09\.2026 · 3 programări/)).toBeTruthy()
  })

  it('чип записи несёт час, имя и услугу, заметка — своим видом', async () => {
    await show()
    const chips = cols()[1]?.querySelectorAll('.wchip') ?? []
    expect(chips).toHaveLength(3)
    expect(chips[0]?.textContent).toContain('09:00')
    expect(chips[0]?.textContent).toContain('Ion Popa')
    expect(chips[0]?.textContent).toContain('Consultație')
    expect(chips[2]?.className).toContain('gnote')
    expect(chips[2]?.textContent).toContain('Livrare materiale')
    expect(chips[2]?.textContent).not.toContain('Ion Popa')
  })

  it('неявка помечена классом, а цвет берётся строкой сервера', async () => {
    await show()
    const chips = cols()[1]?.querySelectorAll('.wchip') ?? []
    expect(chips[1]?.className).toContain('noshow')
    expect((chips[1] as HTMLElement).style.background).toContain('var(--red-soft)')
    expect((chips[0] as HTMLElement).style.background).toContain('var(--green-soft)')
  })

  it('пустой день говорит «— liber —», сегодня отмечен ровно один', async () => {
    await show()
    expect(cols()[0]?.textContent).toContain('— liber —')
    expect(document.querySelectorAll('.wh.tdy')).toHaveLength(1)
  })

  it('соседняя неделя запрашивается у сервера, а не считается на клиенте', async () => {
    const { router } = await show()
    fireEvent.click(screen.getAllByText(/săpt\./)[0] as HTMLElement)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/schedule/week?date=2026-09-14', expect.anything()))
    /* Адрес ведёт РОУТЕР: F5 на нём открывает ту же неделю. */
    expect(router.state.location.search).toBe('?date=2026-09-14')
  })

  it('«Azi» просит неделю без даты, и адрес — без даты', async () => {
    const { router } = await show('2026-09-21')
    fireEvent.click(screen.getByText('Azi'))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/schedule/week', expect.anything()))
    expect(router.state.location.pathname + router.state.location.search).toBe('/admin/week')
  })

  it('открытие по адресу: дату загрузчик берёт из адреса', async () => {
    await show('2026-09-14')
    expect(get).toHaveBeenCalledWith('/schedule/week?date=2026-09-14', expect.anything())
  })
})

/* Права врача: учётка `medic` без привязки — пустая неделя и
   подсказка сервера над колонками. */
describe('права врача: подсказка учётки без врача', () => {
  it('notice модели печатается словами сервера', async () => {
    get.mockResolvedValue(ok({
      ...MODEL, total: 0, days: MODEL.days.map((d) => ({ ...d, count: 0, items: [] })),
      notice: { code: 'no_doctor_link', tone: 'warn', text: 'Contul nu e legat de un medic' },
    }))
    await show()
    const n = screen.getByText('Contul nu e legat de un medic')
    expect(n.className).toBe('banner warn')
    expect(document.querySelectorAll('.wcol .wchip').length).toBe(0)
  })
})

describe('лоток «De mutat» и неделя', () => {
  afterEach(() => { localStorage.removeItem('dp_tray'); localStorage.removeItem('dp_tray_open') })

  it('непустой лоток неделю не ломает: ни полки, ни кнопки, ни запроса о нём — он живёт на экранах дня', async () => {
    localStorage.setItem('dp_tray', JSON.stringify([{ id: 55, copy: false, at: 1 }, { id: 56, copy: true, at: 2 }]))
    localStorage.setItem('dp_tray_open', '1')
    await show()
    expect(cols()).toHaveLength(MODEL.days.length)
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(document.querySelector('.dp-tray-chip')).toBeNull()
    expect(get.mock.calls.some((c) => String(c[0]).includes('/schedule/tray'))).toBe(false)
    expect(JSON.parse(localStorage.getItem('dp_tray')!)).toHaveLength(2)
  })
})

it('бронь с телефона в неделе: слово и кто поставил, видом не заметка', async () => {
  const days = MODEL.days.map((d, i) => (i === 1 ? { ...d, items: [...d.items, { kind: 'note' as const, time: '15:00',
    text_cut: 'Rezervat', hold: { id: 40, by: 'Ana Probă', interval: '15:00–15:45', at: '', actions: [] } }] } : d))
  get.mockResolvedValue({ data: { ...MODEL, days }, code: '', text: '', tone: 'ok' })
  await show()
  const chip = document.querySelector('.wchip.dp-whold')
  expect(chip?.textContent).toContain('15:00')
  expect(chip?.textContent).toContain('Rezervat')
  expect(chip?.getAttribute('title')).toContain('Ana Probă, de pe telefon')
  expect(document.querySelectorAll('.wchip.dp-wnote')).toHaveLength(1)
})
