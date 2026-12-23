import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../types/api'
import { CAN, CAN_DOC, form, list, ok, order, row } from '../../test/lab'
import { allowMotion, endTransition } from '../../test/motion'
import { openScreen } from '../../test/openScreen'
import { LabListScreen, loadLabList } from './LabListScreen'

/* Список «Laborator»: строки и фильтры с сервера, шаги строки — словами
   сервера, этап и переделка — своими окнами, новый заказ — пациент поиском,
   окно по `/api/lab/form`, цена — только с правом на деньги. */

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const nav = vi.fn()
function open(url = '/admin/lab') {
  return openScreen('/admin/lab', url, <LabListScreen navigate={nav} />, loadLabList, nav).router
}

afterEach(() => { cleanup(); get.mockReset(); post.mockReset(); nav.mockReset(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('LabListScreen', () => {
  it('строки: опоздание красным, визит без работы, цена с правом на деньги, пустые фильтры спрятаны', async () => {
    get.mockResolvedValue(ok(list([
      row(),
      row({ id: 2, nr: 44, patient: 'Elena Cara', late: false, due_in: 1, visit_wait: true,
        next_appt: { id: 9, starts_at: '', date: '2026-11-15', time: '09:30', doctor: 'Dr. Elena Rusu', day: 'maine' } }),
    ])))
    open()
    const tr = (await screen.findByText('Ion Popescu')).closest('tr')!
    expect(tr.className).toContain('lb-late-r')
    expect(tr.textContent).toContain('Întârziat')
    expect(tr.textContent).toContain('2 zile în urmă')
    expect(tr.textContent).toContain('1.800')
    const tr2 = screen.getByText('Elena Cara').closest('tr')!
    expect(tr2.className).toContain('lb-warn-r')
    expect(tr2.textContent).toContain('mâine')
    expect(tr2.textContent).toContain('09:30')
    const menu = screen.getByRole('navigation', { name: 'Comenzi laborator' })
    const visit = within(menu).getByRole('button', { name: /Programare fără lucrare/ })
    expect(visit.querySelector('.rg-n')!.className).toContain('bad')
    expect(within(menu).getByRole('button', { name: /În lucru/ }).getAttribute('aria-current')).toBe('page')
    expect(within(menu).queryByRole('button', { name: /Anulate/ })).toBeNull()
    expect(screen.getByRole('columnheader', { name: 'Preț lab.' })).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/lab', expect.anything())
  })

  it('без права на деньги — ни колонки, ни суммы', async () => {
    const r = row()
    delete r.total_bani
    get.mockResolvedValue(ok(list([r], { can: CAN_DOC })))
    open()
    await screen.findByText('Ion Popescu')
    expect(screen.queryByRole('columnheader', { name: 'Preț lab.' })).toBeNull()
    expect(document.body.textContent).not.toContain('preț laborator')
  })

  it('меню слева: фильтр — в адрес и в запрос, заголовок — пункт меню', async () => {
    get.mockResolvedValue(ok(list([row()])))
    const router = open()
    await screen.findByText('Ion Popescu')
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Comenzi laborator' })).getByRole('button', { name: /Întârziate/ }))
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/lab?f=intarziate', expect.anything()))
    expect(router.state.location.search).toBe('?f=intarziate')
    expect(await screen.findByText('Întârziate', { selector: '.lb-ttl' })).toBeTruthy()
  })

  it('главный шаг строки — команда сервера, потом список перечитан; отказ — словами сервера', async () => {
    get.mockResolvedValue(ok(list([row()])))
    post.mockResolvedValueOnce(ok(null, 'ok_lab_step', 'Pasul e notat'))
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'lab_step', text: 'Pasul nu se potrivește' }, 'c'))
    open()
    const tr = (await screen.findByText('Ion Popescu')).closest('tr')!
    fireEvent.click(within(tr).getByRole('button', { name: /E gata/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/lab/order/1/step', { to: 'gata', note: '' }))
    expect(await screen.findByText('Pasul e notat')).toBeTruthy()
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
    fireEvent.click(within(screen.getByText('Ion Popescu').closest('tr')!).getByRole('button', { name: /E gata/ }))
    expect(await screen.findByText('Pasul nu se potrivește')).toBeTruthy()
  })

  it('повтор после команды держит прежний список до ответа: меню и таблица не гаснут', async () => {
    let answer: (v: unknown) => void = () => {}
    get.mockResolvedValueOnce(ok(list([row()])))
    get.mockImplementationOnce(() => new Promise((r) => { answer = r }))
    post.mockResolvedValueOnce(ok(null, 'ok_lab_step', 'Pasul e notat'))
    open()
    const tr = (await screen.findByText('Ion Popescu')).closest('tr')!
    fireEvent.click(within(tr).getByRole('button', { name: /E gata/ }))
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
    const root = document.querySelector('.dp-react-root')!
    await waitFor(() => expect(root.getAttribute('aria-busy')).toBe('true'))
    expect(screen.getByText('Ion Popescu')).toBeTruthy()
    expect(within(screen.getByRole('navigation', { name: 'Comenzi laborator' })).getByRole('button', { name: /În lucru/ })
      .querySelector('.rg-n')).toBeTruthy()
    answer(ok(list([row({ patient: 'Elena Cara' })])))
    expect(await screen.findByText('Elena Cara')).toBeTruthy()
    expect(root.getAttribute('aria-busy')).toBeNull()
  })

  it('после примерки: «Refacere» — причина и кто платит обязательны, уходят в тело', async () => {
    const steps = [{ act: 'finalizat' as const, label: 'Finalizează', main: true }, { act: 'etapa' as const, label: 'Etapa următoare', main: false },
      { act: 'refacere' as const, label: 'Refacere', main: false }]
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/form') ? ok(form()) : ok(list([row({ status: 'proba', status_label: 'La probă', late: false, in_lab: false, steps })]))))
    post.mockResolvedValue(ok(null, 'ok_lab_refacere', 'Trimis la refacere'))
    open()
    const tr = (await screen.findByText('Ion Popescu')).closest('tr')!
    expect(within(tr).getByRole('button', { name: /Etapa următoare/ })).toBeTruthy()
    fireEvent.click(within(tr).getByRole('button', { name: /Refacere/ }))
    const dlg = await screen.findByRole('dialog', { name: /Refacere/ })
    fireEvent.click(await within(dlg).findByRole('button', { name: 'Ocluzie' }))
    fireEvent.click(within(dlg).getByRole('button', { name: 'Laboratorul (garanție)' }))
    fireEvent.change(within(dlg).getByRole('textbox'), { target: { value: 'contact înalt pe 26' } })
    fireEvent.click(within(dlg).getByRole('button', { name: /Trimite la refacere/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/lab/order/1/refacere',
      { cause: 'ocluzie', payer: 'laborator', due_on: '', note: 'contact înalt pe 26' }))
  })

  it('окно шага с движением гаснет: «Renunță» закрывает, узел стоит до конца перехода', async () => {
    allowMotion()
    const steps = [{ act: 'finalizat' as const, label: 'Finalizează', main: true }, { act: 'refacere' as const, label: 'Refacere', main: false }]
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/form') ? ok(form()) : ok(list([row({ status: 'proba', status_label: 'La probă', late: false, in_lab: false, steps })]))))
    open()
    fireEvent.click(within((await screen.findByText('Ion Popescu')).closest('tr')!).getByRole('button', { name: /Refacere/ }))
    const dlg = await screen.findByRole('dialog', { name: /Refacere/ }) as HTMLDialogElement
    fireEvent.click(within(dlg).getByRole('button', { name: 'Renunță' }))
    expect([dlg.open, dlg.isConnected]).toEqual([false, true])
    endTransition(dlg)
    expect(dlg.isConnected).toBe(false)
  })

  it('отмена заказа спрашивает причину', async () => {
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/order/')
      ? ok({ order: order(), steps: [{ act: 'cancel', label: 'Anulează comanda', main: false }], can: CAN_DOC })
      : url.startsWith('/lab/form') ? ok(form()) : ok(list([row()]))))
    post.mockResolvedValue(ok(null, 'ok_lab_cancel', 'Comanda e anulată'))
    open()
    fireEvent.click(within((await screen.findByText('Ion Popescu')).closest('tr')!).getByRole('button', { name: /Deschide comanda/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Comandă la laborator' })
    fireEvent.click(within(dlg).getByRole('button', { name: /Anulează comanda/ }))
    const why = await screen.findByRole('dialog', { name: 'Anulează comanda' })
    fireEvent.click(within(why).getByRole('button', { name: /Anulează comanda/ }))
    expect(post).not.toHaveBeenCalled()
    fireEvent.change(within(why).getByRole('textbox'), { target: { value: 'pacientul a amânat' } })
    fireEvent.click(within(why).getByRole('button', { name: /Anulează comanda/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/lab/order/1/cancel', { why: 'pacientul a amânat' }))
  })

  it('правка открытого заказа: дата отправки не уходит, строка — целиком со своим id, цена без права не уходит', async () => {
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/order/')
      ? ok({ order: order({ status: 'trimis', status_label: 'Trimis la laborator' }), steps: [], can: CAN_DOC })
      : url.startsWith('/lab/form') ? ok(form({ can: CAN_DOC })) : ok(list([row()]))))
    post.mockResolvedValue(ok(null, 'ok_lab_save', 'Comanda e salvată'))
    open()
    fireEvent.click(within((await screen.findByText('Ion Popescu')).closest('tr')!).getByRole('button', { name: /Deschide comanda/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Comandă la laborator' })
    expect(dlg.textContent).not.toContain('Preț laborator')
    fireEvent.click(within(dlg).getByRole('button', { name: /^Salvează$/ }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    const body = post.mock.calls[0]![1] as Record<string, unknown>
    expect(post.mock.calls[0]![0]).toBe('/lab/order/1')
    expect(body).not.toHaveProperty('sent_on')
    expect(body.items).toEqual([{ id: 11, plan_item_id: 3, work: 'Coroană', material: 'Metalo-ceramică', shade: 'A2', teeth: [26], qty: 1, grp: null }])
    expect(body).not.toHaveProperty('appointment_id')
  })

  it('поиск без находок — «Nimic în acest filtru», а не «ещё нет ни одного заказа»', async () => {
    const zero = { lucru: 0, intarziate: 0, ridicat: 0, primite: 0, vizita: 0, finalizate: 0, anulate: 0, toate: 0 }
    get.mockResolvedValue(ok(list([], { total: 3, counts: zero })))
    open('/admin/lab?q=nimeni')
    expect(await screen.findByText('Nimic în acest filtru.')).toBeTruthy()
    expect(screen.queryByText(/Încă nu e nicio comandă/)).toBeNull()
  })

  const openPriced = async () => {
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/order/')
      ? ok({ order: order({ status: 'trimis', status_label: 'Trimis la laborator' }), steps: [], can: CAN })
      : url.startsWith('/lab/form') ? ok(form()) : ok(list([row()]))))
    post.mockResolvedValue(ok(null, 'ok_lab_save', 'Comanda e salvată'))
    open()
    fireEvent.click(within((await screen.findByText('Ion Popescu')).closest('tr')!).getByRole('button', { name: /Deschide comanda/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Comandă la laborator' })
    const price = dlg.querySelector<HTMLInputElement>('.lb-price')!
    /* по знаку, как с клавиатуры: ошибка была в том, что поле само переписывало недописанное */
    const type = (s: string) => {
      fireEvent.change(price, { target: { value: '' } })
      for (const ch of s) fireEvent.change(price, { target: { value: price.value + ch } })
    }
    const sent = () => (post.mock.calls.at(-1)![1] as { items: { price_bani: number | null }[] }).items[0]!.price_bani
    return { dlg, price, type, sent }
  }

  it.each([['12,50', 1250], ['12.5', 1250], ['0,05', 5], ['1.800', 180000], ['1.800,50', 180050], ['12,', 1200], ['', null]])(
    'цена набором «%s» — в поле как набрано, уходит %s бань', async (typed, bani) => {
      const { dlg, price, type, sent } = await openPriced()
      expect(price.value).toBe('1800')
      type(typed)
      expect(price.value).toBe(typed)
      fireEvent.click(within(dlg).getByRole('button', { name: /^Salvează$/ }))
      await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
      expect(sent()).toBe(bani)
    })

  it.each(['Esc', 'крестик'])('несохранённая правка: %s спрашивает, «нет» оставляет окно с правкой, «да» закрывает', async (how) => {
    const { dlg, price, type } = await openPriced()
    const shut = () => (how === 'Esc' ? fireEvent.keyDown(price, { key: 'Escape' }) : fireEvent.click(within(dlg).getByRole('button', { name: 'Închide' })))
    const no = vi.spyOn(window, 'confirm').mockReturnValue(false)
    type('2000')
    shut()
    await waitFor(() => expect(no).toHaveBeenCalledWith('Comanda are modificări nesalvate. Închideți fără să le salvați?'))
    expect((dlg as HTMLDialogElement).open).toBe(true)
    expect(price.value).toBe('2000')
    no.mockReturnValue(true)
    shut()
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Comandă la laborator' })).toBeNull())
  })

  it('без правки и после возврата к прежнему окно закрывается без вопроса; лист по несохранённому — с вопросом', async () => {
    const { dlg, type } = await openPriced()
    const no = vi.spyOn(window, 'confirm').mockReturnValue(false)
    type('2000')
    fireEvent.click(within(dlg).getByRole('button', { name: /Fișa de comandă/ }))
    await waitFor(() => expect(no).toHaveBeenCalledWith('Pe fișa de comandă ajunge doar ce e salvat. Continuați fără să salvați modificările?'))
    expect(nav).not.toHaveBeenCalled()
    type('1800')
    fireEvent.click(within(dlg).getByRole('button', { name: 'Închide' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Comandă la laborator' })).toBeNull())
    expect(no).toHaveBeenCalledTimes(1)
  })

  it.each(['12,5,0', '12 50'])('цена «%s», которую не прочесть, не уходит: поле помечено, слова рядом', async (typed) => {
    const { dlg, price, type } = await openPriced()
    type(typed)
    fireEvent.click(within(dlg).getByRole('button', { name: /^Salvează$/ }))
    expect((await within(dlg).findByRole('alert')).textContent).toBe('Prețul nu e clar. Scrieți, de exemplu, 1800 sau 12,50')
    expect(price.closest('.rg-f')!.className).toContain('lb-bad')
    expect(post).not.toHaveBeenCalled()
  })

  const APPTS = [
    { id: 51, date: '2026-11-20', time: '10:00', doctor: 'Dr. Elena Rusu', service: 'Consultație' },
    { id: 52, date: '2026-11-28', time: '12:30', doctor: 'Dr. Elena Rusu', service: 'Probă' },
  ]
  const openOrder = async (o: Parameters<typeof order>[0]) => {
    get.mockImplementation((url: string) => Promise.resolve(url.startsWith('/lab/order/')
      ? ok({ order: order({ status: 'trimis', status_label: 'Trimis la laborator', due_on: '2026-11-25', ...o }), steps: [], can: CAN_DOC })
      : url.startsWith('/lab/form') ? ok(form({ can: CAN_DOC, appts: APPTS })) : ok(list([row()]))))
    post.mockResolvedValue(ok(null, 'ok_lab_save', 'Comanda e salvată'))
    open()
    fireEvent.click(within((await screen.findByText('Ion Popescu')).closest('tr')!).getByRole('button', { name: /Deschide comanda/ }))
    return screen.findByRole('dialog', { name: 'Comandă la laborator' })
  }

  it('связь с визитом: будущие визиты сервера, выбранный уходит appointment_id, раньше срока — подсказка', async () => {
    const dlg = await openOrder({})
    const pick = within(dlg).getByRole('combobox', { name: 'Pentru programarea' })
    expect([...pick.querySelectorAll('option')].map((x) => x.textContent)).toEqual([
      '— cea mai apropiată programare', '20.11 · 10:00 · Dr. Elena Rusu · Consultație', '28.11 · 12:30 · Dr. Elena Rusu · Probă'])
    const hint = () => pick.closest('.rg-f')!.querySelector('small.hint')!
    expect(hint().textContent).toBe('')
    fireEvent.change(pick, { target: { value: '51' } })
    expect([hint().textContent, hint().classList.contains('lb-hint-warn')])
      .toEqual(['Lucrarea vine abia pe 25.11 — după această programare.', true])
    fireEvent.change(pick, { target: { value: '52' } })
    expect(hint().textContent).toBe('')
    fireEvent.click(within(dlg).getByRole('button', { name: /^Salvează$/ }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    expect((post.mock.calls[0]![1] as Record<string, unknown>).appointment_id).toBe(52)
  })

  it('связь с отменённым визитом видна строкой «nu mai e activă»; «cea mai apropiată» снимает её — null', async () => {
    const dlg = await openOrder({ appointment_id: 50,
      appt: { id: 50, date: '2026-11-18', time: '09:00', doctor: 'Dr. Elena Rusu', service: 'Probă', live: false } })
    const pick = within(dlg).getByRole('combobox', { name: 'Pentru programarea' }) as HTMLSelectElement
    expect([pick.value, pick.selectedOptions[0]!.textContent])
      .toEqual(['50', '18.11 · 09:00 · Dr. Elena Rusu · Probă — nu mai e activă'])
    expect(pick.closest('.rg-f')!.querySelector('small.hint')!.textContent)
      .toBe('Programarea nu mai e activă — comanda ține de cea mai apropiată programare a pacientului.')
    fireEvent.change(pick, { target: { value: '' } })
    fireEvent.click(within(dlg).getByRole('button', { name: /^Salvează$/ }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    expect(post.mock.calls[0]![1]).toHaveProperty('appointment_id', null)
  })

  it('новый заказ из списка: пациент поиском, окно по форме сервера, две работы одним заказом', async () => {
    get.mockImplementation((url: string) => {
      if (url.startsWith('/patients?')) return Promise.resolve(ok({ rows: [{ id: 2, name: 'Ion Popescu', phone: '069' }] }))
      if (url.startsWith('/lab/form')) return Promise.resolve(ok(form()))
      if (url.startsWith('/lab/due')) return Promise.resolve(ok({ due_on: '2026-11-25' }))
      return Promise.resolve(ok(list([])))
    })
    post.mockResolvedValue(ok({ id: 7, nr: 45 }, 'ok_lab_new', 'Comanda nr. 45 e trimisă'))
    open()
    fireEvent.click(await screen.findByRole('button', { name: /Prima comandă/ }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Pacient' }), { target: { value: 'Ion' } })
    fireEvent.click(await screen.findByRole('button', { name: /Ion Popescu/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Comandă la laborator' })
    await waitFor(() => expect(get).toHaveBeenCalledWith('/lab/form?pid=2', expect.anything()))
    fireEvent.change(within(dlg).getAllByRole('combobox')[0]!, { target: { value: 'Coroană' } })
    fireEvent.click(within(dlg).getByRole('button', { name: /încă o lucrare/ }))
    fireEvent.click(within(dlg).getByRole('button', { name: /Punte zirconiu 44–46/ }))
    expect(within(dlg).getAllByRole('tab')).toHaveLength(2)
    await waitFor(() => expect(dlg.querySelector<HTMLInputElement>('input[type=date][min]')!.value).toBe('2026-11-25'))
    fireEvent.click(within(dlg).getByRole('button', { name: /Trimite și tipărește/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/lab/order', expect.objectContaining({
      pid: 2, lab_id: 1, doctor_id: 'er', sent_on: '2026-11-14', due_on: '2026-11-25',
      items: [expect.objectContaining({ work: 'Coroană', teeth: [], plan_item_id: null }),
        expect.objectContaining({ work: 'Punte', material: 'Zirconiu', teeth: [44, 45, 46], plan_item_id: 5 })],
    })))
    await waitFor(() => expect(nav).toHaveBeenCalledWith('/admin/lab/7/tipar?back=%2Fadmin%2Flab'))
  })
})
