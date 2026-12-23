import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { useParams } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../../services/api'
import { allowMotion, endTransition } from '../../../test/motion'
import { openScreen } from '../../../test/openScreen'
import { ApiError } from '../../../types/api'
import type { PerioModel } from '../../clinical/perio'
import type { VisitPage } from '../../visits/visits'
import type { PatientCard } from './card'
import { mdl } from './card'
import { loadPatientCard, PatientCardScreen } from './PatientCardScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках. */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})
/* Мост к оболочке: что заявил экран (`useCommand`) и стоит ли окно оболочки;
   перезагрузка и уход документом — записью, jsdom документ не меняет. */
const { claims, shell, reload, nav } = vi.hoisted(() => ({
  claims: new Map<string, () => void>(), shell: { on: false }, reload: vi.fn(), nav: vi.fn(),
}))
vi.mock('../../../app/bridge', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../../app/bridge')>(),
  shellOn: () => shell.on,
  useCommand: (id: string, run: (() => void) | null | false | undefined) => {
    if (run) claims.set(id, run)
    else claims.delete(id)
  },
}))
vi.mock('../../../hooks/useLive', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../../hooks/useLive')>(),
  defaultReload: reload,
}))
vi.mock('../../../hooks/useLoad', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../../hooks/useLoad')>(),
  defaultNavigate: nav,
}))

/* модель одонтограммы — минимальная: один зуб в каждой дуге, без мостов */
const TOOTH = (n: number, jaw: 'sus' | 'jos') => ({
  jaw, mez: 'right' as const, state: 'ok', note: '', doctor: '', at: '', sf: '', sfx: '', sfst: {}, mk: [], mkx: '',
  milk: false, title: `${n} · Sănătos`, bridge: null,
  svg: { frontal: `<svg class='tooth-svg' aria-label='${n}'><g class='sfz'><circle data-s='O'/></g></svg>`, occlusal: '<svg></svg>' },
})
const ODO = {
  teeth: { '11': TOOTH(11, 'sus'), '41': TOOTH(41, 'jos') }, history: {},
  arches: { upper: [11], lower: [41], milk_upper: [], milk_lower: [] },
  arc: { upper: [0], lower: [0], milk_upper: [], milk_lower: [] },
  milk_open: false, bridges: [], legend: { frontal: [], occlusal: [] },
  states: { ok: 'Sănătos', carie: 'Carie' }, marks: { tratament: 'În tratament' },
  surfaces: { M: 'mezial', O: 'ocluzal', D: 'distal', V: 'vestibular', L: 'lingual' },
  surface_states: ['carie', 'obturatie'],
  tooth_states: { ok: 'Sănătos', coroana: 'Coroană', implant: 'Implant', extras: 'Extras', lipsa: 'Lipsă' }, bridge_roles: { stalp: 'Stâlp', corp: 'Corp de punte' },
  materials: [{ id: 'zirconiu', label: 'Zirconiu' }], patient: { id: 5, name: 'Pin Test', primary_doctor: '' },
  doctors: ['Dr. Activ Doi'],
}

/* пародонтограмма — минимальный осмотр: два зуба, шесть точек */
const PEXAM = { id: 9, at: '18.09.2026', doctor: 'Dr. Activ Doi', note: '', teeth: 1 }
const PERIO: PerioModel = {
  patient: { id: 5, name: 'Pin Test' }, rev: 'r1', exams: [PEXAM, { id: 4, at: '01.03.2026', doctor: '', note: '', teeth: 0 }], exam: PEXAM,
  rows: { '16': { tooth: 16, pd: [3, 2, 3, 4, 2, 5], rec: [0, 0, 0, 0, 0, 0], bop: '000000', mob: 0, furc: 0, cal: [3, 2, 3, 4, 2, 5] } },
  teeth: {
    '16': { state: 'ok', absent: false, title: '16 · Sănătos', svg: { frontal: '', occlusal: '' } },
    '46': { state: 'ok', absent: false, title: '46 · Sănătos', svg: { frontal: '', occlusal: '' } },
  },
  arches: { upper: [16], lower: [46] },
  sites: [
    { key: 'MV', label: 'mezio-vestibular' }, { key: 'V', label: 'vestibular' }, { key: 'DV', label: 'disto-vestibular' },
    { key: 'ML', label: 'mezio-lingual' }, { key: 'L', label: 'lingual / palatinal' }, { key: 'DL', label: 'disto-lingual' },
  ],
  summary: { teeth: 1, sites: 6, bop: 0, pd_mean: 3.2, cal_mean: 3.2, deep: 2, severe: 0, mob: [], furc: [] },
  limits: { mm_max: 12, mob_max: 3, furc_max: 3, deep: 4, severe: 6 },
  colors: { deep: '#F59E0B', severe: '#DC2626' },
  grades: { mob: { '1': 'gr. I' }, furc: { '1': 'gr. I' } }, doctors: ['Dr. Activ Doi'],
}

/* дневник визита — страница визита 3 этого пациента, `back` — эхо адреса вкладки */
const VPAGE: VisitPage = {
  appt: { id: 3, when: '20.09.2026 09:30', patient_id: 5, patient: 'Pin Test', service: 'Consultație',
    doctor: 'Dr. Activ Doi', status: 'confirmed', status_label: 'confirmată', comment: '', tpl: false },
  record: null, editable: true, note: '',
  fields: [
    { id: 'acuze', label: 'Acuze / motivul prezentării', rows: 2, placeholder: '' },
    { id: 'examen', label: 'Examen obiectiv', rows: 3, placeholder: '' },
    { id: 'diagnostic', label: 'Diagnostic', rows: 2, placeholder: '' },
    { id: 'tratament', label: 'Tratament efectuat', rows: 3, placeholder: '' },
    { id: 'recomandari', label: 'Recomandări', rows: 2, placeholder: '' },
  ],
  templates: [], plan: { linked: [], open: [] },
  back: '/admin/patient/5?tab=vizite',
}

const CARD: PatientCard = {
  id: 5, name: 'Pin Test', initials: 'PT', archived: false, erasure: 'anon',
  profile: {
    name: 'Pin Test', phone: '069000111', birth_date: '1985-03-07', birth: '07.03.1985', gender: 'f',
    gender_label: 'F', idnp: '2000000000001', email: 'pin@example.com', address: 'str. Pin 1',
    insurance: 'CNAM activă', primary_doctor: 'Dr. Activ Doi', file_no: 'D-5', notes: 'nota internă',
    lang: 'ro', sms_off: false, mkt: { ok: null, at: '', src: '' }, age: 41, channel: 'recepție', created: '18.09.2026', year: '2026',
  },
  hero: {
    pills: [
      { tone: 'green', icon: 'check', text: 'Pacient activ' },
      { tone: 'orange', icon: 'sos', text: 'Penicilină' },
      { tone: 'red', icon: 'money', text: 'De achitat: 300 MDL' },
      { tone: 'purple', icon: 'set', text: '1 implant' },
    ],
    last: { date: '17.09.2026', service: 'Consultație' },
    next: { date: '20.09.2026', time: '09:30', service: 'Consultație', doctor: 'Dr. Activ Doi' },
    days_ago: 1,
  },
  kpi: { visits: 3, active: 3, done: 1, canc: 1 },
  alerts: [{ id: 1, kind: 'allergy', label: 'Alergie', icon: 'sos', text: 'Penicilină' }],
  anamneza: {
    filled: true, state: 'risk', n_risk: 3, denies: false, flags: ['cardio', 'diabet'],
    texts: { boli: '', medicamente: '', alergii: 'latex', anestezie: '' },
    marked: ['Boli cardiovasculare / hipertensiune', 'Diabet zaharat'],
    free: [{ label: 'Alergii (medicamente, materiale)', text: 'latex', short: 'Alergii' }],
    when: '18.09.2026', author: 'Director',
  },
  ocluzie: { filled: false, fields: { angle_dr: '', angle_st: '', overjet: '', overbite: '', incrucisata: '', deschisa: '', mediana_mm: '', mediana_spre: '', nota: '', doctor: '' }, summary: '', when: '', author: '' },
  recall: [],
  plan: {
    items: [
      { id: 1, tooth: 11, procedure: 'Coroană 11', doctor: 'Dr. Activ Doi', status: 'in_lucru', service_id: null, doctor_id: null, label: 'În lucru', price: 1200, due: '', overdue: false, done: '', motiv: '', next: 'finalizat', refusable: true, deletable: false, editable: false, due_date: '' },
      { id: 3, tooth: 48, procedure: 'Extracție 48', doctor: '', status: 'planificat', service_id: null, doctor_id: null, label: 'Planificat', price: 700, due: '01.01.2020', overdue: true, done: '', motiv: '', next: 'in_lucru', refusable: true, deletable: true, editable: true, due_date: '' },
      { id: 2, tooth: null, procedure: 'Detartraj', doctor: '', status: 'finalizat', service_id: null, doctor_id: null, label: 'Finalizat', price: 500, due: '', overdue: false, done: '18.09.2026', motiv: '', next: 'in_lucru', refusable: false, deletable: false, editable: false, due_date: '' },
      { id: 5, tooth: 36, procedure: 'Implant 36', doctor: '', status: 'refuzat', service_id: null, doctor_id: null, label: 'Refuzat', price: 9000, due: '', overdue: false, done: '18.09.2026', motiv: 'refuză implantul', next: 'planificat', refusable: false, deletable: false, editable: false, due_date: '' },
    ],
    counts: { planificat: 1, in_lucru: 1, finalizat: 1, refuzat: 1 },
    n_act: 2, default_tab: 'act', total: 1900, total_done: 500, n_track: 3, pct_done: 33, can_template: false,
  },
  finance: {
    charged: 500, paid: 200, debt: 300, sold: { kind: 'bad', amount: 300 },
    payments: [
      { id: 2, when: '18.09.2026 10:42', method: 'card', icon: 'card', amount: 100, neg: true, note: 'restituire', taken_by: 'Director' },
      { id: 1, when: '18.09.2026 10:42', method: 'numerar', icon: 'cash', amount: 300, neg: false, note: 'avans', taken_by: 'Director' },
    ],
    can_delete: true,
  },
  documents: [
    { id: 3, filename: 'trimitere.docx', when: '18.09.2026', size: '0 KB', mime: '', category: 'trimitere', category_label: 'Trimitere', icon: 'mail', view: 'ext' },
    { id: 1, filename: 'rx.png', when: '18.09.2026', size: '0 KB', mime: 'image/png', category: 'radiografie', category_label: 'Radiografie', icon: 'xray', view: 'img' },
  ],
  forms: [
    { key: 'acord195', title: 'Informare și acord (Legea 195)', sheet: 'acord', category: 'acord195', printed: '', signed: null, sign: true },
    { key: 'acord_plan', title: 'Acord informat la planul de tratament', sheet: 'plan-acord', category: 'acord_plan', printed: '18.09.2026', signed: null, n_active: 2, total: 1900, stale: false, sign: true },
    { key: 'chestionar', title: 'Chestionar anamneză', sheet: 'anamneza/print', category: 'chestionar', printed: '', signed: null, filled: '18.09.2026', sign: true },
    { key: 'fisa043', title: 'Fișa 043/e', sheet: 'fisa043', category: 'fisa043', printed: '', signed: null, sign: false },
  ],
  todo: [
    { code: 'debt', tone: 'bad', amount: 300 },
    { code: 'plan_unsigned', tone: 'warn', n: 2, amount: 1900 },
  ],
  visits: {
    history: [
      { id: 4, when: '20.09.2026 09:30', status: 'confirmed', status_label: 'confirmată', service: 'Consultație', doctor: 'Dr. Activ Doi', is_next: true, consult: '', diag: '', url: '/admin/visit/4?back=/admin/patient/5' },
      { id: 3, when: '17.09.2026 12:00', status: 'confirmed', status_label: 'confirmată', service: 'Consultație', doctor: 'Dr. Activ Doi', is_next: false, consult: 'invite', diag: '', url: '/admin/visit/3?back=/admin/patient/5' },
      { id: 1, when: '08.09.2026 10:00', status: 'done', status_label: 'finalizată', service: 'Consultație', doctor: 'Dr. Activ Doi', is_next: false, consult: 'rec', diag: 'Pulpită 26', url: '/admin/visit/1?back=/admin/patient/5' },
    ],
    shown: 8, live: [],
    n_total: 4,
  },
  activity: {
    items: Array.from({ length: 12 }, (_, i) => ({
      id: 100 - i, kind: 'plan_add', icon: 'plus', text: `Eveniment ${i + 1}`, when: '18.09.2026', hhmm: '10:42', who: 'Director',
    })),
    shown: 10, views: false,
  },
  appoint: {
    services: [{ id: 'consult', label: 'Consultație' }, { id: 'hygiene', label: 'Igienizare' }],
    doctors: { consult: ['d2', 'd3'], hygiene: ['d3'] },
    names: { d2: 'Dr. Activ Doi', d3: 'Dr. Activ Trei' },
    primary: 'd2', today: '2026-09-18',
  },
  /* прайс плана — свой список: строки «только plan» в окно записи не попадают */
  plan_services: [{ id: 's22', label: 'Restaurare pe 1 suprafață', cat: 'c1', cat_name: 'Terapie' },
    { id: 'consult', label: 'Consultație' }, { id: 'hygiene', label: 'Igienizare' }],
  options: {
    alert_kinds: [{ id: 'allergy', label: 'Alergie' }, { id: 'info', label: 'Info' }],
    anamneza_flags: [{ id: 'cardio', label: 'Boli cardiovasculare / hipertensiune' }, { id: 'diabet', label: 'Diabet zaharat' }],
    anamneza_none: { id: 'niciuna', label: 'Niciuna dintre afecțiunile de mai sus' },
    anamneza_texts: [{ id: 'alergii', label: 'Alergii (medicamente, materiale)', placeholder: 'ex. penicilină' }],
    ocluzie: { angle: [{ id: '', label: 'neevaluat' }, { id: 'I', label: 'I' }, { id: 'II/1', label: 'II/1' }], sides: [{ id: '', label: '—' }, { id: 'dreapta', label: 'dreapta' }] },
    doc_categories: [{ id: 'radiografie', label: 'Radiografie' }, { id: 'acord_plan', label: 'Acord informat la plan — semnat' }, { id: 'alt', label: 'Alt document' }],
    max_doc_mb: 25,
    pay_methods: [{ id: 'numerar', icon: 'cash' }, { id: 'card', icon: 'card' }],
    plan_labels: { planificat: 'Planificat', in_lucru: 'În lucru', finalizat: 'Finalizat', refuzat: 'Refuzat' },
    tab_states: { act: ['planificat', 'in_lucru'], finalizat: ['finalizat'], refuzat: ['refuzat'] },
    teeth: [18, 17, 11], milk: [55, 54],
    doctors: ['Dr. Activ Doi', 'Dr. Activ Trei'],
  },
}
CARD.visits.live = CARD.visits.history

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })

/** Лента в режиме: с ?views=1 сервер добавляет просмотры (журнал доступа) и отражает режим. */
const feed = (card: PatientCard, views: boolean) => (views
  ? { ...card.activity, views, items: [{ id: 999, kind: 'view', icon: 'eye', text: 'Fișa deschisă', when: '18.09.2026', hhmm: '11:00', who: 'Director' }, ...card.activity.items] }
  : { ...card.activity, views })

/** Сервер по адресу: фиша (в режиме ленты из адреса), кусок одонтограммы, лента, часы. */
function serve(card: PatientCard = CARD) {
  get.mockImplementation((path: string) => {
    if (path === '/patients/5') return Promise.resolve(ok(card))
    if (path === '/patients/5?views=1') return Promise.resolve(ok({ ...card, activity: feed(card, true) }))
    if (path === '/patients/5/odontogram') return Promise.resolve(ok(ODO))
    if (path === '/scan/status') return Promise.resolve(ok({ ok: true, name: 'Scaner de test' }))
    if (path.startsWith('/patients/5/activity')) return Promise.resolve(ok(feed(card, path.includes('views=1'))))
    if (path.startsWith('/patients/5/slots')) return Promise.resolve(ok({ slots: ['09:00', '09:30'] }))
    if (path.startsWith('/visits/3')) return Promise.resolve(ok(VPAGE))
    if (path.startsWith('/patients/5/perio')) {
      /* как сервер: осмотр из адреса; неизвестный или без адреса — свежий */
      const id = new URLSearchParams(path.split('?')[1] ?? '').get('exam')
      const ex = PERIO.exams.find((x) => String(x.id) === id) ?? PERIO.exam
      return Promise.resolve(ok({ ...PERIO, exam: ex, rows: ex?.id === PERIO.exam?.id ? PERIO.rows : {} }))
    }
    return Promise.reject(new Error(`unexpected ${path}`))
  })
}

const rowOf = (text: string) => screen.getByText(text, { selector: '.pp' }).closest('.plan-row') as HTMLElement

/** Фиша по адресу — тем же маршрутом, что в App.tsx: загрузчик роутера и его правило перезапуска. */
const open = (url = '/admin/patient/5', navigate?: (url: string) => void) => openScreen(
  '/admin/patient/:pid', url, <PatientCardScreen pid={5} {...(navigate ? { navigate } : {})} />,
  loadPatientCard, navigate)

/** Экран по номеру из адреса — как таблица экранов App.tsx. */
function AnyPatient() {
  return <PatientCardScreen pid={Number(useParams().pid)} />
}

/** Сколько раз фиша ОТКРЫВАЛАСЬ (полная загрузка — на сервере это запись «Fișa deschisă»). */
const opens = () => get.mock.calls.filter(([p]) => p === '/patients/5' || p === '/patients/5?views=1').length

/** Фиша дорисована: оба запроса загрузчика (фиша и карта — `Promise.all`) уже ушли,
 *  дальше запросы только наши. Дуга — на вкладке «Odontogramă», см. `odoReady`. */
const settled = () => screen.findByText('Pin Test', { selector: 'h2' })

/** Дуга компактной одонтограммы нарисована (вкладка «Odontogramă» открыта). */
const odoReady = () => waitFor(() => expect(document.querySelector('#odo .tooth-btn[data-n="11"]')).toBeTruthy())

/** Полоса вкладок фиши (B6) — своим именем: у плана внутри свои вкладки. */
const strip = () => within(screen.getByRole('tablist', { name: 'Secțiunile fișei' }))

/** Щелчок по вкладке фиши и ожидание, пока роутер её откроет (адрес — `?tab=`). */
const tabTo = async (name: string) => {
  fireEvent.click(strip().getByRole('tab', { name }))
  await strip().findByRole('tab', { name, selected: true })
}
const tabOn = () => strip().getByRole('tab', { selected: true }).getAttribute('aria-label')
/** Имена пунктов меню фиши (подпись без числа и подсказки). */
const tabNames = () => strip().getAllByRole('tab').map((x) => x.getAttribute('aria-label'))
/** Меню «Adaugă» шапки и его пункт. */
const addMenu = async (item: string) => {
  fireEvent.click(screen.getByRole('button', { name: 'Adaugă' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: item }))
}

/** F5: свежий роутер на адресе, который оставил экран; подмена сети та же, счёт вызовов — с нуля. */
const reopen = (router: ReturnType<typeof open>['router']) => {
  const url = router.state.location.pathname + router.state.location.search
  cleanup()
  get.mockClear()
  return open(url)
}

beforeEach(() => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  postForm.mockReset()
  claims.clear()
  shell.on = false
  reload.mockReset()
  nav.mockReset()
  vi.restoreAllMocks()
})

describe('mdl', () => {
  it('тысячи пробелом, как в фише', () => {
    expect(mdl(1200)).toBe('1 200')
    expect(mdl(-300)).toBe('300')
    expect(mdl(9000000)).toBe('9 000 000')
  })
})

describe('PatientCardScreen', () => {
  /* Вкладки — в ОДНОЙ проверке: «за весь обход фиша открыта один раз». В полном прогоне параллельные jsdom
     замедляют все шаги, 5 с vitest мало; зависший шаг ловит `waitFor` (3 с). */
  it('успех: шапка и Rezumat сразу; остальное — по вкладкам, без нового открытия фиши', { timeout: 15_000 }, async () => {
    serve()
    const { router } = open()
    expect(await screen.findByText('Pin Test', { selector: 'h2' })).toBeTruthy()
    expect(screen.getByText('41 ani')).toBeTruthy()
    expect(screen.getByText('ID #5')).toBeTruthy()
    const pills = Array.from(document.querySelectorAll('.hero-badges .pill')).map((p) => p.textContent?.trim())
    expect(pills).toEqual(['Pacient activ', 'Penicilină', 'De achitat: 300 MDL', '1 implant'])
    /* шапка: телефон текстом, справа — следующий визит, а не последний */
    expect(screen.getByText('069000111', { selector: '.hero-tel' })).toBeTruthy()
    expect(document.querySelector('.hero-side dd.v')?.textContent).toBe('20.09 · 09:30')
    /* плитки «что дальше» — на Rezumat: визит, план, сальдо; лаборатории без заказов нет */
    const tiles = Array.from(document.querySelectorAll('.dp-tiles .kpi b')).map((b) => b.textContent)
    expect(tiles).toEqual(['20.09 · 09:30', '1 din 3 · 33 %', '300 MDL'])
    /* «De făcut»: строки сервера словами экрана, красное первым */
    expect(Array.from(document.querySelectorAll('.dp-todo li b')).map((b) => b.textContent))
      .toEqual(['De achitat 300 MDL', 'Acordul la plan nu e semnat'])
    /* итог визитов; давность словом («ieri», не «1 zile») */
    expect(document.querySelector('.dp-vsum')?.textContent).toBe('3 vizite · ultima 17.09.2026 (ieri) · 1 procedură finalizată')
    /* крошки «Pacienți › Nume» — подпись раздела */
    expect(document.querySelector('.dp-react-root > .sub')?.textContent).toBe('Pacienți›Pin Test')
    // меню слева: семь разделов, открыт «Rezumat»; с других разделов ничего не смонтировано
    expect(tabNames())
      .toEqual(['Rezumat', 'Odontogramă', 'Parodontogramă', 'Plan și plăți', 'Vizite', 'Documente', 'Date pacient'])
    /* число — где по нему действуют, цвет — где надо действовать; подсказка — словом */
    const plan = strip().getByRole('tab', { name: 'Plan și plăți' })
    expect(plan.querySelector('.rg-n')?.textContent).toBe('2')
    expect(plan.querySelector('.rg-n')?.className).toBe('rg-n bad')
    expect(plan.querySelector('small')?.textContent).toBe('300 MDL de achitat')
    expect(strip().getByRole('tab', { name: 'Rezumat' }).querySelector('.rg-n')?.textContent).toBe('2')
    expect(strip().getByRole('tab', { name: 'Documente' }).querySelector('.rg-n')?.textContent).toBe('2')
    expect(strip().getByRole('tab', { name: 'Vizite' }).querySelector('small')?.textContent).toBe('următoarea 20.09')
    expect(tabOn()).toBe('Rezumat')
    expect(router.state.location.search).toBe('')
    expect(document.querySelector('#odo')).toBeNull()
    expect(screen.queryByText('Coroană 11', { selector: '.pp' })).toBeNull()
    expect(document.querySelector('.dp-pedit')).toBeNull()
    // Rezumat: ближайший визит, история, предупреждения, летопись, быстрые действия
    expect(document.querySelector('.tline.next')?.textContent).toContain('20.09.2026 09:30')
    /* дневник открывается во вкладке Vizite, визит — адресом */
    expect((screen.getByText('+ Consultație') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/patient/5?tab=vizite&visit=3')
    expect(screen.getByText(/: Pulpită 26/)).toBeTruthy()
    expect(document.querySelectorAll('.acti').length).toBe(10)
    expect(screen.getByText('Toate evenimentele (12)')).toBeTruthy()
    expect(screen.getByText(/Penicilină/, { selector: '.alert span' })).toBeTruthy()
    expect(screen.getByText('De făcut')).toBeTruthy()
    // план и платежи — вкладка «Plan și plăți»: вкладка «Active» прячет закрытые; просрочка; отказ с причиной
    await tabTo('Plan și plăți')
    expect(router.state.location.search).toBe('?tab=plan')
    expect(screen.getByText('Coroană 11', { selector: '.pp' })).toBeTruthy()
    expect(screen.queryByText('Detartraj', { selector: '.pp' })).toBeNull()
    expect(screen.getByTitle('Termen depășit').textContent).toContain('01.01.2020')
    expect(screen.getByText('Active (2)').className).toBe('on')
    expect(screen.getByText('Refuzate (1)')).toBeTruthy()
    expect(screen.getByText('1/3 finalizate · 1 refuzate')).toBeTruthy()
    expect(within(rowOf('Coroană 11')).getByText('Finalizează')).toBeTruthy()
    expect(within(rowOf('Extracție 48')).getByText('Începe')).toBeTruthy()
    /* отказ и удаление — в меню «⋯» строки; что в нём — отдельная проверка ниже */
    expect(within(rowOf('Extracție 48')).getByRole('button', { name: /Mai multe acțiuni/ })).toBeTruthy()
    expect(within(rowOf('Extracție 48')).queryByLabelText(/Șterge poziția/)).toBeNull()
    expect(screen.getByText('1 900 MDL', { selector: '.ptotal b' })).toBeTruthy()
    // сальдо и платежи
    expect(screen.getByText('De achitat').nextElementSibling?.textContent).toBe('300 MDL')
    expect(screen.getByText('- 100 MDL')).toBeTruthy()
    expect(screen.getAllByLabelText(/Șterge plata/).length).toBe(2)
    // документы: картинка миниатюрой, docx значком
    await tabTo('Documente')
    expect(document.querySelector("img[src='/admin/doc/1?thumb=1']")).toBeTruthy()
    expect(screen.getByTitle('trimitere.docx').querySelector('svg')).toBeTruthy()
    // данные пациента: профиль (строки и заметка, форма свёрнута) и анамнез (три риска, чипы, дата и автор, опросник свёрнут)
    await tabTo('Date pacient')
    expect(screen.getByText('07.03.1985')).toBeTruthy()
    expect(screen.getByText('F', { selector: '.v' })).toBeTruthy()
    expect(screen.getByText(/nota internă/, { selector: '.dp-notes' })).toBeTruthy()
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('none')
    expect(screen.getByText('Arhivează pacientul')).toBeTruthy()
    expect(screen.getByText('datele de identitate')).toBeTruthy()
    expect(screen.getByText('3 de reținut')).toBeTruthy()
    expect(screen.getByText('Alergii (medicamente, materiale): latex')).toBeTruthy()
    expect(screen.getByText('Completat: 18.09.2026 · Director')).toBeTruthy()
    expect((document.querySelector('details.anform') as HTMLDetailsElement).open).toBe(false)
    // одонтограмма — рабочий стол детальной (инспектор рядом с дугой), модель — из загрузчика, без второго запроса
    await tabTo('Odontogramă')
    await odoReady()
    expect(document.querySelector('.odop .insp')).toBeTruthy()
    expect(screen.getByText('Pe tot ecranul').closest('a')?.getAttribute('href')).toBe('/admin/patient/5/odontograma')
    expect(get).toHaveBeenCalledWith('/patients/5', expect.anything())
    expect(get).toHaveBeenCalledWith('/patients/5/odontogram', expect.anything())
    expect(get.mock.calls.filter(([p]) => p === '/patients/5/odontogram').length).toBe(1)
    // пять вкладок пройдены — фиша ОТКРЫТА один раз (в журнале доступа одна «Fișa deschisă»)
    expect(opens()).toBe(1)
  })

  it.each([
    ['не был, но процедура закрыта', { visits: 0, done: 1 }, '1 procedură finalizată'],
    ['один визит', { visits: 1, done: 0 }, '1 vizită · ultima 17.09.2026 (ieri)'],
    ['не был и ничего не закрыто', { visits: 0, done: 0 }, undefined],
  ])('итог визитов: %s', async (_, kpi, said) => {
    const last = kpi.visits ? CARD.hero.last : null
    serve({ ...CARD, kpi: { ...CARD.kpi, ...kpi }, hero: { ...CARD.hero, last, days_ago: last ? 1 : null } })
    open()
    await screen.findByText('Istoric vizite')
    expect(document.querySelector('.dp-vsum')?.textContent).toBe(said)
  })

  it('визитов больше восьми: видны последние, «Vezi tot istoricul» раскрывает все на месте', async () => {
    const history = Array.from({ length: 11 }, (_, i) => ({ ...CARD.visits.history[2]!, id: 100 + i, service: `Vizita ${i + 1}` }))
    serve({ ...CARD, visits: { ...CARD.visits, history, n_total: 11 } })
    open('/admin/patient/5?tab=vizite')
    await screen.findByText('Istoric vizite')
    expect(document.querySelectorAll('.dp-vlist .tline').length).toBe(8)
    expect(screen.getByText('· ultimele 8')).toBeTruthy()
    fireEvent.click(screen.getByText('Vezi tot istoricul (11)'))
    expect(document.querySelectorAll('.dp-vlist .tline').length).toBe(11)
    expect(screen.getByText('Vizita 11')).toBeTruthy()
    expect(screen.getByText('· în total 11')).toBeTruthy()
    expect(screen.queryByText(/Vezi tot istoricul/)).toBeNull()
  })

  it('визитов восемь и меньше: кнопки «Vezi tot istoricul» нет', async () => {
    serve()
    open('/admin/patient/5?tab=vizite')
    await screen.findByText('Istoric vizite')
    expect(document.querySelectorAll('.dp-vlist .tline').length).toBe(3)
    expect(screen.queryByText(/Vezi tot istoricul/)).toBeNull()
  })

  it('вкладки плана: Finalizate показывает закрытые, Toate — всё', async () => {
    serve()
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('Finalizate (1)'))
    expect(screen.getByText('Detartraj', { selector: '.pp' })).toBeTruthy()
    expect(screen.queryByText('Coroană 11', { selector: '.pp' })).toBeNull()
    expect(within(rowOf('Detartraj')).getByText('Redeschide')).toBeTruthy()
    fireEvent.click(screen.getByText('Toate (4)'))
    expect(document.querySelectorAll('.plan-row').length).toBe(4)
    expect(screen.getByText('refuză implantul').className).toBe('pmotiv')
    expect(within(rowOf('Implant 36')).getByText('Reia')).toBeTruthy()
  })

  it('план: процедура из прайса уходит с ключом услуги, дописанная — без', async () => {
    serve()
    post.mockResolvedValue(ok(CARD, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    const proc = screen.getByLabelText('Procedură (ex. Coroană zirconiu)') as HTMLInputElement
    /* подсказки — прайс плана (`plan_services`), не типы записи агенды */
    fireEvent.keyDown(proc, { key: 'ArrowDown' })
    expect(within(screen.getByRole('listbox')).getAllByRole('option').map((o) => o.querySelector('.dp-svc-name')?.textContent))
      .toEqual(['Restaurare pe 1 suprafață', 'Consultație', 'Igienizare'])
    fireEvent.keyDown(proc, { key: 'Escape' })
    fireEvent.change(proc, { target: { value: 'Igienizare' } })
    fireEvent.change(screen.getByLabelText('Medic —'), { target: { value: 'Dr. Activ Doi' } })
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/plan',
      { tooth: '', procedure: 'Igienizare', doctor: 'Dr. Activ Doi', price: '', due_date: '', service_id: 'hygiene' }))
    await waitFor(() => expect(proc.value).toBe(''))
    fireEvent.change(proc, { target: { value: 'Igienizare profesională' } })
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/plan',
      expect.objectContaining({ procedure: 'Igienizare profesională', service_id: '' })))
  })

  /* прайс с ценами: одна сумма, диапазон, услуга без цены; зуб позиции 3 — в списке формы */
  const PRICED: PatientCard = {
    ...CARD,
    options: { ...CARD.options, teeth: [...CARD.options.teeth, 48] },
    plan_services: [
      { id: 'consult', label: 'Consultație', price: null, price_hint: '' },
      { id: 'hygiene', label: 'Igienizare', price: 1000, price_hint: '' },
      { id: 'canal', label: 'Tratament de canal', price: null, price_hint: '1200–1800 MDL' },
    ],
  }

  it('план: цена из прайса — одна сумма подставляется, диапазон оставляет поле пустым с подсказкой, вписанное рукой не переписывается', async () => {
    serve(PRICED)
    post.mockResolvedValue(ok(PRICED, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    const proc = screen.getByLabelText('Procedură (ex. Coroană zirconiu)') as HTMLInputElement
    const price = screen.getByLabelText('Preț MDL') as HTMLInputElement
    const note = () => document.getElementById(price.getAttribute('aria-describedby') ?? '')?.textContent ?? null
    expect(note()).toBeNull()
    fireEvent.change(proc, { target: { value: 'Igienizare' } })
    expect(price.value).toBe('1000')
    expect(note()).toBe('din lista de prețuri')
    /* диапазон: подставленная цена прежней услуги уходит, поле пустое, рядом диапазон */
    fireEvent.change(proc, { target: { value: 'Tratament de canal' } })
    expect(price.value).toBe('')
    expect(note()).toBe('în listă: 1200–1800 MDL, scrieți prețul')
    fireEvent.change(price, { target: { value: '1500' } })
    expect(note()).toBe('în listă: 1200–1800 MDL')
    /* вписанное рукой смена услуги не трогает; цена прайса — рядом */
    fireEvent.change(proc, { target: { value: 'Igienizare' } })
    expect(price.value).toBe('1500')
    expect(note()).toBe('în listă: 1 000 MDL')
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă în plan' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/plan',
      { tooth: '', procedure: 'Igienizare', doctor: '', price: '1500', due_date: '', service_id: 'hygiene' }))
    /* после записи форма чистая, и следующая услуга снова получает цену прайса */
    await waitFor(() => expect(proc.value).toBe(''))
    fireEvent.change(proc, { target: { value: 'Igienizare' } })
    expect(price.value).toBe('1000')
  })

  describe('план: «Editează»', () => {
    const dlg = () => document.querySelector('dialog.dp-plan-edit') as HTMLDialogElement | null
    const fld = (name: string) => within(dlg() as HTMLElement).getByLabelText(name) as HTMLInputElement
    const save = () => within(dlg() as HTMLElement).getByRole('button', { name: 'Salvează' }) as HTMLButtonElement
    const edit = async (row: string) => {
      fireEvent.click(within(rowOf(row)).getByRole('button', { name: /Mai multe acțiuni/ }))
      fireEvent.click(screen.getByRole('menuitem', { name: 'Editează' }))
      await waitFor(() => expect(dlg()?.hasAttribute('open')).toBe(true))
    }
    const planned = async (card: PatientCard = PRICED) => {
      serve(card)
      const r = open('/admin/patient/5?tab=plan')
      await screen.findByText('Pin Test', { selector: 'h2' })
      return r
    }

    it('только у позиции, которую сервер назвал правимой; окно открывается с её значениями и ничего не шлёт без правки', async () => {
      await planned()
      fireEvent.click(within(rowOf('Coroană 11')).getByRole('button', { name: /Mai multe acțiuni/ }))
      expect(screen.getAllByRole('menuitem').map((x) => x.textContent?.trim())).toEqual(['Refuz'])
      fireEvent.keyDown(document, { key: 'Escape' })
      await edit('Extracție 48')
      expect(screen.queryByRole('menu')).toBeNull()
      expect([fld('Procedură').value, fld('Dinte').value, fld('Medic').value, fld('Preț, MDL').value, fld('Termen planificat').value])
        .toEqual(['Extracție 48', '48', '', '700', ''])
      expect(save().disabled).toBe(true)
      /* правка и возврат к прежнему значению — снова нечего сохранять */
      fireEvent.change(fld('Preț, MDL'), { target: { value: '800' } })
      expect(save().disabled).toBe(false)
      fireEvent.change(fld('Preț, MDL'), { target: { value: '700' } })
      expect(save().disabled).toBe(true)
      expect(post).not.toHaveBeenCalled()
    })

    it('уходит только тронутое; процедура — вместе с ключом услуги и ценой прайса; удача закрывает окно', async () => {
      await planned()
      post.mockResolvedValue(ok(PRICED, 'ok_pedit', 'Procedura din plan a fost modificată'))
      await edit('Extracție 48')
      fireEvent.change(fld('Preț, MDL'), { target: { value: '800' } })
      fireEvent.click(save())
      expect(await screen.findByText('Procedura din plan a fost modificată')).toBeTruthy()
      expect(post).toHaveBeenLastCalledWith('/patients/5/plan/3/edit', { price: '800' })
      await waitFor(() => expect(dlg()).toBeNull())
      await edit('Extracție 48')
      fireEvent.change(fld('Procedură'), { target: { value: 'Igienizare' } })
      /* цена позиции вписана рукой (700 — не из прайса) — услуга её не переписывает */
      expect(fld('Preț, MDL').value).toBe('700')
      fireEvent.change(fld('Dinte'), { target: { value: '' } })
      fireEvent.change(fld('Medic'), { target: { value: 'Dr. Activ Doi' } })
      fireEvent.change(fld('Termen planificat'), { target: { value: '2026-12-01' } })
      fireEvent.click(save())
      await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/plan/3/edit',
        { tooth: '', procedure: 'Igienizare', doctor: 'Dr. Activ Doi', due_date: '2026-12-01', service_id: 'hygiene' }))
    })

    it('с движением окно правки гаснет: «Renunță» и удачная запись держат узел до конца перехода', async () => {
      allowMotion()
      try {
        await planned()
        await edit('Extracție 48')
        fireEvent.click(within(dlg() as HTMLElement).getByRole('button', { name: 'Renunță', hidden: true }))
        await waitFor(() => expect(dlg()?.hasAttribute('open')).toBe(false))
        expect(dlg()).not.toBeNull()
        endTransition(dlg() as HTMLElement)
        expect(dlg()).toBeNull()
        post.mockResolvedValue(ok(PRICED, 'ok_pedit', 'Procedura din plan a fost modificată'))
        await edit('Extracție 48')
        fireEvent.change(fld('Preț, MDL'), { target: { value: '800' } })
        fireEvent.click(save())
        await waitFor(() => expect(dlg()?.hasAttribute('open')).toBe(false))
        expect(dlg()).not.toBeNull()
        endTransition(dlg() as HTMLElement)
        expect(dlg()).toBeNull()
      } finally {
        vi.unstubAllGlobals()
      }
    })

    it('цена позиции равна прайсу — смена услуги ведёт её за собой; диапазон стирает и просит цену', async () => {
      const card: PatientCard = {
        ...PRICED,
        plan: { ...PRICED.plan, items: PRICED.plan.items.map((x) => x.id === 3
          ? { ...x, procedure: 'Igienizare', service_id: 'hygiene', price: 1000, doctor: 'Dr. Plecat', due_date: '2026-12-01' } : x) },
      }
      await planned(card)
      post.mockResolvedValue(ok(card, 'ok_pedit', 'Procedura din plan a fost modificată'))
      await edit('Igienizare')
      /* врач позиции, которого нет в списке, остаётся выбранным, срок — датой */
      expect([fld('Medic').value, fld('Termen planificat').value]).toEqual(['Dr. Plecat', '2026-12-01'])
      const note = () => (dlg() as HTMLElement).querySelector('.dp-price-note')?.textContent
      expect(note()).toBe('din lista de prețuri')
      fireEvent.change(fld('Procedură'), { target: { value: 'Tratament de canal' } })
      expect(fld('Preț, MDL').value).toBe('')
      expect(note()).toBe('în listă: 1200–1800 MDL, scrieți prețul')
      /* место под подсказку прайса занято и без неё: окно по центру экрана высоту при наборе не меняет */
      const slot = () => (dlg() as HTMLElement).querySelector('.pe-note')
      expect(slot()?.contains((dlg() as HTMLElement).querySelector('.dp-price-note'))).toBe(true)
      fireEvent.change(fld('Procedură'), { target: { value: 'Ceva în afara listei' } })
      expect([note(), slot() !== null]).toEqual([undefined, true])
      fireEvent.change(fld('Procedură'), { target: { value: 'Tratament de canal' } })
      fireEvent.click(save())
      await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/plan/3/edit',
        { procedure: 'Tratament de canal', price: '', service_id: 'canal' }))
    })

    it('отказ сервера — словами в окне, окно остаётся; виновное поле подсвечено', async () => {
      await planned()
      post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'bad_pedit', text: 'Se poate modifica doar o procedură neîncepută' }, 'c'))
      post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_card', text: 'Date invalide', field: 'price' }, 'v'))
      await edit('Extracție 48')
      fireEvent.change(fld('Preț, MDL'), { target: { value: '800' } })
      fireEvent.click(save())
      expect((await within(dlg() as HTMLElement).findByRole('alert')).textContent).toContain('Se poate modifica doar o procedură neîncepută')
      expect(dlg()?.hasAttribute('open')).toBe(true)
      fireEvent.click(save())
      await waitFor(() => expect(within(dlg() as HTMLElement).getByRole('alert').textContent).toContain('Date invalide'))
      expect(fld('Preț, MDL').getAttribute('aria-invalid')).toBe('true')
      expect(fld('Preț, MDL').value).toBe('800')
    })

    it('закрытие: без правки — сразу, с правкой — вопрос; отказ оставляет окно и ввод', async () => {
      await planned()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      await edit('Extracție 48')
      fireEvent.click(within(dlg() as HTMLElement).getByRole('button', { name: 'Renunță' }))
      await waitFor(() => expect(dlg()).toBeNull())
      expect(confirm).not.toHaveBeenCalled()
      await edit('Extracție 48')
      fireEvent.change(fld('Preț, MDL'), { target: { value: '800' } })
      fireEvent.click(within(dlg() as HTMLElement).getByRole('button', { name: 'Închide' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith('Renunțați la modificările procedurii? Nu se salvează.'))
      expect(fld('Preț, MDL').value).toBe('800')
      confirm.mockReturnValue(true)
      fireEvent(dlg() as HTMLElement, new Event('cancel', { cancelable: true }))
      await waitFor(() => expect(dlg()).toBeNull())
      expect(post).not.toHaveBeenCalled()
    })
  })

  it('план: Finalizează шлёт переход, фиша подменяется, плашка сервера', async () => {
    serve()
    const after: PatientCard = { ...CARD, plan: { ...CARD.plan, default_tab: 'finalizat', n_act: 0 }, kpi: { ...CARD.kpi, active: 0 } }
    post.mockResolvedValueOnce(ok(after, 'ok_refuz', 'Refuzul a fost consemnat'))
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(within(rowOf('Coroană 11')).getByText('Finalizează'))
    expect(await screen.findByText('Refuzul a fost consemnat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/plan/1/status', { to: 'finalizat', motiv: '' })
    // сервер сменил вкладку по умолчанию — экран последовал за ним
    expect(screen.getByText('Finalizate (1)').className).toBe('on')
    /* активных нет — у пункта плана нет числа */
    expect(strip().getByRole('tab', { name: 'Plan și plăți' }).querySelector('.rg-n')).toBeNull()
  })

  it('план: отказ без причины — 422 с полем, поле подсвечено, текст сервера; с причиной — уходит', async () => {
    serve()
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_refuz', text: 'Scrieți motivul refuzului', field: 'motiv' }, 'v'))
    post.mockResolvedValueOnce(ok(CARD, 'ok_refuz', 'Refuzul a fost consemnat'))
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(within(rowOf('Coroană 11')).getByRole('button', { name: /Mai multe acțiuni/ }))
    fireEvent.click(screen.getByRole('menuitem', { name: /Refuz/ }))
    const area = screen.getByLabelText(/Motivul refuzului/) as HTMLTextAreaElement
    // пробелы проходят required браузера — отбивает СЕРВЕР (ст. 13(5))
    fireEvent.change(area, { target: { value: '  ' } })
    fireEvent.click(screen.getByText('Înregistrează refuzul'))
    expect(await screen.findByText('Scrieți motivul refuzului')).toBeTruthy()
    expect(area.getAttribute('aria-invalid')).toBe('true')
    fireEvent.change(area, { target: { value: 'nu vrea' } })
    fireEvent.click(screen.getByText('Înregistrează refuzul'))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/plan/1/status', { to: 'refuzat', motiv: 'nu vrea' }))
  })

  it('предупреждение: добавление шлёт вид и текст; удаление — свой адрес', async () => {
    serve()
    const after = { ...CARD, alerts: [...CARD.alerts, { id: 2, kind: 'info', label: 'Info', icon: 'info', text: 'Vorbește rusă' }] }
    post.mockResolvedValueOnce(ok(after, 'ok_card', 'Fișa pacientului a fost actualizată'))
    post.mockResolvedValueOnce(ok(CARD))
    open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(screen.queryByLabelText('ex. Alergie: Penicilină')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Atenționare nouă' }))
    fireEvent.change(screen.getByLabelText('Atenționări medicale'), { target: { value: 'info' } })
    fireEvent.change(screen.getByLabelText('ex. Alergie: Penicilină'), { target: { value: 'Vorbește rusă' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adaugă atenționare' }))
    expect(await screen.findByText(/Vorbește rusă/, { selector: '.alert span' })).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/alerts', { kind: 'info', text: 'Vorbește rusă' })
    expect((screen.getByLabelText('ex. Alergie: Penicilină') as HTMLInputElement).value).toBe('')
    fireEvent.click(screen.getByLabelText('Șterge: Vorbește rusă'))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/alerts/2/delete', {}))
  })

  it('удаление того, чего уже нет (сняли с другого места): 404 — плашка сервера, фиша остаётся', async () => {
    /* Сервер отвечает 404 с кодом и текстом и БЕЗ фиши: иначе фиша ушла бы целиком мимо журнала доступа.
       404 действия — не «фиши нет». */
    serve()
    post.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 404, code: 'alert_gone', text: 'Atenționarea nu mai există — reîmprospătați pagina' }, 's'))
    open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByLabelText('Șterge: Penicilină'))
    expect(await screen.findByText('Atenționarea nu mai există — reîmprospătați pagina')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/alerts/1/delete', {})
    expect(screen.getByText('Pin Test', { selector: 'h2' })).toBeTruthy()
    expect(screen.getByText(/Penicilină/, { selector: '.alert span' })).toBeTruthy()
    expect(screen.queryByText('Fișa nu există sau a fost ștearsă.')).toBeNull()
  })

  it('профиль: правка шлёт все поля; 422 bad_idnp подсвечивает IDNP и оставляет форму', async () => {
    serve()
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_idnp', text: 'IDNP trebuie să aibă exact 13 cifre', field: 'idnp' }, 'v'))
    open('/admin/patient/5?tab=date')
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('Editează profilul'))
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
    fireEvent.change(screen.getByLabelText('IDNP (opțional)'), { target: { value: '12' } })
    fireEvent.click(screen.getByText('Salvează profilul'))
    expect(await screen.findByText('IDNP trebuie să aibă exact 13 cifre')).toBeTruthy()
    expect(screen.getByLabelText('IDNP (opțional)').getAttribute('aria-invalid')).toBe('true')
    expect(post).toHaveBeenCalledWith('/patients/5/profile', { idnp: '12', was: { idnp: CARD.profile.idnp } })
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
  })

  it('платёж: форма шлёт сумму, метод и заметку; без права — кнопок удаления нет', async () => {
    serve({ ...CARD, finance: { ...CARD.finance, can_delete: false } })
    post.mockResolvedValueOnce(ok(CARD, 'ok_pay', 'Plata a fost înregistrată'))
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(screen.queryAllByLabelText(/Șterge plata/).length).toBe(0)
    fireEvent.change(screen.getByLabelText('Suma MDL (cu minus = restituire)'), { target: { value: '250' } })
    fireEvent.change(screen.getByLabelText('Metoda'), { target: { value: 'card' } })
    fireEvent.change(screen.getByLabelText('Notă (opțional, ex. avans coroană)'), { target: { value: 'avans' } })
    fireEvent.click(screen.getByText('＋ Înregistrează plata'))
    expect(await screen.findByText('Plata a fost înregistrată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/payments', { amount: '250', method: 'card', note: 'avans' })
  })

  it('одонтограмма приезжает С ФИШЕЙ: дуга в том же кадре, что и шапка, и запрос один', async () => {
    serve()
    open('/admin/patient/5?tab=odonto')
    await screen.findByText('Pin Test', { selector: 'h2' })
    /* без waitFor: дуга обязана быть УЖЕ в кадре шапки — иначе всё под ней прыгнет */
    expect(document.querySelector('#odo .tooth-btn[data-n="11"]')).toBeTruthy()
    expect(get.mock.calls.filter(([p]) => p === '/patients/5/odontogram').length).toBe(1)
    expect(opens()).toBe(1)
  })

  it('карта не ответила загрузчику — фиша открывается, карточка грузит сама и говорит об отказе', async () => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/patients/5/odontogram'
      ? Promise.reject(new ApiError({ kind: 'network', detail: 'down' }, 'n'))
      : base(path)))
    open('/admin/patient/5?tab=odonto')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(await screen.findByText('Formula dentară nu s-a încărcat.')).toBeTruthy()
    expect(get.mock.calls.filter(([p]) => p === '/patients/5/odontogram').length).toBe(2)
  })

  it('стирание: контакт без лечения — уход по адресу сервера', async () => {
    serve({ ...CARD, erasure: 'delete' })
    post.mockResolvedValueOnce(ok({ url: '/admin/search?msg=ok_del' }, 'ok_del', 'Fișa a fost ștearsă'))
    const navigate = vi.fn()
    const { router } = open('/admin/patient/5?tab=date', navigate)
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(screen.getByText('ștearsă definitiv')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('scrieți STERG'), { target: { value: 'sterg' } })
    fireEvent.click(screen.getByText('Șterge definitiv'))
    /* в список — ПЕРЕХОДОМ (плашку «ștearsă» несёт адрес); `navigate` экрана — входу */
    await waitFor(() => expect(router.state.location.pathname + router.state.location.search)
      .toBe('/admin/search?msg=ok_del'))
    expect(navigate).not.toHaveBeenCalled()
    expect(post).toHaveBeenCalledWith('/patients/5/erase', { confirm: 'sterg' })
  })

  it('запись: диалог тянет часы у движка и шлёт запись', async () => {
    serve()
    post.mockResolvedValueOnce(ok(CARD, 'ok', 'Programare adăugată'))
    open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('Programează'))
    expect(await screen.findByText('2 intervale libere în această zi')).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/patients/5/slots?date=2026-09-18&doctor=d2&service=consult', expect.anything())
    fireEvent.change(screen.getByLabelText('Ora — doar intervalele libere'), { target: { value: '09:30' } })
    fireEvent.click(screen.getByText('Adaugă programarea'))
    expect(await screen.findByText('Programare adăugată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/appoint', { date: '2026-09-18', time: '09:30', doctor: 'd2', service: 'consult' })
  })

  it('летопись: «Toate» раскрывает; «accesările» тянет ленту отдельно и меняет адрес', async () => {
    serve()
    const { router } = open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('Toate evenimentele (12)'))
    expect(document.querySelectorAll('.acti').length).toBe(12)
    fireEvent.click(screen.getByText('accesările'))
    expect(await screen.findByText('Fișa deschisă')).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/patients/5/activity?views=1')
    /* Адрес ведёт РОУТЕР (не history мимо него): его и читают загрузчик и действия. */
    await waitFor(() => expect(router.state.location.search).toBe('?views=1'))
    expect(screen.getByText('ascunde accesările')).toBeTruthy()
    /* переключатель не открывает фишу заново: одна полная загрузка — одна запись в журнале */
    expect(opens()).toBe(1)
  })

  it('пока лента едет — прежняя фиша без сброса в ожидание; адрес меняется ПОСЛЕ данных', async () => {
    serve()
    const base = get.getMockImplementation()
    let arrive = () => {}
    get.mockImplementation((path: string) => (path.startsWith('/patients/5/activity')
      ? new Promise<void>((res) => { arrive = res }).then(() => base?.(path))
      : base?.(path)))
    const { router } = open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('accesările'))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/patients/5/activity?views=1'))
    expect(screen.getByText('Pin Test', { selector: 'h2' })).toBeTruthy()
    expect(document.querySelector('.dp-hero-wait')).toBeNull()
    expect(screen.getByText('accesările')).toBeTruthy()
    expect(router.state.location.search).toBe('')
    await act(async () => { arrive() })
    await screen.findByText('ascunde accesările')
    await waitFor(() => expect(router.state.location.search).toBe('?views=1'))
  })

  it('переключатель ленты не перезапускает загрузчик, а повтор — перезапускает, и уже по новому адресу', async () => {
    serve()
    get.mockRejectedValueOnce(new ApiError({ kind: 'network', detail: 'offline' }, 'n'))
    const { router } = open()
    fireEvent.click(await screen.findByText('Reîncearcă'))
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(opens()).toBe(2)
    fireEvent.click(screen.getByText('accesările'))
    await screen.findByText('ascunde accesările')
    await waitFor(() => expect(router.state.location.search).toBe('?views=1'))
    expect(opens()).toBe(2)
    /* перезапуск на том же адресе (так работает «Reîncearcă») — загрузчик видит УЖЕ новый адрес */
    await act(() => router.revalidate())
    /* последним уходит запрос карты (загрузчик просит обе разом) — важен сам факт запроса фиши по новому адресу */
    expect(get).toHaveBeenCalledWith('/patients/5?views=1', expect.anything())
    expect(opens()).toBe(3)
    expect(screen.getByText('Fișa deschisă')).toBeTruthy()
  })

  it('F5 после «accesările»: тот же адрес — та же фиша в том же режиме ленты', async () => {
    serve()
    const { router } = open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    await settled()
    fireEvent.click(screen.getByText('accesările'))
    await screen.findByText('ascunde accesările')
    await waitFor(() => expect(router.state.location.search).toBe('?views=1'))
    const asked = get.mock.calls.at(-1)?.[0] as string
    expect(asked).toBe('/patients/5/activity?views=1')
    reopen(router)
    await screen.findByText('ascunde accesările')
    /* тот же набор: полная загрузка в том же режиме, что принёс переключатель */
    expect(get.mock.calls[0]?.[0]).toBe(asked.replace('/activity', ''))
    expect(screen.getByText('Fișa deschisă')).toBeTruthy()
  })

  it('F5 после «ascunde accesările»: адрес без query (и без прежнего ?msg=) — фиша без просмотров', async () => {
    serve()
    const { router } = open('/admin/patient/5?views=1&msg=ok_card')
    await screen.findByText('ascunde accesările')
    expect(screen.getByText('Fișa deschisă')).toBeTruthy()
    await settled()
    fireEvent.click(screen.getByText('ascunde accesările'))
    await screen.findByText('accesările')
    await waitFor(() => expect(router.state.location.search).toBe(''))
    expect(router.state.location.pathname).toBe('/admin/patient/5')
    const asked = get.mock.calls.at(-1)?.[0] as string
    expect(asked).toBe('/patients/5/activity')
    expect(opens()).toBe(1)
    reopen(router)
    await screen.findByText('accesările')
    expect(get.mock.calls[0]?.[0]).toBe(asked.replace('/activity', ''))
    expect(screen.queryByText('Fișa deschisă')).toBeNull()
  })

  it('режим ленты — из адреса: повтор ключа решает последний, как у сервера; действия несут режим адреса', async () => {
    serve()
    post.mockResolvedValue(ok(CARD))
    open('/admin/patient/5?views=1&views=0')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(get).toHaveBeenCalledWith('/patients/5', expect.anything())
    cleanup()
    get.mockClear()
    open('/admin/patient/5?views=0&views=1')
    await screen.findByText('ascunde accesările')
    expect(get).toHaveBeenCalledWith('/patients/5?views=1', expect.anything())
    await tabTo('Date pacient')
    fireEvent.click(screen.getByText('Arhivează pacientul'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/archive?views=1', { on: true }))
    cleanup()
    post.mockClear()
    /* после переключения действие уходит в НОВОМ режиме: второй копии режима у экрана нет */
    open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('accesările'))
    await screen.findByText('ascunde accesările')
    await tabTo('Date pacient')
    fireEvent.click(screen.getByText('Arhivează pacientul'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/archive?views=1', { on: true }))
  })

  it('зуб из фиши: свежая фиша едет в ответе записи, а не новым открытием (журнал доступа)', async () => {
    /* После записи зуба фиша не перечитывает себя GET-ом: на сервере это ОТКРЫТИЕ, и каждое сохранение
       зуба писало бы ложное «Fișa deschisă». */
    const after: PatientCard = {
      ...CARD, hero: { ...CARD.hero, pills: [...CARD.hero.pills.slice(0, 3), { tone: 'purple', icon: 'set', text: '2 implante' }] },
    }
    const saveTooth11 = async () => {
      await odoReady()
      fireEvent.click(document.querySelector('#odo .tooth-btn[data-n="11"]') as HTMLElement)
      /* во вкладке тот же рабочий стол, что на детальной — инспектор, не диалог */
      const insp = document.querySelector('.insp') as HTMLElement
      expect(within(insp).getByText('11', { selector: '.dp-tp-num' })).toBeTruthy()
      // кисть: кариес — только по поверхностям: кисть в руку, клик по O на кресте
      fireEvent.click(within(insp).getByRole('button', { name: /^Carie/ }))
      fireEvent.click(within(insp).getByRole('button', { name: /^O ocluzal/ }))
      fireEvent.click(within(insp).getByText('Salvează'))
      expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    }
    const pills = () => Array.from(document.querySelectorAll('.hero-badges .pill')).map((p) => p.textContent?.trim())
    serve()
    post.mockResolvedValueOnce(ok({ ...ODO, card: after }, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=odonto')
    await screen.findByText('Pin Test', { selector: 'h2' })
    await saveTooth11()
    expect(opens()).toBe(1)
    expect(post).toHaveBeenCalledWith('/patients/5/teeth?card=1', { teeth: [expect.objectContaining({ n: 11, state: 'ok', state0: 'ok', surfaces: { O: 'carie' } })] })
    await waitFor(() => expect(pills()).toContain('2 implante'))
    expect(opens()).toBe(1)
    /* режим ленты адреса едет и в запись: фиша в ответе — с просмотрами */
    cleanup()
    get.mockClear()
    post.mockReset()
    post.mockResolvedValueOnce(ok({ ...ODO, card: { ...after, activity: feed(after, true) } }, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=odonto&views=1')
    await saveTooth11()
    expect(post).toHaveBeenCalledWith('/patients/5/teeth?card=1&views=1', expect.anything())
    await waitFor(() => expect(pills()).toContain('2 implante'))
    /* лента из ответа записи — с просмотрами: видно на Rezumat, без нового открытия */
    await tabTo('Rezumat')
    expect(screen.getByText('ascunde accesările')).toBeTruthy()
    expect(opens()).toBe(1)
  })

  it('документ для чужой программы: движок не открыл — скачивание', async () => {
    serve()
    post.mockResolvedValueOnce(ok({ opened: false, reason: 'not_local' }))
    const navigate = vi.fn()
    open('/admin/patient/5?tab=docs', navigate)
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByTitle('trimitere.docx'))
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin/doc/3'))
    expect(post).toHaveBeenCalledWith('/documents/3/open', {})
  })

  it('архив: серая пилюля и кнопка возврата', async () => {
    serve({ ...CARD, archived: true, hero: { ...CARD.hero, pills: [{ tone: 'grey', icon: 'box', text: 'Arhivat' }] } })
    post.mockResolvedValueOnce(ok(CARD, 'ok_unarh', 'Pacient scos din arhivă'))
    open('/admin/patient/5?tab=date')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(screen.getByText('Arhivat', { selector: '.pill' })).toBeTruthy()
    fireEvent.click(screen.getByText('Scoate din arhivă'))
    expect(await screen.findByText('Pacient scos din arhivă')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/archive', { on: false })
  })

  it('фиши нет — 404 своим текстом; 401 — уход на вход', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 404, code: '', text: '' }, 's'))
    open()
    expect(await screen.findByText('Fișa nu există sau a fost ștearsă.')).toBeTruthy()
    cleanup()
    get.mockRejectedValue(new ApiError({ kind: 'unauthenticated' }, 'u'))
    const navigate = vi.fn()
    open('/admin/patient/5', navigate)
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin/login?next=x'))
  })

  it('B6 вкладки: адрес ведёт вкладку, неизвестная — Rezumat; щелчок меняет адрес без нового открытия; F5 держит', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=xyz')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(tabOn()).toBe('Rezumat')
    expect(document.querySelector('#odo')).toBeNull()
    await tabTo('Odontogramă')
    expect(router.state.location.search).toBe('?tab=odonto')
    await odoReady()
    expect(opens()).toBe(1)
    /* F5 на этом адресе — та же вкладка; загрузчик снова просит обе разом */
    const r2 = reopen(router)
    await screen.findByText('Pin Test', { selector: 'h2' })
    await strip().findByRole('tab', { name: 'Odontogramă', selected: true })
    await odoReady()
    expect(opens()).toBe(1)
    expect(r2.router.state.location.search).toBe('?tab=odonto')
    /* назад к Rezumat — умолчание в адрес не пишется, одонтограмма размонтирована */
    await tabTo('Rezumat')
    expect(r2.router.state.location.search).toBe('')
    expect(document.querySelector('#odo')).toBeNull()
    expect(opens()).toBe(1)
  })

  it('B6 вкладка и режим ленты — один адрес; адрес действия вкладку не несёт', async () => {
    serve()
    post.mockResolvedValue(ok({ ...CARD, activity: feed(CARD, true) }))
    const { router } = open('/admin/patient/5?views=1')
    await screen.findByText('ascunde accesările')
    await tabTo('Plan și plăți')
    expect(router.state.location.search).toBe('?tab=plan&views=1')
    await tabTo('Date pacient')
    expect(router.state.location.search).toBe('?tab=date&views=1')
    fireEvent.click(screen.getByText('Arhivează pacientul'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/archive?views=1', { on: true }))
    /* переключатель ленты снимает views и не трогает вкладку; обратно — Rezumat без query */
    await tabTo('Rezumat')
    expect(router.state.location.search).toBe('?views=1')
    fireEvent.click(screen.getByText('ascunde accesările'))
    await waitFor(() => expect(router.state.location.search).toBe(''))
    expect(opens()).toBe(1)
  })

  it('плитка плана и меню «Adaugă» ведут в разделы; зуб из плана открывает одонтограмму с этим зубом', async () => {
    serve()
    const { router } = open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('Plan de tratament', { selector: '.dp-tiles .kpi-l' }))
    await strip().findByRole('tab', { name: 'Plan și plăți', selected: true })
    expect(router.state.location.search).toBe('?tab=plan')
    fireEvent.click(rowOf('Coroană 11').querySelector('button.pt') as HTMLElement)
    await strip().findByRole('tab', { name: 'Odontogramă', selected: true })
    await odoReady()
    /* зуб выбран в инспекторе рабочего стола и в фокусе — клавиатура готова */
    await waitFor(() => expect((document.querySelector('.insp .dp-tp-num') as HTMLElement).textContent).toBe('11'))
    expect((document.activeElement as HTMLElement).dataset.n).toBe('11')
    /* всё это — переходы одного адреса: фиша открыта один раз */
    expect(opens()).toBe(1)
    /* «Adaugă › Document» → Documente; «Notiță» → Date pacient с раскрытой формой — из любого раздела */
    await addMenu('Document')
    await strip().findByRole('tab', { name: 'Documente', selected: true })
    await addMenu('Notiță')
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
    /* «Atenționare medicală» — Rezumat с раскрытой формой пометки */
    await addMenu('Atenționare medicală')
    await strip().findByRole('tab', { name: 'Rezumat', selected: true })
    expect(screen.getByLabelText('ex. Alergie: Penicilină')).toBeTruthy()
  })

  it('шапка ушла под верхнюю панель — полоса пациента: имя, риски, долг, визит, «Programează»; вернулась — полосы нет', async () => {
    /* у jsdom нет IntersectionObserver: подменный отдаёт экрану свой обратный вызов */
    let seen: IntersectionObserverCallback | null = null
    vi.stubGlobal('IntersectionObserver', class {
      constructor(f: IntersectionObserverCallback) { seen = f }
      observe() { /* кадр шлёт проверка */ }
      disconnect() { /* нечего снимать */ }
    })
    const fire = (isIntersecting: boolean, top: number) => act(() => {
      seen?.([{ isIntersecting, boundingClientRect: { top } } as IntersectionObserverEntry], {} as IntersectionObserver)
    })
    try {
      serve()
      open()
      await settled()
      /* наблюдателя заводит ПАССИВНЫЙ эффект шапки: шапка уже в DOM, а эффект под нагрузкой ещё в
         планировщике — кадр, посланный раньше него, уходит в никуда. Ждём сам наблюдатель, не время. */
      await waitFor(() => expect(seen).not.toBeNull())
      expect(screen.queryByRole('region', { name: 'Pacientul fișei' })).toBeNull()
      fire(false, -240)
      const bar = within(await screen.findByRole('region', { name: 'Pacientul fișei' }))
      expect(bar.getByText('Pin Test')).toBeTruthy()
      expect(bar.getByText('41 ani · 069000111')).toBeTruthy()
      /* риски — числом: пометка, две галочки и свободное поле анамнеза */
      expect(bar.getByText('4 riscuri')).toBeTruthy()
      expect(bar.getByText('De achitat: 300 MDL')).toBeTruthy()
      expect(bar.getByText('20.09 · 09:30')).toBeTruthy()
      expect(bar.getByRole('button', { name: 'Programează' })).toBeTruthy()
      fire(true, 120)
      await waitFor(() => expect(screen.queryByRole('region', { name: 'Pacientul fișei' })).toBeNull())
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('клавиатура меню: ↑ ↓ (и ← →) Home End ходят по разделам по кругу, фокус идёт следом', async () => {
    serve()
    const { router } = open()
    await screen.findByText('Pin Test', { selector: 'h2' })
    const list = screen.getByRole('tablist', { name: 'Secțiunile fișei' })
    expect(strip().getAllByRole('tab').map((x) => x.tabIndex)).toEqual([0, -1, -1, -1, -1, -1, -1])
    fireEvent.keyDown(list, { key: 'ArrowRight' })
    await strip().findByRole('tab', { name: 'Odontogramă', selected: true })
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Odontogramă')
    expect(router.state.location.search).toBe('?tab=odonto')
    fireEvent.keyDown(list, { key: 'ArrowDown' })
    await strip().findByRole('tab', { name: 'Parodontogramă', selected: true })
    fireEvent.keyDown(list, { key: 'ArrowUp' })
    await strip().findByRole('tab', { name: 'Odontogramă', selected: true })
    fireEvent.keyDown(list, { key: 'End' })
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    fireEvent.keyDown(list, { key: 'ArrowRight' })
    await strip().findByRole('tab', { name: 'Rezumat', selected: true })
    expect(router.state.location.search).toBe('')
    fireEvent.keyDown(list, { key: 'ArrowLeft' })
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    fireEvent.keyDown(list, { key: 'Home' })
    await strip().findByRole('tab', { name: 'Rezumat', selected: true })
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Rezumat')
    expect(strip().getAllByRole('tab').map((x) => x.tabIndex)).toEqual([0, -1, -1, -1, -1, -1, -1])
  })

  it('B6 вкладка Parodontogramă: лист грузит себя сам по осмотру из адреса; смена осмотра и новый осмотр — адресом', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=perio&exam=4')
    await screen.findByText('Pin Test', { selector: 'h2' })
    /* осмотр из адреса — в запрос; фиша не перечитывалась */
    await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy())
    expect(get).toHaveBeenCalledWith('/patients/5/perio?exam=4', expect.anything())
    expect(opens()).toBe(1)
    expect(screen.getByText('Pe tot ecranul').closest('a')?.getAttribute('href')).toBe('/admin/patient/5/parodontograma?exam=4')
    expect(screen.queryByText('Odontogramă', { selector: '.odo-more' })).toBeNull()
    /* выбор другого осмотра — адрес (replace), лист снят на время ответа, потом новый запрос */
    const gets = () => get.mock.calls.filter(([p]) => String(p).startsWith('/patients/5/perio')).length
    const before = gets()
    fireEvent.change(screen.getByLabelText('Examen'), { target: { value: '9' } })
    await waitFor(() => expect(router.state.location.search).toBe('?tab=perio&exam=9'))
    await waitFor(() => expect(gets()).toBe(before + 1))
    expect(get).toHaveBeenLastCalledWith('/patients/5/perio?exam=9', expect.anything())
    await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy())
    /* новый осмотр: ответ POST уже на экране, адрес ведёт к нему БЕЗ нового GET */
    const made = { ...PERIO, exams: [{ ...PEXAM, id: 12, teeth: 0 }, ...PERIO.exams], exam: { ...PEXAM, id: 12, teeth: 0 }, rows: {} }
    post.mockResolvedValueOnce(ok(made, 'ok_perio_new', 'Examen nou'))
    const after = gets()
    fireEvent.click(screen.getByText('Examen nou'))
    await waitFor(() => expect(router.state.location.search).toBe('?tab=perio&exam=12'))
    expect(post).toHaveBeenCalledWith('/patients/5/perio/exams', expect.anything())
    expect(gets()).toBe(after)
    expect(opens()).toBe(1)
    /* другая вкладка снимает лист и осмотр из адреса; обратно — свежий */
    await tabTo('Odontogramă')
    expect(router.state.location.search).toBe('?tab=odonto')
    expect(document.querySelector('.perio')).toBeNull()
    // ссылки «Parodontogramă» на экране одонтограммы нет — обратно вкладкой фиши
    fireEvent.click(strip().getByRole('tab', { name: 'Parodontogramă' }))
    await strip().findByRole('tab', { name: 'Parodontogramă', selected: true })
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/patients/5/perio', expect.anything()))
  })

  it('лист пародонтограммы приезжает С ФИШЕЙ: вкладка рисует лист сразу, без «Se încarcă» и второго запроса', async () => {
    serve()
    open('/admin/patient/5')
    await settled()
    const sheets = () => get.mock.calls.filter(([p]) => String(p).startsWith('/patients/5/perio')).length
    expect(get).toHaveBeenCalledWith('/patients/5/perio', expect.anything())
    expect(sheets()).toBe(1)
    fireEvent.click(strip().getByRole('tab', { name: 'Parodontogramă' }))
    await strip().findByRole('tab', { name: 'Parodontogramă', selected: true })
    /* без waitFor: лист обязан быть уже в кадре вкладки */
    expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy()
    expect(document.querySelector('#wpanel > [aria-busy="true"]')).toBeNull()
    expect(sheets()).toBe(1)
    expect(opens()).toBe(1)
  })

  it('фиша открыта на осмотре из адреса — загрузчик несёт ЕГО лист; не тот осмотр вкладка не берёт', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=perio&exam=4')
    await settled()
    expect(get).toHaveBeenCalledWith('/patients/5/perio?exam=4', expect.anything())
    expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy()
    const sheets = () => get.mock.calls.filter(([p]) => String(p).startsWith('/patients/5/perio')).length
    expect(sheets()).toBe(1)
    /* вкладка снова, уже без осмотра в адресе: засев о четвёртом — не свежий, лист грузится сам */
    await tabTo('Odontogramă')
    await tabTo('Parodontogramă')
    expect(router.state.location.search).toBe('?tab=perio')
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/patients/5/perio', expect.anything()))
    expect(sheets()).toBe(2)
  })

  it('вкладка, грузящая своё, держит высоту панели, пока ждёт: страница не укорачивается и прокрутка не прыгает', async () => {
    /* раскладки в jsdom нет: высоту панели и ResizeObserver подставляем */
    vi.stubGlobal('ResizeObserver', class {
      constructor(private cb: ResizeObserverCallback) {}
      observe(): void { this.cb([], this as unknown as ResizeObserver) }
      unobserve(): void {}
      disconnect(): void {}
    })
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
      return this.id === 'wpanel' ? 900 : 0
    })
    try {
      serve()
      const base = get.getMockImplementation()!
      const { router } = open('/admin/patient/5?tab=perio')
      await settled()
      await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy())
      /* новый осмотр — засев одонтограммы снят, вкладка будет ждать свой запрос */
      const made = { ...PERIO, exams: [{ ...PEXAM, id: 12, teeth: 0 }, ...PERIO.exams], exam: { ...PEXAM, id: 12, teeth: 0 }, rows: {} }
      post.mockResolvedValueOnce(ok(made, 'ok_perio_new', 'Examen nou'))
      fireEvent.click(screen.getByText('Examen nou'))
      await waitFor(() => expect(router.state.location.search).toBe('?tab=perio&exam=12'))
      let answer: (() => void) | null = null
      get.mockImplementation((path: string) => (path === '/patients/5/odontogram'
        ? new Promise((res) => { answer = () => res(ok(ODO)) })
        : base(path)))
      await tabTo('Odontogramă')
      const panel = document.getElementById('wpanel') as HTMLElement
      expect(document.querySelector('#wpanel > [aria-busy="true"]')).toBeTruthy()
      expect(panel.style.minHeight).toBe('900px')
      ;(answer as unknown as () => void)()
      await odoReady()
      await waitFor(() => expect(panel.style.minHeight).toBe(''))
      /* вкладка, нарисованная сразу, высоту не держит вовсе */
      await tabTo('Rezumat')
      expect(panel.style.minHeight).toBe('')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('осмотр пародонта записан во вкладке — одонтограмма при возврате грузится заново, а не с фишей', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=odonto')
    await settled()
    await odoReady()
    const odos = () => get.mock.calls.filter(([p]) => p === '/patients/5/odontogram').length
    expect(odos()).toBe(1)
    /* без записи осмотра вкладка берёт модель, приехавшую с фишей, — второго запроса нет */
    await tabTo('Parodontogramă')
    await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy())
    await tabTo('Odontogramă')
    await odoReady()
    expect(odos()).toBe(1)
    /* новый осмотр: модель с фишей его не знает (слой Parodont, таблица точек) — вкладка грузит свою */
    await tabTo('Parodontogramă')
    await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="16"]')).toBeTruthy())
    const made = { ...PERIO, exams: [{ ...PEXAM, id: 12, teeth: 0 }, ...PERIO.exams], exam: { ...PEXAM, id: 12, teeth: 0 }, rows: {} }
    post.mockResolvedValueOnce(ok(made, 'ok_perio_new', 'Examen nou'))
    fireEvent.click(screen.getByText('Examen nou'))
    await waitFor(() => expect(router.state.location.search).toBe('?tab=perio&exam=12'))
    await tabTo('Odontogramă')
    await odoReady()
    expect(odos()).toBe(2)
    expect(opens()).toBe(1)
  })

  it('B6 вкладка Vizite: дневник визита открывается на месте, визит в адресе; запись без нового открытия фиши; закрытие — история', async () => {
    serve()
    post.mockResolvedValueOnce(ok({ ...VPAGE, record: { acuze: 'Durere nouă', examen: '', diagnostic: '', tratament: '', recomandari: '',
      created: '26.09.2026 14:00', updated: '', author: 'Director' } }, 'ok_visit', 'Consultația a fost salvată'))
    const { router } = open('/admin/patient/5?tab=vizite')
    await screen.findByText('Pin Test', { selector: 'h2' })
    fireEvent.click(screen.getByText('+ Consultație'))
    await waitFor(() => expect(router.state.location.search).toBe('?tab=vizite&visit=3'))
    expect(await screen.findByText('Jurnalul consultației')).toBeTruthy()
    const back = encodeURIComponent('/admin/patient/5?tab=vizite')
    expect(get).toHaveBeenCalledWith(`/visits/3?back=${back}`, expect.anything())
    expect(opens()).toBe(1)
    /* имя пациента — текстом (мы уже в его фише), история и ближайший визит сняты */
    expect(screen.queryByText('Istoric vizite')).toBeNull()
    expect(document.querySelector('.frow .v a')).toBeNull()
    fireEvent.change(screen.getByLabelText('Acuze / motivul prezentării'), { target: { value: 'Durere nouă' } })
    fireEvent.click(screen.getByText('Salvează consultația'))
    expect(await screen.findByText('Consultația a fost salvată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/visits/3', expect.objectContaining({ acuze: 'Durere nouă', done: [], back: '/admin/patient/5?tab=vizite' }))
    expect(screen.getByText(/Înregistrat: 26.09.2026 14:00/)).toBeTruthy()
    expect(opens()).toBe(1)
    /* «Pe tot ecranul» — прежняя страница дневника с возвратом сюда */
    expect(screen.getByText('Pe tot ecranul').closest('a')?.getAttribute('href')).toBe(`/admin/visit/3?back=${back}`)
    /* закрытие — история визитов, адрес без визита; F5 на адресе дневника — снова дневник */
    fireEvent.click(screen.getByText('Vizite', { selector: '.dp-vnav button' }))
    await waitFor(() => expect(router.state.location.search).toBe('?tab=vizite'))
    expect(screen.getByText('Istoric vizite')).toBeTruthy()
    expect(screen.queryByText('Jurnalul consultației')).toBeNull()
    fireEvent.click(screen.getByText('+ Consultație'))
    await waitFor(() => expect(router.state.location.search).toBe('?tab=vizite&visit=3'))
    const r2 = reopen(router)
    expect(await screen.findByText('Jurnalul consultației')).toBeTruthy()
    expect(r2.router.state.location.search).toBe('?tab=vizite&visit=3')
    expect(opens()).toBe(1)
  })

  /* ---- риски в шапке, «Anamneză» рядом с 043/e, черновик, «назад» с листов ---- */

  it('шапка: полоса рисков — предупреждения и анамнез одной строкой, на всех вкладках', async () => {
    serve()
    open()
    await settled()
    const risk = () => screen.getByRole('note', { name: 'Riscuri medicale' })
    expect(risk().textContent).toContain('Alergie: Penicilină')
    expect(risk().textContent).toContain('Diabet zaharat')
    expect(risk().textContent).toContain('Alergii: latex')
    await tabTo('Plan și plăți')
    expect(risk().textContent).toContain('Alergii: latex')
  })

  it('строка срока «Rechemări» под полосой рисков: просрочено красным, скоро янтарным, «nu reamintim · Anulează» только с правом', async () => {
    const line = { service: 'Igienizare', service_id: 'hygiene', last: '02.04.2026', next: '02.10.2026', late_days: 4,
      late: 'întârziere 4 zile', stop: false, can_clear: false, mark: null }
    serve({ ...CARD, recall: [line, { ...line, service: 'Consultație', service_id: 'consult', late_days: -9, late: 'peste 9 zile' }] })
    open()
    await settled()
    const note = screen.getByRole('note', { name: 'Rechemări' })
    const spans = Array.from(note.querySelectorAll(':scope > span'))
    expect(spans.map((s) => s.textContent)).toEqual([
      'Igienizare: ultima 02.04.2026 · următoarea ~02.10.2026 · întârziere 4 zile',
      'Consultație: ultima 02.04.2026 · următoarea ~02.10.2026 · peste 9 zile'])
    expect(spans[0]?.className).toBe('late')
    expect(spans[1]?.className).toBe('')
    cleanup()
    /* stop без права (врач) — серым, без «Anulează»; с правом — кнопка шлёт clear и перечитывает фишу */
    serve({ ...CARD, recall: [{ ...line, stop: true, can_clear: false,
      mark: { result: 'stop', word: 'nu mai reamintim', at: '20.10', actor: 'Director' } }] })
    open()
    await settled()
    expect(screen.getByRole('note', { name: 'Rechemări' }).querySelector('span')?.className).toBe('off')
    expect(screen.queryByRole('button', { name: 'Anulează' })).toBeNull()
    cleanup()
    const stopped = { ...CARD, recall: [{ ...line, stop: true, can_clear: true,
      mark: { result: 'stop', word: 'nu mai reamintim', at: '20.10', actor: 'Director' } }] }
    serve(stopped)
    post.mockResolvedValueOnce(ok(null, 'ok_recall', 'Marcaj salvat'))
    open()
    await settled()
    expect(screen.getByRole('note', { name: 'Rechemări' }).textContent).toContain('nu reamintim')
    get.mockImplementation((path: string) => (path === '/patients/5'
      ? Promise.resolve(ok({ ...CARD, recall: [line] })) : Promise.resolve(ok(CARD))))
    fireEvent.click(screen.getByRole('button', { name: 'Anulează' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/recall/mark', { pid: 5, service_id: 'hygiene', result: 'clear' }))
    expect(await screen.findByText('Marcaj salvat')).toBeTruthy()
    await waitFor(() => expect(screen.getByRole('note', { name: 'Rechemări' }).textContent).toContain('întârziere 4 zile'))
    cleanup()
    /* без услуг со сроком строки нет */
    serve(CARD)
    open()
    await settled()
    expect(screen.queryByRole('note', { name: 'Rechemări' })).toBeNull()
  })

  it('шапка: без рисков полосы нет; анамнез не собирали — мягкое напоминание с кнопкой', async () => {
    serve({ ...CARD, alerts: [], anamneza: { ...CARD.anamneza, state: 'ok', n_risk: 0, marked: [], free: [] } })
    open()
    await settled()
    expect(screen.queryByRole('note', { name: 'Riscuri medicale' })).toBeNull()
    cleanup()
    serve({ ...CARD, alerts: [], anamneza: { ...CARD.anamneza, filled: false, state: 'none', n_risk: 0, marked: [], free: [] } })
    open()
    await settled()
    /* анамнез не собирали — баннер-предупреждение, не полоса рисков */
    expect(screen.queryByRole('note', { name: 'Riscuri medicale' })).toBeNull()
    const note = screen.getByRole('alert')
    expect(note.textContent).toContain('Anamneza nu a fost completată.')
    fireEvent.click(within(note).getByRole('button', { name: 'Completează anamneza' }))
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
  })

  it('третье состояние — собран, рисков нет, заявил, что здоров: серая полоса «Neagă afecțiunile din chestionar» с датой, без баннера и без полосы рисков; «Anamneză ›» ведёт в опросник, где серый чип и «Niciuna…» отмечена', async () => {
    serve({ ...CARD, alerts: [], anamneza: { ...CARD.anamneza, state: 'ok', n_risk: 0, denies: true, flags: ['niciuna'], marked: [], free: [], when: '03.11.2025' } })
    open()
    await settled()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('note', { name: 'Riscuri medicale' })).toBeNull()
    const note = screen.getByRole('note', { name: 'Anamneză' })
    expect(note.className).toContain('none')
    expect(note.textContent).toContain('Neagă afecțiunile din chestionar')
    expect(note.textContent).toContain('completat 03.11.2025')
    fireEvent.click(within(note).getByRole('button', { name: /^Anamneză/ }))
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    const an = document.querySelector('#anamneza') as HTMLElement
    expect(Array.from(an.querySelectorAll('.anlist span.none')).map((e) => e.textContent?.trim()))
      .toEqual(['Neagă afecțiunile din chestionar'])
    expect((within(an).getByLabelText('Niciuna dintre afecțiunile de mai sus') as HTMLInputElement).checked).toBe(true)
    /* «Atenționări» на Rezumat этот ответ не повторяет: он не предупреждение */
    expect(document.querySelector('.dp-alerts .alert.anam')).toBeNull()
  })

  it('блок «Atenționări» на Rezumat сводный — пометки + риски анамнеза серыми; «Modifică în Anamneză ›» ведёт в опросник; на Date pacient блок с формой под опросником', async () => {
    serve()
    open()
    await settled()
    const block = document.querySelector('.dp-alerts') as HTMLElement
    expect(block.querySelectorAll('.alert:not(.anam)').length).toBe(1)
    expect(Array.from(block.querySelectorAll('.alert.anam')).map((e) => e.textContent))
      .toEqual(['Boli cardiovasculare / hipertensiune', 'Diabet zaharat', 'Alergii: latex'])
    expect(block.querySelector('.dp-aempty')).toBeNull()
    fireEvent.click(block.querySelector('button.hero-risk-go') as HTMLButtonElement)
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    expect((document.querySelector('details.anform') as HTMLDetailsElement).open).toBe(true)
    /* под опросником — тот же блок с формой, без повтора рисков анамнеза */
    const side = document.querySelector('.dp-alerts') as HTMLElement
    expect(side.querySelector('.alert.anam')).toBeNull()
    expect(side.querySelector('.alert:not(.anam)')).toBeTruthy()
    expect(screen.getByLabelText('Atenționări medicale')).toBeTruthy()
  })

  it('без пометок и без рисков анамнеза — пустое состояние; риски без пометок — не пустое', async () => {
    serve({ ...CARD, alerts: [], anamneza: { ...CARD.anamneza, state: 'ok', n_risk: 0, marked: [], free: [] } })
    open()
    await settled()
    expect(document.querySelector('.dp-alerts .dp-aempty')).toBeTruthy()
    cleanup()
    serve({ ...CARD, alerts: [] })
    open()
    await settled()
    expect(document.querySelector('.dp-alerts .dp-aempty')).toBeNull()
    expect(document.querySelectorAll('.dp-alerts .alert.anam').length).toBe(3)
  })

  it('?tab=date&anamneza=1 (кнопка «Anamneză» в повестке) открывает фишу сразу с раскрытым опросником', async () => {
    serve()
    open('/admin/patient/5?tab=date&anamneza=1')
    await settled()
    expect(tabOn()).toBe('Date pacient')
    expect((document.querySelector('details.anform') as HTMLDetailsElement).open).toBe(true)
  })

  it('«Completează anamneza» открывает вкладку на своём месте — экран не подводится', async () => {
    /* подвод ставил заголовок опросника под липкую шапку программы (1920×1000: на 19 px при шапке
       до 72), а вкладки и шапку фиши уводил за край */
    const scroll = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: scroll })
    try {
      serve({ ...CARD, alerts: [], anamneza: { ...CARD.anamneza, filled: false, state: 'none', n_risk: 0, marked: [], free: [] } })
      open()
      await settled()
      fireEvent.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Completează anamneza' }))
      await strip().findByRole('tab', { name: 'Date pacient', selected: true })
      expect((document.querySelector('details.anform') as HTMLDetailsElement).open).toBe(true)
      expect(scroll).not.toHaveBeenCalled()
    } finally {
      delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView
    }
  })

  it('?tab=date&edit=1 («Editează» предпросмотра в списке) — Date pacient с раскрытой формой', async () => {
    serve()
    open('/admin/patient/5?tab=date&edit=1')
    await settled()
    expect(tabOn()).toBe('Date pacient')
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
    cleanup()
    serve()
    open('/admin/patient/5?tab=date')
    await settled()
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('none')
  })

  it('курсор в заметки — только по «Notiță» и один раз; «Editează» (?edit=1) курсор не ставит', async () => {
    /* Форма ниже края экрана (1920×1000: с 1074 px): курсор в невидимых
       заметках забирал бы пробел и клавиши прокрутки. И просьба разовая —
       карточка на вкладке монтируется заново при каждом возврате. */
    const notes = () => document.activeElement?.getAttribute('aria-label') === 'Notițe interne'
    serve()
    open('/admin/patient/5?tab=date&edit=1')
    await settled()
    expect(notes()).toBe(false)
    cleanup()
    serve()
    open()
    await settled()
    await addMenu('Notiță')
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    await waitFor(() => expect(notes()).toBe(true))
    await tabTo('Rezumat')
    await tabTo('Date pacient')
    expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
    expect(notes()).toBe(false)
  })

  it('«Acord marketing» в Date pacient — не спрашивали: DA/NU по бумаге; ответ с экрана и вручную — словом с датой; галочка шлёт только ok', async () => {
    serve({ ...CARD, profile: { ...CARD.profile, mkt: { ok: null, at: '', src: '' } } })
    const da = { ...CARD, profile: { ...CARD.profile, mkt: { ok: true, at: '10.11.2026', src: 'manual' } } }
    const nu = { ...CARD, profile: { ...CARD.profile, mkt: { ok: false, at: '10.11.2026', src: 'manual' } } }
    post.mockResolvedValueOnce(ok(da, 'ok_card', 'Fișa pacientului a fost actualizată'))
      .mockResolvedValueOnce(ok(nu, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=date')
    await settled()
    const row = () => document.querySelector('.dp-mkt') as HTMLElement
    await waitFor(() => expect(row()).toBeTruthy())
    expect(row().textContent).toContain('Acord marketing')
    expect(row().textContent).toContain('nu s-a întrebat')
    expect(within(row()).queryByRole('checkbox')).toBeNull()
    fireEvent.click(within(row()).getByRole('button', { name: 'DA' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/mkt', { ok: true }))
    await waitFor(() => expect(row().textContent).toContain('marcat manual 10.11.2026 (foaie pe hârtie)'))
    const box = within(row()).getByRole('checkbox') as HTMLInputElement
    expect(box.checked).toBe(true)
    fireEvent.click(box)
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/patients/5/mkt', { ok: false }))
    await waitFor(() => expect(row().textContent).toContain('NU'))
    expect(row().querySelector('.notel')).toBeTruthy()
    expect(tabOn()).toBe('Date pacient')
  })

  it('«Acord marketing» после подписи листа 195 на экране — DA «semnat pe ecran» с датой', async () => {
    serve({ ...CARD, profile: { ...CARD.profile, mkt: { ok: true, at: '09.11.2026', src: 'ecran' } } })
    open('/admin/patient/5?tab=date')
    await settled()
    await waitFor(() => expect(document.querySelector('.dp-mkt')).toBeTruthy())
    const row = document.querySelector('.dp-mkt') as HTMLElement
    expect(row.textContent).toContain('DA')
    expect(row.textContent).toContain('semnat pe ecran 09.11.2026')
    expect((within(row).getByRole('checkbox') as HTMLInputElement).checked).toBe(true)
  })

  it('«Medic curant» выбирается прямо в шапке — POST только врача, шапка из ответа, вкладка та же', async () => {
    serve({ ...CARD, profile: { ...CARD.profile, primary_doctor: '' } })
    post.mockResolvedValueOnce(ok({ ...CARD, profile: { ...CARD.profile, primary_doctor: 'Dr. Activ Trei' } },
      'ok_card', 'Fișa pacientului a fost actualizată'))
    open()
    await settled()
    const pick = () => screen.getByLabelText('Alege medicul curant') as HTMLSelectElement
    expect(pick().value).toBe('')
    expect(Array.from(pick().options).map((o) => o.text))
      .toEqual(['Setează medicul', 'Dr. Activ Doi', 'Dr. Activ Trei'])
    fireEvent.change(pick(), { target: { value: 'Dr. Activ Trei' } })
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/doctor', { doctor: 'Dr. Activ Trei' })
    expect(pick().value).toBe('Dr. Activ Trei')
    expect(tabOn()).toBe('Rezumat')
  })

  it('врач не из списка клиники виден в шапке; «Fără medic curant» снимает; отказ возвращает прежнего', async () => {
    serve({ ...CARD, profile: { ...CARD.profile, primary_doctor: 'Dr. Plecat' } })
    post.mockRejectedValueOnce(new ApiError({ kind: 'network', detail: 'x' }, 'x'))
    open()
    await settled()
    const pick = () => screen.getByLabelText('Alege medicul curant') as HTMLSelectElement
    expect(pick().value).toBe('Dr. Plecat')
    expect(Array.from(pick().options).map((o) => o.text))
      .toEqual(['Dr. Plecat', 'Dr. Activ Doi', 'Dr. Activ Trei', 'Fără medic curant'])
    fireEvent.change(pick(), { target: { value: '' } })
    expect(post).toHaveBeenCalledWith('/patients/5/doctor', { doctor: '' })
    await waitFor(() => expect(document.querySelector('.toastbox')).toBeTruthy())
    expect(pick().value).toBe('Dr. Plecat')
  })

  it('«Anamneză» в шапке открывает Date pacient; печатные листы несут «назад» на текущую вкладку', async () => {
    serve()
    open()
    await settled()
    const fisa = () => screen.getByRole('link', { name: /Fișa 043\/e/ }) as HTMLAnchorElement
    expect(fisa().getAttribute('href')).toBe('/admin/patient/5/fisa043?back=%2Fadmin%2Fpatient%2F5')
    /* «Anamneză ›» — в полосе рисков */
    fireEvent.click(screen.getByRole('button', { name: /^Anamneză/ }))
    await strip().findByRole('tab', { name: 'Date pacient', selected: true })
    expect((document.querySelector('details.anform') as HTMLDetailsElement).open).toBe(true)
    expect(fisa().getAttribute('href')).toBe('/admin/patient/5/fisa043?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Ddate')
    expect((screen.getByRole('link', { name: /Formular pentru pacient/ }) as HTMLAnchorElement).getAttribute('href'))
      .toBe('/admin/patient/5/anamneza/print?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Ddate')
    expect((screen.getByRole('link', { name: /Informare \/ acord/ }) as HTMLAnchorElement).getAttribute('href'))
      .toBe('/admin/patient/5/acord?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Ddate')
    await tabTo('Plan și plăți')
    expect((within(screen.getByRole('note', { name: 'Acord informat' })).getByRole('link') as HTMLAnchorElement).getAttribute('href'))
      .toBe('/admin/patient/5/plan-acord?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Dplan')
  })

  it('план: «Tipărește devizul» — лист сметы с «назад» на план, в итоге и в меню плана; без активных позиций — нет', async () => {
    serve()
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    const href = '/admin/patient/5/deviz?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Dplan'
    const total = document.querySelector('.ptotal') as HTMLElement
    expect((within(total).getByRole('link', { name: /Tipărește devizul/ }) as HTMLAnchorElement).getAttribute('href')).toBe(href)
    fireEvent.click(screen.getByRole('button', { name: 'Acțiuni pentru tot planul' }))
    expect((screen.getByRole('menuitem', { name: /Tipărește devizul/ }) as HTMLAnchorElement).getAttribute('href')).toBe(href)
    cleanup()
    serve({ ...CARD, plan: { ...CARD.plan, default_tab: 'finalizat', n_act: 0 } })
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Pin Test', { selector: 'h2' })
    expect(screen.queryByRole('link', { name: /Tipărește devizul/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Acțiuni pentru tot planul' }))
    expect(screen.queryByRole('menuitem', { name: /Tipărește devizul/ })).toBeNull()
  })

  /* ---- Documente — центр бумаг; строки плана и полоса согласия ---- */

  it('Documente: бланки со статусом над файлами; «Încarcă semnat» выбирает категорию', async () => {
    serve()
    open()
    await settled()
    await tabTo('Documente')
    const form = (key: string) => document.querySelector(`.dp-form[data-form="${key}"]`) as HTMLElement
    expect(form('acord_plan').textContent).toContain('2 proceduri · 1 900 MDL')
    expect(form('acord_plan').textContent).toContain('tipărit 18.09.2026')
    expect(form('acord_plan').textContent).toContain('nesemnat')
    expect(form('chestionar').textContent).toContain('completat în program 18.09.2026')
    expect(form('acord195').textContent).toContain('netipărit')
    /* у 043/e подписи нет — только печать */
    expect(within(form('fisa043')).queryByRole('button', { name: /Încarcă semnat/ })).toBeNull()
    expect((within(form('acord195')).getByRole('link', { name: /Tipărește/ }) as HTMLAnchorElement).getAttribute('href'))
      .toBe('/admin/patient/5/acord?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Ddocs')
    fireEvent.click(within(form('acord_plan')).getByRole('button', { name: /Încarcă semnat/ }))
    expect((screen.getByLabelText('Categorie') as HTMLSelectElement).value).toBe('acord_plan')
    /* подпись к файлу — категория */
    expect(screen.getByText('Radiografie', { selector: '.dcat' })).toBeTruthy()
  })

  it('Documente: смета (deviz) — бланк плана: покрывает активные, печать с «назад», «Semnează», устаревает от новой позиции', async () => {
    const deviz = { key: 'deviz' as const, title: 'Deviz — plan de tratament', sheet: 'deviz' as const, category: 'deviz', printed: '', signed: { doc_id: 1, when: '19.09.2026' }, n_active: 2, total: 1900, stale: true, sign: true }
    serve({ ...CARD, forms: [...CARD.forms, deviz] })
    open()
    await settled()
    await tabTo('Documente')
    const form = document.querySelector('.dp-form[data-form="deviz"]') as HTMLElement
    expect(form.textContent).toContain('2 proceduri · 1 900 MDL')
    expect(form.textContent).toContain('semnat 19.09.2026')
    expect(form.textContent).toContain('plan modificat după semnare')
    expect((within(form).getByRole('link', { name: /Tipărește/ }) as HTMLAnchorElement).getAttribute('href'))
      .toBe('/admin/patient/5/deviz?back=%2Fadmin%2Fpatient%2F5%3Ftab%3Ddocs')
    expect(within(form).getByRole('button', { name: /Semnează/ })).toBeTruthy()
    expect(within(form).getByRole('button', { name: /Încarcă semnat/ })).toBeTruthy()
  })

  it('Documente: подписанный скан — зелёная отметка, открывается просмотрщиком; план изменён после подписи — предупреждение', async () => {
    const signed = {
      ...CARD,
      documents: [{ id: 9, filename: 'acord-semnat.png', when: '19.09.2026', size: '0 KB', mime: 'image/png', category: 'acord_plan', category_label: 'Acord informat la plan — semnat', icon: 'clipboard', view: 'img' as const }, ...CARD.documents],
      forms: CARD.forms.map((f) => f.key === 'acord_plan' ? { ...f, signed: { doc_id: 9, when: '19.09.2026' }, stale: true } : f),
    }
    serve(signed)
    open()
    await settled()
    await tabTo('Documente')
    const form = document.querySelector('.dp-form[data-form="acord_plan"]') as HTMLElement
    expect(form.textContent).toContain('semnat 19.09.2026')
    expect(form.textContent).toContain('plan modificat după semnare')
    fireEvent.click(within(form).getByRole('button', { name: /semnat 19.09.2026/ }))
    /* `#docs dialog`: у шапки свой dialog.wide (окна KPI) */
    await waitFor(() => expect((document.querySelector('#docs dialog.wide') as HTMLDialogElement).open).toBe(true))
    expect(document.querySelector('.dvbody img')?.getAttribute('src')).toBe('/admin/doc/9?inline=1')
  })

  it('план: шапка колонок, одна кнопка на строку, отказ и удаление в меню, полоса согласия ведёт в Documente', async () => {
    serve()
    open()
    await settled()
    await tabTo('Plan și plăți')
    expect(document.querySelector('.plan-head')?.textContent).toBe('DinteProcedurăMedicTermenStarePreț')
    const row = rowOf('Extracție 48')
    expect(within(row).getAllByRole('button').map((b) => b.textContent?.trim())).toEqual(['48', 'Începe', ''])
    expect(within(row).queryByRole('button', { name: /Refuz/ })).toBeNull()
    fireEvent.click(within(row).getByRole('button', { name: /Mai multe acțiuni/ }))
    const menu = screen.getByRole('menu', { name: 'Extracție 48' })
    expect(within(menu).getAllByRole('menuitem').map((b) => b.textContent?.trim())).toEqual(['Editează', 'Refuz', 'Șterge din plan'])
    /* у начатой позиции удаления нет — только отказ */
    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    fireEvent.click(within(rowOf('Coroană 11')).getByRole('button', { name: /Mai multe acțiuni/ }))
    expect(within(screen.getByRole('menu', { name: 'Coroană 11' })).getAllByRole('menuitem').map((b) => b.textContent?.trim())).toEqual(['Refuz'])
    fireEvent.keyDown(document, { key: 'Escape' })
    /* полоса согласия: напечатан, не подписан → «Încarcă exemplarul semnat» ведёт в Documente с категорией */
    const note = screen.getByRole('note', { name: 'Acord informat' })
    expect(note.textContent).toContain('tipărit 18.09.2026')
    fireEvent.click(within(note).getByRole('button', { name: /Încarcă exemplarul semnat/ }))
    await strip().findByRole('tab', { name: 'Documente', selected: true })
    expect((screen.getByLabelText('Categorie') as HTMLSelectElement).value).toBe('acord_plan')
  })

  it('Documente: «Scanează semnat» — лист за листом в сессию, «Salvează» кладёт PDF с категорией бланка', async () => {
    serve()
    post.mockImplementation((path: string) => {
      if (path === '/patients/5/scan/page') return Promise.resolve(ok({ pages: post.mock.calls.filter(([p]) => p === '/patients/5/scan/page').length, previews: ['data:image/png;base64,AAAA'] }))
      if (path === '/patients/5/scan/finish') return Promise.resolve(ok({ ...CARD, forms: CARD.forms.map((f) => f.key === 'acord_plan' ? { ...f, signed: { doc_id: 9, when: '01.10.2026' } } : f) }, 'ok_scan', 'Document scanat și salvat în fișă'))
      return Promise.reject(new Error(`unexpected ${path}`))
    })
    open()
    await settled()
    await tabTo('Documente')
    expect(await screen.findByText(/Scaner: Scaner de test/)).toBeTruthy()
    const form = document.querySelector('.dp-form[data-form="acord_plan"]') as HTMLElement
    fireEvent.click(within(form).getByRole('button', { name: /Scanează semnat/ }))
    /* первый лист — сразу, без второго щелчка */
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/scan/page', {}))
    const box = await screen.findByRole('region', { name: 'Scanare' })
    expect(box.textContent).toContain('Acord informat la plan — semnat')
    await waitFor(() => expect(box.textContent).toContain('1 pagină'))
    fireEvent.click(within(box).getByRole('button', { name: /Încă o pagină/ }))
    await waitFor(() => expect(box.textContent).toContain('2 pagini'))
    fireEvent.click(within(box).getByRole('button', { name: /Salvează în fișă/ }))
    expect(await screen.findByText('Document scanat și salvat în fișă')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/scan/finish', { category: 'acord_plan', title: 'Acord informat la planul de tratament' })
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Scanare' })).toBeNull())
    expect((document.querySelector('.dp-form[data-form="acord_plan"]') as HTMLElement).textContent).toContain('semnat 01.10.2026')
  })

  /* ---- подпись на экране — «Semnează» по `forms[].sign`, окно, ответ — свежая фиша ---- */

  it('Documente: «Semnează» только там, где сервер разрешил (sign); в плане — «Semnează pe ecran»', async () => {
    const off = { ...CARD, forms: CARD.forms.map((f) => f.key === 'chestionar' ? { ...f, sign: false } : f) }
    serve(off)
    open()
    await settled()
    await tabTo('Documente')
    const form = (key: string) => document.querySelector(`.dp-form[data-form="${key}"]`) as HTMLElement
    const btn = (key: string) => within(form(key)).queryByRole('button', { name: /^Semnează$/ })
    expect(btn('acord195')).toBeTruthy()
    expect(btn('acord_plan')).toBeTruthy()
    /* анкета не введена в фишу (сервер: sign false) и 043/e — без кнопки; бумажный путь на месте */
    expect(btn('chestionar')).toBeNull()
    expect(btn('fisa043')).toBeNull()
    expect(within(form('chestionar')).getByRole('button', { name: /Încarcă semnat/ })).toBeTruthy()
    await tabTo('Plan și plăți')
    expect(within(screen.getByRole('note', { name: 'Acord informat' })).getByRole('button', { name: 'Semnează pe ecran' })).toBeTruthy()
  })

  it('демо без PDF (sign false у всех): ни «Semnează», ни «Semnează pe ecran»', async () => {
    serve({ ...CARD, forms: CARD.forms.map((f) => ({ ...f, sign: false })) })
    open()
    await settled()
    await tabTo('Documente')
    expect(screen.queryByRole('button', { name: /^Semnează$/ })).toBeNull()
    await tabTo('Plan și plăți')
    expect(within(screen.getByRole('note', { name: 'Acord informat' })).queryByRole('button', { name: 'Semnează pe ecran' })).toBeNull()
  })

  it('Documente: «Semnează» → окно с листом-предпросмотром → PNG на сервер → окно закрыто, бланк «semnat»', async () => {
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/png;base64,iVBORw0KGgo=')
    serve()
    const doc = { id: 12, filename: 'Acord - Pin Test - 09.11.2026 - semnat.pdf', when: '09.11.2026', size: '80 KB', mime: 'application/pdf', category: 'acord_plan', category_label: 'Acord informat la plan — semnat', icon: 'file', view: 'pdf' as const }
    post.mockImplementation((path: string) => path === '/patients/5/forms/acord_plan/sign'
      ? Promise.resolve(ok({ ...CARD, doc, documents: [doc, ...CARD.documents],
        forms: CARD.forms.map((f) => f.key === 'acord_plan' ? { ...f, signed: { doc_id: 12, when: '09.11.2026' } } : f) },
      'ok_sign', 'Document semnat și salvat în fișă (PDF)'))
      : Promise.reject(new Error(`unexpected ${path}`)))
    open()
    await settled()
    await tabTo('Documente')
    const form = () => document.querySelector('.dp-form[data-form="acord_plan"]') as HTMLElement
    fireEvent.click(within(form()).getByRole('button', { name: /^Semnează$/ }))
    const dlg = within(await screen.findByRole('dialog', { name: /Semnează: Acord informat la planul de tratament/ }))
    expect(dlg.getByTitle('Acord informat la planul de tratament').getAttribute('src')).toBe('/admin/patient/5/sign/acord_plan')
    for (const name of ['Semnătura pacientului', 'Semnătura medicului']) {
      const c = dlg.getByRole('img', { name })
      fireEvent.pointerDown(c, { pointerType: 'pen', pointerId: 1 })
      fireEvent.pointerUp(c, { pointerType: 'pen', pointerId: 1 })
    }
    fireEvent.click(dlg.getByRole('button', { name: /Salvează semnat/ }))
    expect(await screen.findByText('Document semnat și salvat în fișă (PDF)')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/forms/acord_plan/sign',
      { signer: 'pacient', sig_patient: 'data:image/png;base64,iVBORw0KGgo=', sig_doctor: 'data:image/png;base64,iVBORw0KGgo=' })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /Semnează:/ })).toBeNull())
    expect(form().textContent).toContain('semnat 09.11.2026')
    expect(screen.getByText('Acord - Pin Test - 09.11.2026 - semnat.pdf')).toBeTruthy()
  })

  /* ---- бланк адресом (`?tab=docs&form=`) — с дня врача ---- */

  it('?form= подписываемого бланка: сразу окно «Semnează»; закрыли — адрес без form, F5 окна не откроет', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=docs&form=acord_plan')
    const dlg = await screen.findByRole('dialog', { name: /Semnează: Acord informat la planul de tratament/ })
    expect(tabOn()).toBe('Documente')
    expect(document.querySelector('.dp-form.hl')).toBeNull()
    fireEvent.click(within(dlg).getByRole('button', { name: 'Renunță' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /Semnează:/ })).toBeNull())
    await waitFor(() => expect(router.state.location.search).toBe('?tab=docs'))
    expect(opens()).toBe(1)
  })

  it('?form= бланка, который на экране не подписать (нет Edge): вкладка, строка выделена, окна нет', async () => {
    serve({ ...CARD, forms: CARD.forms.map((f) => ({ ...f, sign: false })) })
    const { router } = open('/admin/patient/5?tab=docs&form=chestionar')
    await settled()
    expect(tabOn()).toBe('Documente')
    expect(screen.queryByRole('dialog', { name: /Semnează:/ })).toBeNull()
    expect(Array.from(document.querySelectorAll('.dp-form.hl')).map((e) => (e as HTMLElement).dataset['form']))
      .toEqual(['chestionar'])
    expect(router.state.location.search).toBe('?tab=docs&form=chestionar')
  })

  it('?form= без подписи на экране: подписанный сканом бланк выделение снимает', async () => {
    const off = { ...CARD, forms: CARD.forms.map((f) => ({ ...f, sign: false })) }
    serve(off)
    post.mockImplementation((path: string) => {
      if (path === '/patients/5/scan/page') return Promise.resolve(ok({ pages: 1, previews: ['data:image/png;base64,AAAA'] }))
      if (path === '/patients/5/scan/finish') return Promise.resolve(ok({ ...off, forms: off.forms.map((f) => f.key === 'chestionar' ? { ...f, signed: { doc_id: 9, when: '01.10.2026' } } : f) }, 'ok_scan', 'Document scanat și salvat în fișă'))
      return Promise.reject(new Error(`unexpected ${path}`))
    })
    open('/admin/patient/5?tab=docs&form=chestionar')
    await settled()
    expect(await screen.findByText(/Scaner: Scaner de test/)).toBeTruthy()
    const row = document.querySelector('.dp-form.hl') as HTMLElement
    expect(row.dataset['form']).toBe('chestionar')
    fireEvent.click(within(row).getByRole('button', { name: /Scanează semnat/ }))
    const box = await screen.findByRole('region', { name: 'Scanare' })
    await waitFor(() => expect(box.textContent).toContain('1 pagină'))
    fireEvent.click(within(box).getByRole('button', { name: /Salvează în fișă/ }))
    expect(await screen.findByText('Document scanat și salvat în fișă')).toBeTruthy()
    expect(document.querySelector('.dp-form.hl')).toBeNull()
  })

  it('?form= чужого ключа и на другой вкладке — ни окна, ни выделения', async () => {
    serve()
    open('/admin/patient/5?tab=docs&form=nu-exista')
    await settled()
    expect(tabOn()).toBe('Documente')
    expect(screen.queryByRole('dialog', { name: /Semnează:/ })).toBeNull()
    expect(document.querySelector('.dp-form.hl')).toBeNull()
    cleanup()
    serve()
    open('/admin/patient/5?tab=plan&form=acord_plan')
    await settled()
    expect(screen.queryByRole('dialog', { name: /Semnează:/ })).toBeNull()
  })

  it('Documente: без сканера кнопок сканирования нет, подпись говорит, что его нет', async () => {
    serve()
    get.mockImplementation((path: string) => {
      if (path === '/scan/status') return Promise.resolve(ok({ ok: false, name: '' }))
      if (path === '/patients/5') return Promise.resolve(ok(CARD))
      if (path === '/patients/5/odontogram') return Promise.resolve(ok(ODO))
      return Promise.reject(new Error(`unexpected ${path}`))
    })
    open()
    await settled()
    await tabTo('Documente')
    expect(await screen.findByText(/niciun scaner găsit/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Scanează/ })).toBeNull()
  })

  it('план: «Finalizează» с ценой спрашивает и называет сумму, которая входит в сольд; отказ не шлёт', async () => {
    serve()
    open()
    await settled()
    await tabTo('Plan și plăți')
    const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    fireEvent.click(within(rowOf('Coroană 11')).getByRole('button', { name: /Finalizează/ }))
    await waitFor(() => expect(ask).toHaveBeenCalledWith(expect.stringContaining('1 200 MDL intră în soldul')))
    expect(post).not.toHaveBeenCalled()
    ask.mockReturnValueOnce(true)
    post.mockResolvedValueOnce(ok(CARD, 'ok_card', 'Fișa pacientului a fost actualizată'))
    fireEvent.click(within(rowOf('Coroană 11')).getByRole('button', { name: /Finalizează/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/patients/5/plan/1/status', { to: 'finalizat', motiv: '' }))
  })

  it('зуб → план из вкладки Odontogramă (ответ моделью): позиция уходит на маршрут плана в режиме ленты, свежие модель с планом зуба и фиша — из ответа, не новым открытием', async () => {
    const added: PatientCard = {
      ...CARD,
      plan: {
        ...CARD.plan, n_act: 3, total: 4900,
        items: [
          { id: 9, tooth: 11, procedure: 'Coroană zirconiu', doctor: 'Dr. Activ Doi', status: 'planificat', service_id: null, doctor_id: null, label: 'Planificat', price: 3000, due: '', overdue: false, done: '', motiv: '', next: 'in_lucru', refusable: true, deletable: true, editable: true, due_date: '' },
          ...CARD.plan.items,
        ],
      },
    }
    /* ответ `?odo=1&card=1` — модель одонтограммы с планом зуба и фиша рядом, как у записи зуба */
    const planned = {
      ...ODO,
      plan: { '11': [{ id: 9, procedure: 'Coroană zirconiu', status: 'planificat', label: 'Planificat', doctor: 'Dr. Activ Doi',
        price: 3000, due: '', overdue: false, done: '', motiv: '', active: true }] },
      card: { ...added, activity: feed(added, true) },
    }
    serve()
    post.mockResolvedValueOnce(ok(planned, 'ok_card', 'Fișa pacientului a fost actualizată'))
    open('/admin/patient/5?tab=odonto&views=1')
    await odoReady()
    fireEvent.click(document.querySelector('#odo .tooth-btn[data-n="11"]') as HTMLElement)
    const insp = document.querySelector('.insp') as HTMLElement
    /* «Adaugă în plan» — во вкладке «Tratament» панели зуба */
    fireEvent.click(within(insp).getByRole('tab', { name: /^Tratament/ }))
    fireEvent.click(within(insp).getByRole('button', { name: 'Adaugă în plan' }))
    const dlg = document.querySelector('dialog.dp-plan-dlg') as HTMLDialogElement
    expect(dlg.hasAttribute('open')).toBe(true)
    expect(dlg.isConnected).toBe(true)
    fireEvent.change(within(dlg).getByLabelText('Procedură (ex. Coroană zirconiu)'), { target: { value: 'Coroană zirconiu' } })
    /* врачи диалога — из модели одонтограммы (у зуба 11 врача нет — список пуст по умолчанию) */
    expect((within(dlg).getByLabelText('Medic —') as HTMLSelectElement).value).toBe('')
    expect(document.activeElement).toBe(within(dlg).getByLabelText('Procedură (ex. Coroană zirconiu)'))
    fireEvent.change(within(dlg).getByLabelText('Medic —'), { target: { value: 'Dr. Activ Doi' } })
    fireEvent.change(within(dlg).getByLabelText('Preț MDL'), { target: { value: '3000' } })
    const arcGets = () => get.mock.calls.filter(([p]) => p === '/patients/5/odontogram').length
    const before = arcGets()
    fireEvent.click(within(dlg).getByRole('button', { name: 'Adaugă în plan' }))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/plan?odo=1&card=1&views=1', {
      tooth: '11', procedure: 'Coroană zirconiu', doctor: 'Dr. Activ Doi', price: '3000', due_date: '', service_id: '',
    })
    /* диалог закрывает эффект — после коммита плашки, поэтому ждём */
    await waitFor(() => expect(dlg.hasAttribute('open')).toBe(false))
    expect(opens()).toBe(1)
    /* модель и фиша — из ответа: тот же узел диалога, ни одного GET дуги
       после ответа, выбранный зуб на месте, ожидания не было */
    expect(arcGets()).toBe(before)
    expect(dlg.isConnected).toBe(true)
    expect(document.querySelector('.dp-odo-wait')).toBeNull()
    expect(document.querySelector('#odo .tooth-btn[data-n="11"]')?.className).toContain('sel')
    /* модель из ответа — вкладка «Tratament» панели уже с позицией, без перечитывания (засев фиши заменён) */
    expect(within(insp).getByRole('tab', { name: /^Tratament/ }).textContent).toBe('Tratament 1')
    expect(document.querySelector('.insp .dp-tpl-r .pr')?.textContent).toBe('Coroană zirconiu')
    await tabTo('Plan și plăți')
    expect(rowOf('Coroană zirconiu').querySelector('.pt')?.textContent).toBe('11')
  })

  describe('набранное в одной форме переживает действие в другой', () => {
    const val = (l: string | RegExp) => (screen.getByLabelText(l) as HTMLInputElement).value
    const type = (l: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(l), { target: { value } })
    /* ответ действия — фиша целиком, новым объектом, как у сервера */
    const again = (over: Partial<PatientCard> = {}): PatientCard => ({ ...structuredClone(CARD), ...over })

    async function typed() {
      serve()
      open('/admin/patient/5?tab=date')
      await settled()
      fireEvent.click(screen.getByText('Editează profilul'))
      type('Adresă', 'str. Nouă 7')
      type(/Alergii/, 'Lidocaină')
      fireEvent.click(screen.getByLabelText('Diabet zaharat'))
    }

    it('галочка SMS, маркетинг: адрес и анамнез на месте, пометка «nesalvate» горит', async () => {
      await typed()
      post.mockResolvedValue(ok(again({ profile: { ...CARD.profile, sms_off: true } }), 'ok_card', 'Fișa pacientului a fost actualizată'))
      fireEvent.click(screen.getByRole('checkbox', { name: /se trimit/ }))
      await screen.findByText('Fără remindere SMS')
      expect([val('Adresă'), val(/Alergii/), (screen.getByLabelText('Diabet zaharat') as HTMLInputElement).checked])
        .toEqual(['str. Nouă 7', 'Lidocaină', false])
      expect(screen.getByText('modificări nesalvate')).toBeTruthy()
    })

    it('«Salvează profilul»: шлёт только адрес, анамнез остаётся набранным, форма профиля закрыта и чиста', async () => {
      await typed()
      post.mockResolvedValueOnce(ok(again({ profile: { ...CARD.profile, address: 'str. Nouă 7' } }), 'ok_card', 'Fișa pacientului a fost actualizată'))
      fireEvent.click(screen.getByText('Salvează profilul'))
      await screen.findByText('Fișa pacientului a fost actualizată')
      expect(post).toHaveBeenCalledWith('/patients/5/profile', { address: 'str. Nouă 7', was: { address: 'str. Pin 1' } })
      expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('none')
      expect(val(/Alergii/)).toBe('Lidocaină')
      post.mockResolvedValueOnce(ok(again(), 'ok_anam', 'Anamneza a fost salvată'))
      fireEvent.click(screen.getByRole('button', { name: /Salvează anamneza/ }))
      await screen.findByText('Anamneza a fost salvată')
      expect(post).toHaveBeenLastCalledWith('/patients/5/anamneza',
        { alergii: 'Lidocaină', flags: [], was: { alergii: CARD.anamneza.texts.alergii, flags: ['diabet'] } })
      expect(screen.queryByText('modificări nesalvate')).toBeNull()
    })

    it('нетронутое поле берёт свежее значение фиши, тронутое — нет', async () => {
      await typed()
      post.mockResolvedValue(ok(again({ profile: { ...CARD.profile, address: 'str. Alta 2', email: 'nou@example.com' } }), 'ok_card', 'Gata'))
      fireEvent.click(screen.getByRole('checkbox', { name: /se trimit/ }))
      await screen.findByText('Gata')
      expect([val('Adresă'), val('E-mail')]).toEqual(['str. Nouă 7', 'nou@example.com'])
    })

    it('отказ «запись изменилась»: слова сервера, набранное на месте, повторная запись сверяется с новым значением', async () => {
      await typed()
      const stale = (now: Record<string, unknown>) => new ApiError({ kind: 'conflict', code: 'card_stale',
        text: 'Între timp, pe alt calculator s-a modificat', data: { now } }, 'c')
      post.mockRejectedValueOnce(stale({ address: 'str. Alta 2' }))
      fireEvent.click(screen.getByText('Salvează profilul'))
      expect(await screen.findByText('Între timp, pe alt calculator s-a modificat')).toBeTruthy()
      expect(val('Adresă')).toBe('str. Nouă 7')
      expect((document.querySelector('.dp-pedit') as HTMLElement).style.display).toBe('flex')
      post.mockResolvedValueOnce(ok(again(), 'ok_card', 'Gata'))
      fireEvent.click(screen.getByText('Salvează profilul'))
      await screen.findByText('Gata')
      expect(post).toHaveBeenLastCalledWith('/patients/5/profile', { address: 'str. Nouă 7', was: { address: 'str. Alta 2' } })
      /* «Niciuna» против чужой отметки: вторая запись снимает её уже по слову человека */
      fireEvent.click(screen.getByLabelText('Niciuna dintre afecțiunile de mai sus'))
      post.mockRejectedValueOnce(stale({ flags: ['hiv'] }))
      fireEvent.click(screen.getByRole('button', { name: /Salvează anamneza/ }))
      await waitFor(() => expect(post).toHaveBeenCalledTimes(3))
      await waitFor(() => expect(screen.getByRole('button', { name: /Salvează anamneza/ })).toHaveProperty('disabled', false))
      post.mockResolvedValueOnce(ok(again(), 'ok_anam', 'Anamneza a fost salvată'))
      fireEvent.click(screen.getByRole('button', { name: /Salvează anamneza/ }))
      await screen.findByText('Anamneza a fost salvată')
      expect(post).toHaveBeenLastCalledWith('/patients/5/anamneza',
        { alergii: 'Lidocaină', flags: ['niciuna'], was: { alergii: CARD.anamneza.texts.alergii, flags: ['diabet', 'cardio', 'hiv'] } })
    })

    it('переход на фишу другого пациента: набранное первому второму не достаётся', async () => {
      serve()
      const base = get.getMockImplementation()!
      const other = again({ id: 6, name: 'Alt Pacient' })
      get.mockImplementation((path: string, ...r: unknown[]) => (path === '/patients/6' ? Promise.resolve(ok(other))
        : (base as (p: string, ...x: unknown[]) => unknown)(path.replace('/patients/6', '/patients/5'), ...r)) as never)
      const { router } = openScreen('/admin/patient/:pid', '/admin/patient/5?tab=date', <AnyPatient />, loadPatientCard)
      await settled()
      fireEvent.click(screen.getByText('Editează profilul'))
      type('Adresă', 'str. Nouă 7')
      type(/Alergii/, 'Lidocaină')
      await act(() => router.navigate('/admin/patient/6?tab=date'))
      await screen.findByText('Alt Pacient', { selector: 'h2' })
      expect([val('Adresă'), val(/Alergii/)]).toEqual(['str. Pin 1', CARD.anamneza.texts.alergii])
      expect(screen.queryByText('modificări nesalvate')).toBeNull()
    })
  })

  it('анамнез: черновик переживает смену вкладки, вкладка помечена, уход с фиши спрашивает', async () => {
    serve()
    const { router } = open()
    await settled()
    await tabTo('Date pacient')
    const diabet = () => screen.getByLabelText('Diabet zaharat') as HTMLInputElement
    expect(diabet().checked).toBe(true)
    fireEvent.click(diabet())
    expect(diabet().checked).toBe(false)
    expect(screen.getByText('modificări nesalvate')).toBeTruthy()
    await tabTo('Rezumat')
    expect(strip().getByRole('tab', { name: /Date pacient/ }).querySelector('.rg-n.dot')).toBeTruthy()
    await tabTo('Date pacient')
    /* вкладка размонтирована, а галочка не вернулась к сохранённой: черновик — у экрана */
    expect(diabet().checked).toBe(false)
    /* уход с фиши — вопрос; отказ оставляет на месте */
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
    await waitFor(() => expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('nesalvate')))
    expect(router.state.location.pathname).toBe('/admin/patient/5')
    expect(diabet().checked).toBe(false)
    /* сохранили — свежая фиша, черновика нет, точки нет */
    post.mockResolvedValueOnce(ok({ ...CARD, anamneza: { ...CARD.anamneza, flags: ['cardio'] } }, 'ok_anam', 'Anamneza a fost salvată'))
    fireEvent.click(screen.getByRole('button', { name: /Salvează anamneza/ }))
    expect(await screen.findByText('Anamneza a fost salvată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/anamneza', { flags: [], was: { flags: ['diabet'] } })
    expect(screen.queryByText('modificări nesalvate')).toBeNull()
    expect(strip().getByRole('tab', { name: /Date pacient/ }).querySelector('.rg-n.dot')).toBeNull()
  })

  it('прикус: в «Date pacient» строка со ссылкой, форма — в панели вкладки Odontogramă; черновик переживает вкладки, точка — на Odontogramă, уход называет прикус; запись — с моделью (?odo=1)', async () => {
    serve()
    const { router } = open()
    await settled()
    await tabTo('Date pacient')
    /* формы здесь больше нет — запись строкой и дорога к ней */
    const line = () => document.querySelector('#ocluzia-line') as HTMLElement
    expect(within(line()).getByText('neînregistrată')).toBeTruthy()
    expect(screen.queryByLabelText('Overjet (mm)')).toBeNull()
    fireEvent.click(within(line()).getByRole('button', { name: /Completează în Odontogramă › Ocluzie/ }))
    await strip().findByRole('tab', { name: 'Odontogramă', selected: true })
    expect(router.state.location.search).toBe('?tab=odonto')
    /* зуб не выбран — панель «Dintele» держит форму, раскрытую */
    const oj = () => screen.getByLabelText('Overjet (mm)') as HTMLInputElement
    await waitFor(() => expect(oj().value).toBe(''))
    fireEvent.change(oj(), { target: { value: '3' } })
    expect(within(document.querySelector('#ocluzia') as HTMLElement).getByText('modificări nesalvate')).toBeTruthy()
    await tabTo('Rezumat')
    const odo = () => strip().getByRole('tab', { name: /Odontogramă/ })
    const date = () => strip().getByRole('tab', { name: /Date pacient/ })
    expect(odo().querySelector('.rg-n.dot')).toBeTruthy()
    expect(odo().getAttribute('title')).toBe('Ocluzie nesalvată')
    expect(date().querySelector('.rg-n.dot')).toBeNull()
    await tabTo('Date pacient')
    expect(within(line()).getByText('Ocluzie nesalvată')).toBeTruthy()
    await tabTo('Odontogramă')
    await waitFor(() => expect(oj().value).toBe('3'))
    /* уход с фиши — вопрос называет прикус (анамнез чист); отказ оставляет на месте */
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith('Ocluzia are modificări nesalvate. Părăsiți fișa fără să le salvați?'))
    expect(router.state.location.pathname).toBe('/admin/patient/5')
    /* оба грязны — у каждой вкладки своя подпись, вопрос называет оба, анамнез первым */
    await tabTo('Date pacient')
    fireEvent.click(screen.getByLabelText('Diabet zaharat'))
    expect(date().getAttribute('title')).toBe('Anamneză nesalvată')
    expect(odo().getAttribute('title')).toBe('Ocluzie nesalvată')
    fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
      'Anamneza are modificări nesalvate. Ocluzia are modificări nesalvate. Părăsiți fișa fără să le salvați?'))
    /* сохранили прикус из панели — тронутым, маршрутом прикуса с ?odo=1 и
       хвостом записи зуба: в ответе модель (сцена берёт запись сразу) и фиша */
    await tabTo('Odontogramă')
    const saved = { ...CARD.ocluzie, filled: true, fields: { ...CARD.ocluzie.fields, overjet: '3' }, summary: 'overjet 3 mm', when: '26.10.2026', author: 'Director' }
    const odoOcl = { recorded: true, fields: saved.fields, summary: 'overjet 3 mm', teeth: { incrucisata: [], deschisa: [] } }
    post.mockResolvedValueOnce(ok({ ...ODO, ocluzie: odoOcl, card: { ...CARD, ocluzie: saved } }, 'ok_occl', 'Ocluzia a fost salvată'))
    fireEvent.click(await screen.findByRole('button', { name: /Salvează ocluzia/ }))
    expect(await screen.findByText('Ocluzia a fost salvată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/patients/5/ocluzie?odo=1&card=1', { overjet: '3', was: { overjet: '' } })
    await waitFor(() => expect(document.querySelector('#ocluzia .ocsum')?.textContent).toBe('overjet 3 mm'))
    expect(within(document.querySelector('#ocluzia') as HTMLElement).queryByText('modificări nesalvate')).toBeNull()
    /* прикус записан — точки на Odontogramă нет; анамнез всё ещё грязен — на Date pacient есть */
    expect(odo().querySelector('.rg-n.dot')).toBeNull()
    expect(date().getAttribute('title')).toBe('Anamneză nesalvată')
    await tabTo('Date pacient')
    expect(within(line()).getByText('overjet 3 mm')).toBeTruthy()
    expect(within(line()).getByRole('button', { name: /Editează în Odontogramă › Ocluzie/ })).toBeTruthy()
  })

  it('прикус: выбор зуба отдаёт панель зубу, снятие выбора возвращает форму', async () => {
    serve()
    const { router } = open('/admin/patient/5?tab=odonto')
    await settled()
    await waitFor(() => expect(screen.getByLabelText('Overjet (mm)')).toBeTruthy())
    fireEvent.click(document.querySelector('.dp-tm-btn[data-n="11"], .tooth-btn[data-n="11"]') as HTMLElement)
    await waitFor(() => expect(screen.queryByLabelText('Overjet (mm)')).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }))
    await waitFor(() => expect(screen.getByLabelText('Overjet (mm)')).toBeTruthy())
    expect(router.state.location.search).toBe('?tab=odonto')
  })

  it('черновик зубов — вопрос и при смене вкладки, и при уходе; анамнез и зубы грязны — вопрос называет оба (один блокер)', async () => {
    /* Роутер держит ОДИН блокер: второй во вкладке молча выключил бы
       вопрос анамнеза — поэтому обе ветки живут в блокере фиши */
    serve()
    post.mockImplementation(() => Promise.reject(new Error('предпросмотр в этой проверке не нужен')))
    const { router } = open()
    await settled()
    await tabTo('Date pacient')
    fireEvent.click(screen.getByLabelText('Diabet zaharat'))              // анамнез грязный
    await tabTo('Odontogramă')                                            // его черновик живёт у экрана — вопроса нет
    await odoReady()
    fireEvent.click(document.querySelector('#odo .tooth-btn[data-n="11"]') as HTMLElement)
    const insp = document.querySelector('.insp') as HTMLElement
    fireEvent.click(within(insp).getByRole('tab', { name: /^Notițe/ }))
    fireEvent.change(within(insp).getByLabelText('Notiță (opțional)'), { target: { value: 'ciornă' } })
    const odoQ = 'Dintele 11 are modificări nesalvate în formula dentară.'
    /* уход с фиши — вопрос называет оба черновика; отказ — на месте */
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
      `Anamneza are modificări nesalvate. ${odoQ} Părăsiți fișa fără să le salvați?`))
    expect(router.state.location.pathname).toBe('/admin/patient/5')
    /* смена вкладки — только про зубы (анамнез вкладки переживает); отказ — вкладка и черновик те же */
    confirm.mockReturnValueOnce(false)
    fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`${odoQ} Părăsiți formula dentară fără să le salvați?`))
    expect(tabOn()).toContain('Odontogramă')
    expect(document.querySelector('#odo .tooth-btn[data-n="11"]')?.className).toContain('dirty')
    /* согласие — вкладка сменилась, черновик зубов ушёл; уход с фиши снова спрашивает про анамнез */
    confirm.mockReturnValueOnce(true)
    await tabTo('Rezumat')
    confirm.mockReturnValueOnce(false)
    fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
    await waitFor(() => expect(confirm).toHaveBeenLastCalledWith('Anamneza are modificări nesalvate. Părăsiți fișa fără să le salvați?'))
    expect(router.state.location.pathname).toBe('/admin/patient/5')
  })

  /* Лист пародонтограммы живёт во вкладке и умирал с её сменой молча; его
     охраняет тот же блокер фиши, что зубы и анамнез. */
  describe('вкладка Parodontogramă: несохранённый осмотр', () => {
    const PQ = 'Parodontograma are modificări nesalvate.'
    const pcell = (n: number) => document.querySelector(`.ptooth[data-tooth="${n}"] input[data-k="pd"][data-i="0"]`) as HTMLInputElement
    const sheet = async () => {
      serve()
      const r = open('/admin/patient/5?tab=perio')
      await settled()
      await waitFor(() => expect(pcell(46)).toBeTruthy())
      return r
    }

    it('нетронутый лист — смена вкладки и уход без вопроса', async () => {
      const { router } = await sheet()
      const confirm = vi.spyOn(window, 'confirm')
      await tabTo('Rezumat')
      fireEvent.click(strip().getByRole('tab', { name: 'Parodontogramă' }))
      await waitFor(() => expect(pcell(46)).toBeTruthy())
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(router.state.location.pathname).toBe('/admin/search'))
      expect(confirm).not.toHaveBeenCalled()
    })

    it('смена вкладки — вопрос; отказ — вкладка и цифра на месте; согласие — вкладка сменилась', async () => {
      const { router } = await sheet()
      fireEvent.change(pcell(46), { target: { value: '7' } })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
      fireEvent.click(strip().getByRole('tab', { name: 'Odontogramă' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`${PQ} Părăsiți parodontograma fără să le salvați?`))
      expect(tabOn()).toContain('Parodontogramă')
      expect(router.state.location.search).toBe('?tab=perio')
      expect(pcell(46).value).toBe('7')
      /* смена осмотра — тот же лист, не уход */
      confirm.mockClear()
      fireEvent.change(screen.getByLabelText('Examen'), { target: { value: '4' } })
      await waitFor(() => expect(router.state.location.search).toBe('?tab=perio&exam=4'))
      expect(confirm).not.toHaveBeenCalled()
      /* черновик осмотра 9 держит вопрос, хоть на экране осмотр 4 */
      await waitFor(() => expect(pcell(46)).toBeTruthy())
      confirm.mockReturnValueOnce(true)
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await strip().findByRole('tab', { name: 'Rezumat', selected: true })
      expect(confirm).toHaveBeenLastCalledWith(`${PQ} Părăsiți parodontograma fără să le salvați?`)
      /* согласие: лист снят, вопроса больше нет */
      confirm.mockClear()
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(router.state.location.pathname).toBe('/admin/search'))
      expect(confirm).not.toHaveBeenCalled()
    })

    it('уход с фиши: раздел меню, «Pe tot ecranul», другая фиша — вопрос «Părăsiți fișa»; анамнез грязен — вопрос называет оба', async () => {
      const { router } = await sheet()
      fireEvent.change(pcell(46), { target: { value: '7' } })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`${PQ} Părăsiți fișa fără să le salvați?`))
      fireEvent.click(screen.getByText('Pe tot ecranul'))
      await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2))
      await act(() => router.navigate('/admin/patient/6'))
      await waitFor(() => expect(confirm).toHaveBeenCalledTimes(3))
      expect(confirm).toHaveBeenLastCalledWith(`${PQ} Părăsiți fișa fără să le salvați?`)
      expect(router.state.location.pathname).toBe('/admin/patient/5')
      expect(pcell(46).value).toBe('7')
      /* анамнез — у экрана; лист — во вкладке: на уходе с фиши оба */
      confirm.mockReturnValueOnce(true)
      await tabTo('Date pacient')
      expect(confirm).toHaveBeenLastCalledWith(`${PQ} Părăsiți parodontograma fără să le salvați?`)
      fireEvent.click(screen.getByLabelText('Diabet zaharat'))
      await tabTo('Parodontogramă')
      await waitFor(() => expect(pcell(46)).toBeTruthy())
      fireEvent.change(pcell(46), { target: { value: '8' } })
      confirm.mockReturnValueOnce(false)
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        `Anamneza are modificări nesalvate. ${PQ} Părăsiți fișa fără să le salvați?`))
    })

    it('записанный осмотр — смена вкладки без вопроса', async () => {
      await sheet()
      fireEvent.change(pcell(46), { target: { value: '5' } })
      const saved = {
        ...PERIO,
        rows: { ...PERIO.rows, '46': { tooth: 46, pd: [5, 0, 0, 0, 0, 0], rec: [0, 0, 0, 0, 0, 0], bop: '000000', mob: 0, furc: 0, cal: [5, 0, 0, 0, 0, 0] } },
      }
      post.mockResolvedValue(ok(saved, 'ok_perio', 'Parodontograma a fost salvată'))
      fireEvent.click(screen.getByRole('button', { name: /Salvează examenul/ }))
      await waitFor(() => expect(screen.queryByText('Nesalvat')).toBeNull())
      const confirm = vi.spyOn(window, 'confirm')
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })
  })
})

/* jsdom прямоугольников не знает — проверяется ВЫЗОВ компенсации по разнице низа карточки, не пиксели;
   пиксели и кадры — стенд `scripts/profile_save_stand.py`. */
describe('ProfileCard: «Salvează profilul» без прыжка', () => {
  const rect = (bottom: number): DOMRect =>
    ({ x: 0, y: 0, top: 0, left: 0, right: 0, bottom, width: 0, height: bottom, toJSON: () => ({}) }) as DOMRect
  /** Низ карточки профиля в окне: с раскрытой формой — ниже на её высоту
   *  (610 px у стенда на 1920×1000); с закрытой — `closed`. Подмена на самом
   *  узле: карточка не размонтируется, узел тот же до и после удачи. */
  const measureCard = (open: number, closed: number) => {
    const card = document.querySelector('.pv2-main .fcard') as HTMLElement
    const form = card.querySelector('.dp-pedit') as HTMLElement
    card.getBoundingClientRect = () => rect(form.style.display === 'none' ? closed : open)
  }
  const saved = () => ok({ ...CARD, profile: { ...CARD.profile, address: 'str. Pin 1 bis' } }, 'ok_card', 'Fișa pacientului a fost actualizată')
  const formDisplay = () => (document.querySelector('.dp-pedit') as HTMLElement).style.display
  /** Фиша на «Date pacient» с раскрытой формой и правкой адреса. */
  const openForm = async (url = '/admin/patient/5?tab=date') => {
    open(url)
    await settled()
    if (!url.includes('edit=1')) fireEvent.click(screen.getByText('Editează profilul'))
    expect(formDisplay()).toBe('flex')
    fireEvent.change(screen.getByLabelText('Adresă'), { target: { value: 'str. Pin 1 bis' } })
  }

  it('удача: низ карточки ушёл вверх на высоту формы — прокрутка на ту же разницу, мгновенно', async () => {
    const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    serve()
    post.mockResolvedValueOnce(saved())
    await openForm()
    measureCard(1177, 567)
    fireEvent.click(screen.getByText('Salvează profilul'))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(formDisplay()).toBe('none')
    expect(screen.getByText('str. Pin 1 bis', { selector: '.frow .v' })).toBeTruthy()
    expect(scroll).toHaveBeenCalledTimes(1)
    expect(scroll).toHaveBeenCalledWith({ top: -610, behavior: 'auto' })
  })

  it('?edit=1 («Editează» из предпросмотра списка) — тот же якорь', async () => {
    const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    serve()
    post.mockResolvedValueOnce(saved())
    await openForm('/admin/patient/5?tab=date&edit=1')
    measureCard(940, 567)
    fireEvent.click(screen.getByText('Salvează profilul'))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(formDisplay()).toBe('none')
    expect(scroll).toHaveBeenCalledWith({ top: -373, behavior: 'auto' })
  })

  it('браузер удержал низ сам (разницы нет) — прокрутка не трогается', async () => {
    /* якорь прокрутки Chromium срабатывает через раз (стенд: 1 случай из 4) —
       компенсация меряет по месту и не удваивает его сдвиг */
    const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    serve()
    post.mockResolvedValueOnce(saved())
    await openForm()
    measureCard(607, 607)
    fireEvent.click(screen.getByText('Salvează profilul'))
    expect(await screen.findByText('Fișa pacientului a fost actualizată')).toBeTruthy()
    expect(formDisplay()).toBe('none')
    expect(scroll).not.toHaveBeenCalled()
  })

  it('отказ сервера с полем и закрытие кнопкой «Editează» — без компенсации', async () => {
    const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    serve()
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_idnp', text: 'IDNP trebuie să aibă exact 13 cifre', field: 'idnp' }, 'v'))
    await openForm()
    measureCard(1177, 567)
    fireEvent.click(screen.getByText('Salvează profilul'))
    expect(await screen.findByText('IDNP trebuie să aibă exact 13 cifre')).toBeTruthy()
    expect(formDisplay()).toBe('flex')
    expect(scroll).not.toHaveBeenCalled()
    /* закрыть без записи: человек смотрит на «Editează», сдвигать её нельзя */
    fireEvent.click(screen.getByText('Editează profilul'))
    expect(formDisplay()).toBe('none')
    expect(scroll).not.toHaveBeenCalled()
  })
})

describe('Materiale pe pacient (склад)', () => {
  const ROWS = [
    { id: 7, at: '2026-11-12T10:00:00Z', on: '2026-11-12', item: 'Implant Osstem TSIII 4.0×10', unit: 'buc', qty_milli: -1000,
      lot: 'TS4010-2405', exp_on: '2029-04-12', note: '', actor: 'Dr. Elena Rusu', undone: false },
  ]
  const withStock = (rows: unknown) => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/stock/patient/5' ? Promise.resolve(ok({ rows })) : base(path)))
  }

  it('блок под планом: материал, количество, лот, срок и кто — из загрузчика фиши', async () => {
    withStock(ROWS)
    open('/admin/patient/5?tab=plan')
    const box = await screen.findByLabelText('Materiale pe pacient')
    expect(box.textContent).toContain('Implant Osstem TSIII 4.0×10')
    expect(box.textContent).toContain('1 buc')
    expect(box.textContent).toContain('TS4010-2405')
    expect(box.textContent).toContain('valabil până la 12.04.2029')
    expect(box.textContent).toContain('Dr. Elena Rusu')
    expect(get).toHaveBeenCalledWith('/stock/patient/5', expect.anything())
  })

  it('пусто или склад отказал — блока нет, фиша открыта', async () => {
    withStock([])
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Plan de tratament', { exact: false })
    expect(screen.queryByLabelText('Materiale pe pacient')).toBeNull()
    cleanup()
    serve()
    open('/admin/patient/5?tab=plan')
    await screen.findByText('Plan de tratament', { exact: false })
    expect(screen.queryByLabelText('Materiale pe pacient')).toBeNull()
  })
})

describe('«Anulează materialele» в строке плана', () => {
  const ROWS = [
    { id: 8, at: '2026-11-14T10:00:00Z', on: '2026-11-14', item: 'Pastă profilactică', unit: 'g', qty_milli: -5000, lot: '', exp_on: null,
      note: '', actor: 'Dr. Activ Doi', undone: false, plan_item_id: 2, source: 'tehcard' },
  ]
  const PLAN = { plan: { id: 2, pid: 5, procedure: 'Detartraj', tooth: null, status: 'finalizat', service_id: 'hygiene', service: 'Igienizare', doctor: '' },
    mode: 'confirmare', state: 'done', lines: [], undo_no: '', can: { stock: false, money: false, settings: false },
    moves: [{ id: 8, at: '', on: '', kind: 'consum', kind_label: 'Pe pacient', item_id: 3, item: 'Pastă profilactică', unit: 'g', qty_milli: -5000,
      doc: null, lot: '', exp_on: null, pid: 5, patient: '', fisa: '', reason: 'pacient', reason_label: '', note: '', actor: '', source: 'manual',
      fixes: null, undone: false, undoable: false }] }

  it('только у finalizat-позиции со списанием по техкарте; вопрос с перечнем, слова сервера, позиция снова ждёт', async () => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/stock/patient/5' ? Promise.resolve(ok({ rows: ROWS }))
      : path === '/stock/plan/2' ? Promise.resolve(ok(PLAN)) : base(path)))
    post.mockResolvedValueOnce(ok({}, 'ok_stock_tc_undo', 'Materialele poziției s-au întors în stoc'))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    open('/admin/patient/5?tab=plan')
    expect(await screen.findByText('Coroană 11', { selector: '.pp' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Anulează materialele: Coroană/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^Finalizate/ }))
    const btn = await screen.findByRole('button', { name: 'Anulează materialele: Detartraj' })
    fireEvent.click(btn)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/stock/plan/2/undo', {}))
    expect(String(confirm.mock.calls.at(-1)?.[0])).toContain('Pastă profilactică 5 g')
    expect(await screen.findByText('Materialele poziției s-au întors în stoc')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Anulează materialele: Detartraj/ })).toBeNull()
    expect(screen.getByRole('button', { name: /Materiale de confirmat/ })).toBeTruthy()
  })

  it('после инвентаризации — причина вместо вопроса, который обещал бы возврат', async () => {
    serve()
    const base = get.getMockImplementation()!
    const undo_no = 'După această scoatere a fost o inventariere — corectați prin inventariere, nu prin anulare'
    get.mockImplementation((path: string) => (path === '/stock/patient/5' ? Promise.resolve(ok({ rows: ROWS }))
      : path === '/stock/plan/2' ? Promise.resolve(ok({ ...PLAN, undo_no })) : base(path)))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    open('/admin/patient/5?tab=plan')
    fireEvent.click(await screen.findByRole('button', { name: /^Finalizate/ }))
    const btn = await screen.findByRole('button', { name: 'Anulează materialele: Detartraj' })
    fireEvent.click(btn)
    expect(await screen.findByText(undo_no)).toBeTruthy()
    expect(confirm).not.toHaveBeenCalled()
    expect(post).not.toHaveBeenCalled()
    expect(btn.title).not.toMatch(/întorc/)
  })
})

/* Всё несохранённое фиши — под одним блокером и одним вопросом: дневник визита
   (вкладка и визит), короткие формы карточек (смена вкладки), F5 и закрытие
   окна (анамнез, прикус, всё прочее), печатные листы (документ, а не экран). */
describe('фиша: несохранённое при уходе, перезагрузке и печати', () => {
  const unload = () => {
    const e = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(e)
    return e.defaultPrevented
  }
  const QF = 'Părăsiți fișa fără să le salvați?'
  const QT = 'Părăsiți secțiunea fără să le salvați?'

  describe('дневник визита во вкладке Vizite', () => {
    const VQ = 'Consultația are modificări nesalvate.'
    const diary = async () => {
      serve()
      const r = open('/admin/patient/5?tab=vizite&visit=3')
      await settled()
      await screen.findByText('Jurnalul consultației')
      return r
    }

    it('нетронутый — вкладка, закрытие визита, уход без вопроса', async () => {
      const { router } = await diary()
      const confirm = vi.spyOn(window, 'confirm')
      fireEvent.click(screen.getByRole('button', { name: /Vizite/ }))
      await waitFor(() => expect(router.state.location.search).toBe('?tab=vizite'))
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })

    it('тронутый — вопрос на закрытие визита, другой визит, смену вкладки и уход; отказ — ввод цел; записанный — без вопроса', async () => {
      const { router } = await diary()
      fireEvent.change(screen.getByLabelText('Examen obiectiv'), { target: { value: 'ciornă' } })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      const VQV = `${VQ} Părăsiți consultația fără să le salvați?`
      fireEvent.click(screen.getByRole('button', { name: /Vizite/ }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(VQV))
      await act(() => router.navigate('/admin/patient/5?tab=vizite&visit=4'))
      await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2))
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenCalledTimes(3))
      expect(confirm).toHaveBeenLastCalledWith(VQV)
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`${VQ} ${QF}`))
      expect(router.state.location.search).toBe('?tab=vizite&visit=3')
      expect((screen.getByLabelText('Examen obiectiv') as HTMLTextAreaElement).value).toBe('ciornă')
      /* запись: страница сервера новая, черновик отпал — вопроса нет */
      post.mockResolvedValueOnce(ok({ ...VPAGE, record: { acuze: '', examen: 'ciornă', diagnostic: '', tratament: '', recomandari: '',
        created: '26.09.2026 14:00', updated: '', author: 'Director' } }, 'ok_visit', 'Consultația a fost salvată'))
      fireEvent.click(screen.getByText('Salvează consultația'))
      await screen.findByText('Consultația a fost salvată')
      confirm.mockClear()
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })
  })

  describe('короткие формы карточек', () => {
    it('позиция плана и платёж: смена вкладки и уход — вопрос, называющий обе; пустые — без вопроса', async () => {
      serve()
      const { router } = open('/admin/patient/5?tab=plan')
      await settled()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
      await tabTo('Plan și plăți')
      fireEvent.change(screen.getByLabelText('Procedură (ex. Coroană zirconiu)'), { target: { value: 'Coroană' } })
      fireEvent.change(screen.getByLabelText('Suma MDL (cu minus = restituire)'), { target: { value: '300' } })
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        `Procedura nouă din plan nu a fost adăugată. Plata nu a fost înregistrată. ${QT}`))
      expect(router.state.location.search).toBe('?tab=plan')
      fireEvent.click(screen.getByRole('link', { name: /Pacienți/ }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        `Procedura nouă din plan nu a fost adăugată. Plata nu a fost înregistrată. ${QF}`))
      /* стёрли руками — форма снова пуста, вопроса нет */
      fireEvent.change(screen.getByLabelText('Procedură (ex. Coroană zirconiu)'), { target: { value: '' } })
      fireEvent.change(screen.getByLabelText('Suma MDL (cu minus = restituire)'), { target: { value: '' } })
      confirm.mockClear()
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })

    it('позиция плана с ценой из прайса: стёртая процедура уносит подставленную цену — форма снова пуста, вопроса нет', async () => {
      serve({ ...CARD, plan_services: [{ id: 'hygiene', label: 'Igienizare', price: 1000, price_hint: '' }] })
      open('/admin/patient/5?tab=plan')
      await settled()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      const proc = screen.getByLabelText('Procedură (ex. Coroană zirconiu)')
      fireEvent.change(proc, { target: { value: 'Igienizare' } })
      expect((screen.getByLabelText('Preț MDL') as HTMLInputElement).value).toBe('1000')
      fireEvent.change(proc, { target: { value: '' } })
      expect((screen.getByLabelText('Preț MDL') as HTMLInputElement).value).toBe('')
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })

    it('правка позиции плана: открытое окно с правкой — вопрос при смене вкладки; без правки и после закрытия — без вопроса', async () => {
      serve()
      const { router } = open('/admin/patient/5?tab=plan')
      await settled()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      const dlg = () => document.querySelector('dialog.dp-plan-edit') as HTMLElement
      const edit = () => {
        fireEvent.click(within(rowOf('Extracție 48')).getByRole('button', { name: /Mai multe acțiuni/ }))
        fireEvent.click(screen.getByRole('menuitem', { name: 'Editează' }))
      }
      /* открытое окно без правки и окно, где цену вернули к прежней, — спрашивать не о чем */
      edit()
      expect(dlg()).toBeTruthy()
      await tabTo('Rezumat')
      await tabTo('Plan și plăți')
      edit()
      fireEvent.change(within(dlg()).getByLabelText('Preț, MDL'), { target: { value: '800' } })
      fireEvent.change(within(dlg()).getByLabelText('Preț, MDL'), { target: { value: '700' } })
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
      await tabTo('Plan și plăți')
      edit()
      fireEvent.change(within(dlg()).getByLabelText('Preț, MDL'), { target: { value: '800' } })
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        `Modificările procedurii din plan nu au fost salvate. ${QT}`))
      expect(router.state.location.search).toBe('?tab=plan')
      expect((within(dlg()).getByLabelText('Preț, MDL') as HTMLInputElement).value).toBe('800')
    })

    it('шаблон плана: окно с правкой строки — вопрос при смене вкладки; вставка подменяет фишу и закрывает окно', async () => {
      const tpls = { doctor: 'Dr. Activ Doi', templates: [{ id: 'pt1', name: 'Igienizare completă', note: '', rows: [
        { procedure: 'Igienizare', service_id: 'hygiene', tooth: false, price: 900 }] }] }
      serve()
      const base = get.getMockImplementation() as (path: string) => Promise<unknown>
      get.mockImplementation((path: string) => (path === '/patients/5/plan/templates' ? Promise.resolve(ok(tpls)) : base(path)))
      const { router } = open('/admin/patient/5?tab=plan')
      await settled()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      const dlg = () => document.querySelector('dialog.dp-plan-tpl') as HTMLElement
      fireEvent.click(screen.getByRole('button', { name: 'Adaugă din șablon' }))
      const price = await within(dlg()).findByLabelText('Prețul procedurii: Igienizare') as HTMLInputElement
      expect(price.value).toBe('900')
      /* открытое окно без правки строк — спрашивать не о чем */
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
      await tabTo('Plan și plăți')
      fireEvent.click(screen.getByRole('button', { name: 'Adaugă din șablon' }))
      fireEvent.change(await within(dlg()).findByLabelText('Prețul procedurii: Igienizare'), { target: { value: '850' } })
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        `Procedurile din șablon nu au fost adăugate în plan. ${QT}`))
      expect(router.state.location.search).toBe('?tab=plan')
      const added = { ...CARD, plan: { ...CARD.plan, items: [...CARD.plan.items,
        { ...CARD.plan.items[1]!, id: 9, tooth: null, procedure: 'Igienizare', price: 850 }] } }
      post.mockResolvedValue(ok(added, 'ok_ptpl_ins', 'Procedurile din șablon au fost adăugate în plan'))
      fireEvent.click(within(dlg()).getByRole('button', { name: 'Adaugă 1 procedură în plan' }))
      expect(await screen.findByText('Procedurile din șablon au fost adăugate în plan')).toBeTruthy()
      expect(post).toHaveBeenLastCalledWith('/patients/5/plan/from-template',
        { template_id: 'pt1', tooth: '', doctor: 'Dr. Activ Doi', rows: [{ i: 0, procedure: 'Igienizare', price: '850' }] })
      await waitFor(() => expect(dlg()).toBeNull())
      expect(rowOf('Igienizare')).toBeTruthy()
      /* окно закрыто — формы больше нет, вкладка меняется без вопроса */
      confirm.mockClear()
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
    })

    it('профиль: раскрытая форма с правкой — вопрос; раскрытая без правки — без вопроса', async () => {
      serve()
      open('/admin/patient/5?tab=date')
      await settled()
      fireEvent.click(screen.getByText('Editează profilul'))
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      await tabTo('Rezumat')
      expect(confirm).not.toHaveBeenCalled()
      await tabTo('Date pacient')                     // форма раскрыта по-прежнему: это состояние экрана
      fireEvent.change(screen.getByLabelText('Nume'), { target: { value: 'Pin Test Nou' } })
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`Profilul pacientului are modificări nesalvate. ${QT}`))
    })

    it('пометка на Rezumat и выбранный файл в Documente — вопрос при смене вкладки', async () => {
      serve()
      open('/admin/patient/5')
      await settled()
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      fireEvent.click(screen.getByRole('button', { name: 'Atenționare nouă' }))
      fireEvent.change(await screen.findByLabelText(/ex\./, { selector: 'input.dp-fld' }), { target: { value: 'alergie' } })
      fireEvent.click(strip().getByRole('tab', { name: 'Plan și plăți' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`Atenționarea nu a fost adăugată. ${QT}`))
      confirm.mockReturnValueOnce(true)
      await tabTo('Documente')
      const file = new File(['x'], 'radiografie.png', { type: 'image/png' })
      fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file] } })
      fireEvent.click(strip().getByRole('tab', { name: 'Rezumat' }))
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(`Fișierul ales nu a fost încărcat. ${QT}`))
    })
  })

  describe('F5 и закрытие окна', () => {
    it('анамнез: без оболочки — beforeunload; в окне оболочки «Reîncarcă» спрашивает своим окном', async () => {
      serve()
      open('/admin/patient/5?tab=date')
      await settled()
      expect(unload()).toBe(false)
      expect(claims.has('act:reload')).toBe(false)
      fireEvent.click(screen.getByLabelText('Diabet zaharat'))
      await waitFor(() => expect(unload()).toBe(true))
      cleanup()
      shell.on = true
      serve()
      open('/admin/patient/5?tab=date')
      await settled()
      fireEvent.click(screen.getByLabelText('Diabet zaharat'))
      expect(unload()).toBe(false)
      const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
      act(() => claims.get('act:reload')!())
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        'Anamneza are modificări nesalvate. Reîncărcați pagina fără să le salvați?'))
      expect(reload).not.toHaveBeenCalled()
      confirm.mockReturnValueOnce(true)
      act(() => claims.get('act:reload')!())
      await waitFor(() => expect(reload).toHaveBeenCalledTimes(1))
    })

    it('прикус и зубы на вкладке Odontogramă — «Reîncarcă» называет оба', async () => {
      shell.on = true
      serve()
      post.mockImplementation(() => Promise.reject(new Error('предпросмотр в этой проверке не нужен')))
      open('/admin/patient/5?tab=odonto')
      await settled()
      await odoReady()
      fireEvent.change(await screen.findByLabelText('Overjet (mm)'), { target: { value: '4' } })
      fireEvent.click(document.querySelector('#odo .tooth-btn[data-n="11"]') as HTMLElement)
      const insp = document.querySelector('.insp') as HTMLElement
      fireEvent.click(within(insp).getByRole('tab', { name: /^Notițe/ }))
      fireEvent.change(within(insp).getByLabelText('Notiță (opțional)'), { target: { value: 'ciornă' } })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
      await waitFor(() => expect(claims.has('act:reload')).toBe(true))
      act(() => claims.get('act:reload')!())
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith('Ocluzia are modificări nesalvate. '
        + 'Dintele 11 are modificări nesalvate în formula dentară. Reîncărcați pagina fără să le salvați?'))
    })
  })

  describe('печатные листы — документ, не экран', () => {
    /** Щелчок по ссылке листа; что сделал обработчик фиши — по `defaultPrevented`
     *  (слушатель окна идёт после React и гасит переход документа в jsdom). */
    const clickSheet = (a: Element) => {
      let prevented = false
      const seen = (e: Event) => { prevented = e.defaultPrevented; e.preventDefault() }
      window.addEventListener('click', seen)
      fireEvent.click(a)
      window.removeEventListener('click', seen)
      return prevented
    }
    const fisa = () => screen.getAllByText('Fișa 043/e')[0]!.closest('a') as HTMLAnchorElement

    it('без несохранённого — лист открывается как прежде', async () => {
      serve()
      open('/admin/patient/5')
      await settled()
      const confirm = vi.spyOn(window, 'confirm')
      expect(clickSheet(fisa())).toBe(false)
      expect(confirm).not.toHaveBeenCalled()
    })

    it('анамнез не записан: 043/e и анкета — сперва вопрос; отказ — на месте; согласие — лист', async () => {
      serve()
      open('/admin/patient/5?tab=date')
      await settled()
      fireEvent.click(screen.getByLabelText('Diabet zaharat'))
      const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
      const Q = 'Anamneza are modificări nesalvate. Pe foaie ajunge doar ce e salvat. Părăsiți fișa fără să le salvați?'
      expect(clickSheet(fisa())).toBe(true)
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(Q))
      expect(nav).not.toHaveBeenCalled()
      confirm.mockReturnValueOnce(true)
      const anketa = screen.getByText('Formular pentru pacient').closest('a') as HTMLAnchorElement
      expect(clickSheet(anketa)).toBe(true)
      await waitFor(() => expect(nav).toHaveBeenCalledWith(anketa.getAttribute('href')))
      expect(confirm).toHaveBeenCalledTimes(2)
      expect(unload()).toBe(false)     // согласились — браузер второй раз не спрашивает
    })

    it('лист пародонтограммы во вкладке — тот же вопрос фиши', async () => {
      serve()
      open('/admin/patient/5?tab=perio')
      await settled()
      await waitFor(() => expect(document.querySelector('.ptooth[data-tooth="46"] input[data-k="pd"][data-i="0"]')).toBeTruthy())
      fireEvent.change(document.querySelector('.ptooth[data-tooth="46"] input[data-k="pd"][data-i="0"]') as HTMLInputElement, { target: { value: '7' } })
      const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
      expect(clickSheet(screen.getByRole('link', { name: /Printează/ }))).toBe(true)
      await waitFor(() => expect(confirm).toHaveBeenLastCalledWith(
        'Parodontograma are modificări nesalvate. Pe foaie ajunge doar ce e salvat. Părăsiți fișa fără să le salvați?'))
      expect(confirm).toHaveBeenCalledTimes(1)
    })
  })
})
