import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import type { ServicesData } from './settings'
import { openScreen } from '../../test/openScreen'
import { loadServicesSettings, ServicesSettingsScreen } from './ServicesSettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})

const DATA: ServicesData = {
  services: [
    { id: 'consult', ro: 'Consultație', ru: 'Консультация', price: 'gratuit', duration: 60, color: '', urgent: false, docs: [] },
    { id: 'pain', ro: 'Durere acută', ru: 'Острая боль', price: '', duration: 60, color: 'red', urgent: true, docs: ['d2'] },
  ],
  palette: { green: 'verde', red: 'roșu' },
  durations: [5, 10, 15, 20, 30, 45, 60, 90, 120],
  dur_step: 5,
  dur_max: 240,
  recalls: [0, 3, 4, 6, 9, 12, 24],
  doctors: [{ id: 'd2', name: 'Dr. Doi' }, { id: 'd3', name: 'Dr. Trei' }],
}

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
const input = (label: string) => screen.getByLabelText(label) as HTMLInputElement
/** Дождаться таблицы и открыть все строки карандашом: в покое строка — сводка без полей, поля — в фише под ней. */
async function openAll() {
  await screen.findByText('Consultație')
  for (const b of screen.queryAllByRole('button', { name: /^Editează: / })) fireEvent.click(b)
}

const open = (navigate?: (url: string) => void) => openScreen(
  '/admin/settings/services', '/admin/settings/services',
  <ServicesSettingsScreen {...(navigate ? { navigate } : {})} />, loadServicesSettings, navigate)

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
})

describe('ServicesSettingsScreen', () => {
  it('строки: цена, длительность, цвет, срочность, врачи галочками', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    open()
    await openAll()
    expect(screen.getByDisplayValue('Consultație')).toBeTruthy()
    expect(input('Preț 1').value).toBe('gratuit')
    expect((screen.getByLabelText('Durată 2') as HTMLSelectElement).value).toBe('60')
    expect((screen.getByLabelText('Culoare 2') as HTMLSelectElement).value).toBe('red')
    expect(input('urgent 2').checked).toBe(true)
    expect(input('urgent 1').checked).toBe(false)
    expect(screen.getAllByText('gol = toți').length).toBe(1)
    expect(document.querySelectorAll('tbody tr.sv-sum').length).toBe(2)
    const panels = document.querySelectorAll('tbody tr.sv-panel')
    expect(panels.length).toBe(2)
    const docs2 = panels[1]?.querySelectorAll('.dp-svc-docs input') as NodeListOf<HTMLInputElement>
    expect(docs2[0]?.checked).toBe(true)
    expect(docs2[1]?.checked).toBe(false)
  })

  it('добавить, поправить, удалить, сохранить: в теле только тронутое', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    post.mockResolvedValueOnce(ok({ ...DATA, services: [DATA.services[1]!, { id: 's1', ro: 'Albire', ru: 'Albire', price: '1500 MDL', duration: 90, color: 'green', urgent: false, docs: ['d3'] }] }, 'ok_set', 'Setări salvate'))
    open()
    await openAll()
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă serviciu' }))
    fireEvent.change(input('Denumire (RO) 3'), { target: { value: 'Albire' } })
    fireEvent.change(input('Preț 3'), { target: { value: '1500 MDL' } })
    fireEvent.change(screen.getByLabelText('Durată 3'), { target: { value: '90' } })
    fireEvent.change(screen.getByLabelText('Culoare 3'), { target: { value: 'green' } })
    const docs3 = document.querySelectorAll('tbody tr.sv-panel')[2]?.querySelectorAll('.dp-svc-docs input') as NodeListOf<HTMLInputElement>
    fireEvent.click(docs3[1] as HTMLInputElement)
    fireEvent.click(screen.getByRole('button', { name: 'Șterge serviciul 1' }))
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Setări salvate')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/services', { services: {}, removed: ['consult'],
      new: [{ ro: 'Albire', ru: '', price: '1500 MDL', duration: 90, color: 'green', urgent: false, docs: ['d3'], recall: 0, where: 'agenda' }],
      was: { consult: DATA.services[0] }, scope: 'agenda' })
    expect(screen.getAllByText('Albire').length).toBeGreaterThan(0)
    expect(screen.queryByText('Consultație')).toBeNull()
    expect(document.querySelectorAll('tbody input[type=text]')).toHaveLength(0)
  })

  it('только вид агенды — строки «только plan» не видны и не уходят, тело со scope, «În plan» у строки', async () => {
    const plan = { id: 's9', ro: 'Coroană zirconiu', ru: 'Коронка', price: '5000', duration: 60, color: '', urgent: false, docs: [], where: 'plan' as const, cat: 'c1' }
    get.mockResolvedValueOnce(ok({ ...DATA, services: [{ ...DATA.services[0]!, where: 'both' as const }, plan, { ...DATA.services[1]!, where: 'agenda' as const }],
      cats: [{ id: 'c1', name: 'Protetică' }] }))
    post.mockResolvedValueOnce(ok({ ...DATA, services: [{ ...DATA.services[0]!, where: 'agenda' as const }, plan, { ...DATA.services[1]!, where: 'agenda' as const }] },
      'ok_set', 'Setări salvate'))
    open()
    await openAll()
    expect(screen.queryByText('Coroană zirconiu')).toBeNull()
    expect(document.querySelectorAll('tbody tr.sv-sum').length).toBe(2)
    const w1 = input('În plan 1')
    expect(w1.checked).toBe(true)
    expect(input('În plan 2').checked).toBe(false)
    fireEvent.click(w1)
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă serviciu' }))
    expect(input('În plan 3').checked).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Șterge serviciul 3' }))
    expect(screen.getByRole('link', { name: 'Servicii și tarife' }).getAttribute('href')).toBe('/admin/tarife')
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Setări salvate')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/services', { services: { consult: { where: 'agenda' } }, new: [], removed: [],
      was: { consult: { where: 'both' } }, scope: 'agenda' })
    /* ответ несёт и прайс — экран снова показывает только агенду */
    expect(screen.queryByText('Coroană zirconiu')).toBeNull()
    expect(document.querySelector('tbody tr.sv-sum')!.textContent).not.toContain('Plan')
  })

  it('колонка «Rechemare» — белый список сервера, заданный срок бирюзой, значение переживает соседнюю правку', async () => {
    get.mockResolvedValueOnce(ok({ ...DATA, services: [{ ...DATA.services[0]!, recall: 6 }, DATA.services[1]!] }))
    post.mockResolvedValueOnce(ok(DATA, 'ok_set', 'Setări salvate'))
    open()
    await openAll()
    const rc1 = screen.getByLabelText('Rechemare 1') as HTMLSelectElement
    expect(rc1.value).toBe('6')
    expect(rc1.className).toContain('dp-rc-set')
    expect(Array.from(rc1.options).map((o) => o.textContent)).toEqual(['—', '3 luni', '4 luni', '6 luni', '9 luni', '12 luni', '24 luni'])
    const rc2 = screen.getByLabelText('Rechemare 2') as HTMLSelectElement
    expect(rc2.value).toBe('0')
    expect(rc2.className).not.toContain('dp-rc-set')
    expect(screen.getByText(/«Rechemare»: după cât timp/)).toBeTruthy()
    /* соседняя правка цены срок не шлёт; у второй строки ключа не было — в `was` его нет */
    fireEvent.change(input('Preț 1'), { target: { value: '1200 MDL' } })
    fireEvent.change(rc2, { target: { value: '12' } })
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Setări salvate')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/services', {
      services: { consult: { price: '1200 MDL' }, pain: { recall: 12 } }, new: [], removed: [],
      was: { consult: { price: 'gratuit' }, pain: {} }, scope: 'agenda' })
  })

  it('длительность: быстрые значения и «Altă durată…»; 25 уходит числом, 7 запирает сохранение', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    post.mockResolvedValueOnce(ok(DATA, 'ok_set', 'Setări salvate'))
    open()
    await openAll()
    const dur = screen.getByLabelText('Durată 1') as HTMLSelectElement
    expect(Array.from(dur.options).map((o) => o.textContent)).toEqual(
      ['5 min', '10 min', '15 min', '20 min', '30 min', '45 min', '60 min', '90 min', '120 min', 'Altă durată…'])
    fireEvent.change(dur, { target: { value: 'other' } })
    const inp = screen.getByLabelText('Durată 1 (min)') as HTMLInputElement
    const save = screen.getByRole('button', { name: /Salvează serviciile/ }) as HTMLButtonElement
    fireEvent.change(inp, { target: { value: '7' } })
    expect(save.disabled).toBe(true)
    expect(document.querySelector('.dp-dur-rule.bad')?.textContent).toBe('din 5 în 5 minute, cel mult 240')
    fireEvent.change(inp, { target: { value: '25' } })
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await waitFor(() => expect(post).toHaveBeenCalled())
    const sent = post.mock.calls[0]?.[1] as { services: Record<string, { duration: number }> }
    expect(sent.services.consult?.duration).toBe(25)
  })

  it('имя стёрто, строка свёрнута — отказ открывает её и подсвечивает поле', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'svc_name', text: 'Completați denumirea', field: 'ro' }, 'v'))
    open()
    await openAll()
    fireEvent.change(input('Denumire (RO) 1'), { target: { value: '' } })
    for (const b of screen.getAllByRole('button', { name: /^Gata/ })) fireEvent.click(b)
    expect(screen.queryByLabelText('Denumire (RO) 1')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Completați denumirea')).toBeTruthy()
    expect(input('Denumire (RO) 1').getAttribute('aria-invalid')).toBe('true')
    expect(screen.queryByLabelText('Denumire (RO) 2')).toBeNull()
  })

  it('сводка — в покое ни полей, ни удаления; карандаш раскрывает фишу под строкой, «Gata» закрывает с правкой', async () => {
    get.mockResolvedValueOnce(ok({ ...DATA, services: [{ ...DATA.services[0]!, recall: 6 }, DATA.services[1]!] }))
    post.mockResolvedValueOnce(ok(DATA, 'ok_set', 'Setări salvate'))
    open()
    await screen.findByText('Consultație')
    expect(document.querySelectorAll('tbody input, tbody select')).toHaveLength(0)
    expect(document.querySelectorAll('tbody tr.sv-panel')).toHaveLength(0)
    expect(screen.queryByRole('button', { name: /^Șterge serviciul/ })).toBeNull()
    /* название RO, под ним RU; цена, под ней длительность; врачи именами; значки */
    const sum = screen.getByText('Durere acută').closest('tr')!
    expect(sum.querySelector('.sv-name small')?.textContent).toBe('Острая боль')
    expect(sum.querySelector('.sv-pd')?.textContent).toBe('—60 min')
    expect(sum.querySelector('.sv-docs')?.textContent).toBe('Doi')
    expect(sum.textContent).toContain('roșu')
    expect(within(sum).getByRole('img', { name: 'urgent' })).toBeTruthy()
    const consult = screen.getByText('Consultație').closest('tr')!
    expect(within(consult).getByText('6 luni')).toBeTruthy()
    expect(consult.querySelector('.sv-docs')?.textContent).toBe('toți medicii')
    /* одно место в конце строки — и в покое, и в правке */
    expect(sum.querySelector('td.sv-act')!.children).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Editează: Durere acută' }))
    const panel = sum.nextElementSibling!
    expect(panel.classList.contains('sv-panel')).toBe(true)
    expect(panel.contains(input('Denumire (RO) 2'))).toBe(true)
    expect(panel.contains(screen.getByRole('button', { name: 'Șterge serviciul 2' }))).toBe(true)
    expect(sum.classList.contains('on')).toBe(true)
    expect(sum.querySelector('td.sv-act')!.children).toHaveLength(1)
    expect(within(sum).getByRole('button', { name: 'Gata: Durere acută' })).toBeTruthy()
    fireEvent.change(input('Preț 2'), { target: { value: '700' } })
    expect(sum.querySelector('.sv-pd span')?.textContent).toBe('700')
    fireEvent.click(screen.getByRole('button', { name: 'Gata: Durere acută' }))
    expect(document.querySelectorAll('tbody input[type=text]')).toHaveLength(0)
    expect(document.querySelector('tbody tr.sv-panel')).toBeNull()
    expect(screen.getByText('700')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Setări salvate')).toBeTruthy()
    expect((post.mock.calls[0]?.[1] as { services: Record<string, { price: string }> }).services.pain?.price).toBe('700')
  })

  it('новая услуга — фиша открыта сразу, вместо «Gata» пустое место; врачи — короткие имена, совпавшие — полными', async () => {
    get.mockResolvedValueOnce(ok({ ...DATA,
      services: [{ ...DATA.services[0]!, docs: ['a1', 'a2', 'e1'] }],
      doctors: [{ id: 'a1', name: 'Dr. Ana Rusu' }, { id: 'a2', name: 'Dr. Andrei Rusu' }, { id: 'e1', name: 'Dr. Elena Maria Popa' }] }))
    open()
    await screen.findByText('Consultație')
    const docs = document.querySelector('tbody tr.sv-sum .sv-docs')!
    expect(docs.textContent).toBe('Ana Rusu, Andrei Rusu, E. M. Popa')
    expect(docs.getAttribute('title')).toBe('Dr. Ana Rusu, Dr. Andrei Rusu, Dr. Elena Maria Popa')
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă serviciu' }))
    const sums = document.querySelectorAll('tbody tr.sv-sum')
    const fresh = sums[1]!
    expect(fresh.querySelector('.sv-name b')?.textContent).toBe('Serviciu nou')
    expect(fresh.querySelector('td.sv-act .sv-slot')).toBeTruthy()
    expect(fresh.nextElementSibling?.classList.contains('sv-panel')).toBe(true)
    fireEvent.change(input('Denumire (RO) 2'), { target: { value: 'Albire' } })
    expect(fresh.querySelector('.sv-name b')?.textContent).toBe('Albire')
  })

  it('отказ сервера — текст в плашке, правки остаются', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_set', text: 'Setări invalide' }, 'v'))
    open()
    await openAll()
    fireEvent.change(input('Denumire (RO) 1'), { target: { value: 'Durere acută' } })
    fireEvent.click(screen.getByRole('button', { name: /Salvează serviciile/ }))
    expect(await screen.findByText('Setări invalide')).toBeTruthy()
    expect(input('Denumire (RO) 1').value).toBe('Durere acută')
  })
})
