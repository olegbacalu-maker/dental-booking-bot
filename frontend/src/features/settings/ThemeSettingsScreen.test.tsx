import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { openScreen } from '../../test/openScreen'
import type { ThemeData } from './settings'
import { loadThemeSettings, ThemeSettingsScreen } from './ThemeSettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})

const THEME: ThemeData = {
  style: 'modern', primary: '#0E9F8A', custom: false,
  styles: [
    { key: 'modern', label: 'Modern', hint: 'implicit', vars: { '--r-card': '14px', '--bg': '#fff', '--line': '#ddd', '--sh': 'none', '--r-ctl': '8px' } },
    { key: 'calm', label: 'Calm', hint: 'moale', vars: { '--r-card': '20px', '--bg': '#f7f7f7', '--line': '#eee', '--sh': 'none', '--r-ctl': '12px' } },
  ],
  menu: 'brand', font: 'inter',
  menus: [
    { key: 'brand', label: 'În culoarea clinicii', hint: 'ca până acum', vars: { '--side-bg': 'var(--teal-d)' } },
    { key: 'neutral', label: 'Neutru', hint: 'fundal deschis', vars: { '--side-bg': 'var(--bg)' } },
  ],
  fonts: [
    { key: 'inter', label: 'Inter', hint: 'inclus', stack: "'Inter',sans-serif" },
    { key: 'system', label: 'Segoe UI', hint: 'Windows', stack: "'Segoe UI',sans-serif" },
  ],
  card: 'name',
  cards: [
    { key: 'name', label: 'Numele întâi', hint: 'numele mare' },
    { key: 'time', label: 'Ora întâi', hint: 'intervalul sus' },
  ],
  presets: [{ hex: '#0E9F8A', name: 'Verde DentPilot' }, { hex: '#7C3AED', name: 'Violet' }],
  palettes: {
    modern: { '#0E9F8A': { '--teal': '#0E9F8A' }, '#7C3AED': { '--teal': '#7C3AED' } },
    calm: { '#0E9F8A': { '--teal': '#0E9F8A' }, '#7C3AED': { '--teal': '#7C3AED' } },
  },
  logo: null, logo_topbar: false, odo_btn: 'hover', logo_max_mb: 2,
  odo_modes: [
    { key: 'on', label: 'Mereu', hint: 'pe fiecare programare' },
    { key: 'hover', label: 'La trecerea mouse-ului', hint: 'sub mouse' },
    { key: 'off', label: 'Ascuns', hint: 'nu apare' },
  ],
  cols: 'auto',
  cols_modes: [
    { key: 'auto', label: 'Automat' }, { key: '3', label: '3' }, { key: '4', label: '4' },
    { key: '5', label: '5' }, { key: '6', label: '6' },
  ],
  tile_fill: 'service',
  fill_modes: [
    { key: 'service', label: 'După serviciu', hint: 'ce lucrare e' },
    { key: 'status', label: 'După stare', hint: 'unde e pacientul' },
  ],
}

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
const teal = () => document.documentElement.style.getPropertyValue('--teal')

const open = (navigate?: (url: string) => void) => openScreen(
  '/admin/settings/theme', '/admin/settings/theme',
  <ThemeSettingsScreen {...(navigate ? { navigate } : {})} />, loadThemeSettings, navigate)

/** Уйти с экрана на соседний, не перезагружая документ. */
const leave = async (router: ReturnType<typeof open>['router']) => {
  await act(() => router.navigate('/admin/settings'))
  await waitFor(() => expect(document.querySelector('.dp-react-root')).toBeNull())
}

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  postForm.mockReset()
  document.documentElement.removeAttribute('style')
  document.documentElement.removeAttribute('data-card')
  document.documentElement.removeAttribute('data-odo')
  document.documentElement.removeAttribute('data-cols')
  document.documentElement.removeAttribute('data-fill')
})

describe('ThemeSettingsScreen', () => {
  it('примерили и ушли без сохранения — вид прежний, и опоздавшая палитра его не меняет', async () => {
    document.documentElement.style.setProperty('--side-bg', 'red')
    get.mockResolvedValue(ok(THEME))
    const { router } = open()
    fireEvent.click(await screen.findByRole('radio', { name: /Neutru/ }))
    fireEvent.click(screen.getByRole('radio', { name: /Calm/ }))
    fireEvent.click(screen.getByDisplayValue('#7C3AED'))
    expect(teal()).toBe('#7C3AED')
    let late: (r: ApiResult<Record<string, string>>) => void = () => {}
    get.mockReturnValueOnce(new Promise((r) => { late = r }))
    fireEvent.change(document.querySelector('input[type=color]')!, { target: { value: '#112233' } })
    await leave(router)
    await act(async () => late(ok({ '--teal': '#112233' })))
    expect(teal()).toBe('')
    expect(document.documentElement.style.getPropertyValue('--side-bg')).toBe('red')
    expect(document.documentElement.style.getPropertyValue('--r-card')).toBe('')
  })

  it('сохранили и ушли — остаётся сохранённый вид', async () => {
    get.mockResolvedValue(ok(THEME))
    post.mockResolvedValueOnce(ok({ ...THEME, primary: '#7C3AED' }, 'ok_theme', 'Aspect salvat'))
    const { router } = open()
    fireEvent.click(await screen.findByDisplayValue('#7C3AED'))
    fireEvent.click(screen.getByRole('button', { name: /Salvează/ }))
    await screen.findByText('Aspect salvat')
    await leave(router)
    expect(teal()).toBe('#7C3AED')
  })

  it('стили и цвета из ответа, текущий выбор отмечен, без логотипа', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    open()
    expect(await screen.findByText('Modern')).toBeTruthy()
    expect((screen.getByDisplayValue('modern') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByDisplayValue('#0E9F8A') as HTMLInputElement).checked).toBe(true)
    expect(screen.getByText('fără logo')).toBeTruthy()
    expect(screen.queryByLabelText(/bara de sus/)).toBeNull()
  })

  it('выбор цвета из набора красит страницу палитрой сервера, без запроса', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    open()
    await screen.findByText('Modern')
    fireEvent.click(screen.getByDisplayValue('#7C3AED'))
    expect(teal()).toBe('#7C3AED')
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('свой цвет: палитру считает сервер', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    get.mockResolvedValueOnce(ok({ '--teal': '#123456' }))
    open()
    await screen.findByText('Modern')
    fireEvent.change(screen.getByLabelText('Culoare personalizată'), { target: { value: '#123456' } })
    await waitFor(() => expect(teal()).toBe('#123456'))
    expect(get).toHaveBeenLastCalledWith('/settings/theme/palette?c=%23123456&style=modern')
  })

  it('сохранение шлёт те же поля, что форма', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    post.mockResolvedValueOnce(ok({ ...THEME, style: 'calm', primary: '#7C3AED' }, 'ok_theme', 'Aspectul clinicii a fost salvat'))
    open()
    await screen.findByText('Modern')
    fireEvent.click(screen.getByDisplayValue('calm'))
    fireEvent.click(screen.getByDisplayValue('#7C3AED'))
    fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
    expect(await screen.findByText('Aspectul clinicii a fost salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/theme', {
      style: 'calm', primary: '#7C3AED', custom: '#0E9F8A', logo_topbar: false, menu: 'brand', font: 'inter',
      card: 'name', odo_btn: 'hover', cols: 'auto', tile_fill: 'service',
    })
  })

  it('меню и шрифт: выбор красит страницу переменными сервера и уезжает в сохранение', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    post.mockResolvedValueOnce(ok({ ...THEME, menu: 'neutral', font: 'system' }, 'ok_theme', 'Aspectul salvat'))
    open()
    await screen.findByText('Modern')
    expect((screen.getByDisplayValue('brand') as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByDisplayValue('neutral'))
    expect(document.documentElement.style.getPropertyValue('--side-bg')).toBe('var(--bg)')
    fireEvent.click(screen.getByDisplayValue('system'))
    expect(document.documentElement.style.getPropertyValue('--font')).toBe("'Segoe UI',sans-serif")
    // предпросмотр — переменные с сервера, арифметики и запросов на клиенте нет
    expect(get).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
    expect(await screen.findByText('Aspectul salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/theme', {
      style: 'modern', primary: '#0E9F8A', custom: '#0E9F8A', logo_topbar: false, menu: 'neutral', font: 'system',
      card: 'name', odo_btn: 'hover', cols: 'auto', tile_fill: 'service',
    })
  })

  it('вид карточки: образцы обоих видов, выбор уезжает в сохранение и сразу ложится атрибутом документа', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    post.mockResolvedValueOnce(ok({ ...THEME, card: 'time' }, 'ok_theme', 'Aspectul salvat'))
    document.documentElement.dataset.card = 'name'
    open()
    await screen.findByText('Modern')
    expect((screen.getByDisplayValue('name') as HTMLInputElement).checked).toBe(true)
    /* образец «времени впереди» несёт интервал, «имени впереди» — нет */
    const samples = [...document.querySelectorAll('.th-box .cv:not([class*="odo-"])')].map((s) => s.textContent)
    expect(samples).toEqual(['Ana Popescu09:00 · 60′ · Control', '09:00–10:00Ana PopescuControl'])
    fireEvent.click(screen.getByDisplayValue('time'))
    /* до сохранения сетки этой вкладки остаются в прежнем виде */
    expect(document.documentElement.dataset.card).toBe('name')
    fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
    expect(await screen.findByText('Aspectul salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/theme', expect.objectContaining({ card: 'time' }))
    expect(document.documentElement.dataset.card).toBe('time')
  })

  it('кнопка зуба: три варианта из ответа, выбор уезжает в сохранение и сразу ложится атрибутом документа', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    document.documentElement.dataset.odo = 'hover'
    open()
    await screen.findByText('Modern')
    const group = [...document.querySelectorAll<HTMLInputElement>('input[name="odo_btn"]')]
    expect(group.map((i) => [i.type, i.value, i.checked])).toEqual(
      [['radio', 'on', false], ['radio', 'hover', true], ['radio', 'off', false]])
    /* образец: скрытая кнопка не нарисована, у двух других зуб есть */
    expect(group.map((i) => document.querySelectorAll(`.cv.odo-${i.value} svg`).length)).toEqual([1, 1, 0])
    const hint = screen.getByText(/Dintele din colțul programării/).textContent ?? ''
    expect(hint).toContain('Pe tabletă')
    expect(hint).toContain('clic dreapta')
    for (const v of ['off', 'on', 'hover']) {
      const was = document.documentElement.dataset.odo
      post.mockResolvedValueOnce(ok({ ...THEME, odo_btn: v }, 'ok_theme', `Salvat ${v}`))
      fireEvent.click(document.querySelector(`input[name="odo_btn"][value="${v}"]`)!)
      /* до сохранения сетки этой вкладки остаются как были */
      expect(document.documentElement.dataset.odo).toBe(was)
      fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
      expect(await screen.findByText(`Salvat ${v}`)).toBeTruthy()
      expect(post).toHaveBeenLastCalledWith('/settings/theme', expect.objectContaining({ odo_btn: v }))
      expect(document.documentElement.dataset.odo).toBe(v)
    }
  })

  it('врачей в ряд: «Automat» и 3–6 из ответа, выбор уезжает в сохранение и сразу ложится атрибутом документа', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    document.documentElement.dataset.cols = 'auto'
    open()
    await screen.findByText('Modern')
    const group = [...document.querySelectorAll<HTMLInputElement>('input[name="cols"]')]
    expect(group.map((i) => [i.value, i.checked, i.parentElement?.textContent])).toEqual([
      ['auto', true, 'Automat'], ['3', false, '3'], ['4', false, '4'], ['5', false, '5'], ['6', false, '6']])
    expect(screen.getByRole('radiogroup', { name: 'Medici în rând' })).toBeTruthy()
    expect(screen.getByText(/Câți medici se văd unul lângă altul/).textContent).toContain('câți încap')
    for (const v of ['6', '3', 'auto']) {
      const was = document.documentElement.dataset.cols
      post.mockResolvedValueOnce(ok({ ...THEME, cols: v }, 'ok_theme', `Salvat ${v}`))
      fireEvent.click(document.querySelector(`input[name="cols"][value="${v}"]`)!)
      /* до сохранения сетки этой вкладки остаются как были */
      expect(document.documentElement.dataset.cols).toBe(was)
      fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
      expect(await screen.findByText(`Salvat ${v}`)).toBeTruthy()
      expect(post).toHaveBeenLastCalledWith('/settings/theme', expect.objectContaining({ cols: v }))
      expect(document.documentElement.dataset.cols).toBe(v)
    }
  })

  it('заливка плитки: два варианта из ответа, образцы, выбор уезжает в сохранение и сразу ложится атрибутом документа', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    document.documentElement.dataset.fill = 'service'
    open()
    await screen.findByText('Modern')
    expect(screen.getByText('Culoarea programărilor')).toBeTruthy()
    const group = [...document.querySelectorAll<HTMLInputElement>('input[name="tile_fill"]')]
    expect(group.map((i) => [i.type, i.value, i.checked])).toEqual([['radio', 'service', true], ['radio', 'status', false]])
    expect(screen.getByText('După stare')).toBeTruthy()
    /* образец «după stare» — квадраты легенды сетки: не sunat (пунктир), confirmat, în cabinet */
    const box = (v: string) => document.querySelector(`input[name="tile_fill"][value="${v}"]`)!.nextElementSibling!
    expect([...box('status').querySelectorAll('.dp-fill-sq')].map((i) => i.className))
      .toEqual(['dp-fill-sq f-nec', 'dp-fill-sq f-conf', 'dp-fill-sq f-cab'])
    expect(box('service').querySelectorAll('.dp-fill-sq').length).toBe(0)
    const hint = screen.getByText(/Pentru toată clinica/).textContent ?? ''
    expect(hint).toContain('Săptămâna')
    expect(hint).toContain('Urgent')
    for (const v of ['status', 'service']) {
      const was = document.documentElement.dataset.fill
      post.mockResolvedValueOnce(ok({ ...THEME, tile_fill: v }, 'ok_theme', `Salvat ${v}`))
      fireEvent.click(document.querySelector(`input[name="tile_fill"][value="${v}"]`)!)
      /* до сохранения сетки этой вкладки остаются как были */
      expect(document.documentElement.dataset.fill).toBe(was)
      fireEvent.click(screen.getByRole('button', { name: 'Salvează' }))
      expect(await screen.findByText(`Salvat ${v}`)).toBeTruthy()
      expect(post).toHaveBeenLastCalledWith('/settings/theme', expect.objectContaining({ tile_fill: v }))
      expect(document.documentElement.dataset.fill).toBe(v)
    }
  })

  it('логотип: загрузка multipart, галочка шапки, удаление', async () => {
    get.mockResolvedValueOnce(ok(THEME))
    postForm.mockResolvedValueOnce(ok({ ...THEME, logo: '/clinic-logo?v=1' }, 'ok_logo', 'Logo salvat'))
    post.mockResolvedValueOnce(ok({ ...THEME, logo: '/clinic-logo?v=1', logo_topbar: true }, 'ok_theme', 'Aspectul salvat'))
    post.mockResolvedValueOnce(ok(THEME, 'no_logo', 'Logo șters'))
    open()
    await screen.findByText('Modern')
    const file = new File([new Uint8Array([137, 80, 78, 71])], 'logo.png', { type: 'image/png' })
    fireEvent.change(document.getElementById('thlogo') as HTMLInputElement, { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Încarcă' }))
    expect(await screen.findByText('Logo salvat')).toBeTruthy()
    expect((postForm.mock.calls[0] as [string, FormData])[0]).toBe('/settings/theme/logo')
    expect(document.querySelector('img.th-logo')?.getAttribute('src')).toBe('/clinic-logo?v=1')
    fireEvent.click(screen.getByLabelText(/bara de sus/))
    expect(await screen.findByText('Aspectul salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/theme', {
      style: 'modern', primary: '#0E9F8A', custom: '#0E9F8A', logo_topbar: true, menu: 'brand', font: 'inter',
      card: 'name', odo_btn: 'hover', cols: 'auto', tile_fill: 'service',
    })
    /* удаление логотипа спрашивает; без хоста окна — через confirm браузера */
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    fireEvent.click(screen.getByRole('button', { name: /Șterge/ }))
    expect(await screen.findByText('Logo șters')).toBeTruthy()
    expect(post).toHaveBeenLastCalledWith('/settings/theme/logo/delete', {})
    expect(screen.getByText('fără logo')).toBeTruthy()
  })
})
