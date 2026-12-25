import { cleanup, fireEvent, render, waitFor, within } from '@testing-library/react'
import { act } from 'react'
import { createMemoryRouter, useParams } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { MountNode } from '../../app/doc'
import { screenRoute } from '../../hooks/useRouteLoad'
import { ApiError } from '../../types/api'
import { DayScreen, loadDay } from './DayScreen'
import type { DashBlock, DashCanvasModel } from './dash'
import type { DayGroup, DayModel } from './day'
import { groupOf, orAll, pickCanvas, pickOf, pickRows, readPick, remembered, savePick, showDoctor } from './docPick'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const DAY = '2026-09-23'
const NEXT = '2026-09-24'
const NAMES: Record<string, string> = { d1: 'Dr. Unu', d2: 'Dr. Doi', d3: 'Dr. Trei', d4: 'Dr. Patru', d5: 'Dr. Cinci', d6: 'Dr. Sase' }
const ALL = Object.keys(NAMES)
const HOURS = [9, 10, 11, 12]

const visit = (id: number, dk: string): DashBlock => ({
  kind: 'appt', id, time: '09:00', name: `Pacient ${id}`, service: 'Consultație', phone: '069000000',
  status: 'confirmed', status_label: 'Confirmat', urgent: false, source: 'panel', dur: 60, comment: '',
  comment_cut: '', age: null, clickable: true, call: '', callable: true, bg: '', bar: '', min: 540, busy: true,
  movable: true, doctor: NAMES[dk]!, pid: id, rec: false, top: 0, height: 1, col: 0, of: 1,
  service_id: 'consult', service_edit: true, title: `Pacient ${id}`, wait_since: null,
})

/** Колонка врача: у dN — N записей в счёте и одна на сетке; d6 в этот день не принимает и без записей. */
const column = (dk: string, more = 0): DashCanvasModel['columns'][number] => {
  const n = dk === 'd6' ? 0 : Number(dk[1])
  return {
    key: `k:${dk}`, id: dk, name: NAMES[dk]!, orphan: false, spec: '', off: false, hue: 'var(--teal)', photo: '',
    initials: dk.toUpperCase(), count: n + more, free: '10:00', title: NAMES[dk]!, room: `Cabinet ${dk[1]}`,
    occupancy: { busy: n * 60, cap: 600, pct: n * 10 }, cells: HOURS.map((h) => dk !== 'd6' && h < 12),
    blocks: n ? [visit(Number(dk[1]), dk)] : [], relink: null,
  }
}

/** Сервер дня: общий — все колонки, день врача — одна; лишние записи врачей — `more`. */
let more: Record<string, number> = {}
let staff = ALL
let groups: DayGroup[] = []
const dayModel = (date: string, only = ''): DayModel => {
  const dks = only ? [only] : staff
  const columns = dks.map((dk) => column(dk, more[dk]))
  return {
    date, day_label: date, day_long: `Zi ${date}`,
    canvas: { date, empty: false, base_min: 540, tight: columns.length > 4, columns, bands: { top: null, bottom: null },
      hours: HOURS.map((h) => ({ h, label: `${String(h).padStart(2, '0')}:00`, now: false })) },
    doctors: dks.map((id) => ({ id, name: NAMES[id]!, spec: '' })),
    hours: [], note_ends: [], note_actions: {},
    form: { doctors: staff.map((id) => ({ id, name: NAMES[id]!, spec: '' })), times: Object.fromEntries(staff.map((id) => [id, ['09:00']])),
      hours: ['09:00'], services: [{ id: 'consult', label: 'Consultație' }], doctor: 'd5', time: '', birth_max: '2026-09-19' },
    cards: Object.fromEntries(dks.filter((dk) => dk !== 'd6').map((dk) => [dk[1]!, { name: `Pacient ${dk[1]}`, phone: '069000000',
      service: 'Consultație', doctor: NAMES[dk]!, time: '09:00', comment: '', age: 40, status: 'confirmed', pid: 7, rec: false,
      call: '', callable: true, service_id: 'consult', service_edit: true }])),
    actions: { confirmed: [] },
    list: dks.filter((dk) => dk !== 'd6').map((dk) => ({ id: Number(dk[1]), is_note: false, time: '09:00', name: `Pacient ${dk[1]}`, age: 40,
      phone: '', service: '', urgent: false, comment: '', comment_cut: '', doctor: NAMES[dk]!, source: 'panel', source_label: '',
      status: 'confirmed', status_view: 'confirmed', status_label: 'Confirmat', reminded: false, reminded_sms: false, rec: false })),
    filter: null, groups,
  } as unknown as DayModel
}
const ok = <T,>(data: T) => ({ data, code: 'ok', text: 'Programare adăugată', tone: 'ok' as const })
const serve = (url: string) => {
  const q = new URL(url, 'http://x').searchParams
  return Promise.resolve(ok(dayModel(q.get('date') || DAY, q.get('doctor') ?? '')))
}

beforeEach(() => {
  more = {}
  staff = ALL
  groups = []
  localStorage.clear()
  get.mockImplementation((url: string) => (url.startsWith('/schedule/day?') || url === '/schedule/day'
    ? serve(url) : Promise.reject(new ApiError({ kind: 'network', detail: '' }, 'net'))))
  post.mockImplementation(() => Promise.resolve(ok(dayModel(DAY))))
})
afterEach(() => { cleanup(); get.mockReset(); post.mockReset(); vi.restoreAllMocks() })

/* оба адреса дня — одним деревом и одним компонентом, как в App: переход между ними экран не пересоздаёт */
const Day = () => <DayScreen doctor={useParams().dk ?? ''} navigate={() => {}} />
const open = async (url = `/admin/all?date=${DAY}`, sees = true, clinic = false) => {
  const node = { shell: { identity: { can: { schedule_all: sees, settings: false, clinic }, doctor: sees ? '' : 'd2' } } } as unknown as MountNode
  const router = createMemoryRouter([{
    id: 'doc', loader: () => node, hydrateFallbackElement: <i />,
    children: [screenRoute('/admin/all', <Day />, loadDay), screenRoute('/admin/doctor/:dk', <Day />, loadDay)],
  }], { initialEntries: [url] })
  render(<RouterProvider router={router} />)
  await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
  return router
}
type Router = Awaited<ReturnType<typeof open>>
/** Адрес роутера; сверять вместе с экраном (`went`): роутер впереди кадра. */
const addr = (r: Router) => r.state.location.pathname + r.state.location.search + r.state.location.hash

const cols = () => Array.from(document.querySelectorAll<HTMLElement>('.gscroll > .gcol[data-dk]')).map((c) => c.dataset.dk)
const went = (r: Router, url: string, shown: string[]) => waitFor(() => {
  expect(addr(r)).toBe(url)
  expect(cols()).toEqual(shown)
})
const main = () => document.querySelector<HTMLButtonElement>('.dp-med-m')
const label = () => main()?.textContent
const cross = () => document.querySelector<HTMLButtonElement>('button[aria-label="Arată toți medicii"]')
const pop = () => document.querySelector<HTMLElement>('[role="dialog"][aria-label="Medici pe ecran"]')
const box = (dk: string) => within(pop()!).getByRole<HTMLInputElement>('checkbox', { name: new RegExp(NAMES[dk]!.replace('.', '\\.')) })
const ticked = () => within(pop()!).getAllByRole<HTMLInputElement>('checkbox').filter((x) => x.checked).length
const btn = (name: string) => fireEvent.click(within(pop()!).getByRole('button', { name }))
const sum = () => document.querySelector('.dp-dh-sum')?.getAttribute('title')
const openPop = async () => {
  fireEvent.click(main()!)
  await waitFor(() => expect(pop()).toBeTruthy())
}
const esc = () => fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
const keep = (...ids: string[]) => localStorage.setItem('dp_docs', JSON.stringify(ids))

describe('все врачи', () => {
  it('без выбора: все колонки, «Toți medicii 6», обычная сводка, крестика нет', async () => {
    await open()
    expect(cols()).toEqual(ALL)
    expect(label()).toBe('Toți medicii6')
    expect(cross()).toBeNull()
    expect(sum()).toBe('5 programări · 25% ocupare')
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it('окошко: у врача кабинет, часы и записи дня, неработающий — последним', async () => {
    await open()
    await openPop()
    const rows = Array.from(pop()!.querySelectorAll('.dp-med-r')).map((r) => r.querySelector('label')!.textContent)
    expect(rows).toHaveLength(6)
    expect(rows[1]).toContain('Dr. DoiCabinet 2 · 2 programări09–12')
    expect(rows[5]).toContain('Dr. SaseCabinet 6nu lucrează')
    expect(ticked()).toBe(6)
  })
})

describe('несколько врачей', () => {
  it('галочка прячет колонку сразу, без нового запроса; сводка и плотность — по показанным', async () => {
    await open()
    expect(document.querySelector('.gridhead')?.classList.contains('tight')).toBe(true)
    await openPop()
    get.mockClear()
    for (const dk of ['d1', 'd4', 'd6']) fireEvent.click(box(dk))
    expect(cols()).toEqual(['d2', 'd3', 'd5'])
    expect(label()).toBe('3 din 6 medici')
    expect(main()?.title).toBe('Dr. Doi, Dr. Trei, Dr. Cinci')
    expect(sum()).toBe('10 din 15 programări · 33% ocupare')
    expect(document.querySelector('.gridhead')?.classList.contains('tight')).toBe(false)
    esc()
    expect(pop()).toBeNull()
    expect(cols()).toEqual(['d2', 'd3', 'd5'])
    expect(readPick()).toEqual(['d2', 'd3', 'd5'])
    expect(get).not.toHaveBeenCalled()
  })

  it('«Lista zilei» и Excel — весь день', async () => {
    keep('d2', 'd3')
    await open()
    expect(cols()).toEqual(['d2', 'd3'])
    expect(Array.from(document.querySelectorAll('table.list tr')).filter((x) => x.querySelector('td'))).toHaveLength(5)
    const excel = document.querySelector('a[href*="export.xlsx"]')
    expect(excel?.getAttribute('href')).toBe(`/admin/export.xlsx?from=${DAY}&to=${DAY}`)
    expect(excel?.getAttribute('title')).toBe('Excel — ziua întreagă, toți medicii')
  })

  it('листание дней и F5 выбор держат, адрес остаётся общим', async () => {
    keep('d2', 'd3')
    const router = await open()
    fireEvent.click(document.querySelectorAll('.nav a')[1]!)
    await went(router, `/admin/all?date=${NEXT}`, ['d2', 'd3'])
    cleanup()
    await open(`/admin/all?date=${NEXT}`)
    expect(cols()).toEqual(['d2', 'd3'])
  })

  it('F5 при открытом окошке не теряет отмеченное', async () => {
    await open()
    await openPop()
    for (const dk of ['d1', 'd2', 'd3', 'd4']) fireEvent.click(box(dk))
    cleanup()
    await open()
    expect(cols()).toEqual(['d5', 'd6'])
  })

  it('крестик возвращает всех и забывает набор', async () => {
    keep('d2', 'd3')
    await open()
    fireEvent.click(cross()!)
    expect(cols()).toEqual(ALL)
    expect(localStorage.getItem('dp_docs')).toBeNull()
    expect(document.activeElement).toBe(main())
  })

  it('отмечены все — это «все», а не набор из шести: новый врач будет виден', async () => {
    keep('d2', 'd3')
    await open()
    await openPop()
    btn('Toți')
    esc()
    expect(label()).toBe('Toți medicii6')
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it('«Niciunul» сетку не опустошает; закрытие без отметок возвращает прежний набор', async () => {
    keep('d2', 'd3')
    await open()
    await openPop()
    btn('Niciunul')
    expect(ticked()).toBe(0)
    expect(pop()?.textContent).toContain('Bifați cel puțin un medic.')
    expect(cols()).toEqual(['d2', 'd3'])
    esc()
    expect(cols()).toEqual(['d2', 'd3'])
    expect(readPick()).toEqual(['d2', 'd3'])
  })

  it('у показанных записей нет: карточка говорит о показанных, а не о дне', async () => {
    staff = ['d1', 'd2', 'd5', 'd6']
    more = { d1: -1, d2: -2 }
    get.mockImplementation((url: string) => serve(url).then((r) => {
      for (const c of r.data.canvas.columns) if (c.id !== 'd5') c.blocks = []
      return r
    }))
    keep('d1', 'd2')
    await open()
    expect(document.querySelector('.dp-daymain')?.textContent).toContain('Medicii afișați nu au programări în această zi')
    expect(document.querySelector('.dp-daymain')?.textContent).not.toContain('Nicio programare')
    expect(sum()).toContain('0 din 5 programări')
  })

  it('свежий день после действия: счёт скрытого врача обновился, показанные колонки — те же узлы', async () => {
    keep('d2', 'd3')
    await open()
    const before = Array.from(document.querySelectorAll('.gscroll > .gcol'))
    more = { d5: 4 }
    fireEvent.contextMenu(document.querySelector('[data-appt="2"]')!)
    const called = await waitFor(() => {
      const b = Array.from(document.querySelectorAll<HTMLButtonElement>('.cardmenu button, [role="menu"] button'))
        .find((x) => x.textContent?.includes('Confirmat'))
      expect(b).toBeTruthy()
      return b!
    })
    fireEvent.click(called)
    await waitFor(() => expect(sum()).toContain('5 din 19 programări'))
    expect(Array.from(document.querySelectorAll('.gscroll > .gcol'))).toEqual(before)
    expect(cols()).toEqual(['d2', 'd3'])
  })
})

describe('один врач — его день', () => {
  it('осталась одна галочка: сетка видна сразу, закрытие открывает адрес дня врача; набор компьютера цел', async () => {
    keep('d2', 'd3')
    const router = await open()
    await openPop()
    fireEvent.click(box('d3'))
    expect(cols()).toEqual(['d2'])
    expect(pop()?.textContent).toContain('la închidere se deschide ziua lui')
    esc()
    await went(router, `/admin/doctor/d2?date=${DAY}`, ['d2'])
    await waitFor(() => expect(sum()).toBe('1 programare · 20% ocupare'))
    expect(get.mock.lastCall?.[0]).toBe(`/schedule/day?date=${DAY}&doctor=d2`)
    expect(label()).toBe('Dr. Doi')
    expect(document.querySelector('a[href*="export.xlsx"]')).toBeNull()
    expect(readPick()).toEqual(['d2', 'd3'])
  })

  it('«Doar» открывает день врача одним щелчком, кнопка выбора — та же', async () => {
    const router = await open()
    const node = main()
    await openPop()
    btn('Doar Dr. Trei')
    await went(router, `/admin/doctor/d3?date=${DAY}`, ['d3'])
    expect(pop()).toBeNull()
    expect(main()).toBe(node)
    expect(document.activeElement).toBe(node)
  })

  it('со дня врача: окошко знает всех, вторая галочка показывает двоих, закрытие — общий день с набором', async () => {
    const router = await open(`/admin/doctor/d2?date=${DAY}`)
    expect(cols()).toEqual(['d2'])
    await openPop()
    expect(get.mock.lastCall?.[0]).toBe(`/schedule/day?date=${DAY}`)
    expect(pop()!.querySelectorAll('.dp-med-r')).toHaveLength(6)
    expect(ticked()).toBe(1)
    fireEvent.click(box('d5'))
    expect(cols()).toEqual(['d2', 'd5'])
    expect(sum()).toBe('7 din 15 programări · 35% ocupare')
    esc()
    expect(cols()).toEqual(['d2', 'd5'])
    await went(router, `/admin/all?date=${DAY}`, ['d2', 'd5'])
    expect(readPick()).toEqual(['d2', 'd5'])
  })

  it('со дня врача: открыл и закрыл — ни перехода, ни записи в память', async () => {
    keep('d3', 'd4')
    const router = await open(`/admin/doctor/d2?date=${DAY}`)
    await openPop()
    get.mockClear()
    esc()
    expect(addr(router)).toBe(`/admin/doctor/d2?date=${DAY}`)
    expect(get).not.toHaveBeenCalled()
    expect(readPick()).toEqual(['d3', 'd4'])
  })

  it('со дня врача: крестик — все врачи, даже если компьютер помнит набор', async () => {
    keep('d3', 'd4')
    const router = await open(`/admin/doctor/d2?date=${DAY}`)
    fireEvent.click(cross()!)
    await went(router, `/admin/all?date=${DAY}`, ALL)
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it('со дня врача: список врачей не пришёл — слово отказа, окошко закрыто, день на месте', async () => {
    await open(`/admin/doctor/d2?date=${DAY}`)
    get.mockRejectedValue(new ApiError({ kind: 'server', status: 500, code: '', text: 'Eroare internă' }, 's'))
    fireEvent.click(main()!)
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('Eroare internă'))
    expect(pop()).toBeNull()
    expect(cols()).toEqual(['d2'])
  })

  it('стрелка сразу после окошка листает уже выбранного врача, а не прежний вид', async () => {
    const router = await open()
    await openPop()
    btn('Niciunul')
    fireEvent.click(box('d4'))
    act(() => { document.querySelectorAll('.nav a')[1]!.dispatchEvent(new Event('pointerdown', { bubbles: true })) })
    fireEvent.click(document.querySelectorAll('.nav a')[1]!)
    await went(router, `/admin/doctor/d4?date=${NEXT}`, ['d4'])
  })
})

describe('переход перебили', () => {
  it('один врач отмечен, и сразу «Programare nouă»: окно записи — над прежним видом, а не над одним врачом', async () => {
    const router = await open()
    await openPop()
    btn('Niciunul')
    fireEvent.click(box('d4'))
    await act(async () => {
      fireEvent.pointerDown(document.body)
      await router.navigate(`/admin/all?date=${DAY}#addform`)
    })
    await waitFor(() => expect(document.querySelector('dialog form.dp-addform')).toBeTruthy())
    expect(addr(router)).toBe(`/admin/all?date=${DAY}#addform`)
    expect(cols()).toEqual(ALL)
    expect(label()).toBe('Toți medicii6')
  })
})

describe('память компьютера', () => {
  it('врача удалили: остальные из набора показаны, память цела', async () => {
    keep('d2', 'd9', 'd3')
    await open()
    expect(cols()).toEqual(['d2', 'd3'])
    expect(label()).toBe('2 din 6 medici')
    await openPop()
    esc()
    expect(readPick()).toEqual(['d2', 'd9', 'd3'])
  })

  it.each([['остался один', ['d2', 'd9']], ['не осталось никого', ['d8', 'd9']]])('врачей удалили, %s — «Toți medicii»', async (_, ids) => {
    keep(...ids)
    await open()
    expect(cols()).toEqual(ALL)
    expect(label()).toBe('Toți medicii6')
  })

  it.each(['{', '"d2"', '{"d2":1}', '[1,2]', 'null'])('в памяти мусор %s — все врачи', async (raw) => {
    localStorage.setItem('dp_docs', raw)
    await open()
    expect(cols()).toEqual(ALL)
  })

  it('хранилище закрыто: выбор всё равно работает, пока экран открыт', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('no') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('no') })
    await open()
    await openPop()
    for (const dk of ['d1', 'd4', 'd5', 'd6']) fireEvent.click(box(dk))
    esc()
    expect(cols()).toEqual(['d2', 'd3'])
  })
})

describe('учётка врача без права на весь журнал', () => {
  it('на общем компьютере с набором регистратуры: ни кнопки, ни счёта, память не тронута', async () => {
    keep('d3', 'd4', 'd5')
    staff = ['d2']
    await open(`/admin/all?date=${DAY}`, false)
    expect(cols()).toEqual(['d2'])
    expect(main()).toBeNull()
    expect(cross()).toBeNull()
    expect(sum()).toBe('1 programare · 20% ocupare')
    expect(readPick()).toEqual(['d3', 'd4', 'd5'])
  })

  it('отбор не действует и на то, что отдал сервер', async () => {
    keep('d3', 'd4')
    await open(`/admin/all?date=${DAY}`, false)
    expect(cols()).toEqual(ALL)
  })
})

describe('запись скрытому врачу', () => {
  const addForm = () => document.querySelector<HTMLFormElement>('dialog form.dp-addform')
  const fill = async (date = DAY) => {
    await waitFor(() => expect(addForm()).toBeTruthy())
    if (date !== DAY) {
      fireEvent.change(addForm()!.querySelector('input[type="date"]')!, { target: { value: date } })
      await waitFor(() => expect(get.mock.lastCall?.[0]).toContain(`date=${date}`))
      await waitFor(() => expect(addForm()!.getAttribute('aria-busy')).toBeNull())
    }
    fireEvent.change(addForm()!.querySelector('input[placeholder="Nume, telefon sau nr. fișei"]')!, { target: { value: 'Nou Pacient' } })
    fireEvent.change(addForm()!.querySelector('input[placeholder="Telefon"]')!, { target: { value: '069112233' } })
    fireEvent.submit(addForm()!)
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect((post.mock.calls[0] as unknown[])[1]).toMatchObject({ date, doctor: 'd5' })
  }

  it('на этот день — врач добавлен в показ и запомнен', async () => {
    keep('d2', 'd3')
    await open(`/admin/all?date=${DAY}#addform`)
    await fill()
    await waitFor(() => expect(cols()).toEqual(['d2', 'd3', 'd5']))
    expect(readPick()).toEqual(['d2', 'd3', 'd5'])
  })

  it('отказ сервера показ не меняет', async () => {
    keep('d2', 'd3')
    post.mockRejectedValue(new ApiError({ kind: 'conflict', code: 'busy', text: 'Ora este ocupată' }, 'c'))
    await open(`/admin/all?date=${DAY}#addform`)
    await fill()
    await waitFor(() => expect(document.querySelector('dialog .dp-addgo')?.textContent).toContain('Ora este ocupată'))
    expect(cols()).toEqual(['d2', 'd3'])
  })

  it('на другой день — показ прежний, пока человек не пошёл по ссылке плашки', async () => {
    keep('d2', 'd3')
    const router = await open(`/admin/all?date=${DAY}#addform`)
    await fill(NEXT)
    const link = await waitFor(() => {
      const a = document.querySelector('.toastbox a')
      expect(a).toBeTruthy()
      return a!
    })
    expect(cols()).toEqual(['d2', 'd3'])
    fireEvent.click(link)
    await went(router, `/admin/all?date=${NEXT}`, ['d2', 'd3', 'd5'])
  })

  it('со дня врача к другому врачу: плашка ведёт в день того, кому записали', async () => {
    await open(`/admin/doctor/d2?date=${DAY}#addform`)
    await fill()
    await waitFor(() => expect(document.querySelector('.toastbox a')?.getAttribute('href'))
      .toBe(`/admin/doctor/d5?date=${DAY}`))
  })

  it('адрес визита скрытого врача (`#vizita-5`) открывает окно и показывает его колонку', async () => {
    keep('d2', 'd3')
    await open(`/admin/all?date=${DAY}#vizita-5`)
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeTruthy())
    await waitFor(() => expect(cols()).toEqual(['d2', 'd3', 'd5']))
  })

  it('записали с другого экрана: набор дополнен, у «всех» и у одного врача в списке ничего не меняется', () => {
    const docs = ALL.map((id) => ({ id }))
    showDoctor('d5', docs)
    expect(readPick()).toEqual([])
    keep('d2', 'd3')
    showDoctor('d9', docs)
    showDoctor('d2', [{ id: 'd2' }])
    expect(readPick()).toEqual(['d2', 'd3'])
    showDoctor('d5', docs)
    expect(readPick()).toEqual(['d2', 'd3', 'd5'])
    keep('d1', 'd2', 'd3', 'd4', 'd5')
    showDoctor('d6', docs)
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })
})

describe('группы клиники', () => {
  const CHIR = { id: 'g1', name: 'Chirurgie', doctors: ['d5', 'd2', 'd3'] }
  const ETAJ = { id: 'g2', name: 'Etaj 1', doctors: ['d1', 'd2', 'd9'] }
  beforeEach(() => { groups = [CHIR, ETAJ, { id: 'g3', name: 'Nimeni', doctors: ['d9'] }] })
  const chips = () => Array.from(pop()!.querySelectorAll('.dp-med-g button')).map((b) => b.textContent)
  const chip = (name: string) => fireEvent.click(within(pop()!).getByRole('button', { name: new RegExp(`^${name}`) }))
  const keepGroup = (g: string, ...plus: string[]) => localStorage.setItem('dp_docs', JSON.stringify({ g, plus }))

  it('в окошке — кнопки групп с числом врачей этого дня; группы без них нет', async () => {
    await open()
    await openPop()
    expect(chips()).toEqual(['Chirurgie3', 'Etaj 12'])
    expect(within(pop()!).getByRole('group', { name: 'Grupuri de medici' })).toBeTruthy()
  })

  it('щелчок по группе: её врачи сразу, окошко закрыто, на кнопке имя и число, память — номер группы', async () => {
    await open()
    await openPop()
    get.mockClear()
    chip('Chirurgie')
    expect(pop()).toBeNull()
    expect(cols()).toEqual(['d2', 'd3', 'd5'])
    expect(label()).toBe('Chirurgie3')
    expect(main()?.title).toBe('Dr. Doi, Dr. Trei, Dr. Cinci')
    expect(cross()).toBeTruthy()
    expect(document.activeElement).toBe(main())
    expect(readPick()).toEqual({ g: 'g1', plus: [] })
    expect(get).not.toHaveBeenCalled()
    await openPop()
    expect(within(pop()!).getByRole('button', { name: /^Chirurgie/ }).getAttribute('aria-pressed')).toBe('true')
    expect(ticked()).toBe(3)
  })

  it('F5 — та же группа; состав сменили в настройках — экран показывает новый', async () => {
    keepGroup('g1')
    await open()
    expect(cols()).toEqual(['d2', 'd3', 'd5'])
    cleanup()
    groups = [{ ...CHIR, doctors: ['d1', 'd4'] }]
    await open()
    expect(cols()).toEqual(['d1', 'd4'])
    expect(label()).toBe('Chirurgie2')
  })

  it('галочка сверх группы — «Chirurgie +1»; снятая галочка врача группы — свой набор', async () => {
    keepGroup('g1')
    await open()
    await openPop()
    fireEvent.click(box('d6'))
    expect(label()).toBe('Chirurgie+1')
    expect(within(pop()!).getByRole('button', { name: /^Chirurgie/ }).getAttribute('aria-pressed')).toBe('true')
    esc()
    expect(cols()).toEqual(['d2', 'd3', 'd5', 'd6'])
    expect(readPick()).toEqual({ g: 'g1', plus: ['d6'] })
    cleanup()
    await open()
    expect(label()).toBe('Chirurgie+1')
    await openPop()
    fireEvent.click(box('d2'))
    expect(label()).toBe('3 din 6 medici')
    esc()
    expect(readPick()).toEqual(['d3', 'd5', 'd6'])
  })

  it('крестик — все врачи, группа забыта', async () => {
    keepGroup('g1', 'd6')
    await open()
    fireEvent.click(cross()!)
    expect(cols()).toEqual(ALL)
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it.each([['удалили', 'g7'], ['ушли все её врачи', 'g3']])('группу %s — «Toți medicii», сетка не пустеет', async (_, g) => {
    keepGroup(g, 'd2', 'd3')
    await open()
    expect(cols()).toEqual(ALL)
    expect(label()).toBe('Toți medicii6')
  })

  it('в группе один врач этого дня — щелчок открывает его день', async () => {
    groups = [{ id: 'g4', name: 'Ortodonție', doctors: ['d6', 'd9'] }]
    const router = await open()
    await openPop()
    chip('Ortodonție')
    await went(router, `/admin/doctor/d6?date=${DAY}`, ['d6'])
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it('со дня врача: щелчок по группе — общий день с группой', async () => {
    const router = await open(`/admin/doctor/d4?date=${DAY}`)
    await openPop()
    chip('Etaj 1')
    expect(cols()).toEqual(['d1', 'd2'])
    await went(router, `/admin/all?date=${DAY}`, ['d1', 'd2'])
    expect(label()).toBe('Etaj 12')
    expect(readPick()).toEqual({ g: 'g2', plus: [] })
  })

  it('«Grupuri ›» — только тому, кто правит настройки клиники', async () => {
    await open()
    await openPop()
    expect(within(pop()!).queryByRole('link')).toBeNull()
    cleanup()
    await open(`/admin/all?date=${DAY}`, true, true)
    await openPop()
    expect(within(pop()!).getByRole('link', { name: 'Grupuri ›' }).getAttribute('href')).toBe('/admin/medici')
  })

  it('без групп у клиники окошко прежнее', async () => {
    groups = []
    await open()
    await openPop()
    expect(pop()!.querySelector('.dp-med-g')).toBeNull()
  })

  it('учётка без права на весь журнал: память группы не тронута', async () => {
    keepGroup('g1')
    await open(`/admin/all?date=${DAY}`, false)
    expect(cols()).toEqual(ALL)
    expect(readPick()).toEqual({ g: 'g1', plus: [] })
  })

  it('запись врачу вне группы с другого экрана — «+1»', () => {
    const docs = ALL.map((id) => ({ id }))
    keepGroup('g1')
    showDoctor('d6', docs, groups)
    expect(readPick()).toEqual({ g: 'g1', plus: ['d6'] })
    showDoctor('d2', docs, groups)
    expect(readPick()).toEqual({ g: 'g1', plus: ['d6'] })
  })

  it('окно записи без групп: врач ложится к группе, день его показывает', () => {
    const docs = ALL.map((id) => ({ id }))
    keepGroup('g1')
    showDoctor('d6', docs)
    expect(readPick()).toEqual({ g: 'g1', plus: ['d6'] })
    expect(remembered(readPick(), docs, groups)).toContain('d6')
    showDoctor('d6', docs)
    showDoctor('d9', docs)
    expect(readPick()).toEqual({ g: 'g1', plus: ['d6'] })
  })

  it('правила: память, набор из группы, надпись', () => {
    const docs = ALL.map((id) => ({ id }))
    expect(remembered({ g: 'g1', plus: ['d1', 'd9'] }, docs, groups)).toEqual(['d1', 'd2', 'd3', 'd5'])
    expect(remembered({ g: 'g1', plus: [] }, docs)).toEqual([])
    expect(pickOf(['d2', 'd3'], docs, groups, { g: 'g1', plus: [] })).toEqual(['d2', 'd3'])
    expect(pickOf(ALL, docs, groups, { g: 'g1', plus: [] })).toEqual([])
    expect(pickOf(['d5', 'd2', 'd3', 'd4'], docs, groups, ['d2'])).toEqual(['d2', 'd3', 'd4', 'd5'])
    expect(groupOf(['d2', 'd3', 'd5'], { g: 'g1', plus: [] }, docs, groups)).toEqual({ id: 'g1', name: 'Chirurgie', n: 3, plus: 0 })
    expect(groupOf([], { g: 'g1', plus: [] }, docs, groups)).toBeNull()
    for (const raw of ['{"g":5}', '{"plus":["d1"]}']) {
      localStorage.setItem('dp_docs', raw)
      expect(readPick()).toEqual([])
    }
    localStorage.setItem('dp_docs', '{"g":"g1","plus":"d2"}')
    expect(readPick()).toEqual({ g: 'g1', plus: [] })
    savePick({ g: 'g1', plus: [] })
    expect(localStorage.getItem('dp_docs')).toBe('{"g":"g1","plus":[]}')
  })
})

describe('клавиатура и читалка', () => {
  it('фокус входит на первую отмеченную, стрелки ходят по врачам, Esc закрывает и возвращает фокус', async () => {
    keep('d2', 'd3')
    await open()
    expect(main()?.getAttribute('aria-expanded')).toBe('false')
    await openPop()
    expect(main()?.getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).toBe(box('d2'))
    const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key })
    press('ArrowDown')
    expect(document.activeElement).toBe(box('d3'))
    press('End')
    expect(document.activeElement).toBe(box('d6'))
    press('ArrowDown')
    expect(document.activeElement).toBe(box('d6'))
    press('Home')
    press('ArrowUp')
    expect(document.activeElement).toBe(box('d1'))
    esc()
    expect(pop()).toBeNull()
    expect(document.activeElement).toBe(main())
  })

  it('Esc закрывает и после щелчка по пустому месту окошка, когда фокуса на кнопках нет', async () => {
    await open()
    await openPop()
    ;(document.activeElement as HTMLElement).blur()
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(pop()).toBeNull()
    expect(document.activeElement).toBe(main())
  })

  it('щелчок мимо закрывает, внутри — нет', async () => {
    await open()
    await openPop()
    fireEvent.pointerDown(box('d2'))
    expect(pop()).toBeTruthy()
    fireEvent.pointerDown(document.body)
    expect(pop()).toBeNull()
  })
})

describe('правила отбора', () => {
  const m = dayModel(DAY)

  it('канва: набор — в порядке дня, пусто и чужие — та же канва целиком', () => {
    expect(pickCanvas(m.canvas, ['d5', 'd2']).columns.map((c) => c.id)).toEqual(['d2', 'd5'])
    expect(pickCanvas(m.canvas, ['d1', 'd2', 'd3', 'd4', 'd5']).tight).toBe(true)
    expect(pickCanvas(m.canvas, [])).toBe(m.canvas)
    expect(pickCanvas(m.canvas, ['d9'])).toBe(m.canvas)
  })

  it('колонка записей без врача справочника видна только среди всех', () => {
    const c = { ...m.canvas, columns: [...m.canvas.columns, { ...column('d1'), key: 'n:Vechi', id: null, name: 'Vechi' }] }
    expect(pickCanvas(c, ['d1', 'd2']).columns.map((x) => x.key)).toEqual(['k:d1', 'k:d2'])
  })

  it('набор: один не хранится, все — пусто', () => {
    expect(orAll(['d1'], [{ id: 'd1' }])).toEqual([])
    expect(remembered(['d1', 'd2'], [{ id: 'd1' }, { id: 'd3' }])).toEqual([])
    savePick(['d1'])
    expect(localStorage.getItem('dp_docs')).toBeNull()
  })

  it('закрытый день клиники: врачи в списке есть, часов нет', () => {
    const closed = { ...m, canvas: { ...m.canvas, hours: [], columns: [] } }
    expect(pickRows(closed).map((r) => [r.id, r.hours])).toEqual(ALL.map((id) => [id, '']))
  })
})
