import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ICONS } from '../../components/icons'
import type { ApiResult } from '../../services/api'
import { openScreen } from '../../test/openScreen'
import { ApiError } from '../../types/api'
import { loadOdontogram, OdontogramScreen } from './OdontogramScreen'

/* three.js — по требованию и только в браузере: в jsdom нет WebGL, поэтому
   загрузчик подменяется отказом. Экран обязан показать текст и оставить 2D. */
vi.mock('./three/loadThree', () => ({
  loadThree: () => Promise.reject(new Error('nu')),
  assetVer: () => '',
  threeUrl: () => '/static/js/three.js',
  resetThree: () => undefined,
}))
import { dimmedTeeth, legendCounts, neighbour, surfaceLetter, surfaceName, toothMatches, type Odontogram, type ToothInfo } from './chart'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const svgOf = (n: number) =>
  `<svg class='tooth-svg' aria-label='${n}'><path d='M0 0'/><g class='sfz'><circle data-s='M'/><circle data-s='O'/><circle data-s='D'/></g></svg>`

function tooth(n: number, jaw: 'sus' | 'jos', extra: Partial<ToothInfo> = {}): ToothInfo {
  return {
    jaw, mez: 'right', state: 'ok', note: '', doctor: '', at: '', sf: '', sfx: '', sfst: {}, mk: [], mkx: '',
    milk: n > 50, title: `${n} · Sănătos`, bridge: null, svg: { frontal: svgOf(n), occlusal: svgOf(n) }, ...extra,
  }
}

const UPPER = [18, 17, 16, 15, 14, 13, 12, 11, 21, 22, 23, 24, 25, 26, 27, 28]
const LOWER = [48, 47, 46, 45, 44, 43, 42, 41, 31, 32, 33, 34, 35, 36, 37, 38]
const teeth: Record<string, ToothInfo> = {}
for (const n of UPPER) teeth[String(n)] = tooth(n, 'sus')
for (const n of LOWER) teeth[String(n)] = tooth(n, 'jos')
teeth['16'] = tooth(16, 'sus', {
  state: 'carie', sf: 'MO', sfx: 'Carie (M), Obturație (O)', sfst: { M: 'carie', O: 'obturatie' },
  note: 'distal', doctor: 'Dr. Activ Doi', at: '18.09.2026', title: '16 · Carie · distal · Carie (M), Obturație (O)',
})
teeth['47'] = tooth(47, 'jos', { bridge: { role: 'stalp', material: 'zirconiu' }, title: '47 · Sănătos · Punte: Stâlp (zirconiu)' })
teeth['46'] = tooth(46, 'jos', { bridge: { role: 'corp', material: 'zirconiu' } })
teeth['55'] = tooth(55, 'sus')

const MODEL: Odontogram = {
  teeth,
  history: { '16': [{ at: '18.09.2026', text: 'Dinte 16: Carie (MO) · Dr. Activ Doi · distal' }] },
  arches: { upper: UPPER, lower: LOWER, milk_upper: [55], milk_lower: [] },
  arc: { upper: UPPER.map(() => 0), lower: LOWER.map(() => 0), milk_upper: [0], milk_lower: [] },
  milk_open: true,
  bridges: [{ id: 3, teeth: [[47, 'stalp'], [46, 'corp']], material: 'zirconiu', doctor: 'Dr. Activ Doi' }],
  legend: {
    frontal: [{ kind: 'state', key: 'carie', label: 'Carie', svg: '<svg></svg>' }, { kind: 'mark', key: 'tratament', label: 'În tratament', svg: '<svg></svg>' }],
    occlusal: [],
  },
  states: { ok: 'Sănătos', carie: 'Carie', obturatie: 'Obturație', coroana: 'Coroană', implant: 'Implant', extras: 'Extras', lipsa: 'Lipsă' },
  marks: { tratament: 'În tratament', devital: 'Nerv extras' },
  surfaces: { M: 'mezial', O: 'ocluzal', D: 'distal', V: 'vestibular', L: 'lingual' },
  surface_states: ['carie', 'obturatie'],
  tooth_states: { ok: 'Sănătos', coroana: 'Coroană', implant: 'Implant', extras: 'Extras', lipsa: 'Lipsă' },
  // режимы шапки (24.10) — словарь сервера; «Parodonțiu» — бывшая кнопка «Parodont»
  modes: [
    { key: 'examinare', label: 'Examinare', kind: 'all', keys: [], bridges: false },
    { key: 'paro', label: 'Parodonțiu', kind: 'perio', keys: [], bridges: false },
  ],
  bridge_roles: { stalp: 'Stâlp', corp: 'Corp de punte' },
  materials: [{ id: 'zirconiu', label: 'Zirconiu' }, { id: 'alt', label: 'Alt material…' }],
  patient: { id: 5, name: 'Odonto Pin', primary_doctor: '' },
  doctors: ['Dr. Activ Doi', 'Dr. Activ Trei'],
  services: [{ id: 'consult', label: 'Consultație' }, { id: 'hygiene', label: 'Igienizare' }],
  perio: { '16': { at: '18.09.2026', exam: 7, text: 'PD 3 2 3 / 4 2 5 · sângerare 2/6' } },
}

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
/* предпросмотр черновика (волна 2) — тоже `post`: проверки записи смотрят только на запись */
const isPreview = (url: unknown) => String(url).endsWith('/odontogram/preview')
const saves = () => post.mock.calls.filter((c) => !isPreview(c[0]))
const btn = (n: number) => document.querySelector(`.odop .arch .tooth-btn[data-n="${n}"]`) as HTMLButtonElement
const inspector = () => document.querySelector('.insp') as HTMLElement
const root = () => document.querySelector('.odop') as HTMLElement
const key = (k: string, target: Element = root()) => fireEvent.keyDown(target, { key: k })
const hitOf = (n: number, s: string) => btn(n).querySelector(`[data-s='${s}']`) as Element
/* панель по вкладкам (24.10, макет B): поле живёт на своей вкладке, и помощник
   сперва открывает её — Suprafețe (кисть, поверхности), Diagnostic (состояние,
   отметки, пародонт), Tratament (план, мост), Notițe (врач, заметка), Istoric */
const tabTo = (name: string) => {
  const t = within(inspector()).getByRole('tab', { name: new RegExp(`^${name}`) })
  if (t.getAttribute('aria-selected') !== 'true') fireEvent.click(t)
}
/* кисть (11.10): кнопки «Carie»/«Obturație» в группе «Pensulă»; состояние
   поверхности читается со строки списка поверхностей (класс sf-…) */
const brushBtn = (name: string) => {
  tabTo('Suprafețe')
  return within(within(inspector()).getByRole('group', { name: 'Pensulă' })).getByRole('button', { name: new RegExp(`^${name}`) }) as HTMLButtonElement
}
const sfStateOf = (name: string) => (Array.from(sfBtn(name).classList).find((c) => c.startsWith('sf-')) ?? '').slice(3)
/* состояние зуба — сетка кнопок (08.10): нажатая = состояние, ни одной — «ok» */
const toothState = () => { tabTo('Diagnostic'); return within(inspector()).getByRole('group', { name: 'Starea dintelui' }) }
const stateOf = () => toothState().querySelector('button[aria-pressed="true"]')?.getAttribute('data-state') ?? 'ok'
const setState = (k: string) => fireEvent.click(within(toothState()).getByRole('button', { name: MODEL.states[k]! }))
const sfBtn = (name: string) => { tabTo('Suprafețe'); return within(inspector()).getByRole('button', { name: new RegExp(`^${name}$`) }) }
const noteFld = () => { tabTo('Notițe'); return within(inspector()).getByLabelText('Notiță (opțional)') as HTMLInputElement }
const unsaved = () => screen.queryByText('Modificări nesalvate')

/* Пациента даёт путь маршрута, зуб — адрес (?t=): экран читает его сам (B4.3). */
const open = (t?: number, navigate?: (url: string) => void) => openScreen(
  '/admin/patient/:pid/odontograma', `/admin/patient/5/odontograma${t !== undefined ? `?t=${t}` : ''}`,
  <OdontogramScreen pid={5} {...(navigate ? { navigate } : {})} />,
  loadOdontogram, navigate)

beforeEach(() => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  get.mockResolvedValue(ok(MODEL))
})

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  vi.restoreAllMocks()
  localStorage.clear()
})

describe('surface labels', () => {
  it('ключи данных не меняются, у верхней челюсти L подписан как P', () => {
    expect(surfaceLetter('L', 'sus')).toBe('P')
    expect(surfaceLetter('L', 'jos')).toBe('L')
    expect(surfaceLetter('V', 'sus')).toBe('V')
    expect(surfaceName('L', 'sus', MODEL.surfaces)).toBe('palatinal')
    expect(surfaceName('L', 'jos', MODEL.surfaces)).toBe('lingual')
  })
})

describe('C22: чистые правила', () => {

  it('сосед по стрелкам: ряд, другая челюсть, край, молочные в своей паре', () => {
    expect(neighbour(MODEL, null, 'ArrowRight')).toBe(18)
    expect(neighbour(MODEL, 16, 'ArrowRight')).toBe(15)
    expect(neighbour(MODEL, 16, 'ArrowLeft')).toBe(17)
    expect(neighbour(MODEL, 18, 'ArrowLeft')).toBeNull()
    expect(neighbour(MODEL, 16, 'ArrowDown')).toBe(46)
    expect(neighbour(MODEL, 46, 'ArrowUp')).toBe(16)
    expect(neighbour(MODEL, 16, 'ArrowUp')).toBeNull()
    expect(neighbour(MODEL, 46, 'ArrowDown')).toBeNull()
    expect(neighbour(MODEL, 55, 'ArrowDown')).toBeNull()
    expect(neighbour(MODEL, 55, 'ArrowRight')).toBeNull()
    expect(neighbour(MODEL, 99, 'ArrowRight')).toBeNull()
  })
})

describe('OdontogramScreen', () => {
  it('дуги из модели: кнопки с серверным SVG и подписью, молочный ряд раскрыт, скобка моста, легенда', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(document.querySelectorAll('.odop .arch .tooth-btn').length).toBe(33)
    expect(btn(16).getAttribute('title')).toBe('16 · Carie · distal · Carie (M), Obturație (O)')
    expect(btn(16).querySelector("svg[aria-label='16']")).toBeTruthy()
    // номер со стороны корней: у верхней дуги перед рисунком, у нижней после
    expect(btn(16).firstElementChild?.className).toBe('num')
    expect(btn(41).lastElementChild?.className).toBe('num')
    expect((document.querySelector('details.milk') as HTMLDetailsElement).open).toBe(true)
    expect(document.querySelector('.arch.lower.br-room')).toBeTruthy()
    expect(screen.getByText('Carie', { selector: '.lg .lg-l' })).toBeTruthy()
    expect(screen.getByText('Odonto Pin', { selector: '.dp-odo-who span' })).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/patients/5/odontogram', expect.anything())
  })

  it('лист печати: шапка с именем и датой, заголовок документа на время печати — имя (08.11)', async () => {
    /* Слушатели печати ставит ПАССИВНЫЙ эффект стола: зубы уже в DOM, а эффект под нагрузкой ещё в
       планировщике — «beforeprint» раньше него никто не слышит, и на листе остаётся дата отрисовки.
       Ждём сам слушатель, а не время: «afterprint» — его ставит только печать, а «beforeprint» на окно
       вешает ещё и `flip.hookPrint`. */
    const listen = vi.spyOn(window, 'addEventListener')
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    await waitFor(() => expect(listen).toHaveBeenCalledWith('afterprint', expect.any(Function)))
    const sheet = document.querySelector('.dp-odo-print') as HTMLElement
    expect(sheet.querySelector('b')?.textContent).toBe('Odonto Pin')
    document.title = 'Clinica mea — registru'
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 10, 9, 10, 0))
    try {
      window.dispatchEvent(new Event('beforeprint'))   // без act: печать не ждёт планировщик React
      // дата — в миг печати, а не открытия страницы; flushSync — уже в обработчике
      expect(sheet.querySelector('span')?.textContent).toBe('Odontogramă · 09.11.2026')
      expect(document.title).toBe('Odonto Pin — Odontogramă')
    } finally {
      vi.useRealTimers()
    }
    act(() => { window.dispatchEvent(new Event('afterprint')) })
    expect(document.title).toBe('Clinica mea — registru')
  })

  it('выбор зуба: из адреса, кликом; инспектор показывает зуб, форму, историю и мост', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(btn(16).className).toContain('sel')
    const insp = inspector()
    expect(within(insp).getByText('16', { selector: 'b' })).toBeTruthy()
    expect(within(insp).getByText('Maxilar')).toBeTruthy()
    // кариес живёт на поверхностях (11.10): в сетке «Starea dintelui» ничего не нажато, кисть доступна
    expect(stateOf()).toBe('ok')
    expect(within(toothState()).queryByRole('button', { name: 'Carie' })).toBeNull()
    expect(brushBtn('Carie').disabled).toBe(false)
    expect(noteFld().value).toBe('distal')
    tabTo('Istoric')
    expect(within(insp).getByText(/Carie \(MO\)/)).toBeTruthy()
    // поверхности: первая отмеченная выбрана, у верхней челюсти P вместо L
    expect(sfBtn('M mezial').className).toContain('on')
    expect(sfBtn('P palatinal')).toBeTruthy()
    fireEvent.click(btn(47))
    expect(within(inspector()).getByText('47', { selector: 'b' })).toBeTruthy()
    tabTo('Tratament')
    expect(within(inspector()).getByText(/Punte 47-46 \(zirconiu\) - rol: Stâlp/)).toBeTruthy()
    expect(within(inspector()).getByText('Șterge puntea')).toBeTruthy()
  })

  it('клик по поверхности внутри рисунка выбирает зуб и поверхность', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.click(hitOf(16, 'O'))
    const insp = inspector()
    expect(within(insp).getByText('16', { selector: 'b' })).toBeTruthy()
    expect(within(insp).getByRole('button', { name: /^O ocluzal/ }).className).toContain('on')
    expect(sfStateOf('O ocluzal')).toBe('obturatie')
    expect(unsaved()).toBeNull()                           // без кисти клик — только выбор
  })

  it('сохранение зуба: намерение явным полем, модель подменяется, плашка сервера', async () => {
    const after: Odontogram = { ...MODEL, teeth: { ...MODEL.teeth, '16': tooth(16, 'sus', { state: 'carie', title: '16 · Carie · MOD' }) } }
    post.mockResolvedValueOnce(ok(after, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    const insp = inspector()
    fireEvent.click(brushBtn('Carie'))                     // кисть в руке — список поверхностей красит
    fireEvent.click(within(insp).getByRole('button', { name: /^D distal/ }))
    tabTo('Diagnostic')
    fireEvent.click(within(insp).getByLabelText('În tratament'))
    expect(unsaved()).toBeTruthy()
    fireEvent.click(within(insp).getByText('Salvează'))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    // состояние зуба форма показала как есть («carie» из модели) — state0 = state, карта — намерение
    // запись — пачкой (волна 2): зуб с намерением явным полем и `base` — каким его показали
    expect(saves()).toEqual([['/patients/5/teeth', { teeth: [{
      n: 16, state: 'carie', state0: 'carie', note: 'distal', doctor: 'Dr. Activ Doi',
      surfaces: { M: 'carie', O: 'obturatie', D: 'carie' }, marks: ['tratament'],
      base: { state: 'carie', sfst: { M: 'carie', O: 'obturatie' }, marks: [], doctor: 'Dr. Activ Doi', note: 'distal' },
    }] }]])
    expect(btn(16).getAttribute('title')).toBe('16 · Carie · MOD')
    expect(unsaved()).toBeNull()                       // свежая модель — черновика нет
    expect(btn(16).className).not.toContain('dirty')
  })

  it('мост: режим выбора, роли крайних — опоры, сохранение шлёт пары и материал', async () => {
    post.mockResolvedValueOnce(ok(MODEL, 'ok_punte', 'Puntea a fost salvată'))
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: /Punte nouă/ }))
    expect(screen.getByText('Continuă').hasAttribute('disabled')).toBe(true)
    fireEvent.click(btn(24))
    fireEvent.click(btn(26))
    fireEvent.click(btn(25))
    fireEvent.click(btn(55))       // молочный — мимо
    expect(btn(24).className).toContain('br-pick')
    expect(btn(55).className).not.toContain('br-pick')
    fireEvent.click(screen.getByText('Continuă'))
    expect(screen.getByText('24 - Stâlp')).toBeTruthy()
    expect(screen.getByText('25 - Corp de punte')).toBeTruthy()
    // диалог открыт — клавиши карты молчат: Esc на карте режим моста не снимает
    key('Escape')
    expect(screen.getByText('Salvează puntea')).toBeTruthy()
    fireEvent.click(screen.getByText('25 - Corp de punte'))
    expect(screen.getByText('25 - Stâlp')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Material'), { target: { value: 'alt' } })
    fireEvent.change(screen.getByLabelText('Materialul punții'), { target: { value: 'aur' } })
    fireEvent.click(screen.getByText('Salvează puntea'))
    expect(await screen.findByText('Puntea a fost salvată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/bridges', {
      teeth: [[24, 'stalp'], [25, 'stalp'], [26, 'stalp']], material: 'alt', material_alt: 'aur', doctor: '',
    })
    expect(screen.queryByText('Continuă')).toBeNull()
  })

  it('снять мост из инспектора', async () => {
    post.mockResolvedValueOnce(ok({ ...MODEL, bridges: [] }, 'ok_punte_del', 'Puntea a fost ștearsă'))
    open(47)
    await waitFor(() => expect(btn(47)).toBeTruthy())
    tabTo('Tratament')
    fireEvent.click(within(inspector()).getByText('Șterge puntea'))
    expect(await screen.findByText('Puntea a fost ștearsă')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/bridges/3/delete', {})
  })

  it('вид: переключение запоминается, как у старой страницы', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(document.querySelector('#odo')?.getAttribute('data-view')).toBe('frontal')
    fireEvent.click(screen.getByText('Vedere ocluzală'))
    expect(document.querySelector('#odo')?.getAttribute('data-view')).toBe('ocluzal')
    expect(localStorage.getItem('dp_odo_view')).toBe('ocluzal')
    expect(document.querySelector('.odo-view.v-ocluzal .arch.occ')).toBeTruthy()
  })

  it('отказ сервера — текст сервера, ввод остаётся; 404 и 401', async () => {
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_card', text: 'Date invalide', field: 'state' }, 'v'))
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.change(noteFld(), { target: { value: 'nou' } })
    fireEvent.click(within(inspector()).getByText('Salvează'))
    expect(await screen.findByText('Date invalide')).toBeTruthy()
    expect(noteFld().value).toBe('nou')
    expect(unsaved()).toBeTruthy()
    cleanup()
    get.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 404, code: '', text: '' }, 's'))
    open()
    expect(await screen.findByText('Fișa nu există sau a fost ștearsă.')).toBeTruthy()
    cleanup()
    get.mockRejectedValue(new ApiError({ kind: 'unauthenticated' }, 'u'))
    const navigate = vi.fn()
    open(undefined, navigate)
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin/login?next=x'))
  })
})

describe('C22: поверхность как первичный жест, черновик, клавиатура, меню', () => {
  it('кисть (11.10): «Carie»/«Obturație» в руке красят поверхности на рисунке и в списке поверхностей, повтор снимает, кисть липкая, Esc отпускает; без кисти клик — выбор', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.click(hitOf(16, 'O'))                        // без кисти — выбор зуба и поверхности, не правка
    expect(sfBtn('O ocluzal').className).toContain('on')
    expect(unsaved()).toBeNull()
    fireEvent.click(hitOf(16, 'O'))                        // повтор без кисти ничего не крутит
    expect(unsaved()).toBeNull()
    expect(root().getAttribute('data-brush')).toBeNull()
    fireEvent.click(brushBtn('Carie'))                     // кисть в руке — кнопка нажата, рабочий стол знает
    expect(brushBtn('Carie').getAttribute('aria-pressed')).toBe('true')
    expect(brushBtn('Carie').textContent).toContain('în mână')
    expect(root().getAttribute('data-brush')).toBe('carie')
    fireEvent.click(hitOf(16, 'D'))                        // рисунок: D → carie
    expect(sfStateOf('D distal')).toBe('carie')
    expect(unsaved()).toBeTruthy()
    expect(btn(16).className).toContain('dirty')
    fireEvent.click(sfBtn('O ocluzal'))                    // список: O obturatie → carie (перекраска)
    expect(sfStateOf('O ocluzal')).toBe('carie')
    fireEvent.click(sfBtn('O ocluzal'))                    // та же кисть по той же поверхности — снять
    expect(sfStateOf('O ocluzal')).toBe('')
    fireEvent.click(brushBtn('Obturație'))                 // другая кисть — перекраска без снятия первой
    expect(brushBtn('Carie').getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(sfBtn('D distal'))
    expect(sfStateOf('D distal')).toBe('obturatie')
    fireEvent.click(btn(17))                               // кисть липкая: сосед — та же в руке
    expect(root().getAttribute('data-brush')).toBe('obturatie')
    fireEvent.click(hitOf(17, 'M'))
    expect(sfStateOf('M mezial')).toBe('obturatie')
    expect(btn(17).className).toContain('dirty')
    key('Escape')                                          // Esc — сперва кисть, черновик цел
    expect(root().getAttribute('data-brush')).toBeNull()
    expect(brushBtn('Obturație').getAttribute('aria-pressed')).toBe('false')
    expect(unsaved()).toBeTruthy()
    key('Escape')                                          // второй Esc — черновик 17 сброшен
    expect(unsaved()).toBeNull()
    expect(btn(16).className).toContain('dirty')           // черновик 16 держится за своим зубом
    expect(post).not.toHaveBeenCalled()                    // кисть ничего не пишет сама
  })

  it('кисть: в сетке и в меню только состояния про весь зуб; под коронкой кисть выключена; старая запись «на весь зуб» — строкой с «Remarchează»/«Șterge»', async () => {
    const old: Odontogram = {
      ...MODEL,
      teeth: { ...MODEL.teeth, '24': tooth(24, 'sus', { state: 'coroana', title: '24 · Coroană' }), '27': tooth(27, 'sus', { state: 'carie', title: '27 · Carie' }) },
    }
    get.mockResolvedValue(ok(old))
    open(24)
    await waitFor(() => expect(btn(24)).toBeTruthy())
    expect(within(toothState()).queryByRole('button', { name: 'Carie' })).toBeNull()
    expect(within(toothState()).queryByRole('button', { name: 'Obturație' })).toBeNull()
    expect(within(toothState()).getByRole('button', { name: 'Coroană' }).getAttribute('aria-pressed')).toBe('true')
    expect(brushBtn('Carie').disabled).toBe(true)
    expect(screen.getByText('Dintele are o stare pe tot dintele — suprafețele nu se marchează')).toBeTruthy()
    fireEvent.contextMenu(btn(24), { clientX: 300, clientY: 200 })
    const menu = screen.getByRole('menu')
    expect(within(menu).queryByRole('menuitemradio', { name: 'Carie' })).toBeNull()
    expect(within(menu).getByRole('menuitemradio', { name: 'Implant' })).toBeTruthy()
    key('Escape')
    // старая запись «C» без поверхностей: рисуется и печатается как раньше, в панели — строка
    fireEvent.click(btn(27))
    expect(screen.getByText('Carie pe tot dintele, din evidența veche (fără suprafețe)')).toBeTruthy()
    expect(stateOf()).toBe('ok')                           // в сетке зуба ей места нет
    tabTo('Suprafețe')
    fireEvent.click(screen.getByRole('button', { name: 'Remarchează pe suprafețe' }))
    expect(root().getAttribute('data-brush')).toBe('carie')
    fireEvent.click(sfBtn('M mezial'))
    expect(screen.queryByText(/din evidența veche/)).toBeNull()   // поверхность названа — старой записи больше нет
    expect(sfStateOf('M mezial')).toBe('carie')
    fireEvent.click(screen.getByText('Renunță'))
    expect(screen.getByText(/din evidența veche/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Șterge' }))
    expect(screen.queryByText(/din evidența veche/)).toBeNull()
    expect(unsaved()).toBeTruthy()
    expect(post).not.toHaveBeenCalled()
  })

  it('B4.3: ?t= сменился на том же пути (переход роутером) — фокус уходит к новому зубу без перезагрузки', async () => {
    const { router } = open(16)
    /* фокус ставит эффект после кадра — ждём его, а не первый кадр дуги */
    await waitFor(() => expect(document.activeElement).toBe(btn(16)))
    /* Узел документа тут ни при чём: зуб читается из АДРЕСА, и адрес сменился
       на месте — загрузчик не перезапускается, дуга та же. */
    await act(() => router.navigate('/admin/patient/5/odontograma?t=21', { replace: true }))
    await waitFor(() => expect(document.activeElement).toBe(btn(21)))
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('клавиатура: стрелки — сосед по ряду и та же позиция другой челюсти, буквы — поверхность, P только сверху', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    // зуб из адреса — в фокусе, клавиши работают сразу; фокус ставит эффект после
    // кадра с дугой — под нагрузкой полного прогона ждать его, а не сверять мгновенно
    await waitFor(() => expect(document.activeElement).toBe(btn(16)))
    key('ArrowRight')
    expect(btn(15).className).toContain('sel')
    expect(document.activeElement).toBe(btn(15))
    key('ArrowDown')
    expect(btn(45).className).toContain('sel')
    key('ArrowUp')
    expect(btn(15).className).toContain('sel')
    key('ArrowLeft'); key('ArrowLeft'); key('ArrowLeft')
    expect(btn(18).className).toContain('sel')
    key('ArrowLeft')
    expect(btn(18).className).toContain('sel')             // край ряда
    key('ArrowUp')
    expect(btn(18).className).toContain('sel')             // выше верхней челюсти нет
    key('d')
    expect(sfBtn('D distal').className).toContain('on')
    key('p')
    expect(sfBtn('P palatinal').className).toContain('on') // алиас L на верхней челюсти
    key('ArrowDown')
    expect(btn(48).className).toContain('sel')
    key('p')
    expect(sfBtn('L lingual').className).not.toContain('on') // внизу P ничего не значит
    expect(sfBtn('O ocluzal').className).toContain('on')
    key('v')
    expect(sfBtn('V vestibular').className).toContain('on')
    key('x')                                               // чужая буква — ничего
    expect(sfBtn('V vestibular').className).toContain('on')
  })

  it('Enter записывает черновик, когда карта в фокусе; в поле ввода — нет; Esc сбрасывает', async () => {
    const after: Odontogram = {
      ...MODEL,
      teeth: { ...MODEL.teeth, '16': tooth(16, 'sus', { state: 'carie', sf: 'M', sfx: 'Carie (M)', sfst: { M: 'carie' }, note: 'distal', doctor: 'Dr. Activ Doi', title: '16 · Carie · distal · Carie (M)' }) },
    }
    post.mockResolvedValue(ok(after, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    key('Enter')
    expect(saves()).toEqual([])                            // нечего записывать
    fireEvent.click(brushBtn('Obturație'))
    fireEvent.click(hitOf(16, 'O'))                        // та же кисть по O: obturatie → снято
    expect(unsaved()).toBeTruthy()
    fireEvent.keyDown(noteFld(), { key: 'Enter' })
    expect(saves()).toEqual([])                            // в поле ввода Enter — браузерный
    fireEvent.keyDown(within(inspector()).getByLabelText('Medic'), { key: 'Escape' })
    expect(unsaved()).toBeTruthy()                         // и Esc в списке черновик не трогает
    key('Escape')                                          // первый Esc отпускает кисть
    expect(root().getAttribute('data-brush')).toBeNull()
    expect(unsaved()).toBeTruthy()
    key('Escape')                                          // второй — сбрасывает черновик
    expect(unsaved()).toBeNull()
    expect(sfStateOf('O ocluzal')).toBe('obturatie')
    fireEvent.click(brushBtn('Obturație'))
    fireEvent.click(hitOf(16, 'O'))                        // снова снять O
    expect(unsaved()).toBeTruthy()
    fireEvent.keyDown(btn(16), { key: 'Enter' })           // фокус на зубе внутри карты
    expect(saves()).toEqual([['/patients/5/teeth', { teeth: [expect.objectContaining({
      n: 16, state: 'carie', state0: 'carie', note: 'distal', doctor: 'Dr. Activ Doi', surfaces: { M: 'carie' }, marks: [],
    })] }]])
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(unsaved()).toBeNull()
    expect(btn(16).className).not.toContain('dirty')
    expect(btn(16).getAttribute('title')).toBe('16 · Carie · distal · Carie (M)')
  })

  it('черновик держится за зубом: клик по соседу правку не теряет, на дуге зуб помечен', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    setState('coroana')
    expect(btn(16).className).toContain('dirty')
    fireEvent.click(btn(21))
    expect(unsaved()).toBeNull()                           // у 21 правки нет
    expect(btn(16).className).toContain('dirty')           // а у 16 есть — видно на дуге
    expect(btn(16).className).not.toContain('sel')
    fireEvent.click(btn(16))
    expect(stateOf()).toBe('coroana')
    expect(unsaved()).toBeTruthy()
  })

  it('контекстное меню: состояние — в черновик, мост от зуба; у молочного моста нет; в режиме моста меню нет', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.contextMenu(btn(21), { clientX: 300, clientY: 200 })
    const menu = screen.getByRole('menu')
    expect(within(menu).getByText('Dinte 21')).toBeTruthy()
    expect(within(menu).getByRole('menuitemradio', { name: 'Sănătos' }).getAttribute('aria-checked')).toBe('true')
    fireEvent.click(within(menu).getByText('Coroană'))
    expect(screen.queryByRole('menu')).toBeNull()
    expect(btn(21).className).toContain('sel')
    expect(btn(21).className).toContain('dirty')
    expect(stateOf()).toBe('coroana')
    expect(unsaved()).toBeTruthy()
    expect(post).not.toHaveBeenCalled()                    // меню не пишет само
    fireEvent.contextMenu(btn(21))
    expect(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'Coroană' }).getAttribute('aria-checked')).toBe('true')
    // 03.10: отметки — на самом зубе, под чертой, НЕЗАВИСИМО от состояния
    const nerv = within(screen.getByRole('menu')).getByRole('menuitemcheckbox', { name: 'Nerv extras' })
    expect(nerv.getAttribute('aria-checked')).toBe('false')
    fireEvent.click(nerv)
    expect(screen.queryByRole('menu')).toBeNull()
    expect(stateOf()).toBe('coroana')                // коронка осталась — отметка поверх
    tabTo('Diagnostic')
    expect((within(inspector()).getByLabelText('Nerv extras') as HTMLInputElement).checked).toBe(true)
    fireEvent.contextMenu(btn(21))
    expect(within(screen.getByRole('menu')).getByRole('menuitemcheckbox', { name: 'Nerv extras' }).getAttribute('aria-checked')).toBe('true')
    expect(within(screen.getByRole('menu')).getByRole('menuitemcheckbox', { name: 'În tratament' }).getAttribute('aria-checked')).toBe('false')
    expect(post).not.toHaveBeenCalled()                    // и отметку меню не пишет само
    key('Escape')
    expect(screen.queryByRole('menu')).toBeNull()
    expect(unsaved()).toBeTruthy()                         // Esc закрыл меню, черновик не тронул
    fireEvent.contextMenu(btn(55))
    expect(within(screen.getByRole('menu')).queryByText('Punte nouă de la acest dinte')).toBeNull()
    fireEvent.contextMenu(btn(24))
    fireEvent.click(within(screen.getByRole('menu')).getByText('Punte nouă de la acest dinte'))
    expect(btn(24).className).toContain('br-pick')
    expect(screen.getByText('Continuă')).toBeTruthy()
    fireEvent.contextMenu(btn(25))
    expect(screen.queryByRole('menu')).toBeNull()          // в режиме моста меню не открывается
    key('ArrowRight')
    expect(btn(25).className).not.toContain('sel')         // и стрелки молчат
    key('Escape')
    expect(screen.queryByText('Continuă')).toBeNull()      // Esc выходит из режима моста
    // тот же путь из инспектора — меню не единственный
    fireEvent.click(btn(16))
    tabTo('Tratament')
    fireEvent.click(within(inspector()).getByText('Punte nouă de la acest dinte'))
    expect(btn(16).className).toContain('br-pick')
    expect(screen.getByText('Continuă')).toBeTruthy()
  })
})

describe('замер пародонта в инспекторе', () => {
  it('у зуба с осмотром — строка сервера и ссылка в тот же осмотр', async () => {
    open(16, () => {})
    await waitFor(() => expect(btn(16)).toBeTruthy())
    tabTo('Diagnostic')
    const box = document.querySelector('.i-perio') as HTMLElement
    expect(box.textContent).toContain('PD 3 2 3 / 4 2 5 · sângerare 2/6')
    expect(box.textContent).toContain('18.09.2026')
    expect(box.querySelector('a')?.getAttribute('href'))
      .toBe('/admin/patient/5/parodontograma?exam=7')
  })

  it('у зуба без осмотра блока нет — нулей не выдумываем', async () => {
    open(21, () => {})
    await waitFor(() => expect(btn(21)).toBeTruthy())
    tabTo('Diagnostic')
    expect(document.querySelector('.i-perio')).toBeNull()
  })

  // 06.10: тот же осмотр числами — таблица шести точек вместо строки
  const LAYER: NonNullable<Odontogram['perio_layer']> = {
    exam: { id: 7, at: '18.09.2026' },
    rows: { '16': { tooth: 16, pd: [3, 2, 3, 4, 2, 6], rec: [1, 0, 0, 0, 0, 2], bop: '010010', mob: 1, furc: 2, cal: [4, 2, 3, 4, 2, 8] } },
    limits: { deep: 4, severe: 6 },
    colors: { deep: '#F59E0B', severe: '#DC2626' },
    sites: ['MV', 'V', 'DV', 'ML', 'L', 'DL'].map((key) => ({ key, label: key.toLowerCase() })),
    grades: { mob: { '1': 'gr. I', '2': 'gr. II', '3': 'gr. III' }, furc: { '1': 'gr. I', '2': 'gr. II', '3': 'gr. III' } },
  }

  it('со слоем пародонта — таблица точек: P у верхней челюсти, CAL сервера, порог цветом, BOP точкой', async () => {
    get.mockResolvedValue(ok({ ...MODEL, perio_layer: LAYER }))
    open(16, () => {})
    await waitFor(() => expect(btn(16)).toBeTruthy())
    tabTo('Diagnostic')
    await waitFor(() => expect(document.querySelector('.i-ptab')).toBeTruthy())
    const rows = [...document.querySelectorAll('.i-ptab tbody tr')].map((tr) =>
      [...tr.children].map((c) => (c.querySelector('.i-bop') ? '●' : c.textContent)))
    expect(rows).toEqual([
      ['MV', '3', '1', '4', '–'],
      ['V', '2', '·', '2', '●'],
      ['DV', '3', '·', '3', '–'],
      ['MP', '4', '·', '4', '–'],
      ['P', '2', '·', '2', '●'],
      ['DP', '6', '2', '8', '–'],
    ])
    const pd = [...document.querySelectorAll('.i-ptab tbody tr td:nth-of-type(1)')].map((c) => c.className)
    expect(pd).toEqual(['', '', '', 'deep', '', 'sev'])
    const box = document.querySelector('.i-perio') as HTMLElement
    expect(box.textContent).toContain('Mobilitate gr. I · Furcație gr. II')
    // строка сервера не дублирует таблицу, ссылка в тот же осмотр осталась
    expect(box.textContent).not.toContain('PD 3 2 3 / 4 2 5')
    expect(box.querySelector('a')?.getAttribute('href')).toBe('/admin/patient/5/parodontograma?exam=7')
  })

  it('в 3D кнопка «Parodont»: без осмотра выключена и говорит почему, с осмотром — называет его дату', async () => {
    localStorage.setItem('dp_odo_view', '3d')
    open(16, () => {})
    await waitFor(() => expect(document.querySelector('[data-mode="paro"]')).toBeTruthy())
    expect(document.querySelector('[data-mode="paro"]')?.getAttribute('title')).toBe('Pacientul nu are încă o parodontogramă cu măsurători')
    cleanup()
    get.mockResolvedValue(ok({ ...MODEL, perio_layer: LAYER }))
    open(16, () => {})
    await waitFor(() => expect(document.querySelector('[data-mode="paro"]')).toBeTruthy())
    expect(document.querySelector('[data-mode="paro"]')?.getAttribute('title')).toContain('18.09.2026')
  })
})

describe('вид 3D (B7)', () => {
  it('третья кнопка ставит data-view="3d" и помнит выбор; без three — текст отказа, инспектор и 2D-кнопки живы', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    const b3 = screen.getByRole('button', { name: '3D' })
    expect(b3.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(b3)
    expect(root().getAttribute('data-view')).toBe('3d')
    expect(localStorage.getItem('dp_odo_view')).toBe('3d')
    expect(await screen.findByText('3D nu s-a încărcat. Vederea frontală și cea ocluzală funcționează.')).toBeTruthy()
    expect(document.querySelector('.odo-stage')).toBeTruthy()
    expect(btn(16)).toBeNull()
    /* инспектор остался с выбранным зубом; кнопки сцены выключены, пока сцены нет */
    expect(inspector().textContent).toContain('16')
    expect((screen.getByRole('button', { name: 'Frontal' }) as HTMLButtonElement).disabled).toBe(true)
    /* обратно в 2D — кнопкой «2D» той же полосы, дуга на месте */
    fireEvent.click(screen.getByRole('button', { name: '2D' }))
    fireEvent.click(screen.getByRole('button', { name: 'Vedere ocluzală' }))
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(root().getAttribute('data-view')).toBe('ocluzal')
  })

  it('фокус камеры (01.10): F и «Apropie» — переключатель на выбранном зубе, только в 3D; без сцены кнопка выключена, состояние живёт', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    key('f')                                                 // в 2D клавиша молчит
    fireEvent.click(screen.getByRole('button', { name: '3D' }))
    await screen.findByText(/3D nu s-a încărcat/)
    const stage = () => document.querySelector('.odo-3d') as HTMLElement
    const zoomBtn = () => screen.getByRole('button', { name: 'Camera la dinte' }) as HTMLButtonElement
    expect(stage().getAttribute('data-focus')).toBeNull()
    expect(zoomBtn().disabled).toBe(true)                    // сцены нет — кнопке нечего двигать
    expect(zoomBtn().getAttribute('aria-pressed')).toBe('false')
    key('f')
    expect(stage().getAttribute('data-focus')).toBe('16')
    expect(zoomBtn().getAttribute('aria-pressed')).toBe('true')
    /* режим держится за ВЫБРАННЫМ зубом: стрелка — камера к соседу, снятие выбора — фокуса нет */
    key('ArrowRight')
    expect(stage().getAttribute('data-focus')).toBe('15')
    fireEvent.click(within(inspector()).getByRole('button', { name: 'Închide' }))
    expect(stage().getAttribute('data-focus')).toBeNull()
    expect(zoomBtn().disabled).toBe(true)
    key('f')                                                 // без зуба — нечего приближать
    expect(stage().getAttribute('data-focus')).toBeNull()
    /* обратно в 2D и снова в 3D — режим не теряется, пока зуб выбран */
    fireEvent.click(screen.getByRole('button', { name: '2D' }))
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.click(btn(21))
    fireEvent.click(screen.getByRole('button', { name: '3D' }))
    await screen.findByText(/3D nu s-a încărcat/)
    expect(stage().getAttribute('data-focus')).toBe('21')
    key('F')
    expect(stage().getAttribute('data-focus')).toBeNull()
  })

  it('сохранённый вид 3d открывается сразу в 3D; молочный ряд — надпись про 2D', async () => {
    localStorage.setItem('dp_odo_view', '3d')
    get.mockResolvedValue(ok({ ...MODEL, milk_open: true }))
    open()
    await waitFor(() => expect(root()).toBeTruthy())
    expect(root().getAttribute('data-view')).toBe('3d')
    expect(await screen.findByText(/Dinții de lapte/)).toBeTruthy()
    localStorage.removeItem('dp_odo_view')
  })

  it('слой «Numere» по умолчанию выключен (11.10), остальные слои — как прежде', async () => {
    localStorage.setItem('dp_odo_view', '3d')
    open()
    await screen.findByText(/3D nu s-a încărcat/)
    // слои — в поповере «Straturi» у зума (раскладка B, 25.10)
    fireEvent.click(screen.getByRole('button', { name: 'Straturi' }))
    const tog = (k: string) => document.querySelector(`[data-tog="${k}"]`)?.getAttribute('aria-pressed')
    expect(tog('labels')).toBe('false')
    expect(tog('upper')).toBe('true')
    expect(tog('lower')).toBe('true')
    expect(tog('xray')).toBe('false')
    localStorage.removeItem('dp_odo_view')
  })

  it('раскладка B (25.10): «Straturi» — поповер у зума; открывается и без сцены, закрывают повтор, Esc и нажатие мимо; Esc не снимает черновик', async () => {
    localStorage.setItem('dp_odo_view', '3d')
    open(16)
    await screen.findByText(/3D nu s-a încărcat/)
    const lay = () => screen.getByRole('button', { name: 'Straturi' })
    const pop = () => screen.queryByRole('group', { name: 'Straturi' })
    expect(pop()).toBeNull()                                 // закрыт — переключателей нет
    expect(lay().getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(lay())
    expect(lay().getAttribute('aria-expanded')).toBe('true')
    expect(within(pop() as HTMLElement).getAllByRole('button').map((b) => b.getAttribute('data-tog')))
      .toEqual(['upper', 'lower', 'xray', 'labels', 'closed', 'rotate'])
    // сцены нет — переключатели выключены, но их состояние видно
    expect((document.querySelector('[data-tog="upper"]') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(lay())
    expect(pop()).toBeNull()
    /* черновик зуба + открытый поповер: Esc на поповере закрывает его — и только его */
    fireEvent.click(within(inspector()).getByRole('tab', { name: /Diagnostic/ }))
    fireEvent.click(within(inspector()).getByRole('button', { name: 'Coroană' }))
    expect(document.querySelector('.dp-draft')).toBeTruthy()
    fireEvent.click(lay())
    fireEvent.keyDown(lay(), { key: 'Escape' })
    expect(pop()).toBeNull()
    expect(document.querySelector('.dp-draft')).toBeTruthy()
    /* нажатие мимо — закрывает */
    fireEvent.click(lay())
    fireEvent.pointerDown(document.body)
    expect(pop()).toBeNull()
    localStorage.removeItem('dp_odo_view')
  })

  it('раскладка B (25.10): на странице — имя пациента ссылкой в фишу и метка страницы; ряд зубов — группа «Harta dinților»', async () => {
    open(16)
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(root().hasAttribute('data-page')).toBe(true)
    const who = document.querySelector('.dp-odo-who a') as HTMLAnchorElement
    expect(who.getAttribute('href')).toBe('/admin/patient/5?tab=odonto')
    expect(who.textContent).toContain(MODEL.patient.name)
    const map = screen.getByRole('group', { name: 'Harta dinților' })
    expect(map.closest('.odop-main')).toBeTruthy()
    // «Punte nouă» — значком с именем: подпись прячет узкая шапка, имя кнопки остаётся
    expect(screen.getByRole('button', { name: 'Punte nouă' }).getAttribute('title')).toBe('Punte nouă')
  })

  it('ракурсы значками (Олег 24.10): у каждого вида свой значок из layout._I, имя — в aria-label и подсказке; «2D» — значок и слово', async () => {
    localStorage.setItem('dp_odo_view', '3d')
    open(16)
    await screen.findByText(/3D nu s-a încărcat/)
    const group = screen.getByRole('group', { name: 'Vedere 3D' })
    // разметка значка, прочитанная тем же разбором, что и у кнопки (кавычки атрибутов он меняет)
    const glyph = (name: keyof typeof ICONS) => {
      const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
      s.innerHTML = ICONS[name]
      return s.innerHTML
    }
    const want = [['frontal', 'Frontal', 'arch-front'], ['sus', 'Ocluzal sus', 'arch-up'], ['jos', 'Ocluzal jos', 'arch-down'],
      ['dreapta', 'Dreapta', 'arch-right'], ['stanga', 'Stânga', 'arch-left']] as const
    expect(within(group).getAllByRole('button').map((b) => b.getAttribute('data-v3'))).toEqual([...want.map(([v]) => v), '2d'])
    for (const [v, name, icon] of want) {
      const b = within(group).getByRole('button', { name })
      expect(b.getAttribute('data-v3')).toBe(v)
      expect(b.getAttribute('title')).toBe(name)
      expect(b.querySelector('svg')?.innerHTML).toBe(glyph(icon))
    }
    expect(within(group).getByRole('button', { name: 'Frontal' }).getAttribute('aria-pressed')).toBe('true')
    expect(within(group).getByRole('button', { name: '2D' }).querySelector('svg')?.innerHTML).toBe(glyph('arch-flat'))
    // «Straturi» — тоже значком, как в макете B: имя в aria-label и подсказке
    const lay = screen.getByRole('button', { name: 'Straturi' })
    expect(lay.getAttribute('title')).toBe('Straturi')
    expect(lay.querySelector('svg')?.innerHTML).toBe(glyph('layers'))
    localStorage.removeItem('dp_odo_view')
  })
})

describe('карта зубов коронками (11.10)', () => {
  const mapBtn = (n: number) => document.querySelector(`.dp-tm-btn[data-n="${n}"]`) as HTMLButtonElement

  it('кнопка карты — тот же окклюзионный SVG сервера и номер со стороны корней; полоски и точек нет', async () => {
    get.mockResolvedValue(ok({ ...MODEL, milk_open: true }))
    open(16)
    await waitFor(() => expect(mapBtn(16)).toBeTruthy())
    // столько же кнопок, сколько зубов в модели (32 постоянных + молочный 55), у каждой рисунок сервера
    expect(document.querySelectorAll('.dp-tm-btn').length).toBe(33)
    expect(document.querySelectorAll('.dp-tm-btn .pic svg.tooth-svg').length).toBe(33)
    expect(mapBtn(16).querySelector(".pic svg[aria-label='16']")).toBeTruthy()
    expect(mapBtn(16).querySelector('.pic')?.getAttribute('aria-hidden')).toBe('true')
    expect(mapBtn(16).querySelector('.num')?.textContent).toBe('16')
    expect(mapBtn(16).className).toContain(' up')
    expect(mapBtn(41).className).toContain(' low')
    expect(mapBtn(16).getAttribute('aria-label')).toBe('16 · Carie · distal · Carie (M), Obturație (O)')
    expect(document.querySelector('.dp-tm-btn .bar')).toBeNull()
    expect(document.querySelector('.dp-tm-btn .flag')).toBeNull()
    expect(mapBtn(16).className).toContain('sel')
    expect(mapBtn(16).getAttribute('aria-pressed')).toBe('true')
  })

  it('клик по карте — тот же выбор, что на дуге; клик по цели поверхности внутри рисунка выбирает ЗУБ, не поверхность', async () => {
    open(16)
    await waitFor(() => expect(mapBtn(16)).toBeTruthy())
    fireEvent.click(mapBtn(21))
    expect(btn(21).className).toContain('sel')
    expect(mapBtn(21).className).toContain('sel')
    expect(inspector().textContent).toContain('21')
    fireEvent.click(mapBtn(16).querySelector("[data-s='D']") as Element)
    expect(mapBtn(16).className).toContain('sel')
    expect(sfBtn('M mezial').getAttribute('aria-pressed')).toBe('true')   // поверхность осталась прежней
    expect(unsaved()).toBeNull()
  })
})

describe('B7 · планшет: инспектор — шторка', () => {
  it('выбранный зуб — в data-sel рабочего стола (по нему CSS пальцем показывает шторку); «Închide» снимает выбор, черновик остаётся (волна 2)', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(root().getAttribute('data-sel')).toBeNull()
    fireEvent.click(btn(16))
    expect(root().getAttribute('data-sel')).toBe('16')
    fireEvent.change(noteFld(), { target: { value: 'ciornă' } })
    expect(unsaved()).toBeTruthy()
    fireEvent.click(within(inspector()).getByRole('button', { name: 'Închide' }))
    expect(root().getAttribute('data-sel')).toBeNull()
    expect(within(inspector()).queryByRole('button', { name: 'Închide' })).toBeNull()
    // до 25.10 «Închide» выбрасывал черновик молча; теперь зуб помечен, а
    // записать его можно и без выбранного зуба — подвал остаётся
    expect(btn(16).className).toContain('dirty')
    expect(within(inspector()).getByText('Nesalvat: dintele 16')).toBeTruthy()
    expect(within(inspector()).getByRole('button', { name: 'Salvează' })).toBeTruthy()
    fireEvent.click(btn(16))
    expect(noteFld().value).toBe('ciornă')
    expect(unsaved()).toBeTruthy()
  })
})

describe('зуб → план (01.10)', () => {
  const dlg = () => document.querySelector('dialog.dp-plan-dlg') as HTMLDialogElement
  const proc = () => within(dlg()).getByLabelText('Procedură (ex. Coroană zirconiu)') as HTMLInputElement

  it('из меню зуба: диалог с номером, врач зуба подставлен, позиция уходит на маршрут плана; модель из ответа — план зуба сразу во вкладке', async () => {
    /* 24.10: `?odo=1` — в ответе модель одонтограммы с планом зуба (вкладка «Tratament») */
    const planned: Odontogram = {
      ...MODEL,
      plan: { '16': [{ id: 31, procedure: 'Coroană zirconiu', status: 'planificat', label: 'Planificat', doctor: 'Dr. Activ Doi',
        price: 1500, due: '', overdue: false, done: '', motiv: '', active: true }] },
    }
    post.mockResolvedValueOnce(ok(planned, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.contextMenu(btn(16), { clientX: 300, clientY: 200 })
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    expect(screen.queryByRole('menu')).toBeNull()
    expect(dlg().hasAttribute('open')).toBe(true)
    expect(within(dlg()).getByText('16', { selector: 'b' })).toBeTruthy()
    expect(within(dlg()).getByText('16 · Carie · distal · Carie (M), Obturație (O)')).toBeTruthy()
    expect((within(dlg()).getByLabelText('Medic —') as HTMLSelectElement).value).toBe('Dr. Activ Doi')
    expect(post).not.toHaveBeenCalled()
    fireEvent.change(proc(), { target: { value: 'Coroană zirconiu' } })
    fireEvent.change(within(dlg()).getByLabelText('Preț MDL'), { target: { value: '1500' } })
    const loads = get.mock.calls.length
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă în plan' }))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/plan?odo=1', {
      tooth: '16', procedure: 'Coroană zirconiu', doctor: 'Dr. Activ Doi', price: '1500', due_date: '', service_id: '',
    })
    await waitFor(() => expect(dlg().hasAttribute('open')).toBe(false))
    /* ответ плана — модель с позицией: дуга на месте, ни одного GET после ответа, «Tratament» уже знает позицию */
    expect(btn(16)).toBeTruthy()
    expect(get.mock.calls.length).toBe(loads)
    fireEvent.click(btn(16))
    expect(within(inspector()).getByRole('tab', { name: /^Tratament/ }).textContent).toBe('Tratament 1')
    tabTo('Tratament')
    expect(inspector().querySelector('.dp-tpl-r .pr')?.textContent).toBe('Coroană zirconiu')
    /* следующий зуб — чистая форма */
    fireEvent.contextMenu(btn(21))
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    expect(within(dlg()).getByText('21', { selector: 'b' })).toBeTruthy()
    expect(proc().value).toBe('')
    expect((within(dlg()).getByLabelText('Medic —') as HTMLSelectElement).value).toBe('')
  })

  it('«Din șablon…»: окно шаблонов с этим зубом; набор уходит на маршрут шаблона с ?odo=1, модель из ответа — план зуба сразу', async () => {
    const tpls = { doctor: 'Dr. Activ Doi', templates: [{ id: 'pt1', name: 'Canal + coroană', note: '', rows: [
      { procedure: 'Consultație', service_id: 'consult', tooth: false, price: null },
      { procedure: 'Coroană zirconiu', service_id: '', tooth: true, price: 4500 }] }] }
    get.mockImplementation((path: string) => Promise.resolve(path === '/patients/5/plan/templates' ? ok(tpls) : ok(MODEL)))
    const planned: Odontogram = {
      ...MODEL,
      plan: { '16': [{ id: 31, procedure: 'Coroană zirconiu', status: 'planificat', label: 'Planificat', doctor: 'Dr. Activ Doi',
        price: 4500, due: '', overdue: false, done: '', motiv: '', active: true }] },
    }
    post.mockResolvedValueOnce(ok(planned, 'ok_ptpl_ins', 'Procedurile din șablon au fost adăugate în plan'))
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.contextMenu(btn(16), { clientX: 300, clientY: 200 })
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Din șablon…' }))
    /* окно одной процедуры уступило место окну шаблонов */
    await waitFor(() => expect(dlg().hasAttribute('open')).toBe(false))
    const tdlg = () => document.querySelector('dialog.dp-plan-tpl') as HTMLDialogElement | null
    await waitFor(() => expect(tdlg()?.hasAttribute('open')).toBe(true))
    const t = within(tdlg() as HTMLElement)
    expect(await t.findByText('Coroană zirconiu')).toBeTruthy()
    /* зуб, с которого открыли, — на весь шаблон и у строки «с зубом»; врач — медик курант с сервера */
    expect((t.getByLabelText('Dinte (pentru tot șablonul)') as HTMLSelectElement).value).toBe('16')
    expect((t.getByLabelText('Dintele procedurii: Coroană zirconiu') as HTMLSelectElement).value).toBe('16')
    expect((t.getByLabelText(/^Medic/) as HTMLSelectElement).value).toBe('Dr. Activ Doi')
    const loads = get.mock.calls.length
    fireEvent.click(t.getByRole('button', { name: 'Adaugă 2 proceduri în plan' }))
    expect(await screen.findByText('Procedurile din șablon au fost adăugate în plan')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/plan/from-template?odo=1', {
      template_id: 'pt1', tooth: '16', doctor: 'Dr. Activ Doi',
      rows: [{ i: 0, procedure: 'Consultație', price: '' }, { i: 1, procedure: 'Coroană zirconiu', tooth: '16', price: '4500' }],
    })
    await waitFor(() => expect(tdlg()).toBeNull())
    /* ответ — модель с позицией: ни одного GET после ответа, «Tratament» зуба уже знает её */
    expect(get.mock.calls.length).toBe(loads)
    fireEvent.click(btn(16))
    expect(within(inspector()).getByRole('tab', { name: /^Tratament/ }).textContent).toBe('Tratament 1')
  })

  it('«Din șablon…»: отказ сервера — словами в окне шаблонов, окно остаётся', async () => {
    const tpls = { doctor: '', templates: [{ id: 'pt1', name: 'Igienizare completă', note: '', rows: [
      { procedure: 'Igienizare', service_id: 'hygiene', tooth: false, price: 900 }] }] }
    get.mockImplementation((path: string) => Promise.resolve(path === '/patients/5/plan/templates' ? ok(tpls) : ok(MODEL)))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_card', text: 'Date invalide', field: 'price' }, 'v'))
    open()
    await waitFor(() => expect(btn(21)).toBeTruthy())
    fireEvent.contextMenu(btn(21))
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Din șablon…' }))
    const tdlg = () => document.querySelector('dialog.dp-plan-tpl') as HTMLDialogElement
    await waitFor(() => expect(tdlg()?.hasAttribute('open')).toBe(true))
    fireEvent.click(await within(tdlg()).findByRole('button', { name: 'Adaugă 1 procedură în plan' }))
    expect((await within(tdlg()).findByRole('alert')).textContent).toContain('Date invalide')
    expect(tdlg().hasAttribute('open')).toBe(true)
  })

  it('процедура из прайса: подсказки — услуги модели, ключ уходит только при точном имени', async () => {
    post.mockResolvedValue(ok(MODEL, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.contextMenu(btn(16), { clientX: 300, clientY: 200 })
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    fireEvent.keyDown(proc(), { key: 'ArrowDown' })
    expect(within(within(dlg()).getByRole('listbox')).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['Consultație', 'Igienizare'])
    /* ⛔ Esc закрывает список, а не окно с зубом */
    fireEvent.keyDown(proc(), { key: 'Escape' })
    expect(within(dlg()).queryByRole('listbox')).toBeNull()
    expect(dlg().hasAttribute('open')).toBe(true)
    fireEvent.change(proc(), { target: { value: ' Igienizare ' } })
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/plan?odo=1',
      expect.objectContaining({ procedure: ' Igienizare ', service_id: 'hygiene' })))
    await waitFor(() => expect(dlg().hasAttribute('open')).toBe(false))
    fireEvent.contextMenu(btn(21))
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    fireEvent.change(proc(), { target: { value: 'Igienizare + fluor' } })
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/plan?odo=1',
      expect.objectContaining({ tooth: '21', procedure: 'Igienizare + fluor', service_id: '' })))
  })

  it('цена из прайса: одна сумма подставляется, диапазон оставляет поле пустым с подсказкой; новый зуб — чистая цена', async () => {
    const priced: Odontogram = { ...MODEL, services: [
      { id: 'hygiene', label: 'Igienizare', price: 1000, price_hint: '' },
      { id: 'canal', label: 'Tratament de canal', price: null, price_hint: '1200–1800 MDL' },
    ] }
    get.mockResolvedValue(ok(priced))
    post.mockResolvedValue(ok(priced, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    fireEvent.contextMenu(btn(16), { clientX: 300, clientY: 200 })
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    const price = () => within(dlg()).getByLabelText('Preț MDL') as HTMLInputElement
    const note = () => dlg().querySelector('.dp-price-note')?.textContent ?? null
    /* место подсказки занято и без неё: окно стоит по центру и росло бы при выборе услуги */
    const slot = dlg().querySelector('.pd-note')
    expect(slot).toBeTruthy()
    expect(note()).toBeNull()
    fireEvent.change(proc(), { target: { value: 'Tratament de canal' } })
    expect(dlg().querySelector('.pd-note')).toBe(slot)
    expect(slot!.querySelector('.dp-price-note')).toBeTruthy()
    expect(price().value).toBe('')
    expect(note()).toBe('în listă: 1200–1800 MDL, scrieți prețul')
    fireEvent.change(proc(), { target: { value: 'Igienizare' } })
    expect(price().value).toBe('1000')
    expect(note()).toBe('din lista de prețuri')
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/plan?odo=1',
      expect.objectContaining({ tooth: '16', procedure: 'Igienizare', price: '1000', service_id: 'hygiene' })))
    await waitFor(() => expect(dlg().hasAttribute('open')).toBe(false))
    /* другой зуб: форма чистая, и вписанная рукой цена услугой не переписывается */
    fireEvent.contextMenu(btn(21))
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Adaugă în plan' }))
    expect(price().value).toBe('')
    fireEvent.change(price(), { target: { value: '900' } })
    fireEvent.change(proc(), { target: { value: 'Igienizare' } })
    expect(price().value).toBe('900')
    expect(note()).toBe('în listă: 1 000 MDL')
  })

  it('из инспектора: отказ сервера подсвечивает поле и оставляет диалог; «Închide» закрывает', async () => {
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_card', text: 'Date invalide', field: 'procedure' }, 'v'))
    open(21)
    await waitFor(() => expect(btn(21)).toBeTruthy())
    tabTo('Tratament')
    fireEvent.click(within(inspector()).getByRole('button', { name: 'Adaugă în plan' }))
    expect(within(dlg()).getByText('21', { selector: 'b' })).toBeTruthy()
    fireEvent.change(proc(), { target: { value: '   ' } })
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă în plan' }))
    expect(await screen.findByText('Date invalide')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/plan?odo=1', expect.objectContaining({ tooth: '21', procedure: '   ' }))
    expect(dlg().hasAttribute('open')).toBe(true)
    expect(proc().getAttribute('aria-invalid')).toBe('true')
    fireEvent.click(within(dlg()).getByRole('button', { name: 'Închide' }))
    expect(dlg().hasAttribute('open')).toBe(false)
    /* молочный зуб тоже планируется (как в форме плана фиши), моста у него нет */
    fireEvent.contextMenu(btn(55))
    const menu = screen.getByRole('menu')
    expect(within(menu).getByRole('menuitem', { name: 'Adaugă în plan' })).toBeTruthy()
    expect(within(menu).queryByText('Punte nouă de la acest dinte')).toBeNull()
  })
})

describe('легенда-фильтр (01.10)', () => {
  it('toothMatches: состояние целиком, на поверхности или отметкой; dimmedTeeth и счётчик по модели', () => {
    const t16 = MODEL.teeth['16']!
    expect(toothMatches(t16, 'carie')).toBe(true)          // M: carie при state carie
    expect(toothMatches(t16, 'obturatie')).toBe(true)      // O: obturatie — только на поверхности
    expect(toothMatches(t16, 'coroana')).toBe(false)
    expect(toothMatches({ state: 'ok', sfst: {}, mk: ['tratament'] }, 'tratament')).toBe(true)
    expect(toothMatches({ state: 'ok', sfst: {}, mk: [] }, 'ok')).toBe(true)
    expect(dimmedTeeth(MODEL, null).size).toBe(0)
    const d = dimmedTeeth(MODEL, 'carie')
    expect(d.has(16)).toBe(false)
    expect(d.has(21)).toBe(true)
    expect(d.has(55)).toBe(true)
    expect(d.size).toBe(Object.keys(MODEL.teeth).length - 1)
    expect(legendCounts(MODEL, MODEL.legend.frontal)).toEqual({ carie: 1, tratament: 0 })
    // молочный ряд закрыт — его зубы не считаются
    expect(legendCounts({ ...MODEL, milk_open: false, teeth: { ...MODEL.teeth, '55': tooth(55, 'sus', { state: 'carie' }) } }, MODEL.legend.frontal).carie).toBe(1)
    expect(legendCounts({ ...MODEL, teeth: { ...MODEL.teeth, '55': tooth(55, 'sus', { state: 'carie' }) } }, MODEL.legend.frontal).carie).toBe(2)
  })

  it('пункт легенды — кнопка: нажатие гасит зубы не про него (класс dim), счётчик виден, повтор снимает; фильтр переживает вид и стоит в 3D', async () => {
    open()
    await waitFor(() => expect(btn(16)).toBeTruthy())
    const leg = () => document.querySelector('.odop .tleg') as HTMLElement
    const carie = () => within(leg()).getByRole('button', { name: /Carie/ })
    expect(carie().getAttribute('aria-pressed')).toBe('false')
    expect(within(carie()).getByText('1', { selector: '.lg-n' })).toBeTruthy()
    expect(within(leg()).getByRole('button', { name: /În tratament/ }).querySelector('.lg-n')).toBeNull()   // ноль — без счётчика
    expect(leg().getAttribute('data-filter')).toBeNull()
    fireEvent.click(carie())
    expect(carie().getAttribute('aria-pressed')).toBe('true')
    expect(leg().getAttribute('data-filter')).toBe('carie')
    expect(btn(16).className).not.toContain('dim')
    expect(btn(21).className).toContain('dim')
    expect(btn(55).className).toContain('dim')
    expect(document.querySelectorAll('.odop .arch .tooth-btn.dim').length).toBe(32)
    /* выбор и правка под фильтром работают как обычно */
    fireEvent.click(btn(21))
    expect(btn(21).className).toContain('sel')
    expect(btn(21).className).toContain('dim')
    /* вид — фильтр остаётся (легенда окклюзии в модели пуста, но зубы погашены) */
    fireEvent.click(screen.getByRole('button', { name: 'Vedere ocluzală' }))
    expect(btn(21).className).toContain('dim')
    fireEvent.click(screen.getByRole('button', { name: 'Vedere frontală' }))
    /* 3D: легенда на месте, нажатый пункт — тоже */
    fireEvent.click(screen.getByRole('button', { name: '3D' }))
    await screen.findByText(/3D nu s-a încărcat/)
    expect(carie().getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(carie())
    expect(carie().getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(screen.getByRole('button', { name: '2D' }))
    await waitFor(() => expect(btn(16)).toBeTruthy())
    expect(document.querySelectorAll('.odop .arch .tooth-btn.dim').length).toBe(0)
    expect(leg().getAttribute('data-filter')).toBeNull()
  })

  it('прикус на «Pe tot ecranul» (этап 3, 07.11): зуб не выбран — панель держит запись строкой сервера и ссылку в фишу; формы здесь нет (GET фиши — открытие, закон 195)', async () => {
    const oc = { recorded: true, fields: {}, summary: 'Angle III · overbite 1 mm', teeth: { incrucisata: [], deschisa: [] } }
    get.mockResolvedValue(ok({ ...MODEL, ocluzie: oc }))
    open()
    await waitFor(() => expect(document.querySelector('#ocluzia')).toBeTruthy())
    const box = document.querySelector('#ocluzia') as HTMLElement
    expect(within(box).getByText('Angle III · overbite 1 mm')).toBeTruthy()
    expect(within(box).getByRole('link', { name: /Editează în fișă/ }).getAttribute('href')).toBe('/admin/patient/5?tab=odonto')
    expect(screen.queryByLabelText('Overjet (mm)')).toBeNull()
    expect(get.mock.calls.some(([p]) => p === '/patients/5')).toBe(false)
    fireEvent.click(btn(16))
    await waitFor(() => expect(document.querySelector('#ocluzia')).toBeNull())
  })

  it('прикус не записан — «neînregistrată» и «Completează în fișă», без слов о норме', async () => {
    get.mockResolvedValue(ok({ ...MODEL, ocluzie: { recorded: false, fields: {}, summary: '', teeth: { incrucisata: [], deschisa: [] } } }))
    open()
    await waitFor(() => expect(document.querySelector('#ocluzia')).toBeTruthy())
    const box = document.querySelector('#ocluzia') as HTMLElement
    expect(within(box).getByText('neînregistrată')).toBeTruthy()
    expect(within(box).getByRole('link', { name: /Completează în fișă/ })).toBeTruthy()
    expect(box.textContent).not.toMatch(/normal/i)
  })
})
