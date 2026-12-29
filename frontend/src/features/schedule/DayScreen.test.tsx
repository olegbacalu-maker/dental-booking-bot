import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { act } from 'react'
import { useParams } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { allowMotion } from '../../test/motion'
import { openScreen } from '../../test/openScreen'
import { ApiError } from '../../types/api'
import { AddDialog } from './AddDialog'
import { ConfirmHost } from '../../components/ConfirmHost'
import { DayScreen, loadDay, shortDay } from './DayScreen'
import type { DashBlock, DashCanvasModel, DashNote } from './dash'
import type { DayForm, DayModel } from './day'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const appt = (id: number, time: string, name: string, extra = {}) => ({
  kind: 'appt' as const, id, time, name, service: 'Consultație',
  phone: '069000000', status: 'confirmed', status_label: 'Confirmat',
  urgent: false, source: 'panel', dur: 60, comment: '', comment_cut: '', age: null,
  clickable: true, bg: 'var(--green-soft)', bar: 'var(--green)',
  min: 600, busy: true, movable: true, ...extra,
})

const LONG = 'Alergie la penicilină; de sunat cu o zi înainte; vine cu mama; dimineața'

/* Блок канвы — тот же вид записи, что у панели (`canvas.blocks` из
   `day.appt_view`) плюс геометрия. */
const block = (id: number, time: string, name: string,
  extra: Partial<Extract<DashBlock, { kind: 'appt' }>> = {}): Extract<DashBlock, { kind: 'appt' }> => ({
  kind: 'appt', id, time, name, service: 'Consultație', phone: '069000000',
  status: 'confirmed', status_label: 'Confirmat', urgent: false, source: 'panel', dur: 60,
  comment: '', comment_cut: '', age: null, clickable: true, call: '', callable: true,
  bg: 'var(--green-soft)', bar: 'var(--green)', min: 540, busy: true, movable: true,
  doctor: 'Dr. Activ Doi', pid: 7, rec: false, top: 0, height: 1, col: 0, of: 1,
  service_id: 'consult', service_edit: true,
  title: `${time} · 60′ · Consultație · ${name}`, wait_since: null, ...extra,
})

/* Сетка дня — канва панели. Часы 9–12, ряды по 40 пикселей с сотого (подмена геометрии ниже).
   У Doi закрыт 12:00, в 11:00 у него заметка стойки; Trei выключен и принимает весь день. */
const HOURS = [9, 10, 11, 12]
const CANVAS: DashCanvasModel = {
  date: '2026-09-23', empty: false, base_min: 540, tight: false,
  hours: HOURS.map((h) => ({ h, label: `${String(h).padStart(2, '0')}:00`, now: h === 10 })),
  bands: { top: null, bottom: null },
  columns: [
    {
      key: 'k:d2', id: 'd2', name: 'Dr. Activ Doi', orphan: false, spec: 'Terapeut', off: false,
      hue: 'var(--teal)', photo: '', initials: 'AD', count: 1, free: '10:00',
      occupancy: { busy: 60, cap: 480, pct: 13 }, title: 'Dr. Activ Doi',
      cells: [true, true, true, false],
      blocks: [
        block(1, '09:00', 'Ion Popa', { comment: LONG, comment_cut: LONG.slice(0, 60) }),
        { kind: 'note', id: 9, time: '11:00', min: 660, dur: 60, busy: true, movable: true,
          status: 'confirmed', top: 2, height: 1, col: 0, of: 1,
          title: 'Livrare', text: 'Livrare', label: 'Livrare' },
      ],
      relink: null,
    },
    {
      key: 'k:d3', id: 'd3', name: 'Dr. Activ Trei', orphan: false, spec: 'Ortodont', off: true,
      hue: 'var(--violet)', photo: '', initials: 'AT', count: 1, free: '09:00',
      occupancy: null, title: 'Dr. Activ Trei', cells: [true, true, true, true],
      blocks: [block(2, '10:00', 'Maria Rusu', {
        min: 600, top: 1, status: 'noshow', status_label: 'Nu s-a prezentat', urgent: true,
        service: 'Durere acută', age: 36, comment: 'sună înainte', comment_cut: 'sună înainte',
        bg: 'var(--red-soft)', bar: 'var(--red)', movable: false, busy: false,
        doctor: 'Dr. Activ Trei', pid: 8, rec: true,
      })],
      relink: null,
    },
  ],
}

/* Две колонки, и вторая пустая в 09:00: если ячейки раскладывать не по
   позиции в списке врачей, запись переедет к соседу — и это выглядит нормально. */
const MODEL: DayModel = {
  date: '2026-09-23',
  day_label: 'Mi 23.09.2026',
  day_long: 'Miercuri, 23 septembrie 2026',
  canvas: CANVAS,
  doctors: [
    { id: 'd2', name: 'Dr. Activ Doi', spec: 'Terapeut' },
    { id: 'd3', name: 'Dr. Activ Trei', spec: 'Ortodont · inactiv' },
  ],
  hours: [
    {
      h: 9, label: '09:00', closed: '', now: false, cells: [
        { kind: 'appts', drop: true, items: [appt(1, '09:00', 'Ion Popa', {
          min: 540, comment: LONG, comment_cut: LONG.slice(0, 60),
        })] },
        { kind: 'free', drop: true, items: [] },
      ],
    },
    {
      h: 10, label: '10:00', closed: '', now: true, cells: [
        { kind: 'busy', drop: true, items: [] },
        {
          kind: 'appts', drop: true, items: [appt(2, '10:00', 'Maria Rusu', {
            status: 'noshow', status_label: 'Nu s-a prezentat', urgent: true,
            service: 'Durere acută', age: 36,
            // короткий комментарий: обрезок совпадает с полным — так его
            // и отдаёт сервер, и ячейка обязана его показать
            comment: 'sună înainte', comment_cut: 'sună înainte',
            bg: 'var(--red-soft)', bar: 'var(--red)', movable: false, busy: false,
          })],
        },
      ],
    },
    {
      h: 13, label: '13:00', closed: 'pauza', now: false, cells: [
        { kind: 'off', drop: false, items: [] },
        { kind: 'off', drop: false, items: [] },
      ],
    },
    {
      h: 19, label: '19:00', closed: 'inchis', now: false, cells: [
        { kind: 'appts', drop: false, items: [{ kind: 'note', id: 9, time: '19:00', text: 'Livrare', status: 'confirmed', min: 1140, dur: 60, busy: false, movable: false }] },
        { kind: 'off', drop: false, items: [] },
      ],
    },
  ],
  form: {
    doctors: [{ id: 'd2', name: 'Dr. Activ Doi', spec: '' },
      { id: 'd4', name: 'Dr. Activ Patru', spec: '' }],
    times: { d2: ['09:00', '10:00'], d4: ['14:00'] },
    hours: ['09:00', '10:00', '14:00'],
    services: [{ id: 'consult', label: 'Consultație' }, { id: 'pain', label: 'Durere acută' }],
    doctor: 'd2', time: '', birth_max: '2026-09-19',
  },
  note_ends: [10, 11, 12, 15],
  cards: {
    1: { name: 'Ion Popa', phone: '069000000', service: 'Consultație',
      doctor: 'Dr. Activ Doi', time: '09:00', comment: LONG, age: 41,
      status: 'confirmed', pid: 7, rec: false, call: '', callable: true,
      service_id: 'consult', service_edit: true },
    2: { name: 'Maria Rusu', phone: '069000001', service: 'Durere acută',
      doctor: 'Dr. Activ Trei', time: '10:00', comment: '', age: 36,
      status: 'noshow', pid: 8, rec: true, call: '', callable: false,
      service_id: 'pain', service_edit: false },
  },
  actions: {
    confirmed: [{ to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
      { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' }],
    noshow: [{ to: 'confirmed', cls: 'b-reopen', label: 'Redeschide',
      confirm: 'Redeschideți programarea (înapoi la «confirmată»)?' }],
  },
  note_actions: {
    confirmed: [{ to: 'cancelled', cls: 'b-cancel', label: 'Șterge', confirm: '' }],
    cancelled: [{ to: 'confirmed', cls: 'b-reopen', label: 'Restabilește',
      confirm: 'Restabiliți notița?' }],
  },
  list: [
    { id: 1, is_note: false, time: '09:00', name: 'Ion Popa', age: 41,
      phone: '069000000', service: 'Consultație', urgent: false, comment: LONG, comment_cut: LONG.slice(0, 80),
      doctor: 'Dr. Activ Doi', source: 'panel', source_label: 'manual',
      status: 'confirmed', status_view: 'confirmed', status_label: 'Confirmat', reminded: false, reminded_sms: false, rec: false },
    { id: 2, is_note: false, time: '10:00', name: 'Maria Rusu', age: 36,
      phone: '069000001', service: 'Durere acută', urgent: true, comment: '', comment_cut: '',
      doctor: 'Dr. Activ Trei', source: 'bot', source_label: 'bot',
      status: 'noshow', status_view: 'noshow', status_label: 'Nu s-a prezentat', reminded: true, reminded_sms: false, rec: true },
    { id: 9, is_note: true, time: '19:00', name: '', age: null, phone: '',
      service: 'Livrare', urgent: false, comment: '', comment_cut: '', doctor: 'Dr. Activ Doi',
      source: 'note', source_label: 'notiță', status: 'confirmed', status_view: 'confirmed',
      status_label: 'Confirmat', reminded: false, reminded_sms: false, rec: false },
  ],
  filter: null,
}

const ok = <T,>(data: T): ApiResult<T> => ({ data, code: 'ok', text: 'Programare adăugată', tone: 'ok' })
/* День ответа — тот, что спрошен в адресе: иначе любой переход «приезжал»
   бы тем же днём, и смена дня была бы невидима — ни окну записи, ни
   проверке, которая ждёт новый день на ЭКРАНЕ (см. `addr`). */
const dayOfUrl = (url: string) => {
  const date = /date=([\d-]+)/.exec(url)?.[1] ?? MODEL.date
  return Promise.resolve(ok({ ...MODEL, date, day_label: `Zi ${date}`, day_long: `Zi ${date}` }))
}
/* Места ссылок в шапке дня при закрытом календаре: «‹ день», «день ›», «Azi», сегмент
   «Zi | Săptămâna», потом Excel; за ним — кнопка «Ecran complet». */
const PREV = 0, NEXT = 1, AZI = 2, DAY = 3, WEEK = 4
const navLink = (i: number) => document.querySelectorAll('.nav a')[i] as HTMLElement
const dayLabel = () => document.querySelector('.dp-dayhead .dp-daysub-date')?.textContent
const excel = () => document.querySelector('.dp-dh-r > :nth-last-child(2)') as HTMLElement
/* Канва: колонка врача, её час, блок записи. */
const colOf = (dk: string) => document.querySelector(`.gscroll > .gcol[data-dk="${dk}"]`) as HTMLElement
const cellOf = (dk: string, h: number) => colOf(dk)?.querySelector(`.gcell[data-h="${h}"]`) as HTMLElement
const blk = (id: number) => document.querySelector(`.gridbody [data-appt="${id}"]`) as HTMLElement
const canvasShown = () => !!document.querySelector('.gridbody')

/* Координату броска доставлять руками: в jsdom нет `DragEvent`, и fireEvent.drop({clientY}) роняет
   её по дороге; мышиное событие того же имени React разбирает так же, координата в нём настоящая. */
const dropAt = (el: Element, type: 'dragover' | 'drop', clientY: number) =>
  act(() => { fireEvent(el, new MouseEvent(type, { bubbles: true, cancelable: true, clientY })) })

/* jsdom не считает геометрию: ряды канвы подставляются по `data-h`, по 40
   пикселей начиная со сотого (9:00 — 100–140, 10:00 — 140–180…). Без этого
   мишень переноса и половина часа не проверяются вовсе. */
beforeEach(() => {
  get.mockResolvedValue(ok(MODEL))
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
    function rect(this: Element) {
      const h = (this as HTMLElement).dataset?.h
      const i = h === undefined ? -1 : HOURS.indexOf(Number(h))
      const top = i < 0 ? 0 : 100 + i * 40
      return { top, height: i < 0 ? 0 : 40, bottom: top + 40,
        left: 0, right: 0, width: 0, x: 0, y: top, toJSON: () => ({}) } as DOMRect
    })
})
afterEach(() => { cleanup(); get.mockReset(); post.mockReset(); vi.restoreAllMocks() })

/* Экран открывается ТЕМ ЖЕ маршрутом, что в App.tsx: путь решает, общий это
   журнал или день врача, и врача экран получает из пути, как и там. */
const open = async (url: string) => {
  const dk = /^\/admin\/doctor\/([^/?]+)/.exec(url)?.[1] ?? ''
  const r = openScreen(dk ? '/admin/doctor/:dk' : '/admin/all', url,
    <DayScreen doctor={dk} navigate={() => {}} />, loadDay)
  await waitFor(() => expect(canvasShown()).toBe(true))
  return r
}

const show = (props: { date?: string; doctor?: string; f?: string } = {}) => {
  const q = new URLSearchParams()
  if (props.date) q.set('date', props.date)
  if (props.f) q.set('f', props.f)
  const tail = q.toString()
  return open(`${props.doctor ? `/admin/doctor/${props.doctor}` : '/admin/all'}${tail ? `?${tail}` : ''}`)
}

type Router = Awaited<ReturnType<typeof open>>['router']
/** Адрес, которым владеет роутер (его увидит F5); сверять ПОСЛЕ экрана: со сменой дня роутер впереди. */
const addr = (router: Router) => router.state.location.pathname + router.state.location.search

/* F5-паритет: адрес, записанный экраном, открытый ЗАНОВО свежим роутером, обязан спросить
   у сервера тот же день — иначе переход изменил адрес только для глаз. */
const reloadParity = async (router: Router) => {
  const before = get.mock.lastCall?.[0]
  const at = addr(router)
  cleanup()
  get.mockClear()
  await open(at)
  expect(get).toHaveBeenCalledTimes(1)
  expect(get.mock.lastCall?.[0]).toBe(before)
}

/* Сетка «Programări» — КАНВА панели; сама канва проверена в DashCanvas.test, здесь — что экран
   дня рисует ИМЕННО её из своей модели. */
describe('день журнала: чтение', () => {
  it('сетка — канва панели: шапки врачей сервера, ссылка в их день, выключенный назван', async () => {
    await show()
    const heads = Array.from(document.querySelectorAll('.gridhead .gh-doc .nm a'))
    expect(heads.map((h) => h.textContent)).toEqual(['Activ', 'Activ'])
    expect(Array.from(document.querySelectorAll('.gridhead .gh-doc'), (h) => h.getAttribute('title')?.split(' · ')[0]))
      .toEqual(['Dr. Activ Doi', 'Dr. Activ Trei'])
    expect(heads[0]?.getAttribute('href')).toBe('/admin/doctor/d2?date=2026-09-23')
    expect(document.querySelectorAll('.gridhead .gh-doc')[1]?.textContent).toContain('inactiv')
    /* шапка с цветом врача и загрузкой — как у панели */
    expect(document.querySelectorAll('.gridhead .dcard .av')[0]?.textContent).toBe('AD')
    expect(document.querySelector('.gridhead .track')?.getAttribute('title')).toContain('13%')
  })

  it('таблицы нет: ни рядов с «+», ни ссылок в форму', async () => {
    await show()
    expect(document.querySelector('table.grid')).toBeNull()
    expect(document.querySelector('a.free')).toBeNull()
    expect(cellOf('d3', 9)?.textContent).toBe('')
  })

  it('запись стоит в колонке своего врача, а свободный час — пустая ячейка', async () => {
    await show()
    expect(colOf('d2').querySelector('[data-appt="1"]')).toBeTruthy()
    expect(colOf('d3').querySelector('[data-appt="1"]')).toBeNull()
    expect(cellOf('d3', 9)).toBeTruthy()
  })

  it('закрытый час — штриховка без мишени', async () => {
    await show()
    expect(colOf('d2').querySelectorAll('.gcell.off')).toHaveLength(1)
    expect(cellOf('d2', 12)).toBeFalsy()
  })

  it('текущий час подсвечен ровно один раз', async () => {
    await show()
    const nowh = document.querySelectorAll('.gcol-time .nowh')
    expect(nowh).toHaveLength(1)
    expect(nowh[0]?.textContent).toBe('10:00')
  })

  it('блок несёт слово статуса сервера, его цвет и значок комментария', async () => {
    await show()
    const card = blk(2)
    expect(card.className).toContain('noshow')
    expect(card.textContent).toContain('Nu s-a prezentat')   // а не «noshow»
    expect(card.style.background).toBe('var(--red-soft)')
    /* полный комментарий — в подсказке блока; на самом блоке — значок */
    expect(card.title).toContain('sună înainte')
  })

  it('вид блока — тот же выбор, что у панели: имя, начало, интервал', async () => {
    /* Выбор вида — у panel.css по `<html data-card>`: «имя впереди» видит
       имя и «09:00 · 60′ · услуга», «время впереди» — интервал (.gtm). */
    await show()
    const card = blk(1)
    expect(card.querySelector('b')?.textContent?.trim()).toBe('Ion Popa')
    expect(card.querySelector('.gtm')?.textContent).toBe('09:00–10:00')
    expect(card.querySelector('.gt')?.textContent).toBe('09:00 · 60′ · ')
  })

  it('заметка стойки — своим видом, и нажатие открывает ЕЁ окно с кнопкой сервера', async () => {
    await show()
    const note = blk(9)
    expect(note.className).toContain('gnote')
    expect(note.textContent).toContain('Livrare')
    fireEvent.click(note)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(Array.from(document.querySelectorAll('dialog button'))
      .map((b) => b.textContent?.trim())).toContain('Șterge')
  })

  it('соседний день запрашивается у сервера', async () => {
    const { router } = await show({ date: '2026-09-23' })
    fireEvent.click(navLink(PREV))
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      '/schedule/day?date=2026-09-22', expect.anything()))
    /* Адрес ведёт РОУТЕР, а не запись мимо него. */
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-22'))
  })

  it('все врачи: лист бланков — из блока, без фактов; подпись видна после следующей загрузки дня', async () => {
    const pen = (id: number) => blk(id)?.querySelector(':scope > b > .vf-pen')
    const signed = structuredClone(MODEL)
    const unsigned = structuredClone(MODEL)
    const b1 = unsigned.canvas.columns[0]!.blocks[0]!
    if (b1.kind === 'appt') {
      b1.docs = [{ key: 'acord195', state: 'none', sign: true }, { key: 'chestionar', state: 'none', sign: false }]
    }
    get.mockResolvedValue(ok(unsigned))
    await show()
    expect(pen(1)?.getAttribute('href')).toBe('/admin/patient/7?tab=docs')
    expect(pen(1)?.getAttribute('title')).toBe('De semnat: Acord 195, Chestionar — deschide Documente')
    expect(pen(2)).toBeNull()
    cleanup()
    get.mockResolvedValue(ok(signed))
    await show()
    expect([pen(1), blk(1).classList.contains('has-pen')]).toEqual([null, false])
  })

  it('день врача просит только его записи', async () => {
    await show({ doctor: 'd2' })
    expect(get).toHaveBeenCalledWith('/schedule/day?doctor=d2', expect.anything())
  })

  it('заказы лаборатории — «n din of primite» в шапке вне сводки: сводка прячет невлезшее, чего нет — в подсказке; без ключа строки нет', async () => {
    const line = () => document.querySelector('.dp-dayhead > .dp-daylab')
    get.mockResolvedValue(ok({ ...MODEL, lab: { n: 2, of: 3, out: [
      { nr: 14, time: '09:00', patient: 'Ion Popa', work: 'Coroană', state: 'vine', due: '2026-12-14' }] } }))
    await show()
    expect(line()?.textContent).toBe(' Laborator: 2 din 3 primite')
    expect(line()?.getAttribute('aria-label')).toBe('Laborator: 2 din 3 primite')
    expect(line()?.classList.contains('out')).toBe(true)
    expect(line()?.getAttribute('title'))
      .toBe('Laborator: 2 din 3 primite\n09:00 · Ion Popa · comanda nr. 14 (Coroană) — vine abia pe 14.12')
    cleanup()
    get.mockResolvedValue(ok({ ...MODEL, lab: { n: 1, of: 1, out: [] } }))
    await show()
    expect(line()?.classList.contains('out')).toBe(false)
    expect(line()?.getAttribute('title')).toBe('Laborator: 1 din 1 primite')
    cleanup()
    get.mockResolvedValue(ok({ ...MODEL, lab: null }))
    await show()
    expect(line()).toBeNull()
  })

  it('«După stare»: строка стадий со словами и числами — над сеткой, квадратов главной здесь нет; по услуге — ничего', async () => {
    get.mockResolvedValue(ok({ ...MODEL, canvas: { ...CANVAS, fill: [
      { key: 'nec', label: 'programată' }, { key: 'conf', label: 'confirmată' }] } }))
    await show()
    expect(document.querySelector('.dp-fill-lgd')).toBeNull()
    cleanup()
    document.documentElement.dataset.fill = 'status'
    try {
      await show()
      const lgd = document.querySelector('.dp-fill-lgd')
      expect(lgd?.nextElementSibling?.classList.contains('dp-daymain')).toBe(true)
      expect(Array.from(lgd?.querySelectorAll('.lg') ?? [], (i) => i.textContent)).toEqual(['programată 0', 'confirmată 0'])
      expect(document.querySelector('.dp-fill-dots')).toBeNull()
    } finally {
      document.documentElement.removeAttribute('data-fill')
    }
  })
})

/* Факты карточки визита (`extras`) приходят ТОЛЬКО в модели дня одного врача; календарь кнопкой
   даты — когда модель принесла `minical`. */
describe('день врача: колонки фактов и календарь шапки', () => {
  const cell = (date: string, over = {}) => ({
    date, day: Number(date.slice(8)), other: false, today: false, selected: false, busy: false,
    href: `/admin/doctor/d2?date=${date}`, ...over,
  })
  const week = (from: number) => Array.from({ length: 7 }, (_, i) =>
    cell(`2026-09-${String(from + i).padStart(2, '0')}`, from + i === 23
      ? { selected: true, busy: true } : from + i === 30 ? { busy: true } : {}))
  const DOC: DayModel = {
    ...MODEL,
    doctors: [MODEL.doctors[0]!],
    extras: {
      1: { nth: 2, last: [{ date: '2026-09-09', what: 'Detartraj' }], next: null, anam: true, denies: null,
        risks: [{ tone: 'orange', icon: 'sos', text: 'Alergie: latex', title: 'Alergie: latex' }],
        plan: [{ tooth: 36, proc: 'Obturație', work: false }], docs: [], noshow: [], late_cancel: [], lab: [] },
    },
    minical: {
      title: 'Septembrie 2026', weekdays: ['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'],
      weeks: [week(21), week(28).map((c, i) => i < 3 ? c : { ...c, date: `2026-10-0${i - 2}`,
        day: i - 2, other: true, href: `/admin/doctor/d2?date=2026-10-0${i - 2}` })],
      prev: { date: '2026-08-01', href: '/admin/doctor/d2?date=2026-08-01' },
      next: { date: '2026-10-01', href: '/admin/doctor/d2?date=2026-10-01' },
    },
  }
  const btn = () => document.querySelector('.dp-dayhead .dp-calbtn > button') as HTMLButtonElement
  const pop = () => document.querySelector('.dp-calpop')

  it('общий день: колонок фактов нет; без календаря в модели дата — текстом', async () => {
    await show()
    expect(document.querySelector('.vf')).toBeNull()
    expect(btn()).toBeNull()
    expect(dayLabel()).toBe('Miercuri, 23 sept. 2026')
  })

  it('общий день: дата — кнопка календаря, день открывается роутером на общем дне', async () => {
    const all = (s: string) => s.replace('/admin/doctor/d2', '/admin/all')
    const cal = { ...DOC.minical!,
      weeks: DOC.minical!.weeks.map((w) => w.map((c) => ({ ...c, href: all(c.href) }))),
      prev: { ...DOC.minical!.prev, href: all(DOC.minical!.prev.href) },
      next: { ...DOC.minical!.next, href: all(DOC.minical!.next.href) } }
    get.mockImplementation((url: string) => Promise.resolve(ok({
      ...MODEL, minical: cal, date: /date=([\d-]+)/.exec(url)?.[1] ?? MODEL.date })))
    const { router } = await show()
    expect(btn().textContent).toBe('Miercuri, 23 sept. 2026')
    /* с клавиатуры: кнопка настоящая, фокус на ней остаётся, Esc закрывает */
    btn().focus()
    fireEvent.click(btn())
    expect(document.activeElement).toBe(btn())
    expect(pop()?.querySelector('a.seld')?.textContent).toBe('23')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(pop()).toBeNull()
    fireEvent.click(btn())
    fireEvent.click(pop()!.querySelector('a[href="/admin/all?date=2026-09-30"]')!)
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-30'))
    expect(pop()).toBeNull()
  })

  it('день врача: у визита с фактами — колонки, у прочих — нет', async () => {
    get.mockResolvedValue(ok(DOC))
    await show({ doctor: 'd2' })
    expect(blk(1).classList.contains('has-vf')).toBe(true)
    expect(blk(1).querySelector('.vf-chip')?.textContent).toBe('Alergie: latex')
    /* давность — от дня ЭКРАНА (`23.09`), а не от часов прогона */
    expect(blk(1).querySelector('.vf-last')?.textContent).toBe('ultima 09.09 · acum 2 săpt.')
    expect(blk(2).querySelector('.vf')).toBeNull()
  })

  it('дата — кнопка: открывает календарь врача, Esc и щелчок мимо закрывают', async () => {
    get.mockResolvedValue(ok(DOC))
    await show({ doctor: 'd2' })
    expect(btn().textContent).toBe('Miercuri, 23 sept. 2026')
    expect(pop()).toBeNull()
    fireEvent.click(btn())
    expect(btn().getAttribute('aria-expanded')).toBe('true')
    expect(pop()?.querySelector('.mcal .mhead b')?.textContent).toBe('Septembrie 2026')
    /* точки — с сервера: дни записей ЭТОГО врача */
    const busy = Array.from(pop()!.querySelectorAll('td a')).filter((a) => a.querySelector('.dot'))
    expect(busy.map((a) => a.getAttribute('href')))
      .toEqual(['/admin/doctor/d2?date=2026-09-23', '/admin/doctor/d2?date=2026-09-30'])
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(pop()).toBeNull()
    fireEvent.click(btn())
    fireEvent.pointerDown(document.body)
    expect(pop()).toBeNull()
    /* щелчок по самому окну его не закрывает */
    fireEvent.click(btn())
    fireEvent.pointerDown(pop()!.querySelector('.mhead b')!)
    expect(pop()).not.toBeNull()
  })

  it('день в календаре ведёт роутером на день ЭТОГО врача и закрывает окно', async () => {
    get.mockImplementation((url: string) => Promise.resolve(ok({
      ...DOC, date: /date=([\d-]+)/.exec(url)?.[1] ?? DOC.date })))
    const { router } = await show({ doctor: 'd2' })
    fireEvent.click(btn())
    fireEvent.click(pop()!.querySelector('a[href="/admin/doctor/d2?date=2026-09-30"]')!)
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      '/schedule/day?date=2026-09-30&doctor=d2', expect.anything()))
    await waitFor(() => expect(addr(router)).toBe('/admin/doctor/d2?date=2026-09-30'))
    expect(pop()).toBeNull()
  })

  it('стрелка месяца листает, не закрывая окно', async () => {
    get.mockImplementation((url: string) => Promise.resolve(ok({
      ...DOC, date: /date=([\d-]+)/.exec(url)?.[1] ?? DOC.date })))
    const { router } = await show({ doctor: 'd2' })
    fireEvent.click(btn())
    fireEvent.click(pop()!.querySelector('.mhead a[aria-label="Luna următoare"]')!)
    await waitFor(() => expect(addr(router)).toBe('/admin/doctor/d2?date=2026-10-01'))
    expect(pop()).not.toBeNull()
  })
})

/* Ручная запись — ОКНОМ «Programare nouă»; открывает его `#addform` в адресе: туда ведёт кнопка
   шапки программы, и адрес — единственное состояние окна. */
describe('окно записи «Programare nouă»', () => {
  const openAdd = (date = '2026-09-23') => open(`/admin/all?date=${date}#addform`)
  const addForm = () => document.querySelector('dialog form.dp-addform') as HTMLFormElement | null
  const sel = (i: number) => addForm()?.querySelectorAll('select')[i] as HTMLSelectElement
  const addDate = () => (addForm()?.querySelector('input[type="date"]') as HTMLInputElement).value
  const field = (ph: string) => addForm()?.querySelector(`input[placeholder="${ph}"]`) as HTMLInputElement

  it('формы внизу страницы нет; без #addform нет и окна', async () => {
    await show()
    expect(document.querySelector('form.add')).toBeNull()
    expect(document.getElementById('addform')).toBeNull()
    expect(addForm()).toBeNull()
  })

  it('дата в прошлом — янтарная строка и включённая галочка «Vizita a avut loc»; в теле `done`; снятая — `done: false`; сегодня и позже — ничего', async () => {
    get.mockImplementation(dayOfUrl)
    post.mockResolvedValue(ok(MODEL))
    await openAdd('2026-09-10')
    const past = () => addForm()?.querySelector('.dp-past') as HTMLElement | null
    expect(past()?.textContent).toContain('Data este în trecut.')
    const box = past()?.querySelector('input[type="checkbox"]') as HTMLInputElement
    expect(box.checked).toBe(true)
    expect(past()?.textContent).toContain('Vizita a avut loc — intră direct ca finalizată')
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Hartie Veche' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112233' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect((post.mock.calls[0] as unknown[])[1]).toMatchObject({ date: '2026-09-10', done: true })
    cleanup()
    post.mockClear()
    await openAdd('2026-09-10')
    fireEvent.click(addForm()?.querySelector('.dp-past input[type="checkbox"]') as HTMLInputElement)
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Hartie Noua' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112244' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect((post.mock.calls[0] as unknown[])[1]).toMatchObject({ done: false })
    cleanup()
    post.mockClear()
    /* сегодня (birth_max формы) и будущее — ни строки, ни поля */
    await openAdd('2026-09-19')
    expect(past()).toBeNull()
    await openAdd('2026-09-23')
    expect(past()).toBeNull()
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Azi Nu' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112255' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect((post.mock.calls[0] as unknown[])[1]).not.toHaveProperty('done')
  })

  it('#addform открывает окно на дне экрана; «Închide» закрывает его и убирает якорь', async () => {
    get.mockImplementation(dayOfUrl)
    const { router } = await openAdd('2026-09-22')
    expect(addForm()).toBeTruthy()
    expect(addDate()).toBe('2026-09-22')
    fireEvent.click(document.querySelector('dialog .dlg-head button') as HTMLElement)
    /* окно ушло с экрана — значит, и роутер уже без якоря (не наоборот, см. `addr`) */
    await waitFor(() => expect(addForm()).toBeNull())
    expect(router.state.location.hash).toBe('')
    expect(addr(router)).toBe('/admin/all?date=2026-09-22')
  })

  it('шапка окна показывает выбранное время сразу: дата, час, минуты, длительность', async () => {
    const withDur = { ...MODEL.form!, services: [{ id: 'consult', label: 'Consultație', dur: 30 }],
      durations: [15, 30, 60], dur_step: 5, dur_max: 240 }
    get.mockImplementation((url: string) => dayOfUrl(url).then((r) => ({ ...r, data: { ...r.data, form: withDur } })))
    await openAdd('2026-09-23')
    const when = () => document.querySelector('dialog .dp-when')?.textContent?.replace(/\s+/g, ' ').trim()
    const dlg = document.querySelector('dialog') as HTMLElement
    expect(dlg.querySelector('.dlg-head')?.nextElementSibling).toBe(dlg.querySelector('.dp-when'))
    fireEvent.change(dlg.querySelector('select.dp-dur') as HTMLSelectElement, { target: { value: '60' } })
    expect(when()).toBe('miercuri, 23.09 · 09:00–10:00')
    fireEvent.click(screen.getByRole('button', { name: '09:25' }))
    expect(when()).toBe('miercuri, 23.09 · 09:25–10:25')
    fireEvent.change(dlg.querySelector('select.dp-dur') as HTMLSelectElement, { target: { value: '30' } })
    expect(when()).toBe('miercuri, 23.09 · 09:25–09:55')
    fireEvent.change(sel(0), { target: { value: '10:00' } })
    expect(when()).toBe('miercuri, 23.09 · 10:25–10:55')
    fireEvent.change(addForm()?.querySelector('input[type="date"]') as HTMLInputElement,
      { target: { value: '2026-09-24' } })
    expect(when()).toMatch(/^joi, 24\.09 · /)
  })

  /* Закрытие окна день НЕ перечитывает (снятие якоря роутер считает перезагрузкой): свежесть дню
     дают переход по дате и ответ действия, а отказ лишнего GET менял бы весь день на плашку. */
  it('«Închide» не перечитывает день: второго GET нет', async () => {
    const { router } = await openAdd()
    expect(get).toHaveBeenCalledTimes(1)
    fireEvent.click(document.querySelector('dialog .dlg-head button') as HTMLElement)
    await waitFor(() => expect(addForm()).toBeNull())
    expect(router.state.location.hash).toBe('')
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('после записи окно закрывается без второго GET, и на экране — день из ответа', async () => {
    /* Новая строка есть в ответе записи и нет в GET: перечитай экран день
       после закрытия — и она пропала бы вместе с подменой. */
    post.mockResolvedValue(ok({ ...MODEL, list: [...MODEL.list,
      { ...MODEL.list[0]!, id: 3, time: '09:30', name: 'Vasile Lupu', age: null }] }))
    await openAdd()
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112233' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(addForm()).toBeNull())
    expect(document.querySelector('table.list')?.textContent).toContain('Vasile Lupu')
    /* считаем GET дня: набор имени открывает список «Pacienți», и его поиск по картотеке
       (`/patients?q=`, через 150 мс) под нагрузкой уходит раньше, чем закроется окно, — это не
       перечитывание дня */
    expect(get.mock.calls.filter(([url]) => String(url).startsWith('/schedule/day'))).toHaveLength(1)
  })

  /* Правило — только про ЯКОРЬ: тот же адрес без окна и повтор после отказа перечитывают день —
     правило «тот же путь и query — не грузить» отняло бы у экрана обновление. */
  it('«Zi» на том же дне без окна перечитывает день', async () => {
    const { router } = await show({ date: '2026-09-23' })
    fireEvent.click(navLink(DAY))
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(router.state.navigation.state).toBe('idle'))
  })

  it('повтор после отказа перечитывает день и с окном в адресе', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'network', detail: 'x' }, 'x'))
    openScreen('/admin/all', '/admin/all?date=2026-09-23#addform',
      <DayScreen navigate={() => {}} />, loadDay)
    fireEvent.click(await screen.findByRole('button', { name: /Reîncearcă/ }))
    await waitFor(() => expect(addForm()).toBeTruthy())
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('врачи и часы — из формы сервера, а не из колонок канвы', async () => {
    await openAdd()
    expect(Array.from(sel(1).options).map((o) => o.value)).toEqual(['d2', 'd4'])
    expect(Array.from(sel(0).options).map((o) => o.value)).toEqual(['09:00', '10:00'])
  })

  it('«Ora» — час, минута — кнопками шагом 5: уходит «10:05»', async () => {
    post.mockResolvedValue(ok(MODEL))
    await openAdd()
    expect(Array.from(sel(0).options).map((o) => o.textContent)).toEqual(['09', '10'])
    const mins = () => Array.from(addForm()?.querySelectorAll('.dp-minpick .mp') ?? []) as HTMLButtonElement[]
    expect(mins()).toHaveLength(12)
    expect(mins().some((b) => b.disabled)).toBe(false)
    fireEvent.change(sel(0), { target: { value: '10:00' } })
    fireEvent.click(mins()[1] as HTMLElement)
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Ana Cinci' } })
    fireEvent.change(field('Telefon'), { target: { value: '069111222' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments?date=2026-09-23',
      expect.objectContaining({ time: '10:05', name: 'Ana Cinci' })))
  })

  it('окно открывается заполненным из `preset`, без него — как прежде', async () => {
    const onAdd = vi.fn<(b: unknown, f: (t: string) => void) => Promise<boolean>>(async () => true)
    render(<AddDialog open form={{ ...MODEL.form!, durations: [15, 30, 60], dur_step: 5, dur_max: 240 }}
      date="2026-09-23" of="" busy={false} onClose={() => {}} onAdd={onAdd}
      preset={{ time: '10:35', duration: 25, doctor: 'd4', service: 'consult',
        name: 'Elena Din Calendar', phone: '069333444' }} />)
    expect(sel(0).value).toBe('14:00')        /* у d4 часа 10 нет — первый его час */
    expect(sel(1).value).toBe('d4')
    expect(field('Nume, telefon sau nr. fișei').value).toBe('Elena Din Calendar')
    expect(field('Telefon').value).toBe('069333444')
    expect(Array.from(addForm()?.querySelectorAll('.dp-minpick .mp.on') ?? []).map((b) => b.textContent))
      .toEqual([':35'])
    expect((addForm()?.querySelector('select[aria-label="Durată"]') as HTMLSelectElement).value).toBe('25')
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(onAdd).toHaveBeenCalled())
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({ date: '2026-09-23', time: '14:35', doctor: 'd4',
      service: 'consult', name: 'Elena Din Calendar', phone: '069333444', duration: 25 })
  })

  it('смена врача переписывает часы', async () => {
    await openAdd()
    fireEvent.change(sel(1), { target: { value: 'd4' } })
    expect(Array.from(sel(0).options).map((o) => o.value)).toEqual(['14:00'])
  })

  it('галочка «fără telefon» гасит поле и снимает требование', async () => {
    await openAdd()
    expect(field('Telefon').required).toBe(true)
    fireEvent.click(addForm()?.querySelector('.nophone input') as HTMLElement)
    expect(field('Telefon').disabled).toBe(true)
    expect(field('Telefon').required).toBe(false)
  })

  it('отправка шлёт выбранное, показывает плашку сервера и закрывает окно', async () => {
    post.mockResolvedValue(ok(MODEL))
    const { router } = await openAdd()
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112233' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments?date=2026-09-23', {
      date: '2026-09-23', time: '09:00', doctor: 'd2', service: 'consult',
      name: 'Vasile Lupu', phone: '069112233', nophone: false, birth: '',
    }))
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent)
      .toContain('Programare adăugată'))
    await waitFor(() => expect(router.state.location.hash).toBe(''))
  })

  /* Окно закрывается ТОЛЬКО на удаче — иначе ввод потерян без объяснения; слово отказа — В САМОМ
     окне: плашка экрана живёт под модальным `<dialog>` (top layer). */
  it('отказ: окно остаётся открытым с набранным, слово отказа — в окне', async () => {
    post.mockRejectedValue(new ApiError(
      { kind: 'conflict', code: 'conflict', text: 'Intervalul este ocupat' }, 'c'))
    const { router } = await openAdd()
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
    fireEvent.change(field('Telefon'), { target: { value: '069112233' } })
    fireEvent.submit(addForm() as HTMLFormElement)
    await waitFor(() => expect(document.querySelector('dialog .dp-addgo .banner.err')?.textContent)
      .toBe('Intervalul este ocupat'))
    expect(document.querySelector('.toastbox')).toBeNull()
    expect(router.state.location.hash).toBe('#addform')
    expect(field('Nume, telefon sau nr. fișei').value).toBe('Vasile Lupu')
  })

  /* Галочка «SMS reminder» рядом с «fără telefon»: видна по
     `form.sms` сервера, в тело уходит только тронутая (`SmsBox`). */
  describe('галочка «SMS reminder»', () => {
    const box = () => {
      const label = Array.from(addForm()?.querySelectorAll('label.nophone') ?? [])
        .find((l) => l.textContent?.includes('SMS reminder'))
      return (label?.querySelector('input') as HTMLInputElement | undefined) ?? null
    }
    const withSms = (on: boolean) => get.mockResolvedValue(ok({ ...MODEL,
      form: { ...(MODEL.form as DayForm), sms: on } }))

    it('сервер не сказал `sms` — галочки нет, рядом «fără telefon» и «vrea mai devreme»', async () => {
      withSms(false)
      await openAdd()
      expect(addForm()?.querySelectorAll('label.nophone').length).toBe(2)
      expect(box()).toBeNull()
    })

    it('у нового номера стоит; нетронутая — в теле поля нет', async () => {
      withSms(true)
      post.mockImplementation((path: string) => Promise.resolve(path === '/schedule/sms-of'
        ? ok({ sms: true }) : ok(MODEL)))
      await openAdd()
      expect(box()?.checked).toBe(true)
      fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
      fireEvent.change(field('Telefon'), { target: { value: '069112233' } })
      await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/sms-of',
        { phone: '069112233' }, expect.anything()))
      fireEvent.submit(addForm() as HTMLFormElement)
      await waitFor(() => expect(post).toHaveBeenCalledWith(
        '/schedule/appointments?date=2026-09-23', expect.not.objectContaining({ sms: expect.anything() })))
    })

    it('номер пациента, отказавшегося от SMS, — галочка снята; поставленная руками уходит `sms: true`', async () => {
      withSms(true)
      post.mockImplementation((path: string) => Promise.resolve(path === '/schedule/sms-of'
        ? ok({ sms: false }) : ok(MODEL)))
      await openAdd()
      fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
      fireEvent.change(field('Telefon'), { target: { value: '069 112 233' } })
      await waitFor(() => expect(box()?.checked).toBe(false))
      fireEvent.click(box() as HTMLInputElement)
      expect(box()?.checked).toBe(true)
      fireEvent.submit(addForm() as HTMLFormElement)
      await waitFor(() => expect(post).toHaveBeenCalledWith(
        '/schedule/appointments?date=2026-09-23', expect.objectContaining({ sms: true })))
    })

    it('«fără telefon» выключает галочку, и поля в теле нет даже у тронутой', async () => {
      withSms(true)
      post.mockResolvedValue(ok(MODEL))
      await openAdd()
      fireEvent.click(box() as HTMLInputElement)
      expect(box()?.checked).toBe(false)
      fireEvent.click(addForm()?.querySelector('label.nophone input') as HTMLElement)
      expect(box()?.disabled).toBe(true)
      fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Vasile Lupu' } })
      fireEvent.submit(addForm() as HTMLFormElement)
      await waitFor(() => expect(post).toHaveBeenCalledWith(
        '/schedule/appointments?date=2026-09-23', expect.objectContaining({ nophone: true })))
      expect(post.mock.calls.at(-1)?.[1]).not.toHaveProperty('sms')
    })
  })

  /* Смена дня — новая запись: переход по дню убирает якорь, и окно, открытое снова, засевает
     НОВЫЙ день, а недонабранное не переезжает. */
  it('смена дня закрывает окно; открытое снова — на новом дне и чистое', async () => {
    get.mockImplementation(dayOfUrl)
    const { router } = await openAdd('2026-09-22')
    fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Ion Popa' } })
    fireEvent.click(navLink(NEXT))
    await waitFor(() => expect(dayLabel()).toBe('Zi 2026-09-23'))
    expect(addForm()).toBeNull()
    await act(async () => { await router.navigate('/admin/all?date=2026-09-23#addform') })
    await waitFor(() => expect(addForm()).toBeTruthy())
    expect(addDate()).toBe('2026-09-23')
    expect(field('Nume, telefon sau nr. fișei').value).toBe('')
  })

  it('у выключенного врача окна нет вовсе, даже по #addform', async () => {
    get.mockResolvedValue(ok({ ...MODEL, form: null }))
    await open('/admin/doctor/d3#addform')
    expect(addForm()).toBeNull()
  })

  /* Часы — ДАТЫ ОКНА: окно из шапки открывается на сегодня, а в воскресенье у формы нет часов
     ни у одного врача — смена даты в окне обязана перестроить список. */
  describe('часы — даты окна, а не дня экрана', () => {
    const SUNDAY = '2026-10-18', TUESDAY = '2026-10-20'
    const FORM = MODEL.form as DayForm
    const CLOSED: DayForm = { ...FORM, times: { d2: [], d4: [] }, hours: [] }
    const dayByDate = (url: string) => {
      const date = /date=([\d-]+)/.exec(url)?.[1] ?? MODEL.date
      return Promise.resolve(ok({ ...MODEL, date, form: date === SUNDAY ? CLOSED : FORM }))
    }
    const setDate = (v: string) => fireEvent.change(
      addForm()?.querySelector('input[type="date"]') as HTMLInputElement, { target: { value: v } })
    const hours = () => Array.from(sel(0).options).map((o) => o.value)
    const goBtn = () => document.querySelector('dialog .dp-addgo > button') as HTMLButtonElement
    const closedHint = () => addForm()?.querySelector('p.hint')?.textContent ?? ''

    beforeEach(() => { get.mockImplementation(dayByDate) })

    it('окно шапки на закрытом дне: «Zi liberă», смена даты строит часы новой даты', async () => {
      await openAdd(SUNDAY)
      expect(hours()).toEqual([])
      expect(closedHint()).toBe('Zi liberă — clinica este închisă')
      expect(goBtn().disabled).toBe(true)
      setDate(TUESDAY)
      await waitFor(() => expect(hours()).toEqual(['09:00', '10:00']))
      expect(get).toHaveBeenLastCalledWith(`/schedule/day?date=${TUESDAY}`, expect.anything())
      expect(closedHint()).toBe('')
      expect(goBtn().disabled).toBe(false)
      post.mockResolvedValue(ok({ ...MODEL, date: SUNDAY, form: CLOSED }))
      fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Igor S' } })
      fireEvent.click(addForm()?.querySelector('.nophone input') as HTMLElement)
      fireEvent.submit(addForm() as HTMLFormElement)
      await waitFor(() => expect(post).toHaveBeenCalledWith(
        `/schedule/appointments?date=${SUNDAY}`, expect.objectContaining({
          date: TUESDAY, time: '09:00', doctor: 'd2', nophone: true })))
    })

    it('день врача: форма другой даты спрашивается у этого врача', async () => {
      await open(`/admin/doctor/d2?date=${SUNDAY}#addform`)
      expect(hours()).toEqual([])
      setDate(TUESDAY)
      await waitFor(() => expect(hours()).toEqual(['09:00', '10:00']))
      expect(get).toHaveBeenLastCalledWith(`/schedule/day?date=${TUESDAY}&doctor=d2`,
        expect.anything())
    })

    it('и обратно: рабочий день → закрытый гасит кнопку; день экрана — без запроса', async () => {
      await openAdd(TUESDAY)
      fireEvent.change(sel(1), { target: { value: 'd4' } })
      expect(hours()).toEqual(['14:00'])
      setDate(SUNDAY)
      await waitFor(() => expect(closedHint()).toBe('Zi liberă — clinica este închisă'))
      expect(hours()).toEqual([])
      expect(goBtn().disabled).toBe(true)
      const asked = get.mock.calls.length
      setDate(TUESDAY)
      /* выбранный врач пережил обе смены даты */
      expect(hours()).toEqual(['14:00'])
      expect(get).toHaveBeenCalledTimes(asked)
    })

    it('пока ответ в пути — кнопка ждёт; ответ на прежнюю дату не перебивает последнюю', async () => {
      let release = () => {}
      get.mockImplementation((url: string) => url.includes('date=2026-10-21')
        ? new Promise((res) => {
          release = () => res(ok({ ...MODEL, date: '2026-10-21',
            form: { ...FORM, times: { d2: ['11:00'], d4: ['11:00'] } } }))
        })
        : dayByDate(url))
      await openAdd(TUESDAY)
      setDate('2026-10-21')
      expect(goBtn().disabled).toBe(true)
      setDate(SUNDAY)
      await waitFor(() => expect(closedHint()).not.toBe(''))
      await act(async () => { release() })
      expect(hours()).toEqual([])
    })

    it('форма не пришла — список дня экрана, и запись решает сервер', async () => {
      get.mockImplementation((url: string) => url.includes(`date=${TUESDAY}`)
        ? Promise.reject(new ApiError({ kind: 'network', detail: 'x' }, 'x'))
        : dayByDate(url))
      await openAdd()
      setDate(TUESDAY)
      await waitFor(() => expect(goBtn().disabled).toBe(false))
      expect(hours()).toEqual(['09:00', '10:00'])
    })

    it('сервер ответил другим днём (кривая дата — «сегодня») — ответ не принят', async () => {
      get.mockImplementation((url: string) => url.includes(`date=${TUESDAY}`)
        ? Promise.resolve(ok({ ...MODEL, date: '2026-10-19', form: CLOSED }))
        : dayByDate(url))
      await openAdd()
      setDate(TUESDAY)
      await waitFor(() => expect(goBtn().disabled).toBe(false))
      expect(hours()).toEqual(['09:00', '10:00'])
      expect(closedHint()).toBe('')
    })
  })
})

describe('окно свободного часа', () => {
  /* Пустой час канвы — клик по самой ячейке, как на панели (знака «+» нет). */
  const openSlot = async () => {
    await show()
    fireEvent.click(cellOf('d3', 9))
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  }

  it('открывается на своей ячейке: врач в заголовке, час ровный', async () => {
    await openSlot()
    expect(document.querySelector('.dlg-head span')?.textContent)
      .toBe('Dr. Activ Trei — 09:00')
    expect(document.querySelectorAll('.dp-minpick .mp')[0]?.className).toContain('on')
  })

  it('получас меняет ТОЛЬКО время записи', async () => {
    post.mockResolvedValue(ok(MODEL))
    await openSlot()
    fireEvent.click(document.querySelectorAll('.dp-minpick .mp')[6] as HTMLElement)
    expect(document.querySelector('.dlg-head span')?.textContent).toContain('09:30')
    fireEvent.change(document.querySelector('.dlg-form input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLElement,
      { target: { value: 'Ana' } })
    fireEvent.change(document.querySelector('.dlg-form input[placeholder="Telefon"]') as HTMLElement,
      { target: { value: '069111222' } })
    fireEvent.submit(document.querySelector('.dlg-form') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments',
      expect.objectContaining({ time: '09:30', doctor: 'd3' })))
  })

  it('вкладка заметки предлагает только концы ПОЗЖЕ начала и шлёт голый час', async () => {
    post.mockResolvedValue(ok(MODEL))
    await openSlot()
    fireEvent.click(document.querySelectorAll('.tabbtn')[1] as HTMLElement)
    const until = document.querySelector('.dlg-form select') as HTMLSelectElement
    expect(Array.from(until.options).map((o) => o.value)).toEqual(['10', '11', '12', '15'])
    fireEvent.change(document.querySelector('.dlg-form input') as HTMLElement,
      { target: { value: 'Ședință' } })
    fireEvent.change(until, { target: { value: '12' } })
    fireEvent.submit(document.querySelector('.dlg-form') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/notes', {
      date: '2026-09-23', time: '09:00', doctor: 'd3', text: 'Ședință', until: 12,
    }))
  })
})

describe('карточка визита', () => {
  const openCard = async (id: number) => {
    await show()
    fireEvent.click(blk(id))
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  }

  /* Правится ПОЛНОЕ значение из `cards`: на блоке канвы — только значок, в списке — обрезок
     сервера, и ни один из них не источник для диалога. */
  it('на блоке — значок комментария, а правится ПОЛНОЕ значение', async () => {
    await openCard(1)
    expect(blk(1).querySelector('b svg')).toBeTruthy()
    expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe(LONG)
  })

  it('кнопки исхода — те, что прислал сервер для этого состояния', async () => {
    await openCard(1)
    expect(Array.from(document.querySelectorAll('.dp-card-next, .dp-card-step'))
      .map((b) => b.textContent?.trim())).toEqual(['A venit', 'Finalizat'])
  })

  it('правая кнопка по записи на канве — меню с ТЕМИ ЖЕ исходами, «Finalizat» шлёт статус', async () => {
    post.mockResolvedValue(ok(MODEL))
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 200, clientY: 200 })
    const menu = document.querySelector('.dp-cmenu') as HTMLElement
    expect(Array.from(menu.querySelectorAll('button')).map((b) => b.textContent?.trim()))
      .toEqual(['A venit', 'Finalizat', 'Confirmat', 'Nu răspunde',  // + звонок (`callable`)
        'Mută în altă zi', 'Copiază în altă zi'])  // + лоток «De mutat»
    expect(Array.from(menu.querySelectorAll('a')).map((a) => a.getAttribute('href')))
      .toEqual(['/admin/patient/7/odontograma', '/admin/patient/7'])
    fireEvent.click(Array.from(menu.querySelectorAll('button')).find((b) => b.textContent?.trim() === 'Finalizat') as HTMLButtonElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?date=2026-09-23', { to: 'done', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
    await waitFor(() => expect(document.querySelector('.dp-cmenu')).toBeNull())
  })

  it('«Confirmat» из карточки — тот же маршрут, что у «De confirmat»; день отвечает свежим днём', async () => {
    const after = { ...MODEL, cards: { ...MODEL.cards, 1: { ...MODEL.cards[1]!, call: 'ok' as const } } }
    post.mockResolvedValue(ok(after))
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-call')).toBeTruthy())
    const seg = () => Array.from(document.querySelectorAll('dialog .dp-card-call button')) as HTMLButtonElement[]
    expect(seg().map((b) => b.textContent?.trim())).toEqual(['Confirmat', 'Nu răspunde'])
    fireEvent.click(seg()[0] as HTMLButtonElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/desk/call/1?date=2026-09-23', { result: 'ok' }))
    /* ответ — свежий день: в окне горит «Confirmat», окно открыто; щелчок по горящему снимает отметку */
    await waitFor(() => expect(seg()[0]?.getAttribute('aria-pressed')).toBe('true'))
    expect(seg()[0]?.classList.contains('on')).toBe(true)
    expect(document.querySelector('dialog[open]')).toBeTruthy()
    fireEvent.click(seg()[0] as HTMLButtonElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/desk/call/1?date=2026-09-23', { result: '' }))
  })

  it('#vizita-<id> (строка колокольчика «Deschide vizita») открывает окно визита; закрытие снимает якорь', async () => {
    const { router } = await open('/admin/all?date=2026-09-23#vizita-1')
    await waitFor(() => expect(document.querySelector('dialog[open] .dp-card-call')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog[open] button[aria-label="Închide"]') as HTMLElement)
    await waitFor(() => expect(router.state.location.hash).toBe(''))
    expect(addr(router)).toBe('/admin/all?date=2026-09-23')
  })

  it('#vizita-<id> чужого или прошедшего визита (его нет в дне) — окна нет, день на месте', async () => {
    await open('/admin/all?date=2026-09-23#vizita-999')
    expect(document.querySelector('dialog[open] .dp-card-call')).toBeNull()
  })

  it('у закрытой записи (callable false) строки звонка в карточке нет', async () => {
    await show()
    fireEvent.click(blk(2))
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-call')).toBeNull()
  })

  it('возврат из меню спрашивает то же серверное подтверждение, что и диалог', async () => {
    post.mockResolvedValue(ok(MODEL))
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(2), { clientX: 200, clientY: 200 })
    fireEvent.click(Array.from(document.querySelectorAll('.dp-cmenu button'))
      .find((b) => /Redeschide/.test(b.textContent ?? '')) as HTMLButtonElement)
    expect(ask).toHaveBeenCalledWith('Redeschideți programarea (înapoi la «confirmată»)?')
    expect(post).not.toHaveBeenCalled()
  })

  it('отмена из меню дня: вопрос «кто отменил», выбранный ответ — в теле команды дня', async () => {
    const by = [{ key: 'pacient', label: 'A anulat pacientul' }, { key: 'clinica', label: 'A anulat clinica' }]
    get.mockResolvedValue(ok({ ...MODEL, actions: { ...MODEL.actions, confirmed: [
      ...(MODEL.actions.confirmed ?? []),
      { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: 'Anulați programarea?', by },
    ] } }))
    post.mockResolvedValue(ok(MODEL))
    render(<ConfirmHost />)
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 200, clientY: 200 })
    fireEvent.click(Array.from(document.querySelectorAll('.dp-cmenu button'))
      .find((b) => b.textContent?.trim() === 'Anulează') as HTMLButtonElement)
    fireEvent.click(await screen.findByRole('button', { name: 'A anulat clinica' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?date=2026-09-23', { to: 'cancelled', by: 'clinica', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
  })

  it('возврат закрытой записи спрашивает подтверждение', async () => {
    post.mockResolvedValue(ok(MODEL))
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await openCard(2)
    fireEvent.click(document.querySelector('.dp-card-step.reopen') as HTMLButtonElement)
    expect(ask).toHaveBeenCalledWith('Redeschideți programarea (înapoi la «confirmată»)?')
    expect(post).not.toHaveBeenCalled()
  })

  it('дневник визита: слово зависит от того, заполнен ли он', async () => {
    await openCard(1)
    expect(document.querySelectorAll('.dp-card-link')[1]?.textContent)
      .toContain('Completează')
    cleanup()
    await openCard(2)
    expect(document.querySelectorAll('.dp-card-link')[1]?.textContent?.trim()).toBe('Consultația')
  })

  it('комментарий уходит на сервер вместе с id записи', async () => {
    post.mockResolvedValue(ok(MODEL))
    await openCard(1)
    fireEvent.change(document.querySelector('textarea') as HTMLElement,
      { target: { value: 'Nou' } })
    fireEvent.submit(document.querySelector('.dp-card-cmt') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/comment', { comment: 'Nou' }))
    /* сохранено — окно закрывается, как после исхода */
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
  })

  it('отказ сохранения комментария — окно и набранное остаются', async () => {
    post.mockRejectedValueOnce(new Error('offline'))
    await openCard(1)
    fireEvent.change(document.querySelector('textarea') as HTMLElement,
      { target: { value: 'Nou' } })
    fireEvent.submit(document.querySelector('.dp-card-cmt') as HTMLFormElement)
    await waitFor(() => expect(document.querySelector('.toastbox')).toBeTruthy())
    expect((document.querySelector('dialog textarea') as HTMLTextAreaElement).value).toBe('Nou')
  })
})

/* «Mută» окна визита: день и врача выбирают в окне, канву дня оно спрашивает тем же `GET /schedule/day`.
   «Сегодня» фикстуры — `19.09` (`form.birth_max`), экран стоит на `23.09`. */
describe('«Mută» окна визита: перенос на другой день', () => {
  const NEXT_DAY = '2026-09-24'
  const dateField = () => document.querySelector('dialog input[type="date"]') as HTMLInputElement
  const yes = () => document.querySelectorAll('dialog .mv-act button')[1] as HTMLButtonElement
  const rows = () => Array.from(document.querySelectorAll('dialog .mv-rows b')).map((b) => b.textContent)
  const banners = (kind: 'err' | 'warn') => Array.from(document.querySelectorAll(`dialog .banner.${kind}`))
    .map((b) => b.textContent)
  const dayGets = () => get.mock.calls.map((c) => String(c[0])).filter((u) => u.startsWith('/schedule/day'))
  const dayIn = (url: string) => /date=([0-9-]+)/.exec(url)?.[1] ?? MODEL.date
  /* день с тем же графиком; у Doi — только названные блоки */
  const dayWith = (date: string, blocks: DashBlock[] = []): DayModel => ({ ...MODEL, date,
    canvas: { ...CANVAS, date, columns: CANVAS.columns.map((c) => (c.id === 'd2' ? { ...c, blocks } : c)) } })
  const openMove = async (days: Record<string, DayModel> = {}) => {
    get.mockImplementation((url: string) => {
      const date = dayIn(url)
      return Promise.resolve(ok(days[date] ?? (date === MODEL.date ? MODEL : dayWith(date))))
    })
    await show()
    fireEvent.click(blk(1))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-move')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog .dp-card-move') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .mv-rows')).toBeTruthy())
  }
  const pickDate = async (iso: string) => {
    fireEvent.change(dateField(), { target: { value: iso } })
    await waitFor(() => expect(dayGets().some((u) => u.includes(`date=${iso}`))).toBe(true))
    await waitFor(() => expect(document.querySelector('dialog .dlg-form')?.getAttribute('aria-busy')).toBeNull())
  }

  it('кнопка есть у активной записи и нет у закрытой — как перетаскивание', async () => {
    await show()
    fireEvent.click(blk(1))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-move')).toBeTruthy())
    cleanup()
    await show()
    fireEvent.click(blk(2))
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-move')).toBeNull()
  })

  it('окно открывается на месте записи: день, час и врач её; своё же место подтвердить нельзя', async () => {
    await openMove()
    expect(document.querySelector('dialog .dp-card-acts')).toBeNull()
    expect(dateField().value).toBe('2026-09-23')
    /* день и час — первыми: строка одна и режется с хвоста */
    expect(rows()).toEqual(['Ion Popa', 'miercuri, 23.09 · 09:00 · Dr. Activ Doi',
      'miercuri, 23.09 · 09:00 · Dr. Activ Doi'])
    expect((document.querySelector('dialog .dp-hourpick select') as HTMLSelectElement).value).toBe('09:00')
    expect(yes().disabled).toBe(true)
    /* врачи — из формы сервера (активные), а не из колонок канвы */
    await waitFor(() => expect(Array.from(
      (document.querySelector('dialog select[aria-label="Medic"]') as HTMLSelectElement).options)
      .map((o) => o.value)).toEqual(['d2', 'd4']))
    expect(yes().disabled).toBe(true)
  })

  it('другой день: канва спрошена у сервера, уходит дата окна, плашка ведёт в новый день', async () => {
    post.mockResolvedValue({ data: MODEL, code: 'ok_move', text: 'Programare mutată', tone: 'ok' })
    await openMove()
    await pickDate(NEXT_DAY)
    expect(dayGets()[dayGets().length - 1]).toBe(`/schedule/day?date=${NEXT_DAY}`)
    expect(rows()[2]).toBe('joi, 24.09 · 09:00 · Dr. Activ Doi')
    expect(yes().disabled).toBe(false)
    fireEvent.click(document.querySelectorAll('dialog .dp-minpick .mp')[6] as HTMLElement)
    fireEvent.click(yes())
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/1/move',
      { date: NEXT_DAY, time: '09:30', doctor: 'd2', was: { date: '2026-09-23', time: '09:00', doctor: 'd2' } }))
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
    const toast = document.querySelector('.toastbox') as HTMLElement
    expect(toast.textContent).toContain('Programare mutată')
    expect(toast.querySelector('a')?.getAttribute('href')).toBe(`/admin/all?date=${NEXT_DAY}`)
  })

  it('занятые минуты и помеха — по канве ВЫБРАННОГО дня, не дня экрана', async () => {
    await openMove({ [NEXT_DAY]: dayWith(NEXT_DAY, [block(5, '09:30', 'Ocupa Ora', { min: 570 })]) })
    await pickDate(NEXT_DAY)
    expect(banners('err')).toEqual(['Medicul are deja o programare la 09:30.'])
    expect(yes().disabled).toBe(true)
    const mins = () => Array.from(document.querySelectorAll('dialog .dp-minpick .mp')) as HTMLButtonElement[]
    expect(mins().every((b) => b.disabled)).toBe(true)
    /* 10:30 свободно: заметка 11:00 стоит в дне экрана, а в выбранном её нет */
    fireEvent.change(document.querySelector('dialog .dp-hourpick select') as HTMLElement, { target: { value: '10:00' } })
    fireEvent.click(mins()[6] as HTMLElement)
    expect(banners('err')).toEqual([])
    expect(yes().disabled).toBe(false)
  })

  it('пока канва дня в пути — кнопка ждёт; не пришла — слова в окне', async () => {
    let answer: (m: ApiResult<DayModel>) => void = () => {}
    await openMove()
    get.mockImplementation((url: string) => (dayIn(url) === NEXT_DAY
      ? new Promise<ApiResult<DayModel>>((res) => { answer = res })
      : Promise.reject(new Error('offline'))))
    fireEvent.change(dateField(), { target: { value: NEXT_DAY } })
    await waitFor(() => expect(document.querySelector('dialog .dlg-form')?.getAttribute('aria-busy')).toBe('true'))
    expect(yes().disabled).toBe(true)
    await act(async () => { answer(ok(dayWith(NEXT_DAY))) })
    await waitFor(() => expect(yes().disabled).toBe(false))

    fireEvent.change(dateField(), { target: { value: '2026-09-25' } })
    await waitFor(() => expect(banners('err')).toEqual(['Programul nu răspunde. Reîncercați.']))
    expect(yes().disabled).toBe(true)
  })

  it('час, которого у врача нет в выбранный день, остаётся выбранным и назван словом', async () => {
    const short = dayWith(NEXT_DAY)
    short.canvas = { ...short.canvas, columns: short.canvas.columns.map((c) => (
      c.id === 'd2' ? { ...c, cells: [false, true, true, false] } : c)) }
    await openMove({ [NEXT_DAY]: short })
    await pickDate(NEXT_DAY)
    const hour = document.querySelector('dialog .dp-hourpick select') as HTMLSelectElement
    expect(hour.value).toBe('09:00')
    expect(banners('err')).toEqual(['Medicul nu are program la ora 09:00.'])
    expect(yes().disabled).toBe(true)
    fireEvent.change(hour, { target: { value: '10:00' } })
    expect(banners('err')).toEqual([])
    expect(yes().disabled).toBe(false)
    expect(Array.from(hour.options).map((o) => o.value)).toEqual(['10:00', '11:00'])
  })

  it('закрытый день клиники и врач без графика — словами, кнопка заперта', async () => {
    const closed = { ...dayWith(NEXT_DAY), canvas: { ...CANVAS, date: NEXT_DAY, empty: true, hours: [], columns: [] } }
    await openMove({ [NEXT_DAY]: closed })
    await pickDate(NEXT_DAY)
    expect(banners('err')).toEqual(['Zi liberă — clinica este închisă'])
    expect(yes().disabled).toBe(true)

    await pickDate('2026-09-25')
    fireEvent.change(document.querySelector('dialog select[aria-label="Medic"]') as HTMLElement,
      { target: { value: 'd4' } })
    expect(rows()[2]).toBe('vineri, 25.09 · 09:00 · Dr. Activ Patru')
    expect(banners('err')).toEqual(['Medicul nu are program în ziua aleasă.'])
    expect(yes().disabled).toBe(true)
  })

  it('прошедший день — предупреждение, перенос не заперт; сегодня и позже — молча', async () => {
    await openMove()
    await pickDate('2026-09-18')
    expect(banners('warn')).toEqual(['Atenție: data aleasă este în trecut.'])
    expect(yes().disabled).toBe(false)
    await pickDate('2026-09-19')
    expect(banners('warn')).toEqual([])
  })

  it('место под слово занято всегда, а слово одно: помеха важнее предупреждения о прошедшем дне', async () => {
    const PAST = '2026-09-18'
    await openMove({ [PAST]: dayWith(PAST, [block(5, '09:00', 'Ocupa Ora', { min: 540 })]) })
    const slot = () => document.querySelector('dialog .mv-say') as HTMLElement
    expect(slot().querySelector('.mv-say-room')?.getAttribute('aria-hidden')).toBe('true')
    expect(slot().querySelectorAll('.banner:not(.mv-say-room)')).toHaveLength(0)
    await pickDate(PAST)
    expect(Array.from(slot().querySelectorAll('.banner:not(.mv-say-room)')).map((b) => b.textContent))
      .toEqual(['Medicul are deja o programare la 09:00.'])
    fireEvent.change(document.querySelector('dialog .dp-hourpick select') as HTMLElement, { target: { value: '10:00' } })
    expect(Array.from(slot().querySelectorAll('.banner:not(.mv-say-room)')).map((b) => b.textContent))
      .toEqual(['Atenție: data aleasă este în trecut.'])
  })

  it('отказ сервера — его словами в окне: окно, день и час остаются, плашки нет', async () => {
    post.mockRejectedValue(new ApiError(
      { kind: 'conflict', code: 'conflict', text: 'Intervalul este deja ocupat la acest medic' }, 'c'))
    await openMove()
    await pickDate(NEXT_DAY)
    fireEvent.click(yes())
    await waitFor(() => expect(banners('err')).toEqual(['Intervalul este deja ocupat la acest medic']))
    expect(document.querySelector('.toastbox')).toBeNull()
    expect(dateField().value).toBe(NEXT_DAY)
    /* день под окном уже другой: его канва спрошена заново */
    await waitFor(() => expect(dayGets().filter((u) => u.includes(`date=${NEXT_DAY}`))).toHaveLength(2))
    /* новый выбор — час, минута, день — снимает слово прежнего отказа */
    fireEvent.click(document.querySelectorAll('dialog .dp-minpick .mp')[3] as HTMLElement)
    expect(banners('err')).toEqual([])
    fireEvent.click(yes())
    await waitFor(() => expect(banners('err')).toEqual(['Intervalul este deja ocupat la acest medic']))
    await pickDate('2026-09-25')
    expect(banners('err')).toEqual([])
  })

  it('на дне врача окно спрашивает ОБЩИЙ день: перенос к другому врачу не вслепую', async () => {
    get.mockImplementation((url: string) => dayOfUrl(url))
    await show({ doctor: 'd2', date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-move')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog .dp-card-move') as HTMLElement)
    await waitFor(() => expect(dayGets()).toContain('/schedule/day?date=2026-09-23'))
  })
})

/* Перенос — по канве, как у панели: мишень — КОЛОНКА, ячейка под курсором
   ищется по координате среди `.gcell[data-h]` (ряды по 40 px со сотого:
   9:00 — 100–140, 10:00 — 140–180, 12:00 у Doi закрыт). */
describe('перетаскивание', () => {
  const dragTo = (dk: string, y: number, id = 1) => {
    fireEvent.dragStart(blk(id))
    dropAt(colOf(dk), 'dragover', y)
    dropAt(colOf(dk), 'drop', y)
  }

  it('закрытый визит не тащится вовсе', async () => {
    await show()
    expect(blk(2).getAttribute('draggable')).toBeNull()
  })

  it('бросок липнет к ближайшему делению в четверть часа', async () => {
    await show()
    dragTo('d2', 141)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    expect(document.querySelectorAll('.mv-rows b')[2]?.textContent)
      .toBe('Dr. Activ Doi · 10:00')
    fireEvent.click(document.querySelector('.mv-no') as HTMLElement)

    dragTo('d2', 161)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    expect(document.querySelectorAll('.mv-rows b')[2]?.textContent)
      .toBe('Dr. Activ Doi · 10:30')
    fireEvent.click(document.querySelector('.mv-no') as HTMLElement)

    /* окно открывается с точной минутой броска — и отмеченной кнопкой минут */
    dragTo('d2', 151)
    await waitFor(() => expect(document.querySelectorAll('.mv-rows b')[2]?.textContent)
      .toBe('Dr. Activ Doi · 10:15'))
  })

  it('диалог говорит, КОГО и ОТКУДА двигают — и к какому врачу', async () => {
    await show()
    dragTo('d3', 101)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    const b = document.querySelectorAll('.mv-rows b')
    expect([b[0]?.textContent, b[1]?.textContent, b[2]?.textContent])
      .toEqual(['Ion Popa', 'Dr. Activ Doi · 09:00', 'Dr. Activ Trei · 09:00'])
  })

  it('БРОСОК НА СВОЁ ЖЕ МЕСТО диалога не открывает и запроса не шлёт', async () => {
    await show()
    dragTo('d2', 101)
    expect(document.querySelector('.mv-rows')).toBeNull()
    expect(post).not.toHaveBeenCalled()
  })

  it('закрытый час не принимает бросок', async () => {
    await show()
    dragTo('d2', 230)
    expect(document.querySelector('.mv-rows')).toBeNull()
  })

  /* На 10:00, а не на 10:30: в 11:00 у Doi заметка стойки, и 10:30–11:30
     с ней пересекается — подтверждение там честно заперто (см. ниже). */
  it('подтверждение шлёт час, врача и дату экрана', async () => {
    post.mockResolvedValue(ok(MODEL))
    await show()
    dragTo('d2', 141)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    fireEvent.click(document.querySelectorAll('.mv-act button')[1] as HTMLElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/1/move',
      { date: '2026-09-23', time: '10:00', doctor: 'd2', was: { date: '2026-09-23', time: '09:00', doctor: 'd2' } }))
  })

  it('заметка стойки занимает свой час: перенос на 10:30 предупреждает и заперт', async () => {
    await show()
    dragTo('d2', 170)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    expect(document.querySelector('.banner.err')?.textContent)
      .toContain('Medicul are deja o programare la 11:00.')
    expect((document.querySelectorAll('.mv-act button')[1] as HTMLButtonElement).disabled)
      .toBe(true)
  })

  it('занятый интервал предупреждает и не даёт подтвердить — по блокам КАНВЫ', async () => {
    const [doi, trei] = CANVAS.columns
    get.mockResolvedValue(ok({
      ...MODEL,
      canvas: { ...CANVAS, columns: [
        { ...doi!, blocks: [...doi!.blocks,
          block(5, '10:00', 'Ocupa Ora', { min: 600, top: 1 })] },
        trei!,
      ] },
    }))
    await show()
    dragTo('d2', 141)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    expect(document.querySelector('.banner.err')?.textContent)
      .toContain('Medicul are deja o programare la 10:00.')
    expect((document.querySelectorAll('.mv-act button')[1] as HTMLButtonElement).disabled)
      .toBe(true)
  })
})

describe('список дня', () => {
  const list = () => Array.from(document.querySelectorAll('table.list tr')).slice(1)
  const cells = (i: number) =>
    Array.from(list()[i]?.querySelectorAll('td') ?? []).map((c) => c.textContent?.trim())

  it('строки — все записи дня, включая заметку, в порядке сервера', async () => {
    await show()
    expect(list()).toHaveLength(3)
    expect(list().map((r) => r.className)).toEqual(['confirmed', 'noshow', 'confirmed'])
    expect(cells(0)?.slice(0, 3)).toEqual(['09:00', 'Ion Popa 41 ani', '069000000'])
  })

  it('комментарий строки — обрезанный сервером, а правится полный в карточке', async () => {
    await show()
    expect(document.querySelector('table.list .dp-cmt')?.textContent)
      .toContain(LONG.slice(0, 80))
    fireEvent.click(document.querySelector('table.list .plink') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog textarea')).toBeTruthy())
    expect((document.querySelector('dialog textarea') as HTMLTextAreaElement).value).toBe(LONG)
  })

  it('плашка статуса — по ВИДУ с учётом звонка, кнопки — по коду', async () => {
    /* «confirmată» даёт звонок из «De confirmat»: код записи остаётся
       `confirmed` (по нему кнопки исхода), а вид и слово — `called`. */
    get.mockResolvedValue(ok({ ...MODEL, list: MODEL.list.map((r) => (r.id === 1
      ? { ...r, status_view: 'called', status_label: 'confirmată' } : r)) }))
    await show()
    const pill = list()[0]?.querySelector('.stat')
    expect(pill?.className).toBe('stat s-called')
    expect(pill?.textContent).toBe('confirmată')
    expect(list()[0]?.className).toBe('confirmed')
  })

  it('метки напоминания и консультации — у своих строк', async () => {
    await show()
    expect(list()[1]?.querySelector('.rem-mark')).toBeTruthy()
    expect(list()[1]?.querySelector('.rec-mark')).toBeTruthy()
    expect(list()[0]?.querySelector('.rem-mark')).toBeNull()
  })

  it('у ЗАМЕТКИ своя кнопка, и по имени её не открыть', async () => {
    await show()
    expect(Array.from(list()[2]?.querySelectorAll('button') ?? [])
      .map((b) => b.textContent?.trim())).toEqual(['Șterge'])
    expect(list()[2]?.querySelector('.plink')).toBeNull()
  })

  it('визит изменили с другого компьютера: слово сервера и свежий день — у экрана дня своего опроса нет', async () => {
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'appt_stale', text: 'Programarea s-a schimbat' }, 'c'))
    await show()
    const before = get.mock.calls.length
    get.mockResolvedValue(ok({ ...MODEL, list: MODEL.list.map((r) => (r.id === 1 ? { ...r, time: '11:40' } : r)) }))
    fireEvent.submit(list()[0]?.querySelector('form.act') as HTMLFormElement)
    await waitFor(() => expect(screen.getByText('Programarea s-a schimbat')).toBeTruthy())
    await waitFor(() => expect(list()[0]?.textContent).toContain('11:40'))
    expect(get.mock.calls.length).toBe(before + 1)
  })

  it('перечитанный день, опоздавший к переходу на другого врача того же дня, его день не подменяет', async () => {
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'appt_stale', text: 'Programarea s-a schimbat' }, 'c'))
    const Day = () => <DayScreen doctor={useParams().dk ?? ''} navigate={() => {}} />
    const { router } = openScreen('/admin/doctor/:dk', '/admin/doctor/d2', <Day />, loadDay)
    await waitFor(() => expect(canvasShown()).toBe(true))
    const named = (name: string) => ({ ...MODEL, list: MODEL.list.map((r) => (r.id === 1 ? { ...r, name } : r)) })
    let late: (v: ApiResult<DayModel>) => void = () => undefined
    get.mockImplementation((url: string) => (String(url).includes('doctor=d3')
      ? Promise.resolve(ok(named('Al treilea')))
      : new Promise<ApiResult<DayModel>>((done) => { late = done })))
    const before = get.mock.calls.length
    fireEvent.submit(list()[0]?.querySelector('form.act') as HTMLFormElement)
    await waitFor(() => expect(get.mock.calls.length).toBe(before + 1))
    await act(async () => { await router.navigate(`/admin/doctor/d3?date=${MODEL.date}`) })
    await waitFor(() => expect(list()[0]?.textContent).toContain('Al treilea'))
    await act(async () => { late(ok(named('Al doilea'))) })
    expect(list()[0]?.textContent).toContain('Al treilea')
  })

  it('кнопка строки шлёт статус этой записи', async () => {
    post.mockResolvedValue(ok(MODEL))
    await show()
    fireEvent.submit(list()[0]?.querySelector('form.act') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status', { to: 'waiting', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
  })

  /* У визита — ОДНА кнопка, следующий шаг (первое действие матрицы сервера), остальное — в «⋯»,
     то же меню, что по правой кнопке: пять цветных кнопок перекрикивали список. */
  it('у визита — следующий шаг и «⋯»; «⋯» открывает меню с ТЕМИ ЖЕ исходами и фишей', async () => {
    post.mockResolvedValue(ok(MODEL))
    await show()
    expect(Array.from(list()[0]?.querySelectorAll('form.act button') ?? [])
      .map((b) => b.textContent?.trim())).toEqual(['A venit'])
    fireEvent.click(list()[0]?.querySelector('.dp-more') as HTMLElement)
    const menu = document.querySelector('.dp-cmenu') as HTMLElement
    expect(Array.from(menu.querySelectorAll('button')).map((b) => b.textContent?.trim()))
      .toEqual(['A venit', 'Finalizat', 'Confirmat', 'Nu răspunde',  // + звонок (`callable`)
        'Mută în altă zi', 'Copiază în altă zi'])  // + лоток «De mutat»
    expect(Array.from(menu.querySelectorAll('a')).map((a) => a.getAttribute('href')))
      .toEqual(['/admin/patient/7/odontograma', '/admin/patient/7'])
    fireEvent.click(Array.from(menu.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === 'Finalizat') as HTMLButtonElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status', { to: 'done', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
  })

  it('у заметки «⋯» нет — её единственная кнопка и так на месте', async () => {
    await show()
    expect(list()[2]?.querySelector('.dp-more')).toBeNull()
  })

  /* Колонки «Sursă» нет: запись бота (`source: 'bot'`) в строке источником не подписывается. */
  it('колонки «Sursă» нет — ни в шапке, ни в строках', async () => {
    await show()
    const head = Array.from(document.querySelectorAll('table.list th')).map((th) => th.textContent)
    expect(head).not.toContain('Sursă')
    expect(head).toHaveLength(7)
    expect(cells(0)).toHaveLength(7)
    expect(cells(2)?.join('|')).not.toContain('notiță')
  })

  it('возврат неявки спрашивает подтверждение записи, а не заметки', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await show()
    fireEvent.submit(list()[1]?.querySelector('form.act') as HTMLFormElement)
    expect(ask).toHaveBeenCalledWith('Redeschideți programarea (înapoi la «confirmată»)?')
    expect(post).not.toHaveBeenCalled()
  })

  it('фильтр плитки: спрашивается у сервера и называет себя', async () => {
    get.mockResolvedValue(ok({
      ...MODEL, list: [MODEL.list[1]!],
      filter: { key: 'noshow', label: 'neprezentări', count: 1 },
    }))
    await show({ f: 'noshow' })
    expect(get).toHaveBeenCalledWith('/schedule/day?f=noshow', expect.anything())
    expect(document.querySelector('.banner.ok')?.textContent)
      .toContain('neprezentări')
    expect(list()).toHaveLength(1)
    // отфильтрованный список стоит НАД сеткой
    expect(document.querySelectorAll('h2')[0]?.textContent).toContain('neprezentări')
    const all = Array.from(document.querySelectorAll('table'))
    expect(all[0]?.className).toBe('list')
  })

  it('«arată tot» снимает отбор и перезапрашивает день', async () => {
    get.mockResolvedValue(ok({
      ...MODEL, list: [MODEL.list[1]!],
      filter: { key: 'noshow', label: 'neprezentări', count: 1 },
    }))
    const { router } = await show({ f: 'noshow' })
    get.mockResolvedValue(ok(MODEL))
    fireEvent.click(document.querySelector('.banner.ok a') as HTMLElement)
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      '/schedule/day?date=2026-09-23', expect.anything()))
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-23'))
  })

  it('Excel — ссылка этого дня, и только у общего журнала', async () => {
    await show()
    expect(document.querySelector('a[href*="export.xlsx"]')?.getAttribute('href'))
      .toBe('/admin/export.xlsx?from=2026-09-23&to=2026-09-23')
    expect(excel().getAttribute('href')).toBe('/admin/export.xlsx?from=2026-09-23&to=2026-09-23')
    expect(excel().getAttribute('aria-label')).toBe('Excel')
    cleanup()
    /* у дня врача выгрузки нет, но место кнопки занято: выбор врача не уезжает */
    await show({ doctor: 'd2' })
    expect(document.querySelector('a[href*="export.xlsx"]')).toBeNull()
    expect((excel() as HTMLButtonElement).disabled).toBe(true)
    expect(excel().title).toBe('Excel — doar la «Toți medicii»')
  })

  it('из сети: кнопка Excel говорит слова сервера, журнал файлом только на ПК программы', async () => {
    const text = 'Această acțiune se face doar pe calculatorul principal al clinicii'
    get.mockResolvedValue(ok({ ...MODEL, remote: { code: 'only_local', tone: 'warn', text } }))
    await show()
    expect(document.querySelector('a[href*="export.xlsx"]')).toBeNull()
    expect(excel().title).toBe(text)
    expect(document.querySelector('.banner')).toBeNull()
    fireEvent.click(excel())
    expect(document.querySelector('.banner.warn')?.textContent).toContain(text)
  })
})

/* День, отбор и врач живут в АДРЕСЕ, им владеет роутер; своей копии у экрана нет, поэтому F5
   на любом записанном им адресе открывает тот же день с тем же отбором. */
describe('адрес дня', () => {
  const FILTERED = ok({
    ...MODEL, list: [MODEL.list[0]!],
    filter: { key: 'noshow', label: 'neprezentări', count: 1 },
  })
  const nav = (i: number) => fireEvent.click(navLink(i))

  it('шапка — одна строка: дата, стрелки, «Azi», сводка, врач, вид, Excel, «Ecran complet»; подзаголовка под ней нет', async () => {
    await show({ date: '2026-09-23' })
    const row = document.querySelector('.dp-react-root > .nav') as HTMLElement
    expect(document.querySelector('.dp-react-root > .sub')).toBeNull()
    expect(Array.from(row.children).map((e) => e.className || e.textContent))
      .toEqual(['dp-daysub-date', 'dp-ibtn', 'dp-ibtn', 'Azi', 'dp-dh-sum', 'dp-dh-r'])
    expect(Array.from(row.querySelectorAll('.dp-dh-r > *')).map((e) => e.className)).toEqual(['dp-med', 'dp-seg', 'dp-ibtn', 'dp-ibtn dp-fs-in'])
    /* врача называет кнопка выбора, а не сводка */
    cleanup()
    await show({ doctor: 'd2' })
    expect((document.querySelector('.dp-dh-r .dp-med-m') as HTMLElement).title).toBe('Dr. Activ Doi')
    expect(document.querySelector('.dp-dh-sum')?.textContent).not.toContain('Dr.')
  })

  it('месяц даты сокращён, слова — сервера', () => {
    const months = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august',
      'septembrie', 'octombrie', 'noiembrie', 'decembrie']
    expect(months.map((m) => shortDay(`Sâmbătă, 8 ${m} 2026`).split(' ')[2]))
      .toEqual(['ian.', 'feb.', 'mar.', 'apr.', 'mai', 'iun.', 'iul.', 'aug.', 'sept.', 'oct.', 'nov.', 'dec.'])
    expect(shortDay('Sâmbătă, 8 mai 2026')).toBe('Sâmbătă, 8 mai 2026')
  })

  it('шапка: дата словами и сводка, стрелки на день с датой в подсказке, «Azi»', async () => {
    await show({ date: '2026-09-23' })
    expect(dayLabel()).toBe('Miercuri, 23 sept. 2026')
    expect((document.querySelector('.dp-dh-sum') as HTMLElement).title).toMatch(/^\d+ programări · \d+% ocupare$/)
    const hrefs = [PREV, NEXT, AZI].map((i) => navLink(i).getAttribute('href'))
    expect(hrefs).toEqual(['/admin/all?date=2026-09-22', '/admin/all?date=2026-09-24', '/admin/all'])
    expect([navLink(PREV).title, navLink(NEXT).title]).toEqual(['Ziua precedentă · 22.09', 'Ziua următoare · 24.09'])
    expect(document.querySelector('.dp-dh-r .dp-med-m')?.textContent).toBe('Toți medicii2')
  })

  /* Неделя — вкладка этого же раздела, рядом с днём. */
  it('«Zi / Săptămâna»: день выделен, неделя — этого же дня', async () => {
    await show({ date: '2026-09-23' })
    expect(navLink(DAY).textContent).toBe('Zi')
    expect(navLink(DAY).className).toBe('on')
    expect(navLink(WEEK).textContent).toBe('Săptămâna')
    expect(navLink(WEEK).getAttribute('href')).toBe('/admin/week?date=2026-09-23')
  })

  it('«›» у дня врача с отбором: врач в пути и отбор остаются; F5 — тот же запрос', async () => {
    get.mockResolvedValue(FILTERED)
    const { router } = await show({ doctor: 'd2', date: '2026-09-23', f: 'noshow' })
    nav(NEXT)
    await waitFor(() => expect(addr(router)).toBe('/admin/doctor/d2?date=2026-09-24&f=noshow'))
    expect(get.mock.lastCall?.[0]).toBe('/schedule/day?date=2026-09-24&doctor=d2&f=noshow')
    await reloadParity(router)
  })



  it('открытие по адресу: день и отбор загрузчик берёт из адреса', async () => {
    await open('/admin/all?date=2026-09-20&f=noshow')
    expect(get).toHaveBeenCalledWith('/schedule/day?date=2026-09-20&f=noshow', expect.anything())
  })

  /* `doctor` в адресе общего журнала — предвыбор формы, а у `/api/schedule/day` он значит «день
     одного врача»: переслать query как есть — и откроется чужая сетка. */
  it('предвыбор формы в адресе не делает общий журнал днём врача', async () => {
    await open('/admin/all?date=2026-09-23&doctor=d2&time_pre=10:00&msg=ok_add')
    expect(get).toHaveBeenCalledTimes(1)
    expect(get).toHaveBeenCalledWith('/schedule/day?date=2026-09-23', expect.anything())
  })

  it('день назад: адрес — день и отбор, без хвоста; F5 — тот же запрос', async () => {
    get.mockResolvedValue(FILTERED)
    const { router } = await open('/admin/all?date=2026-09-23&f=noshow&msg=ok_add')
    nav(PREV)
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-22&f=noshow'))
    expect(get.mock.lastCall?.[0]).toBe('/schedule/day?date=2026-09-22&f=noshow')
    await reloadParity(router)
  })

  it('день вперёд у дня врача: врач остаётся в пути; F5 — тот же запрос', async () => {
    const { router } = await show({ doctor: 'd2', date: '2026-09-23' })
    nav(NEXT)
    await waitFor(() => expect(addr(router)).toBe('/admin/doctor/d2?date=2026-09-24'))
    expect(get.mock.lastCall?.[0]).toBe('/schedule/day?date=2026-09-24&doctor=d2')
    await reloadParity(router)
  })

  it('«Azi»: адрес без даты, отбор остаётся; F5 — тот же запрос', async () => {
    get.mockResolvedValue(FILTERED)
    const { router } = await show({ date: '2026-09-20', f: 'noshow' })
    nav(AZI)
    await waitFor(() => expect(addr(router)).toBe('/admin/all?f=noshow'))
    expect(get.mock.lastCall?.[0]).toBe('/schedule/day?f=noshow')
    await reloadParity(router)
  })

  it('«arată tot»: F5 — тот же запрос', async () => {
    get.mockResolvedValue(FILTERED)
    const { router } = await show({ date: '2026-09-23', f: 'noshow' })
    get.mockResolvedValue(ok(MODEL))
    fireEvent.click(document.querySelector('.banner.ok a') as HTMLElement)
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-23'))
    await reloadParity(router)
  })

  /* Отбор — эхо сервера: чужой ключ он не признаёт (`filter: null`), и дальше
     — ни в адрес, ни в действия — такой ключ не уходит. */
  it('чужой отбор из адреса не переезжает ни в адрес, ни в действие', async () => {
    post.mockResolvedValue(ok(MODEL))
    const { router } = await open('/admin/all?date=2026-09-23&f=bogus')
    fireEvent.submit(document.querySelector('table.list form.act') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?date=2026-09-23', { to: 'waiting', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
    nav(PREV)
    await waitFor(() => expect(addr(router)).toBe('/admin/all?date=2026-09-22'))
  })

  it('признанный отбор уходит в действие', async () => {
    get.mockResolvedValue(FILTERED)
    post.mockResolvedValue(FILTERED)
    await show({ f: 'noshow' })
    fireEvent.submit(document.querySelector('table.list form.act') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?f=noshow', { to: 'waiting', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
  })

  /* Своя копия даты, засеянная первой загрузкой, слала бы действие в день,
     которого на экране давно нет. */
  it('после перехода действие шлёт день АДРЕСА', async () => {
    get.mockImplementation(dayOfUrl)
    post.mockResolvedValue(ok(MODEL))
    const { router } = await show({ date: '2026-09-23' })
    nav(PREV)
    /* Ждать новый день на ЭКРАНЕ, а не в роутере (см. `addr`): форма
       прежней отрисовки несёт прежний день, и действие ушло бы в 23-е. */
    await waitFor(() => expect(dayLabel()).toBe('Zi 2026-09-22'))
    expect(addr(router)).toBe('/admin/all?date=2026-09-22')
    fireEvent.submit(document.querySelector('table.list form.act') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?date=2026-09-22', { to: 'waiting', was: { date: '2026-09-22', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
  })

  it('пока новый день грузится, на экране прежний, а не загрузка', async () => {
    const { router } = await show({ date: '2026-09-23' })
    get.mockReturnValueOnce(new Promise(() => {}))
    nav(NEXT)
    await waitFor(() => expect(router.state.navigation.state).toBe('loading'))
    expect(document.querySelector('[aria-busy="true"]')).toBeNull()
    expect(canvasShown()).toBe(true)
    expect(dayLabel()).toBe('Miercuri, 23 sept. 2026')
  })
})

/* Смена процедуры у стоящей записи (вторая услуга в одну запись не делается): можно ли — флаг
   сервера на карточке, список окно спрашивает само; ответ — свежий день, отказ — словом В ОКНЕ. */
describe('карточка визита: смена процедуры', () => {
  const OPTS = { service_id: 'consult', options: [{ id: 'consult', label: 'Consultație' },
    { id: 'pain', label: 'Durere acută' }] }
  const pick = () => document.querySelector('dialog select[aria-label="Procedura"]') as
    HTMLSelectElement | null
  const pen = () => document.querySelector('dialog button[aria-label="Schimbă procedura"]') as
    HTMLButtonElement | null
  const svcForm = () => document.querySelector('dialog form.dp-card-svc') as HTMLFormElement
  beforeEach(() => {
    get.mockImplementation(async (url: string) =>
      (url.includes('/service') ? ok(OPTS) : ok(MODEL)))
  })

  it('у активного визита — услуги врача с сервера; у закрытого не спрашивает вовсе', async () => {
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    /* список окно спрашивает при открытии, а на экран его выводит карандаш */
    await waitFor(() => expect(pen()).toBeTruthy())
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/service', expect.anything())
    expect(pick()).toBeNull()
    fireEvent.click(pen() as HTMLButtonElement)
    expect(Array.from(pick()?.options ?? []).map((o) => o.textContent))
      .toEqual(['Consultație', 'Durere acută'])
    fireEvent.click(document.querySelector('dialog .dlg-head button') as HTMLButtonElement)
    get.mockClear()
    fireEvent.click(blk(2))
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(pen()).toBeNull()
    expect(pick()).toBeNull()
    expect(get).not.toHaveBeenCalled()
  })

  it('выбор уходит ключом услуги в день экрана, окно закрывается, день — из ответа', async () => {
    const after = { ...MODEL, cards: { ...MODEL.cards,
      1: { ...MODEL.cards[1]!, service: 'Durere acută', service_id: 'pain' } } }
    post.mockResolvedValue({ ...ok(after), code: 'ok_svc', text: 'Procedura a fost schimbată' })
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    fireEvent.change(pick() as HTMLSelectElement, { target: { value: 'pain' } })
    fireEvent.submit(svcForm())
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/service?date=2026-09-23', { service_id: 'pain' }))
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
    expect(document.querySelector('.toastbox')?.textContent).toContain('Procedura a fost schimbată')
    /* день не перечитывался: один GET дня (и GET списка окна) */
    expect(get.mock.calls.map((c) => String(c[0])).filter((u) => u.startsWith('/schedule/day')))
      .toHaveLength(1)
  })

  it('отказ сервера — словом в окне, окно и выбор остаются', async () => {
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'conflict',
      text: 'Intervalul este deja ocupat la acest medic' },
      'Intervalul este deja ocupat la acest medic'))
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    fireEvent.change(pick() as HTMLSelectElement, { target: { value: 'pain' } })
    fireEvent.submit(svcForm())
    await waitFor(() => expect(svcForm().querySelector('.banner.err')?.textContent)
      .toBe('Intervalul este deja ocupat la acest medic'))
    expect(document.querySelector('dialog[open]')).toBeTruthy()
    expect(pick()?.value).toBe('pain')
  })
})

/* Длительность визита руками: карандаш у минут в окне визита — тем же флагом и ответом
   `GET …/service`, что процедура; ответ — свежий день; окно записи шлёт `duration` только тронутым. */
describe('длительность визита', () => {
  const OPTS = { service_id: 'consult', options: [{ id: 'consult', label: 'Consultație', dur: 15 }],
    dur: 15, dur_set: false, durations: [15, 30, 45, 60] }
  const withDur = { ...MODEL, cards: { ...MODEL.cards, 1: { ...MODEL.cards[1]!, dur: 15 } },
    form: { ...MODEL.form!, durations: [15, 30, 45, 60],
      services: MODEL.form!.services.map((x) => ({ ...x, dur: 15 })) } }
  const durPen = () => document.querySelector('dialog button[aria-label="Schimbă durata"]') as
    HTMLButtonElement | null
  const durForm = () => document.querySelector('dialog form.dp-card-dur') as HTMLFormElement

  it('окно визита: 15 → 30 уходит числом в день экрана, окно закрывается', async () => {
    get.mockImplementation(async (url: string) =>
      (url.includes('/service') ? ok(OPTS) : ok(withDur)))
    post.mockResolvedValue({ ...ok(withDur), code: 'ok_dur', text: 'Durata programării a fost schimbată' })
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(durPen()).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-facts')?.textContent).toContain('15 min')
    fireEvent.click(durPen() as HTMLButtonElement)
    fireEvent.change(durForm().querySelector('select') as HTMLSelectElement, { target: { value: '30' } })
    fireEvent.submit(durForm())
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/duration?date=2026-09-23', { minutes: 30 }))
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
    expect(document.querySelector('.toastbox')?.textContent).toContain('Durata programării a fost schimbată')
  })

  it('окно записи: тронутая «Durată» уходит в теле, нетронутая — нет', async () => {
    get.mockImplementation(async () => ok(withDur))
    post.mockResolvedValue(ok(withDur))
    const addForm = () => document.querySelector('dialog form.dp-addform') as HTMLFormElement
    const field = (ph: string) => addForm().querySelector(`input[placeholder="${ph}"]`) as HTMLInputElement
    const fillAndSend = async () => {
      fireEvent.change(field('Nume, telefon sau nr. fișei'), { target: { value: 'Durata Test' } })
      fireEvent.change(field('Telefon'), { target: { value: '069123456' } })
      fireEvent.submit(addForm())
      await waitFor(() => expect(post).toHaveBeenCalled())
    }
    await open('/admin/all?date=2026-09-23#addform')
    const dur = addForm().querySelector('select[aria-label="Durată"]') as HTMLSelectElement
    expect(dur.value).toBe('15')
    await fillAndSend()
    expect((post.mock.calls[0] as unknown[])[1]).not.toHaveProperty('duration')
    cleanup()
    post.mockClear()
    await open('/admin/all?date=2026-09-23#addform')
    fireEvent.change(addForm().querySelector('select[aria-label="Durată"]') as HTMLSelectElement,
      { target: { value: '30' } })
    await fillAndSend()
    expect((post.mock.calls[0] as unknown[])[1]).toMatchObject({ duration: 30 })
  })
})

/* Права врача: учётка `medic` без привязки к врачу получает пустой
   день и подсказку сервера — состоянием в потоке, не плашкой. */
describe('права врача: подсказка учётки без врача', () => {
  const NOTICE = { code: 'no_doctor_link', tone: 'warn', text: 'Contul nu e legat de un medic' }
  const EMPTY: DayModel = {
    ...MODEL, doctors: [], hours: [], form: null, list: [], cards: {},
    canvas: { ...CANVAS, columns: [] }, notice: NOTICE,
  }

  it('notice сервера печатается словами сервера и тоном warn', async () => {
    get.mockResolvedValue(ok(EMPTY))
    openScreen('/admin/all', '/admin/all?date=2026-09-23', <DayScreen navigate={() => {}} />, loadDay)
    const n = await screen.findByText('Contul nu e legat de un medic')
    expect(n.className).toBe('banner warn')
    expect(n.getAttribute('data-code')).toBe('no_doctor_link')
    /* формы нет — окна записи нет, даже с якорем в адресе */
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('без notice строки нет', async () => {
    openScreen('/admin/all', '/admin/all?date=2026-09-23', <DayScreen navigate={() => {}} />, loadDay)
    await screen.findAllByText('Ion Popa')
    expect(document.querySelector('.banner.warn')).toBeNull()
  })
})

/* Окно визита после «Finalizat» не
   закрывается и предлагает следующий визит; у будущей записи — чип
   «Copiază pentru WhatsApp». Данные блока, место и текст окно спрашивает само. */
describe('окно визита: остаётся после «Finalizat», следующий визит, WhatsApp', () => {
  const REOPEN = { to: 'confirmed', cls: 'b-reopen', label: 'Redeschide', confirm: '' }
  const DONE_DAY: DayModel = {
    ...MODEL,
    cards: { ...MODEL.cards, 1: { ...MODEL.cards[1]!, status: 'done', callable: false, service_edit: false } },
    actions: { ...MODEL.actions, done: [REOPEN] },
  }
  const NEXT = {
    doctor: { dk: 'd2', name: 'Dr. Activ Doi' }, dur: 60, service: 'consult',
    person: { id: 7, name: 'Ion Popa', phone: '069000000', year: '1985', file_no: '', last: '23.09.2026' },
    targets: [{ weeks: 1, date: '2026-09-30', label: 'mi 30.09' }, { weeks: 2, date: '2026-10-07', label: 'mi 07.10' },
      { weeks: 4, date: '2026-10-21', label: 'mi 21.10' }],
    booked: null, blocked: null,
  }
  const PLACE = { date: '2026-09-30', time: '10:00', found: true, shifted: false,
    note: [{ t: 'Următoarea vizită, peste o săptămână după cea din 23.09.2026. ', b: false },
      { t: 'miercuri, 30 septembrie', b: true }, { t: ' — primul loc liber la Dr. Activ Doi: ', b: false },
      { t: '10:00', b: true }, { t: '.', b: false }] }
  const WA = { text: 'Bună ziua! Vă așteptăm la Clinica Test miercuri, 23 septembrie, la ora 09:00.', lang: 'ro' }
  const quiet = <T,>(data: T): ApiResult<T> => ({ data, code: '', text: '', tone: 'ok' })
  const net = () => get.mockImplementation((url: string) => {
    if (url.includes('/next/place')) return Promise.resolve(quiet(PLACE))
    if (url.endsWith('/next')) return Promise.resolve(quiet(NEXT))
    if (url.endsWith('/wa')) return Promise.resolve(quiet(WA))
    return dayOfUrl(url)
  })
  const inCard = (word: string) => Array.from(document.querySelectorAll('dialog button'))
    .find((b) => b.textContent?.trim().startsWith(word)) as HTMLButtonElement

  it('«Finalizat» в окне: окно остаётся с зелёной строкой и блоком; кнопка недели открывает окно записи с пациентом', async () => {
    net()
    post.mockImplementation((url: string) => Promise.resolve(
      url.includes('/status') ? quiet(DONE_DAY) : ok(DONE_DAY)))
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
    fireEvent.click(inCard('Finalizat'))
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/schedule/appointments/1/status?date=2026-09-23', { to: 'done', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } }))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-done')?.textContent?.trim())
      .toBe('Vizită finalizată.'))
    expect(document.querySelector('dialog[open] .dlg-head span')?.textContent).toBe('09:00 — Ion Popa')
    await waitFor(() => expect(inCard('1 săptămână')).toBeTruthy())
    expect(Array.from(document.querySelectorAll('dialog .dp-card-next, dialog .dp-card-step')).map((b) => b.textContent?.trim()))
      .toEqual(['Redeschide'])

    fireEvent.click(inCard('1 săptămână'))
    await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).not.toBeNull())
    /* окно визита закрыто, на экране одно окно — записи */
    expect(document.querySelector('dialog .dp-card-side')).toBeNull()
    expect(document.querySelector('dialog.dp-adddlg .dlg-head span')?.textContent?.trim()).toBe('Următoarea programare')
    expect((document.querySelector('dialog.dp-adddlg input[type="date"]') as HTMLInputElement).value).toBe('2026-09-30')
    expect(document.querySelector('dialog.dp-adddlg .dp-addnote')?.textContent).toContain('miercuri, 30 septembrie')
    fireEvent.submit(document.querySelector('dialog.dp-adddlg form') as HTMLFormElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments?date=2026-09-23',
      expect.objectContaining({ date: '2026-09-30', time: '10:00', doctor: 'd2', service: 'consult', pid: 7 })))
    await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).toBeNull())
    /* запись легла на другой день — плашка ведёт туда */
    expect(document.querySelector('.toastbox a')?.getAttribute('href')).toBe('/admin/all?date=2026-09-30')
  })

  it('прочий исход («A venit») окно закрывает', async () => {
    net()
    post.mockResolvedValue(quiet(MODEL))
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(inCard('A venit')).toBeTruthy())
    fireEvent.click(inCard('A venit'))
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    expect(post).toHaveBeenCalledWith('/schedule/appointments/1/status?date=2026-09-23', { to: 'waiting', was: { date: '2026-09-23', time: '09:00', doctor: 'd2', status: 'confirmed' } })
  })

  it('будущая запись с пациентом: чип «Copiază pentru WhatsApp» рядом с «Mută», текст спрошен при открытии', async () => {
    net()
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect((document.querySelector('dialog .dp-card-wa') as HTMLButtonElement)?.disabled).toBe(false))
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/wa', expect.anything())
    expect(Array.from(document.querySelectorAll('dialog .dp-card-acts > *')).map((x) => x.className.split(' ').pop()))
      .toEqual(['dp-card-add', 'dp-card-link', 'dp-card-link', 'dp-card-wa', 'dp-card-talon', 'dp-card-pair'])
    /* у закрытой записи (`callable` снят) чипа нет и текст не спрашивается */
    fireEvent.click(document.querySelector('dialog[open] .dlg-head button') as HTMLElement)
    get.mockClear()
    net()
    const row = Array.from(document.querySelectorAll('.dp-dl tbody tr, table.list tbody tr'))
      .find((r) => r.textContent?.includes('Maria Rusu'))
    fireEvent.click(row?.querySelector('.plink') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog[open] .dlg-head span')?.textContent).toContain('Maria Rusu'))
    expect(document.querySelector('dialog .dp-card-wa')).toBeNull()
    expect(get.mock.calls.some(([u]) => String(u).endsWith('/wa'))).toBe(false)
  })
  /** Окно визита по кадрам DOM от этой минуты до ухода из дерева: есть ли блок следующего визита и
   *  кнопка «Finalizat», открыто ли. Уход с движением: окно держится ещё ступень закрытым. */
  function watchCard(): () => { nx: boolean; fin: boolean; open: boolean }[] {
    const d = Array.from(document.querySelectorAll('dialog')).find((x) => !x.classList.contains('dp-adddlg'))!
    const seen: { nx: boolean; fin: boolean; open: boolean }[] = []
    const look = () => seen.push({
      nx: !!d.querySelector('.dp-card-nx'),
      fin: Array.from(d.querySelectorAll('button')).some((b) => b.textContent?.trim() === 'Finalizat'),
      open: d.hasAttribute('open'),
    })
    const mo = new MutationObserver(look)
    mo.observe(d, { subtree: true, childList: true, attributes: true, characterData: true })
    look()
    return () => { mo.disconnect(); return seen }
  }

  /* Уходящее окно рисовалось снимком открытия: после «Finalizat» оно жило дальше, и при закрытии
     за кадр до затухания теряло блок, получало «Finalizat» и садилось по высоте. */
  it('с движением: «1 săptămână» — уходящее окно визита до конца с блоком, без «Finalizat»', async () => {
    allowMotion()
    try {
      net()
      post.mockImplementation((url: string) => Promise.resolve(
        url.includes('/status') ? quiet(DONE_DAY) : ok(DONE_DAY)))
      await show({ date: '2026-09-23' })
      fireEvent.click(blk(1))
      await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
      fireEvent.click(inCard('Finalizat'))
      await waitFor(() => expect(inCard('1 săptămână')).toBeTruthy())
      const seen = watchCard()
      fireEvent.click(inCard('1 săptămână'))
      await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).not.toBeNull())
      await waitFor(() => expect(Array.from(document.querySelectorAll('dialog'))
        .filter((x) => !x.classList.contains('dp-adddlg'))).toHaveLength(0))
      const frames = seen()
      expect(frames.some((f) => !f.open)).toBe(true)
      expect(frames.filter((f) => !f.nx || f.fin)).toEqual([])
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('с движением: «Finalizat», потом крестик — уходящее окно с блоком, без «Finalizat»', async () => {
    allowMotion()
    try {
      net()
      post.mockImplementation((url: string) => Promise.resolve(
        url.includes('/status') ? quiet(DONE_DAY) : ok(DONE_DAY)))
      await show({ date: '2026-09-23' })
      fireEvent.click(blk(1))
      await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
      fireEvent.click(inCard('Finalizat'))
      await waitFor(() => expect(inCard('1 săptămână')).toBeTruthy())
      const seen = watchCard()
      fireEvent.click(document.querySelector('dialog[open] .dlg-head button') as HTMLElement)
      await waitFor(() => expect(document.querySelectorAll('dialog')).toHaveLength(0))
      const frames = seen()
      expect(frames.some((f) => !f.open)).toBe(true)
      expect(frames.filter((f) => !f.nx || f.fin)).toEqual([])
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

/* Лоток «De mutat» на дне журнала: три двери внутрь, бросок карточки наружу. Сеть — день и состояние визитов
   лотка; сам лоток — память компьютера. */
describe('лоток «De mutat»', () => {
  const HELD = { id: 55, copy: false, date: '2026-09-22', min: 600, dur: 30, dk: 'd2', doctor: 'Dr. Activ Doi',
    nm: 'Rusu Maria', service: 'Consultație', sid: 'consult', comment: '', pid: 8, bar: 'var(--green)', at: 1 }
  const ONE = { id: 1, date: '2026-09-23', min: 540, dur: 60, dk: 'd2', doctor: 'Dr. Activ Doi', name: 'Ion Popa',
    service: 'Consultație', service_id: 'consult', svc_ok: true, comment: LONG, pid: 7, movable: true,
    bar: 'var(--green)' }
  /* услуга вне списка окна записи — та, которую дверь записи не возьмёт */
  const nowOf = (i: typeof HELD) => ({ id: i.id, date: i.date, min: i.min, dur: i.dur, dk: i.dk, doctor: i.doctor,
    name: i.nm, service: i.service, service_id: i.sid, svc_ok: i.sid === 'consult', comment: i.comment, pid: i.pid,
    movable: true, bar: i.bar })
  /* сервер называет визиты лотка; `gone` — тех, которых больше нет; `locked` — слово закрытой записи */
  const net = (items: unknown[], gone: number[] = [], locked = '') => get.mockImplementation((url: string) => (
    url.startsWith('/schedule/tray') ? Promise.resolve({ data: { items, gone, locked } }) : dayOfUrl(url)))
  const refs = (items: { id: number; copy: boolean; at: number }[]) => items.map(({ id, copy, at }) => ({ id, copy, at }))
  const seed = (items: (typeof HELD)[]) => {
    localStorage.setItem('dp_tray', JSON.stringify(refs(items)))
    localStorage.setItem('dp_tray_open', '1')
    net(items.map(nowOf))
  }
  const stored = () => JSON.parse(localStorage.getItem('dp_tray') ?? '[]') as (typeof HELD)[]
  const cards = () => Array.from(document.querySelectorAll<HTMLElement>('.dp-tray-card'))
  const chip = () => document.querySelector<HTMLElement>('.dp-tray-chip')
  const menuBtn = (text: string) => Array.from(document.querySelectorAll<HTMLElement>('.dp-cmenu button'))
    .find((x) => x.textContent?.trim() === text) as HTMLElement
  const yes = () => document.querySelector('dialog .mv-act button:last-child') as HTMLButtonElement
  const carry = async (y: number) => {
    await waitFor(() => expect(cards()).toHaveLength(1))
    fireEvent.dragStart(cards()[0] as HTMLElement)
    dropAt(colOf('d2'), 'dragover', y)
    dropAt(colOf('d2'), 'drop', y)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
  }
  const posted = (part: string) => post.mock.calls.filter((c) => String(c[0]).includes(part))

  beforeEach(() => { localStorage.removeItem('dp_tray'); localStorage.removeItem('dp_tray_open') })
  afterEach(() => { localStorage.removeItem('dp_tray'); localStorage.removeItem('dp_tray_open') })

  it('пустой лоток: ни полки, ни кнопки, ни запроса о нём', async () => {
    await show({ date: '2026-09-23' })
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(document.querySelector('.dp-tray-chip')).toBeNull()
    expect(get.mock.calls.some((c) => String(c[0]).includes('/schedule/tray'))).toBe(false)
  })

  it('«Mută în altă zi» из меню: плитка бледнеет на своём времени, визит на полке; дописанное в меню уходит комментарием и у карточки не переспрашивается', async () => {
    net([{ ...ONE, comment: 'după 10 ianuarie' }])
    post.mockResolvedValue(ok(MODEL))
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    const wish = document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement
    expect(wish.value).toBe(LONG)
    fireEvent.change(wish, { target: { value: 'după 10 ianuarie' } })
    fireEvent.click(menuBtn('Mută în altă zi'))
    await waitFor(() => expect(blk(1).hasAttribute('data-tray')).toBe(true))
    /* полка сама не встаёт: визит — под кнопкой с числом */
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(chip()?.querySelector('b')?.textContent).toBe('1')
    /* в памяти компьютера — номер визита, без имени и комментария */
    expect(Object.keys(stored()[0]!).sort()).toEqual(['at', 'copy', 'id'])
    expect(stored()[0]).toMatchObject({ id: 1, copy: false })
    expect(localStorage.getItem('dp_tray')).not.toMatch(/Popa|ianuarie/)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/1/comment?date=2026-09-23',
      { comment: 'după 10 ianuarie', was: LONG }))
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    /* визит никуда не переехал: на сервер ушёл только комментарий */
    expect(posted('/move')).toHaveLength(0)
    expect(blk(1).getAttribute('draggable')).toBe('true')
    fireEvent.click(chip()!)
    expect(cards().map((c) => c.querySelector('b')?.textContent)).toEqual(['Ion Popa'])
  })

  it('«Mută în altă zi» в окне визита: окно закрывается, у кнопки лотка открыто поле с прежним комментарием, полка свёрнута', async () => {
    net([ONE])
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(1))
    await waitFor(() => expect(document.querySelector('dialog .dp-card-tray')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog .dp-card-tray') as HTMLElement)
    await waitFor(() => expect(blk(1).hasAttribute('data-tray')).toBe(true))
    expect((document.querySelector('.dp-tray-when textarea') as HTMLTextAreaElement).value).toBe(LONG)
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(chip()?.classList.contains('new')).toBe(true)
    expect(post).not.toHaveBeenCalled()
  })

  it('«Copiază în altă zi»: на полке копия, плитка оригинала не бледнеет', async () => {
    net([ONE])
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.click(menuBtn('Copiază în altă zi'))
    await waitFor(() => expect(chip()?.querySelector('b')?.textContent).toBe('1'))
    fireEvent.click(chip()!)
    expect(cards()).toHaveLength(1)
    expect(cards()[0]?.querySelector('.cp')?.textContent).toBe('copie')
    expect(stored()[0]).toMatchObject({ id: 1, copy: true })
    expect(blk(1).hasAttribute('data-tray')).toBe(false)
    expect(document.querySelector('.dp-tray-when')).toBeNull()
  })

  it('плитку бросили на кнопку «De mutat»: она видна и при пустом лотке; визит в лотке, полка свёрнута, на сервер ничего не ушло', async () => {
    net([ONE])
    await show({ date: '2026-09-23' })
    expect(chip()).toBeNull()
    fireEvent.dragStart(blk(1))
    await waitFor(() => expect(chip()?.classList.contains('aim')).toBe(true))
    expect(document.querySelector('.dp-tray')).toBeNull()
    fireEvent.drop(chip()!)
    await waitFor(() => expect(blk(1).hasAttribute('data-tray')).toBe(true))
    expect(chip()?.classList.contains('aim')).toBe(false)
    expect(chip()?.querySelector('b')?.textContent).toBe('1')
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(document.querySelector('.dp-tray-when textarea')).toBeTruthy()
    expect(post).not.toHaveBeenCalled()
    expect(document.querySelector('.mv-rows')).toBeNull()
  })

  it('плитка в руке — сетка свободна до самого низа: полки нет, бросок в последний час — перенос, а не лоток', async () => {
    net([ONE])
    await show({ date: '2026-09-23' })
    fireEvent.dragStart(blk(1))
    await waitFor(() => expect(chip()?.classList.contains('aim')).toBe(true))
    expect(document.querySelector('.dp-tray')).toBeNull()
    /* последний открытый час сетки, вторая его половина */
    const last = 100 + (HOURS.length - 1) * 40 + 21
    dropAt(colOf('d3'), 'dragover', last)
    dropAt(colOf('d3'), 'drop', last)
    await waitFor(() => expect(document.querySelector('.mv-rows')).toBeTruthy())
    expect(Array.from(document.querySelectorAll('.mv-rows b')).map((x) => x.textContent).join(' ')).toContain('12:')
    expect(localStorage.getItem('dp_tray')).toBeNull()
    expect(blk(1).hasAttribute('data-tray')).toBe(false)
  })

  it('заметку стойки несут: кнопка пустого лотка не появляется', async () => {
    await show({ date: '2026-09-23' })
    const note = document.querySelector('.gridbody .gnote[draggable="true"]') as HTMLElement
    expect(note).toBeTruthy()
    fireEvent.dragStart(note)
    await act(async () => { await Promise.resolve() })
    expect(chip()).toBeNull()
    expect(document.querySelector('.dp-tray')).toBeNull()
  })

  it('карточку с полки бросили в сетку другого дня: окно называет оба дня, перенос — прежней дверью, полка пустеет', async () => {
    seed([HELD])
    post.mockResolvedValue({ ...ok(MODEL), code: 'ok_move', text: 'Programare mutată' })
    await show({ date: '2026-09-23' })
    /* то же время у того же врача, но день другой — это перенос, а не «своё же место» */
    await carry(141)
    expect(Array.from(document.querySelectorAll('.mv-rows b')).map((x) => x.textContent)).toEqual([
      'Rusu Maria', 'marți, 22.09 · 10:00 · Dr. Activ Doi', 'miercuri, 23.09 · 10:00 · Dr. Activ Doi'])
    fireEvent.click(yes())
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/55/move?date=2026-09-23',
      { date: '2026-09-23', time: '10:00', doctor: 'd2', was: { date: '2026-09-22', time: '10:00', doctor: 'd2' } }))
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(localStorage.getItem('dp_tray_open')).toBeNull()
  })

  it('копию ставят дверью записи: фиша, услуга и длительность оригинала; оригинал не трогают', async () => {
    seed([{ ...HELD, copy: true }])
    post.mockResolvedValue(ok(MODEL))
    await show({ date: '2026-09-23' })
    await carry(141)
    expect(document.querySelector('dialog .dlg-head span')?.textContent).toBe('Copiere programare')
    expect(yes().textContent?.trim()).toBe('Da, copiază')
    fireEvent.click(yes())
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments?date=2026-09-23', {
      date: '2026-09-23', time: '10:00', doctor: 'd2', service: 'consult', name: '', phone: '', nophone: false,
      birth: '', duration: 30, pid: 8 }))
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
    expect(posted('/move')).toHaveLength(0)
  })

  it('копия визита, чью услугу дверь записи не возьмёт: окно называет причину и ждёт выбора услуги', async () => {
    seed([{ ...HELD, copy: true, sid: '', service: 'Proteză veche' }])
    post.mockResolvedValue(ok(MODEL))
    await show({ date: '2026-09-23' })
    await carry(141)
    const pick = document.querySelector('dialog .mv-svc select') as HTMLSelectElement
    expect(document.querySelector('dialog .mv-svc-why')?.textContent).toContain('„Proteză veche”')
    expect(Array.from(pick.options).map((o) => o.value)).toEqual(['', 'consult', 'pain'])
    expect(yes().disabled).toBe(true)
    fireEvent.change(pick, { target: { value: 'pain' } })
    expect(yes().disabled).toBe(false)
    fireEvent.click(yes())
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments?date=2026-09-23', {
      date: '2026-09-23', time: '10:00', doctor: 'd2', service: 'pain', name: '', phone: '', nophone: false,
      birth: '', duration: 30, pid: 8 }))
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
  })

  it('перенос того же визита и копия с услугой журнала услугу не спрашивают', async () => {
    seed([{ ...HELD, sid: '', service: 'Proteză veche' }])
    await show({ date: '2026-09-23' })
    await carry(141)
    expect(document.querySelector('dialog .mv-svc')).toBeNull()
    expect(yes().disabled).toBe(false)
  })

  it('отказ «ocupat» оставляет карточку на полке; «визита больше нет» — снимает', async () => {
    seed([HELD])
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'conflict', text: 'Intervalul este ocupat' }, 'c'))
    await show({ date: '2026-09-23' })
    await carry(141)
    fireEvent.click(yes())
    await waitFor(() => expect(screen.getByText('Intervalul este ocupat')).toBeTruthy())
    expect(stored()).toHaveLength(1)

    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'mv_gone', text: 'Programarea nu mai există' }, 'c'))
    await carry(141)
    fireEvent.click(yes())
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
    expect(screen.getByText('Programarea nu mai există')).toBeTruthy()
  })

  it('сервер говорит, что визита нет или он закрыт, — карточка уходит сама; новый комментарий приезжает на карточку', async () => {
    const other = { ...HELD, id: 56, nm: 'Lupu Vasile', at: 2 }
    localStorage.setItem('dp_tray', JSON.stringify(refs([HELD, other, { ...HELD, id: 57, at: 3 }])))
    localStorage.setItem('dp_tray_open', '1')
    net([{ ...nowOf(other), comment: 'doar dimineața' }, { ...nowOf(HELD), id: 57, movable: false }], [55])
    await show({ date: '2026-09-23' })
    await waitFor(() => expect(stored().map((i) => i.id)).toEqual([56]))
    expect(cards()[0]?.querySelector('.nt')?.textContent).toBe('doar dimineața')
  })

  it('полный лоток: пятьдесят первый визит не ложится, плитка не бледнеет, отказ назван по-румынски', async () => {
    localStorage.setItem('dp_tray', JSON.stringify(Array.from({ length: 50 }, (_, n) => ({ id: 100 + n, copy: false, at: n + 1 }))))
    net([])
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.click(menuBtn('Mută în altă zi'))
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('cel mult 50 de programări'))
    expect(stored()).toHaveLength(50)
    expect(stored().some((i) => i.id === 1)).toBe(false)
    expect(blk(1).hasAttribute('data-tray')).toBe(false)
    expect(posted('/comment')).toHaveLength(0)
  })

  it('набрали в меню и щёлкнули мимо: текст сохранён комментарием, визит в лоток не ушёл', async () => {
    post.mockResolvedValue(ok(MODEL))
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.change(document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement,
      { target: { value: `${LONG}; după 10 ianuarie` } })
    fireEvent.pointerDown(document.body)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/1/comment?date=2026-09-23',
      { comment: `${LONG}; după 10 ianuarie`, was: LONG }))
    expect(posted('/comment')).toHaveLength(1)
    expect(stored()).toEqual([])
    expect(blk(1).hasAttribute('data-tray')).toBe(false)
    /* Esc набранное бросает */
    post.mockClear()
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.change(document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement, { target: { value: 'joi' } })
    fireEvent.keyDown(document, { key: 'Escape' })
    await act(async () => { await Promise.resolve() })
    expect(posted('/comment')).toHaveLength(0)
  })

  it('набрали, щёлкнули мимо и ушли на другой день: поздний ответ команды новый день не подменяет', async () => {
    let done: (r: ApiResult<DayModel>) => void = () => {}
    post.mockReturnValue(new Promise<ApiResult<DayModel>>((r) => { done = r }))
    net([])
    const { router } = await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.change(document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement, { target: { value: 'joi' } })
    fireEvent.pointerDown(document.body)
    await waitFor(() => expect(posted('/comment')).toHaveLength(1))
    await act(async () => { await router.navigate('/admin/all?date=2026-09-24') })
    await waitFor(() => expect(dayLabel()).toContain('2026-09-24'))
    await act(async () => {
      done({ ...ok({ ...MODEL, date: '2026-09-23', day_label: 'Zi 2026-09-23', day_long: 'Zi 2026-09-23' }), text: 'Comentariu salvat' })
      await Promise.resolve()
    })
    expect(dayLabel()).toContain('2026-09-24')
    /* слово сервера о сохранённом — на экране и на новом дне */
    expect(document.querySelector('.toastbox')?.textContent).toContain('Comentariu salvat')
  })

  it('режим чтения: лежащее в лотке видно, а положить нельзя ни из меню, ни из окна визита — со словом сервера', async () => {
    seed([HELD])
    net([nowOf(HELD)], [], 'Programul este în regim de citire.')
    await show({ date: '2026-09-23' })
    await waitFor(() => expect(cards()).toHaveLength(1))
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.change(document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement, { target: { value: 'joi' } })
    await waitFor(() => { fireEvent.click(menuBtn('Mută în altă zi')); expect(document.querySelector('.toastbox')).toBeTruthy() })
    expect(document.querySelector('.toastbox')?.textContent).toContain('regim de citire')
    expect(stored().map((i) => i.id)).toEqual([55])
    expect(blk(1).hasAttribute('data-tray')).toBe(false)
    expect(posted('/comment')).toHaveLength(0)
    /* и с полки карточку не унести: рука пустая, окна переноса нет */
    fireEvent.dragStart(cards()[0] as HTMLElement)
    dropAt(colOf('d2'), 'dragover', 300)
    dropAt(colOf('d2'), 'drop', 300)
    expect(document.querySelector('.mv-rows')).toBeNull()
    expect(posted('/move')).toHaveLength(0)
  })

  it('режим чтения при пустом лотке: первый положенный визит возвращается на место со словом сервера', async () => {
    net([{ ...ONE }], [], 'Programul este în regim de citire.')
    await show({ date: '2026-09-23' })
    fireEvent.contextMenu(blk(1), { clientX: 120, clientY: 140 })
    fireEvent.click(menuBtn('Copiază în altă zi'))
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('regim de citire'))
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
    expect(cards()).toHaveLength(0)
  })
})

describe('бронь с телефона без пациента', () => {
  const hold = { id: 40, by: 'Ana Probă', interval: '11:15–12:00', at: '08.12, 14:26',
  actions: [{ to: 'cancelled', cls: 'b-cancel', label: 'Eliberează ora', confirm: 'Eliberați ora?' }] }
  const tile = { kind: 'note', id: 40, time: '11:15', min: 675, dur: 45, busy: true, movable: true, status: 'confirmed',
    top: 2.25, height: 0.75, col: 0, of: 1, title: 'x', text: 'x', label: 'x', room_id: '', hold } as unknown as DashNote
  const row = { ...MODEL.list[2]!, id: 40, time: '11:15', name: 'Rezervat, fără pacient', service: '', source_label: 'de pe telefon',
    status_label: 'rezervat', hold }
  const [c0, ...rest] = CANVAS.columns
  const HELD: DayModel = { ...MODEL, list: [...MODEL.list, row],
    canvas: { ...CANVAS, columns: [{ ...c0!, blocks: [...c0!.blocks, tile] }, ...rest] } }
  const band = () => document.querySelector('dialog[open] .dp-holdband')
  const shut = () => fireEvent.click(document.querySelector('dialog[open] button[aria-label="Închide"]') as HTMLElement)

  it('плитка открывает окно с пациентом, а не заметку; строка списка — то же окно и своя кнопка', async () => {
    get.mockResolvedValue(ok(HELD))
    await show({ date: '2026-09-23' })
    fireEvent.click(blk(40))
    await waitFor(() => expect(band()?.textContent).toContain('Rezervat de pe telefon, fără pacient'))
    shut()
    const tr = Array.from(document.querySelectorAll('table.list tr')).find((x) => x.textContent?.includes('Rezervat, fără pacient'))!
    expect(tr.textContent).toContain('de pe telefon')
    expect(tr.textContent).not.toContain('Fără telefon')
    fireEvent.click(tr.querySelector('a') as HTMLElement)
    await waitFor(() => expect(band()).toBeTruthy())
    shut()
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(true)
    post.mockResolvedValue(ok(MODEL))
    fireEvent.click(tr.querySelector('form.act button') as HTMLElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/40/status?date=2026-09-23', { to: 'cancelled', hold: true,
      was: { date: '2026-09-23', time: '11:15', doctor: HELD.canvas.columns[0]!.id, status: row.status } }))
    expect(ask).toHaveBeenCalledWith('Eliberați ora?')
  })

  it('#rezervare-<id> открывает окно; бронь сняли с другого компьютера — набранное и окно на месте', async () => {
    get.mockResolvedValue(ok(HELD))
    const { router } = await open('/admin/all?date=2026-09-23#rezervare-40')
    await waitFor(() => expect(band()).toBeTruthy())
    const name = document.querySelector('dialog[open] input[placeholder^="Nume"]') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'Ion Popa' } })
    get.mockResolvedValue(ok(MODEL))
    await act(async () => { await router.revalidate() })
    await waitFor(() => expect(blk(40)).toBeNull())
    expect(band()).toBeTruthy()
    expect((document.querySelector('dialog[open] input[placeholder^="Nume"]') as HTMLInputElement).value).toBe('Ion Popa')
    shut()
    await waitFor(() => expect(router.state.location.hash).toBe(''))
    expect(band()).toBeNull()
  })

  it('бронь перенесли при открытом окне: «Eliberează ora» говорит о часе окна, и сервер видит чужой перенос', async () => {
    get.mockResolvedValue(ok(HELD))
    const { router } = await open('/admin/all?date=2026-09-23#rezervare-40')
    await waitFor(() => expect(band()).toBeTruthy())
    get.mockResolvedValue(ok({ ...HELD, canvas: { ...CANVAS, columns: [{ ...c0!, 
      blocks: [{ ...tile, time: '16:00', min: 960, hold: { ...hold, interval: '16:00–16:45' } } as unknown as DashNote] }, ...rest] } }))
    await act(async () => { await router.revalidate() })
    await waitFor(() => expect(blk(40).textContent).toContain('16:00–16:45'))
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(document.querySelector('.dp-holdfree button') as HTMLElement)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/schedule/appointments/40/status?date=2026-09-23', { to: 'cancelled', hold: true,
      was: { date: '2026-09-23', time: '11:15', doctor: c0!.id, status: 'confirmed' } }))
  })

  it('#rezervare-<id> брони, которой в дне уже нет, — окна нет', async () => {
    await open('/admin/all?date=2026-09-23#rezervare-999')
    expect(document.querySelector('dialog[open]')).toBeNull()
  })
})
