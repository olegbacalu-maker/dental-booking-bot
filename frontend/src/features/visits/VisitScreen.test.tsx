import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { useParams } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { openScreen } from '../../test/openScreen'
import { ApiError } from '../../types/api'
import type { VisitForm, VisitPage } from './visits'
import { loadVisit, VisitScreen } from './VisitScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках. */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})
/* Мост к оболочке: что заявил экран (`useCommand`) и стоит ли окно оболочки;
   перезагрузка — записью, jsdom документ не меняет. */
const { claims, shell, reload } = vi.hoisted(() => ({
  claims: new Map<string, () => void>(), shell: { on: false }, reload: vi.fn(),
}))
vi.mock('../../app/bridge', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../app/bridge')>(),
  shellOn: () => shell.on,
  useCommand: (id: string, run: (() => void) | null | false | undefined) => {
    if (run) claims.set(id, run)
    else claims.delete(id)
  },
}))
vi.mock('../../hooks/useLive', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../hooks/useLive')>(),
  defaultReload: reload,
}))

const PAGE: VisitPage = {
  appt: { id: 7, when: '16.09.2026 10:00', patient_id: 3, patient: 'Vizita Test', service: 'Consultație',
    doctor: 'Dr. Activ Doi', status: 'confirmed', status_label: 'confirmată', comment: 'de sunat înainte', tpl: false },
  record: { acuze: 'Durere la rece', examen: '', diagnostic: 'Pulpită 26', tratament: 'Trat', recomandari: '',
    created: '18.09.2026 11:58', updated: '', author: 'Director' },
  editable: true,
  note: '',
  fields: [
    { id: 'acuze', label: 'Acuze / motivul prezentării', rows: 2, placeholder: 'Ce acuză pacientul…' },
    { id: 'examen', label: 'Examen obiectiv', rows: 3, placeholder: 'Statusul local…' },
    { id: 'diagnostic', label: 'Diagnostic', rows: 2, placeholder: 'Diagnosticul stabilit…' },
    { id: 'tratament', label: 'Tratament efectuat', rows: 3, placeholder: 'Ce s-a efectuat…' },
    { id: 'recomandari', label: 'Recomandări', rows: 2, placeholder: 'Recomandări pentru pacient…' },
  ],
  templates: [
    { id: 'consult', label: 'Consultație', values: { acuze: 'Prezentare pentru consultație.', examen: 'Mucoasa orală roz.', diagnostic: '', tratament: 'Examen clinic complet.', recomandari: 'Control peste 6 luni.' } },
    { id: 'control', label: 'Control', values: { acuze: 'Prezentare la control programat.', examen: '', diagnostic: '', tratament: '', recomandari: '' } },
  ],
  plan: {
    linked: [{ id: 1, text: 'dinte 26 · Obturație 26 · 500 MDL' }],
    open: [{ id: 2, text: 'Detartraj · 300 MDL', in_lucru: true, price: 300, tpl: false },
      { id: 4, text: 'Consult gratuit', in_lucru: false, price: 0, tpl: false }],
  },
  back: '/admin/all?date=2026-09-16',
}

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
const area = (label: string) => screen.getByLabelText(label) as HTMLTextAreaElement

const BACK = '/admin/all?date=2026-09-16'
const url = (aid: number, back = '') => `/admin/visit/${aid}${back ? `?back=${encodeURIComponent(back)}` : ''}`

/* Номер визита — из параметра пути, как в App.tsx › SCREENS. */
function Routed({ navigate }: { navigate?: (u: string) => void }) {
  const p = useParams()
  return <VisitScreen aid={Number(p.appt_id)} {...(navigate ? { navigate } : {})} />
}

const open = (u: string, navigate?: (u: string) => void) => openScreen(
  '/admin/visit/:appt_id', u, <Routed {...(navigate ? { navigate } : {})} />, loadVisit, navigate)
const here = (r: { state: { location: { pathname: string; search: string } } }) =>
  r.state.location.pathname + r.state.location.search

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  claims.clear()
  shell.on = false
  reload.mockReset()
  vi.restoreAllMocks()
})

/** Вопрос о сольде: хоста окон в проверке нет — `ask` спрашивает `window.confirm`. */
const PRICE_ONE = 'Procedura bifată devine «Finalizat»: „Detartraj · 300 MDL". '
  + 'Prețul de 300 MDL intră în soldul pacientului.'

describe('VisitScreen', () => {
  it('успех: шапка с комментарием, графы с записью, шаблоны, выполненное и открытое, авторство', async () => {
    get.mockResolvedValueOnce(ok(PAGE))
    open(url(7, BACK))
    expect(await screen.findByText(/vizita #7/)).toBeTruthy()
    expect((screen.getByText('Vizita Test') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/patient/3')
    expect(screen.getByText('confirmată')).toBeTruthy()
    expect(screen.getByText(/de sunat înainte/)).toBeTruthy()
    expect((screen.getByText('Înapoi').closest('a') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/all?date=2026-09-16')
    expect(area('Acuze / motivul prezentării').value).toBe('Durere la rece')
    expect(area('Examen obiectiv').value).toBe('')
    expect(area('Examen obiectiv').rows).toBe(3)
    expect(screen.getByRole('button', { name: 'Consultație' })).toBeTruthy()
    expect(screen.getByText('dinte 26 · Obturație 26 · 500 MDL')).toBeTruthy()
    expect(screen.getByLabelText(/Detartraj · 300 MDL/)).toBeTruthy()
    expect(screen.getByText('— în lucru')).toBeTruthy()
    expect(screen.getByText('Înregistrat: 18.09.2026 11:58 · de Director')).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/visits/7?back=%2Fadmin%2Fall%3Fdate%3D2026-09-16', expect.anything())
  })

  it('шаблон заполняет только пустые графы', async () => {
    get.mockResolvedValueOnce(ok(PAGE))
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.click(screen.getByRole('button', { name: 'Consultație' }))
    expect(area('Acuze / motivul prezentării').value).toBe('Durere la rece')
    expect(area('Examen obiectiv').value).toBe('Mucoasa orală roz.')
    expect(area('Diagnostic').value).toBe('Pulpită 26')
    expect(area('Recomandări').value).toBe('Control peste 6 luni.')
  })

  it('без шаблонов у услуг кнопки «Din șablon» нет — только заготовки', async () => {
    get.mockResolvedValueOnce(ok(PAGE))
    open(url(7))
    await screen.findByText(/vizita #7/)
    expect(screen.queryByRole('button', { name: /Din șablon/ })).toBeNull()
    expect(screen.getByText('Șablonul completează doar câmpurile goale')).toBeTruthy()
    expect(screen.getByText('Șabloane generale:')).toBeTruthy()
  })

  it('«Din șablon» — сервер получает отмеченные позиции, заполняются ТОЛЬКО пустые графы', async () => {
    const page: VisitPage = { ...PAGE, appt: { ...PAGE.appt, tpl: true },
      plan: { ...PAGE.plan, open: [{ ...PAGE.plan.open[0]!, tpl: true }, PAGE.plan.open[1]!] } }
    get.mockResolvedValueOnce(ok(page))
    open(url(7))
    await screen.findByText(/vizita #7/)
    expect(screen.getByText(/textele clinicii pentru serviciul vizitei/)).toBeTruthy()
    fireEvent.click(screen.getByRole('checkbox', { name: /Detartraj/ }))
    fireEvent.change(area('Recomandări'), { target: { value: 'scris de medic' } })
    get.mockResolvedValueOnce(ok({ values: { acuze: 'Din tpl acuze', examen: 'Examen 26, 16.02.2026',
      diagnostic: 'NU — câmpul e completat', tratament: '', recomandari: 'NU — scris de medic' } }))
    fireEvent.click(screen.getByRole('button', { name: /Din șablon/ }))
    await waitFor(() => expect(area('Examen obiectiv').value).toBe('Examen 26, 16.02.2026'))
    expect(get).toHaveBeenLastCalledWith('/visits/7/template?done=2')
    expect(area('Acuze / motivul prezentării').value).toBe('Durere la rece')
    expect(area('Diagnostic').value).toBe('Pulpită 26')
    expect(area('Tratament efectuat').value).toBe('Trat')
    expect(area('Recomandări').value).toBe('scris de medic')
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('«Din șablon» без единой пустой графы или без текстов — словом, не молча; отказ — текстом сервера', async () => {
    const page: VisitPage = { ...PAGE, appt: { ...PAGE.appt, tpl: true },
      record: { ...PAGE.record!, examen: 'e', recomandari: 'r' } }
    get.mockResolvedValueOnce(ok(page))
    open(url(7))
    await screen.findByText(/vizita #7/)
    get.mockResolvedValueOnce(ok({ values: { acuze: 'a', examen: 'b', diagnostic: '', tratament: '', recomandari: '' } }))
    fireEvent.click(screen.getByRole('button', { name: /Din șablon/ }))
    expect((await screen.findByRole('status')).textContent).toMatch(/deja completate/)
    expect(get).toHaveBeenLastCalledWith('/visits/7/template')
    fireEvent.change(area('Diagnostic'), { target: { value: '' } })
    expect(screen.queryByRole('status')).toBeNull()
    get.mockResolvedValueOnce(ok({ values: { acuze: '', examen: '', diagnostic: '', tratament: '', recomandari: '' } }))
    fireEvent.click(screen.getByRole('button', { name: /Din șablon/ }))
    expect((await screen.findByRole('status')).textContent).toMatch(/nu au șablon/)
    get.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 500, code: '', text: 'Eroare de test' }, 's'))
    fireEvent.click(screen.getByRole('button', { name: /Din șablon/ }))
    expect((await screen.findByRole('status')).textContent).toBe('Eroare de test')
    expect(area('Diagnostic').value).toBe('')
  })

  it('сохранение: шлёт графы, отмеченные позиции и адрес возврата; страница подменяется, плашка сервера', async () => {
    get.mockResolvedValueOnce(ok(PAGE))
    const after: VisitPage = { ...PAGE, record: { ...PAGE.record!, tratament: 'Detartraj efectuat', updated: '18.09.2026 12:30' },
      plan: { linked: [...PAGE.plan.linked, { id: 2, text: 'Detartraj · 300 MDL' }], open: [PAGE.plan.open[1]!] } }
    post.mockResolvedValueOnce(ok(after, 'ok_visit', 'Consultația a fost salvată'))
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    open(url(7, BACK))
    await screen.findByText(/vizita #7/)
    fireEvent.change(area('Tratament efectuat'), { target: { value: 'Detartraj efectuat' } })
    fireEvent.click(screen.getByLabelText(/Detartraj · 300 MDL/))
    fireEvent.click(screen.getByText('Salvează consultația'))
    expect(await screen.findByText('Consultația a fost salvată')).toBeTruthy()
    expect(asked).toHaveBeenCalledWith(PRICE_ONE)
    expect(post).toHaveBeenCalledWith('/visits/7', {
      tratament: 'Detartraj efectuat', was: { tratament: PAGE.record!.tratament },
      done: [2], back: '/admin/all?date=2026-09-16',
    })
    expect(screen.getByText(/actualizat: 18.09.2026 12:30/)).toBeTruthy()
    expect(screen.getAllByText('Detartraj · 300 MDL').length).toBe(1)
    expect(screen.queryByLabelText(/Detartraj · 300 MDL/)).toBeNull()
  })

  it('графу изменил другой ПК: слова сервера, набранное на месте, повторная запись сверяется с новым текстом', async () => {
    get.mockResolvedValueOnce(ok(PAGE))
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'card_stale', text: 'S-a modificat: Diagnostic',
      data: { now: { diagnostic: 'Carie 26' } } }, 'c'))
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.change(area('Diagnostic'), { target: { value: 'Pulpită 27' } })
    fireEvent.click(screen.getByText('Salvează consultația'))
    expect(await screen.findByText('S-a modificat: Diagnostic')).toBeTruthy()
    expect((area('Diagnostic') as HTMLTextAreaElement).value).toBe('Pulpită 27')
    post.mockResolvedValueOnce(ok(PAGE, 'ok_visit', 'Consultația a fost salvată'))
    fireEvent.click(screen.getByText('Salvează consultația'))
    await screen.findByText('Consultația a fost salvată')
    expect(post.mock.calls.map((c) => [(c[1] as VisitForm).diagnostic, (c[1] as VisitForm).was]))
      .toEqual([['Pulpită 27', { diagnostic: 'Pulpită 26' }], ['Pulpită 27', { diagnostic: 'Carie 26' }]])
  })

  it('отмеченная позиция с ценой: вопрос о сольде; «нет» — ничего не ушло, отметка осталась', async () => {
    /* Отметка финализирует позицию, и цена входит в сольд — как у «Finalizează», поэтому и вопрос тот же. */
    get.mockResolvedValueOnce(ok(PAGE))
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(false)
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.click(screen.getByLabelText(/Detartraj · 300 MDL/))
    fireEvent.click(screen.getByText('Salvează consultația'))
    await waitFor(() => expect(asked).toHaveBeenCalledWith(PRICE_ONE))
    expect(post).not.toHaveBeenCalled()
    expect((screen.getByLabelText(/Detartraj · 300 MDL/) as HTMLInputElement).checked).toBe(true)
  })

  it('позиция без цены — без вопроса; несколько — названы все отмеченные, сумма их цен', async () => {
    const many: VisitPage = { ...PAGE, plan: { linked: [], open: [...PAGE.plan.open,
      { id: 6, text: 'dinte 26 · Obturație 26 · 1500 MDL', in_lucru: false, price: 1500, tpl: false }] } }
    get.mockResolvedValue(ok(many))
    post.mockResolvedValue(ok(many, 'ok_visit', 'Consultația a fost salvată'))
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.click(screen.getByLabelText(/Consult gratuit/))
    fireEvent.click(screen.getByText('Salvează consultația'))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    expect(asked).not.toHaveBeenCalled()
    expect(post.mock.calls[0]?.[1]).toMatchObject({ done: [4] })

    cleanup()
    post.mockClear()
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.click(screen.getByLabelText(/Detartraj · 300 MDL/))
    fireEvent.click(screen.getByLabelText(/Consult gratuit/))
    fireEvent.click(screen.getByLabelText(/Obturație 26/))
    fireEvent.click(screen.getByText('Salvează consultația'))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    expect(asked).toHaveBeenCalledWith('Procedurile bifate devin «Finalizat»: „Detartraj · 300 MDL", '
      + '„Consult gratuit", „dinte 26 · Obturație 26 · 1500 MDL". '
      + 'Suma de 1 800 MDL intră în soldul pacientului.')
    expect(post.mock.calls[0]?.[1]).toMatchObject({ done: [2, 4, 6] })
  })

  it('пустая запись — текст сервера, ввод остаётся', async () => {
    get.mockResolvedValueOnce(ok({ ...PAGE, record: null, plan: { linked: [], open: [] } }))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_visit', text: 'Completați cel puțin o rubrică' }, 'v'))
    open(url(7))
    await screen.findByText(/vizita #7/)
    fireEvent.change(area('Acuze / motivul prezentării'), { target: { value: '  ' } })
    fireEvent.click(screen.getByText('Salvează consultația'))
    expect(await screen.findByText('Completați cel puțin o rubrică')).toBeTruthy()
    expect(area('Acuze / motivul prezentării').value).toBe('  ')
  })

  it('отменённый визит: предупреждение и запись для чтения, без формы', async () => {
    get.mockResolvedValueOnce(ok({ ...PAGE, editable: false, note: 'Vizita este anulată — consultația nu se completează.',
      appt: { ...PAGE.appt, status: 'cancelled', status_label: 'anulată' } }))
    open(url(7))
    expect(await screen.findByText('Vizita este anulată — consultația nu se completează.')).toBeTruthy()
    expect(screen.queryByText('Salvează consultația')).toBeNull()
    expect(screen.getByText('Acuze / motivul prezentării:')).toBeTruthy()
    expect(screen.getByText('Durere la rece')).toBeTruthy()
    expect(screen.queryByText('Examen obiectiv:')).toBeNull()
    expect(screen.getByText(/Înregistrat: 18.09.2026 11:58/)).toBeTruthy()
  })

  it('визита нет — 404 своим текстом; 401 — уход на вход', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 404, code: '', text: '' }, 's'))
    open(url(7))
    expect(await screen.findByText('Vizita nu există sau este o notă fără pacient.')).toBeTruthy()
    cleanup()
    get.mockRejectedValue(new ApiError({ kind: 'unauthenticated' }, 'u'))
    const navigate = vi.fn()
    open(url(7), navigate)
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin/login?next=x'))
  })

  it('чужой ?back — серверу как есть, а на экране и в POST только эхо сервера', async () => {
    get.mockResolvedValueOnce(ok({ ...PAGE, back: '/admin/patient/3' }))
    post.mockResolvedValueOnce(ok({ ...PAGE, back: '/admin/patient/3' }, 'ok_visit', 'Consultația a fost salvată'))
    open(url(7, 'http://evil.example'))
    await screen.findByText(/vizita #7/)
    expect(get).toHaveBeenCalledWith('/visits/7?back=http%3A%2F%2Fevil.example', expect.anything())
    expect((screen.getByText('Înapoi').closest('a') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/patient/3')
    expect(document.querySelector('a[href*="evil"]')).toBeNull()
    fireEvent.click(screen.getByText('Salvează consultația'))
    await screen.findByText('Consultația a fost salvată')
    expect(post).toHaveBeenCalledWith('/visits/7', expect.objectContaining({ back: '/admin/patient/3' }))
    expect(document.querySelector('a[href*="evil"]')).toBeNull()
  })

  it('F5: сохранение адрес не пишет, и свежий роутер на том же адресе просит то же', async () => {
    get.mockResolvedValue(ok(PAGE))
    post.mockResolvedValueOnce(ok(PAGE, 'ok_visit', 'Consultația a fost salvată'))
    /* адрес документа jsdom живёт между проверками файла — берём свой */
    window.history.replaceState(null, '', '/document')
    const { router } = open(url(7, BACK))
    await screen.findByText(/vizita #7/)
    const doc = window.location.href
    fireEvent.click(screen.getByText('Salvează consultația'))
    await screen.findByText('Consultația a fost salvată')
    /* ни роутером, ни мимо него (history напрямую) */
    expect(here(router)).toBe(url(7, BACK))
    expect(window.location.href).toBe(doc)
    const asked = get.mock.calls.at(-1)?.[0] as string
    expect(asked).toBe('/visits/7?back=%2Fadmin%2Fall%3Fdate%3D2026-09-16')
    const at = here(router)
    cleanup()
    get.mockClear()
    open(at)
    await screen.findByText(/vizita #7/)
    expect(get).toHaveBeenCalledTimes(1)
    expect(get).toHaveBeenCalledWith(asked, expect.anything())
  })

  it('переход роутером на другой визит: пока ответа нет — ожидание, а не прежняя форма', async () => {
    let release: (v: ApiResult<VisitPage>) => void = () => {}
    get.mockResolvedValueOnce(ok(PAGE)).mockReturnValueOnce(new Promise((r) => { release = r }))
    post.mockResolvedValueOnce(ok({ ...PAGE, appt: { ...PAGE.appt, id: 8 } }, 'ok_visit', 'Consultația a fost salvată'))
    const { router } = open(url(7, BACK))
    await screen.findByText(/vizita #7/)
    act(() => { void router.navigate(url(8, BACK)) })
    await waitFor(() => expect(screen.queryByText('Salvează consultația')).toBeNull())
    expect(screen.queryByText(/vizita #7/)).toBeNull()
    expect(document.querySelector('section.dp-react-root')?.getAttribute('aria-busy')).toBe('true')
    expect(get).toHaveBeenLastCalledWith('/visits/8?back=%2Fadmin%2Fall%3Fdate%3D2026-09-16', expect.anything())
    await act(async () => { release(ok({ ...PAGE, appt: { ...PAGE.appt, id: 8 } })) })
    expect(await screen.findByText(/vizita #8/)).toBeTruthy()
    fireEvent.click(screen.getByText('Salvează consultația'))
    await screen.findByText('Consultația a fost salvată')
    expect(post).toHaveBeenCalledWith('/visits/8', expect.anything())
  })
})

/* Несохранённый дневник при уходе: без вопроса набранное пропадало молча.
   Блокер — у страницы (владельца), окно — `ask`; F5 и закрытие —
   `useUnsavedPage`, как у одонтограммы и пародонтограммы. */
describe('вопрос при уходе с несохранённым дневником', () => {
  const Q = 'Consultația are modificări nesalvate. Părăsiți consultația fără să le salvați?'
  const unload = () => {
    const e = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(e)
    return e.defaultPrevented
  }
  const show = async () => {
    get.mockResolvedValue(ok(PAGE))
    const r = open(url(7, BACK))
    await screen.findByText(/vizita #7/)
    return r
  }

  it('нетронутый дневник — уход без вопроса', async () => {
    const { router } = await show()
    const confirm = vi.spyOn(window, 'confirm')
    fireEvent.click(screen.getByText('Înapoi'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/all'))
    expect(confirm).not.toHaveBeenCalled()
    expect(unload()).toBe(false)
  })

  it('графа или отметка плана — вопрос; отказ — на месте, ввод цел; согласие — уход', async () => {
    const { router } = await show()
    fireEvent.change(area('Examen obiectiv'), { target: { value: 'ciornă' } })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    fireEvent.click(screen.getByText('Înapoi'))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(Q))
    expect(here(router)).toBe(url(7, BACK))
    expect(area('Examen obiectiv').value).toBe('ciornă')
    /* фиша пациента и другой визит — тоже уход */
    confirm.mockReturnValueOnce(false)
    fireEvent.click(screen.getByText('Fișa pacientului'))
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2))
    confirm.mockReturnValueOnce(false)
    await act(() => router.navigate(url(8, BACK)))
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(3))
    expect(here(router)).toBe(url(7, BACK))
    /* графу вернули как было — но отметка позиции тоже черновик */
    fireEvent.change(area('Examen obiectiv'), { target: { value: '' } })
    fireEvent.click(screen.getByLabelText(/Consult gratuit/))
    confirm.mockReturnValueOnce(true)
    fireEvent.click(screen.getByText('Înapoi'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/all'))
    expect(confirm).toHaveBeenCalledTimes(4)
    expect(confirm).toHaveBeenLastCalledWith(Q)
  })

  it('записанный дневник — уход без вопроса', async () => {
    const { router } = await show()
    fireEvent.change(area('Tratament efectuat'), { target: { value: 'Detartraj efectuat' } })
    post.mockResolvedValueOnce(ok({ ...PAGE, record: { ...PAGE.record!, tratament: 'Detartraj efectuat' } }, 'ok_visit', 'Consultația a fost salvată'))
    fireEvent.click(screen.getByText('Salvează consultația'))
    await screen.findByText('Consultația a fost salvată')
    const confirm = vi.spyOn(window, 'confirm')
    await waitFor(() => expect(unload()).toBe(false))    // «чисто» стол сообщает эффектом
    fireEvent.click(screen.getByText('Înapoi'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/all'))
    expect(confirm).not.toHaveBeenCalled()
  })

  it('без оболочки — beforeunload только с черновиком; в окне оболочки F5 спрашивает своим окном', async () => {
    await show()
    expect(claims.has('act:reload')).toBe(false)
    fireEvent.change(area('Examen obiectiv'), { target: { value: 'ciornă' } })
    expect(unload()).toBe(true)
    cleanup()
    shell.on = true
    await show()
    fireEvent.change(area('Examen obiectiv'), { target: { value: 'ciornă' } })
    expect(unload()).toBe(false)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    act(() => claims.get('act:reload')!())
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
      'Consultația are modificări nesalvate. Reîncărcați pagina fără să le salvați?'))
    expect(reload).not.toHaveBeenCalled()
    confirm.mockReturnValueOnce(true)
    act(() => claims.get('act:reload')!())
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1))
  })
})
