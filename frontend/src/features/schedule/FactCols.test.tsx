import { createRef } from 'react'
import { cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ICONS } from '../../components/icons'
import { DashCanvas } from './DashCanvas'
import { ago } from './FactCols'
import { fitFacts } from './dashFx'
import type { DashBlock, DashCanvasModel } from './dash'
import type { VisitFacts } from './day'

/* Факты карточки дня ОДНОГО врача: строит сервер; канва рисует их, только когда их дали, ровно то, что дали,
   одним списком по важности, а не влезшее уходит в «+N». */

const DAY = '2026-09-23'

function appt(over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {})
  : Extract<DashBlock, { kind: 'appt' }> {
  return {
    kind: 'appt', id: 1, time: '09:00', min: 540, dur: 60, busy: true, movable: true,
    top: 0, height: 1, col: 0, of: 1, title: '09:00 · 60′ · Consultație · Pavel Moraru',
    name: 'Pavel Moraru', service: 'Consultație', phone: '069000000',
    status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual',
    comment: '', comment_cut: '', age: null,
    doctor: 'Dr. Ion', pid: 17, rec: false, call: '', callable: true, clickable: true,
    service_id: 'consult', service_edit: true,
    bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  }
}

const MODEL: DashCanvasModel = {
  date: DAY, empty: false, base_min: 9 * 60, tight: false,
  hours: [{ h: 9, label: '09:00', now: false }, { h: 10, label: '10:00', now: false },
    { h: 11, label: '11:00', now: false }],
  bands: { top: null, bottom: null },
  columns: [{
    key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: '', off: false,
    hue: 'var(--teal)', photo: '', initials: 'DI', count: 2, free: null,
    occupancy: null, title: '', cells: [true, true, true], relink: null,
    blocks: [appt(), appt({ id: 2, time: '10:30', min: 630, top: 1.5, height: 0.5,
      name: 'Ana Nouă', title: '10:30 · 30′ · Consultație · Ana Nouă' })],
  }],
}

/* Pavel: пять рисков (сервер уже свёл дубли), план с «în lucru», четвёртый визит, два ранних (один — прошлого
   года), следующая запись. Ana: новая, анамнез не собран, плана и следующей записи нет. */
const PAVEL: VisitFacts = {
  nth: 4, anam: true, denies: null,
  last: [{ date: '2026-08-12', what: 'Extracție 46' }, { date: '2026-06-30', what: 'Radiografie dentară' },
    { date: '2025-12-15', what: 'Consultație' }],
  next: { date: '2026-10-07', time: '10:00', what: 'Implant' },
  risks: [
    { tone: 'orange', icon: 'sos', text: 'Alergie: penicilină', title: 'Alergie: penicilină' },
    { tone: 'orange', icon: 'pill', text: 'Anticoagulant: Xarelto 20 mg', title: 'Anticoagulant: Xarelto 20 mg' },
    { tone: 'amber', icon: 'sos', text: 'latex', title: 'Alergii: latex' },
    { tone: 'amber', icon: 'pill', text: 'Concor 5 mg', title: 'Medicamente: Concor 5 mg' },
    { tone: 'amber', icon: '', text: 'Boli cardiovasculare', title: 'Boli cardiovasculare / hipertensiune' },
  ],
  plan: [{ tooth: 46, proc: 'Implant', work: true }, { tooth: 45, proc: 'Obturație compozit', work: false },
    { tooth: 44, proc: 'Obturație compozit', work: false }],
  docs: [], noshow: [], late_cancel: [], lab: [],
}
const ANA: VisitFacts = { nth: 1, last: [], next: null, anam: false, denies: null, risks: [], plan: [], docs: [], noshow: [], late_cancel: [], lab: [] }
/* Maria: анамнез собран, заявила, что ничем из списка не болеет —
   третье состояние колонки, дата опроса из данных сервера. */
const MARIA: VisitFacts = { nth: 2, last: [{ date: '2025-11-03', what: 'Consultație' }], next: null, anam: true,
  denies: '2025-11-03', risks: [], plan: [], docs: [], noshow: [], late_cancel: [], lab: [] }

const withBlocks = (blocks: DashBlock[]): DashCanvasModel =>
  ({ ...MODEL, columns: [{ ...MODEL.columns[0]!, blocks }] })

const rail = createRef<HTMLDivElement>()
const show = (facts?: Record<string, VisitFacts>, model: DashCanvasModel = MODEL, onCard = vi.fn()) =>
  render(<DashCanvas model={model} rail={rail} waitTick={0} lineTick={0}
    onCard={onCard} onSlot={vi.fn()} onNote={vi.fn()}
    drag={null} hover="" onDrag={vi.fn()} onHover={vi.fn()} onDrop={vi.fn()}
    fresh={new Set()} facts={facts} />)

const blk = (id: number) => document.querySelector(`[data-appt="${id}"]`) as HTMLElement
const flow = (id: number) => blk(id).querySelector<HTMLElement>('.vf .vf-col')!
const strip = (id: number, line: 'b' | 'small') => blk(id).querySelector<HTMLElement>(`:scope > ${line} > .vf-sl`)!
const rows = (el: Element) => Array.from(el.children).filter((c) => !c.classList.contains('vf-more'))
const texts = (el: Element, q: string) =>
  Array.from(el.querySelectorAll(q)).map((e) => e.textContent?.trim())

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('день врача: факты карточки', () => {
  it('без фактов (главная, «Toți medicii») карточка прежняя: ни списка, ни полосы, ни обёртки имени', () => {
    show()
    expect(document.querySelector('.vf, .vf-sl, .vf-nm')).toBeNull()
    expect(blk(1).className).toBe('gappt')
    expect(blk(1).querySelector('b')!.textContent).toBe('Pavel Moraru')
  })

  it('с фактами — один список у визита, о котором они есть; у прочих — ничего', () => {
    show({ 1: PAVEL })
    expect(blk(1).classList.contains('has-vf')).toBe(true)
    expect(blk(1).querySelectorAll('.vf .vf-col')).toHaveLength(1)
    expect(blk(2).querySelector('.vf, .vf-sl')).toBeNull()
    expect(blk(2).classList.contains('has-vf')).toBe(false)
  })

  it('порядок по важности: предупреждения, план, визиты, следующая запись, комментарий, телефон, ранние визиты', () => {
    show({ 1: PAVEL }, withBlocks([appt({ comment: 'Vine cu fiica', comment_cut: 'Vine cu fiica' })]))
    expect(rows(flow(1)).map((c) => c.textContent)).toEqual([
      ...PAVEL.risks.map((r) => r.text), '46Implant', '4544Obturație compozit',
      'vizita a 4-a', 'ultima 12.08 · acum 6 săpt.', 'Extracție 46', 'următoarea 07.10 10:00 · Implant',
      'Vine cu fiica', '069000000', '30.06 · Radiografie dentară', '15.12.2025 · Consultație'])
    /* комментарий целиком — в подсказке строки, «+N» возьмёт его */
    expect(flow(1).querySelector('.vf-lo')!.getAttribute('title')).toBe('Vine cu fiica')
  })

  it('риски — ровно список сервера, по порядку: сведение без дублей — его, второго здесь нет', () => {
    show({ 1: PAVEL })
    expect(texts(flow(1), '.vf-chip')).toEqual(PAVEL.risks.map((r) => r.text))
    expect(Array.from(flow(1).querySelectorAll('.vf-chip')).map((e) => e.className))
      .toEqual(['vf-chip orange', 'vf-chip orange', 'vf-chip amber', 'vf-chip amber', 'vf-chip amber'])
    /* подсказка называет поле анамнеза; у галочки значка нет */
    expect(flow(1).querySelectorAll('.vf-chip')[2]!.getAttribute('title')).toBe('Alergii: latex')
    expect(flow(1).querySelectorAll('.vf-chip')[4]!.querySelector('svg')).toBeNull()
  })

  it('план — по процедуре, номера зубов значками; «în lucru» залит', () => {
    show({ 1: PAVEL })
    expect(texts(flow(1), '.vf-proc')).toEqual(['Implant', 'Obturație compozit'])
    expect(texts(flow(1), '.vf-tn')).toEqual(['46', '45', '44'])
    expect(Array.from(flow(1).querySelectorAll('.vf-tn.work')).map((e) => e.textContent)).toEqual(['46'])
  })

  it('визиты: какой по счёту и прошлый с давностью от ДНЯ ЭКРАНА; денег нет', () => {
    show({ 1: PAVEL })
    /* `12.08` → `23.09`: 42 дня, шесть недель — от дня экрана, не от часов */
    expect(texts(flow(1), '.vf-nth, .vf-last:not(.vf-lo):not(.vf-nx)'))
      .toEqual(['vizita a 4-a', 'ultima 12.08 · acum 6 săpt.', 'Extracție 46'])
    /* деньги врачу на этом экране не нужны */
    expect(blk(1).textContent).not.toMatch(/Datorie|Avans|MDL/)
  })

  it('новый пациент без анамнеза: «Pacient nou», серое «Anamneză necompletată»', () => {
    show({ 2: ANA })
    expect(texts(flow(2), '.vf-chip.grey')).toEqual(['Anamneză necompletată'])
    expect(texts(flow(2), '.vf-muted')).toEqual(['fără plan activ', 'fără programare următoare'])
    expect(texts(flow(2), '.vf-chip.green')).toEqual(['Pacient nou'])
    expect(flow(2).querySelector('.vf-last:not(.vf-lo)')).toBeNull()
  })

  it('собранный анамнез без рисков — «fără riscuri», без серой метки', () => {
    show({ 2: { ...ANA, anam: true } })
    expect(texts(flow(2), '.vf-muted')).toEqual(['fără riscuri', 'fără plan activ', 'fără programare următoare'])
    expect(flow(2).querySelector('.vf-chip.grey')).toBeNull()
  })

  it('заявил, что здоров, рисков нет — серое «Neagă afecțiunile din chestionar» и дата опроса с годом; ни «fără riscuri», ни «necompletată»', () => {
    show({ 2: MARIA })
    expect(texts(flow(2), '.vf-chip.grey')).toEqual(['Neagă afecțiunile din chestionar'])
    expect(texts(flow(2), '.vf-muted')).toEqual(['completat 03.11.2025', 'fără plan activ', 'fără programare următoare'])
    expect(flow(2).textContent).not.toMatch(/fără riscuri|necompletată/)
    /* подсказка несёт слово и дату целиком — в «+N» уходит она */
    expect(flow(2).querySelector('.vf-chip.grey')!.getAttribute('title'))
      .toBe('Neagă afecțiunile din chestionar · completat 03.11.2025')
  })

  it('заявил, что здоров, но свободное поле дало риск — видны риски, слова «neagă» нет', () => {
    show({ 2: { ...MARIA, risks: [{ tone: 'amber', icon: 'sos', text: 'penicilină', title: 'Alergii: penicilină' }] } })
    expect(texts(flow(2), '.vf-chip:not(.green)')).toEqual(['penicilină'])
    expect(flow(2).textContent).not.toMatch(/Neagă|completat/)
  })

  it('следующая запись — дата, час и услуга значком календаря; полная строка — в подсказке', () => {
    show({ 1: PAVEL })
    const nx = flow(1).querySelector('.vf-nx')!
    expect(nx.textContent).toBe('următoarea 07.10 10:00 · Implant')
    expect(nx.querySelector('svg')).not.toBeNull()
    expect(nx.getAttribute('title')).toBe('următoarea 07.10 10:00 · Implant')
  })

  it('следующая запись другого года — с годом; без услуги — без точки', () => {
    show({ 1: { ...PAVEL, next: { date: '2027-01-15', time: '11:00', what: '' } } })
    expect(flow(1).querySelector('.vf-nx')!.textContent).toBe('următoarea 15.01.2027 11:00')
  })

  it('без следующей записи — серое «fără programare următoare», не пусто', () => {
    show({ 1: { ...PAVEL, next: null } })
    const nx = flow(1).querySelector('.vf-nx')!
    expect(nx.className).toBe('vf-muted vf-nx')
    expect(nx.textContent).toBe('fără programare următoare')
  })

  it('ранние визиты — до «ultima», последними, низкой строкой (в одну строку прячутся, как телефон)', () => {
    show({ 1: PAVEL })
    const early = Array.from(flow(1).querySelectorAll('.vf-early'))
    expect(early.map((e) => e.textContent)).toEqual(['30.06 · Radiografie dentară', '15.12.2025 · Consultație'])
    expect(early.every((e) => e.classList.contains('vf-lo'))).toBe(true)
    expect(rows(flow(1)).slice(-2)).toEqual(early)
    expect(early[0]!.getAttribute('title')).toBe('30.06 · Radiografie dentară')
  })

  it('один прошлый визит — ранних нет; «ultima» и «что было» — с первого', () => {
    show({ 2: MARIA })
    expect(flow(2).querySelector('.vf-early')).toBeNull()
    expect(texts(flow(2), '.vf-last:not(.vf-lo)')).toEqual(['ultima 03.11.2025 · acum 11 luni', 'Consultație'])
  })
})

/* Бланки без подписи: правило — сервера (`core/forms.marks`, то же у вкладки «Documente»), экран рисует, что дали. */
const DOCS: VisitFacts['docs'] = [
  { key: 'acord195', state: 'none', sign: true },
  { key: 'acord_plan', state: 'stale', sign: false },
]
const pen = (id: number) => blk(id).querySelector<HTMLAnchorElement>(':scope > b > .vf-pen')

describe('день врача: бланки без подписи', () => {
  it('строка на бланк — сразу после предупреждений, до плана; слова состояния — как во вкладке «Documente»', () => {
    show({ 1: { ...PAVEL, docs: DOCS } })
    expect(rows(flow(1)).map((c) => c.textContent).slice(PAVEL.risks.length, PAVEL.risks.length + 3))
      .toEqual(['Acord 195 · nesemnat', 'Acord plan · plan modificat după semnare', '46Implant'])
  })

  it('строка ведёт в фишу на свой бланк; щелчок по ней окно визита не открывает, блок за ней не тащится', () => {
    const onCard = vi.fn()
    show({ 1: { ...PAVEL, docs: DOCS } }, MODEL, onCard)
    const links = Array.from(flow(1).querySelectorAll<HTMLAnchorElement>('a.vf-doc'))
    expect(links.map((a) => a.getAttribute('href')))
      .toEqual(['/admin/patient/17?tab=docs&form=acord195', '/admin/patient/17?tab=docs&form=acord_plan'])
    expect(links.map((a) => a.getAttribute('draggable'))).toEqual(['false', 'false'])
    links[0]!.addEventListener('click', (e) => e.preventDefault())
    fireEvent.click(links[0]!)
    expect(onCard).not.toHaveBeenCalled()
  })

  it('лист с ручкой — сразу после имени: один бланк ведёт на него, два — во вкладку; подсказка называет бланки', () => {
    const onCard = vi.fn()
    /* лист — из блока: сервер кладёт те же `docs` и в блок, и в факты */
    const model = withBlocks([appt({ docs: DOCS }), appt({ id: 2, time: '10:30', min: 630, top: 1.5, height: 0.5,
      name: 'Ana Nouă', title: '10:30 · 30′ · Consultație · Ana Nouă', docs: [DOCS[0]!] })])
    show({ 1: { ...PAVEL, docs: DOCS }, 2: { ...ANA, docs: [DOCS[0]!] } }, model, onCard)
    expect(blk(1).querySelector(':scope > b > .vf-nm')!.nextElementSibling).toBe(pen(1))
    expect([pen(1)!.getAttribute('href'), pen(1)!.title])
      .toEqual(['/admin/patient/17?tab=docs', 'De semnat: Acord 195, Acord plan — deschide Documente'])
    expect([pen(2)!.getAttribute('href'), pen(2)!.getAttribute('aria-label')])
      .toEqual(['/admin/patient/17?tab=docs&form=acord195', 'De semnat: Acord 195 — semnează pe ecran'])
    expect([blk(1).classList.contains('has-pen'), pen(1)!.getAttribute('draggable')]).toEqual([true, 'false'])
    /* переход документа jsdom не умеет: проверяется только, что щелчок не всплыл к блоку */
    pen(1)!.addEventListener('click', (e) => e.preventDefault())
    fireEvent.click(pen(1)!)
    expect(onCard).not.toHaveBeenCalled()
  })

  it('значок у бланков один — в строке имени, в потоке и в полосе; строки листа — первым контуром', () => {
    const drawn = (e: Element | null | undefined) => e?.querySelector('svg')?.innerHTML
    const want = document.createElement('div')
    want.innerHTML = `<svg>${ICONS['doc-pen']}</svg>`
    show({ 1: { ...PAVEL, docs: DOCS } }, withBlocks([appt({ docs: DOCS })]))
    const all = [pen(1), ...blk(1).querySelectorAll('.vf-doc, .vf-dsl')].map(drawn)
    expect(all.length).toBeGreaterThan(2)
    expect(new Set(all)).toEqual(new Set([want.firstElementChild!.innerHTML]))
    /* app.css прячет первый контур на мелкой карточке: там обязаны быть строки, а не лист и не ручка */
    expect(want.querySelector('path')!.getAttribute('d')).toMatch(/^(M[\d.]+ [\d.]+h[\d.]+)+$/)
  })

  it('всё подписано — ни листа, ни строк, ни «De semnat»', () => {
    show({ 1: PAVEL })
    expect(blk(1).querySelector('.vf-pen, .vf-doc, .vf-dsl')).toBeNull()
    expect(blk(1).classList.contains('has-pen')).toBe(false)
  })

  it('полоса: одна «De semnat: …» первой в строке услуги, без слова состояния', () => {
    show({ 1: { ...PAVEL, docs: DOCS } })
    expect(rows(strip(1, 'small'))[0]!.textContent).toBe('De semnat: Acord 195, Acord plan')
    expect(strip(1, 'small').querySelector('a')).toBeNull()
  })
})

/* окно и отмены отсеял сервер: экран только называет, даты — от дня экрана DAY */
const NOSHOW = ['2026-09-02', '2026-07-15', '2025-12-20']
const ns = (el: Element) => el.querySelector<HTMLElement>('.vf-ns')

describe('день врача: неявки за 12 месяцев', () => {
  it('нет неявок — строки нет ни в потоке, ни в полосе', () => {
    show({ 1: PAVEL, 2: ANA })
    expect(document.querySelector('.vf-ns')).toBeNull()
  })

  it('число румынской формой, значок неявки, тон предупреждения; даты — в подсказке, другой год — с годом', () => {
    show({ 1: { ...PAVEL, noshow: NOSHOW.slice(0, 1) }, 2: { ...ANA, noshow: NOSHOW } })
    expect([ns(flow(1))!.textContent, ns(flow(1))!.title])
      .toEqual(['1 neprezentare în 12 luni', '1 neprezentare în 12 luni · Nu a venit: 02.09'])
    expect([ns(flow(2))!.textContent, ns(flow(2))!.title])
      .toEqual(['3 neprezentări în 12 luni', '3 neprezentări în 12 luni · Nu a venit: 02.09, 15.07, 20.12.2025'])
    expect(ns(flow(1))!.className).toBe('vf-chip amber vf-ns')
    expect(ns(flow(1))!.querySelector('path')!.getAttribute('d')).toBe(/d='([^']+)'/.exec(ICONS.ban)![1])
  })

  it('двадцать и больше — с «de»', () => {
    show({ 1: { ...PAVEL, noshow: Array<string>(20).fill('2026-09-02') } })
    expect(ns(flow(1))!.textContent).toBe('20 de neprezentări în 12 luni')
  })

  it('место — сразу после рисков, до серого состояния анамнеза и бланков', () => {
    show({ 1: { ...PAVEL, noshow: NOSHOW, docs: DOCS }, 2: { ...ANA, noshow: NOSHOW } })
    expect(rows(flow(1)).map((c) => c.textContent).slice(PAVEL.risks.length - 1, PAVEL.risks.length + 2))
      .toEqual(['Boli cardiovasculare', '3 neprezentări în 12 luni', 'Acord 195 · nesemnat'])
    expect(rows(flow(2)).map((c) => c.textContent).slice(0, 2))
      .toEqual(['3 neprezentări în 12 luni', 'Anamneză necompletată'])
  })

  it('ни одного визита, одни неявки — и «Pacient nou», и строка неявок: визитом неявка не считается', () => {
    show({ 2: { ...ANA, noshow: NOSHOW.slice(0, 2) } })
    expect([texts(flow(2), '.vf-chip.green'), ns(flow(2))!.textContent])
      .toEqual([['Pacient nou'], '2 neprezentări în 12 luni'])
  })

  it('полоса: в строке имени коротко, без «în 12 luni»; строка имени есть и без рисков', () => {
    show({ 1: { ...PAVEL, anam: true, risks: [], denies: null, noshow: NOSHOW.slice(0, 2) } })
    expect(rows(strip(1, 'b')).map((c) => c.textContent)).toEqual(['2 neprezentări'])
    expect(ns(strip(1, 'b'))!.title).toBe('2 neprezentări în 12 luni · Nu a venit: 02.09, 15.07')
    expect(strip(1, 'small').querySelector('.vf-ns')).toBeNull()
  })
})

/* «поздняя» и «чья» решил сервер (меньше суток, отменил пациент); экран только называет, даты — от дня DAY */
const LATE = ['2026-08-30', '2025-11-04']
const lc = (el: Element) => el.querySelector<HTMLElement>('.vf-lc')

describe('день врача: поздние отмены за 12 месяцев', () => {
  it('нет поздних отмен — строки нет ни в потоке, ни в полосе', () => {
    show({ 1: { ...PAVEL, noshow: NOSHOW }, 2: ANA })
    expect(document.querySelector('.vf-lc')).toBeNull()
  })

  it('число румынской формой, песочные часы, тон предупреждения; кто и за сколько — в подсказке, другой год — с годом', () => {
    show({ 1: { ...PAVEL, late_cancel: LATE.slice(0, 1) }, 2: { ...ANA, late_cancel: LATE } })
    expect([lc(flow(1))!.textContent, lc(flow(1))!.title]).toEqual(['1 anulare târzie în 12 luni',
      '1 anulare târzie în 12 luni · Anulate de pacient cu mai puțin de 24 de ore înainte: 30.08'])
    expect([lc(flow(2))!.textContent, lc(flow(2))!.title]).toEqual(['2 anulări târzii în 12 luni',
      '2 anulări târzii în 12 luni · Anulate de pacient cu mai puțin de 24 de ore înainte: 30.08, 04.11.2025'])
    expect(lc(flow(1))!.className).toBe('vf-chip amber vf-lc')
    expect(lc(flow(1))!.querySelector('path')!.getAttribute('d')).toBe(/d='([^']+)'/.exec(ICONS.hourglass)![1])
  })

  it('двадцать и больше — с «de»', () => {
    show({ 1: { ...PAVEL, late_cancel: Array<string>(20).fill('2026-08-30') } })
    expect(lc(flow(1))!.textContent).toBe('20 de anulări târzii în 12 luni')
  })

  it('место — сразу после неявок, до лаборатории и серого состояния анамнеза', () => {
    show({ 2: { ...ANA, noshow: NOSHOW.slice(0, 1), late_cancel: LATE.slice(0, 1),
      lab: [{ nr: 33, state: 'neprimita', due: null, work: '', lab: '' }] } })
    expect(rows(flow(2)).map((c) => c.textContent).slice(0, 4)).toEqual(['1 neprezentare în 12 luni',
      '1 anulare târzie în 12 luni', 'Laborator: neprimită', 'Anamneză necompletată'])
  })

  it('полоса: в строке имени коротко, без «în 12 luni»; строка имени есть и с одними поздними отменами', () => {
    show({ 1: { ...PAVEL, anam: true, risks: [], denies: null, late_cancel: LATE.slice(0, 1) } })
    expect(rows(strip(1, 'b')).map((c) => c.textContent)).toEqual(['1 anulare târzie'])
    expect(lc(strip(1, 'b'))!.title)
      .toBe('1 anulare târzie în 12 luni · Anulate de pacient cu mai puțin de 24 de ore înainte: 30.08')
    expect(strip(1, 'small').querySelector('.vf-lc')).toBeNull()
  })
})

/* статус и порядок решил сервер (срок первым, без срока — последним); экран только называет, даты — от дня DAY */
const LAB: VisitFacts['lab'] = [
  { nr: 31, state: 'neprimita', due: '2025-12-20', work: 'Coroană zirconiu', lab: 'Dental Lab Prim' },
  { nr: 30, state: 'gata', due: '2026-09-15', work: 'Gutieră', lab: 'Dental Lab Prim' },
  { nr: 32, state: 'vine', due: '2026-10-02', work: 'Proteză', lab: 'Lab Nord' },
  { nr: 33, state: 'neprimita', due: null, work: '', lab: '' },
]
const labs = (el: Element) => Array.from(el.querySelectorAll<HTMLElement>('.vf-lab'))

describe('день врача: работа лаборатории не в клинике', () => {
  it('заказов нет — строки нет ни в потоке, ни в полосе', () => {
    show({ 1: PAVEL, 2: ANA })
    expect(document.querySelector('.vf-lab')).toBeNull()
  })

  it('строка на заказ: три слова, срок у «neprimită», другой год — с годом; подсказка — номер, работа, лаборатория', () => {
    show({ 1: { ...PAVEL, lab: LAB } })
    expect(labs(flow(1)).map((c) => [c.textContent, c.title])).toEqual([
      ['Laborator: neprimită · termen 20.12.2025',
        'Laborator: neprimită · termen 20.12.2025 · Comanda nr. 31 · Coroană zirconiu · Dental Lab Prim'],
      ['Laborator: gata, de ridicat', 'Laborator: gata, de ridicat · Comanda nr. 30 · Gutieră · Dental Lab Prim'],
      ['Laborator: vine abia pe 02.10', 'Laborator: vine abia pe 02.10 · Comanda nr. 32 · Proteză · Lab Nord'],
      ['Laborator: neprimită', 'Laborator: neprimită · Comanda nr. 33'],
    ])
  })

  it('тон предупреждения на мягкой заливке и значок колбы, как у лаборатории в меню', () => {
    show({ 1: { ...PAVEL, lab: LAB.slice(0, 1) } })
    const row = labs(flow(1))[0]!
    expect(row.className).toBe('vf-chip amber vf-lab')
    expect(row.querySelector('path')!.getAttribute('d')).toBe(/d='([^']+)'/.exec(ICONS.flask)![1])
  })

  it('место — последним в предупреждениях: после неявок, до серого состояния анамнеза и бланков', () => {
    show({ 1: { ...PAVEL, noshow: NOSHOW, docs: DOCS, lab: LAB.slice(1, 2) }, 2: { ...ANA, lab: LAB.slice(1, 2) } })
    expect(rows(flow(1)).map((c) => c.textContent).slice(PAVEL.risks.length, PAVEL.risks.length + 3))
      .toEqual(['3 neprezentări în 12 luni', 'Laborator: gata, de ridicat', 'Acord 195 · nesemnat'])
    expect(rows(flow(2)).map((c) => c.textContent).slice(0, 2))
      .toEqual(['Laborator: gata, de ridicat', 'Anamneză necompletată'])
  })

  it('полоса: в строке имени, срок «neprimită» — только в подсказке; строка имени есть и без рисков', () => {
    show({ 1: { ...PAVEL, anam: true, risks: [], denies: null, lab: LAB } })
    expect(rows(strip(1, 'b')).map((c) => c.textContent)).toEqual(['Laborator: neprimită',
      'Laborator: gata, de ridicat', 'Laborator: vine abia pe 02.10', 'Laborator: neprimită'])
    expect(labs(strip(1, 'b'))[0]!.title)
      .toBe('Laborator: neprimită · termen 20.12.2025 · Comanda nr. 31 · Coroană zirconiu · Dental Lab Prim')
    expect(strip(1, 'small').querySelector('.vf-lab')).toBeNull()
  })
})

describe('полоса узкой карточки: факты в строках имени и услуги', () => {
  it('имя и услуга — своим узлом; в строке имени риски, в строке услуги план, визиты и запись', () => {
    show({ 1: PAVEL })
    const b = blk(1).querySelector(':scope > b')!
    expect(b.querySelector(':scope > .vf-nm')!.textContent).toBe('Pavel Moraru')
    expect(texts(strip(1, 'b'), '.vf-chip')).toEqual(PAVEL.risks.map((r) => r.text))
    expect(blk(1).querySelector(':scope > small > .vf-nm')!.textContent).toBe('09:00 · 60′ · Consultație')
    expect(rows(strip(1, 'small')).map((c) => c.textContent)).toEqual(['46Implant', '4544Obturație compozit',
      'vizita a 4-a', 'ultima 12.08 · acum 6 săpt.', 'următoarea 07.10 10:00', '069000000'])
    /* ранних визитов в полосе нет; услуга следующей записи — только в подсказке */
    expect(strip(1, 'small').querySelector('.vf-early')).toBeNull()
    expect(strip(1, 'small').querySelector('.vf-nx')!.getAttribute('title')).toBe('următoarea 07.10 10:00 · Implant')
  })

  it('в полосе нет строк-пояснений: ни даты опроса, ни «fără riscuri», ни «fără plan activ», ни «fără programare»', () => {
    show({ 1: { ...MARIA, anam: true }, 2: { ...ANA, anam: true } })
    expect(rows(strip(1, 'b')).map((c) => c.textContent)).toEqual(['Neagă afecțiunile din chestionar'])
    expect(blk(2).querySelector(':scope > b > .vf-sl')).toBeNull()
    expect(rows(strip(2, 'small')).map((c) => c.textContent)).toEqual(['Pacient nou', '069000000'])
  })
})

describe('«+N»: не влезшее не режется, а называется числом', () => {
  /* jsdom геометрию не считает: высота списка подставлена — 49px (блок часа на полу), строка 16px; полоса —
     ширина 100px, строка 40px; не влезло то, что не спрятано `vf-cut`. */
  const seen = (el: HTMLElement) => rows(el).filter((c) => !c.classList.contains('vf-cut')).length
  const stub = (height = 49) => {
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-col') ? seen(this) * 16 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-col') ? height : 0
    })
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? seen(this) * 40 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? 100 : 0
    })
  }

  it('список на три строки: видно три первых и «+N» с полным текстом спрятанного', () => {
    stub()
    show({ 1: PAVEL })
    const cut = rows(flow(1)).map((c) => c.classList.contains('vf-cut'))
    expect(cut.slice(0, 3)).toEqual([false, false, false])
    expect(cut.slice(3).every(Boolean)).toBe(true)
    const more = flow(1).querySelector('.vf-more')!
    expect(more.className).toBe('vf-more on')
    expect(more.textContent).toBe(`+${cut.length - 3}`)
    /* подсказка — полный текст спрятанного, как у поля анамнеза */
    expect(more.getAttribute('title')!.split('\n').slice(0, 2))
      .toEqual(['Medicamente: Concor 5 mg', 'Boli cardiovasculare / hipertensiune'])
  })

  it('полоса меряется по ширине: две строки и «+N»', () => {
    stub()
    show({ 1: PAVEL })
    const s = strip(1, 'b')
    expect(seen(s)).toBe(2)
    expect(s.querySelector('.vf-more')!.textContent).toBe('+3')
  })

  it('влезло — «+N» нет, ничего не спрятано', () => {
    stub(64)
    show({ 2: { ...ANA, anam: true } }, withBlocks([appt({ id: 2, phone: '' })]))
    expect(rows(flow(2))).toHaveLength(4)
    expect(flow(2).querySelector('.vf-cut')).toBeNull()
    expect(flow(2).querySelector('.vf-more')!.className).toBe('vf-more')
  })

  it('первая строка остаётся всегда: не влезла и одна — сжимается многоточием', () => {
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-col') ? 999 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-col') ? 10 : 0
    })
    show({ 1: PAVEL })
    const first = rows(flow(1))[0]!
    expect(first.classList.contains('vf-cut')).toBe(false)
    expect(first.classList.contains('vf-shrink')).toBe(true)
    expect(flow(1).querySelector('.vf-more')!.textContent).toBe(`+${rows(flow(1)).length - 1}`)
  })

  it('полоса без места для первой строки несёт одно «+N» со всеми строками: предупреждение не пропадает', () => {
    /* влезает только «+N»: ширина полосы — по видимым строкам */
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? rows(this).filter((r) => !r.classList.contains('vf-cut')).length * 40 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? 30 : 10
    })
    show({ 1: PAVEL })
    const name = strip(1, 'b')
    expect(name.classList.contains('vf-off')).toBe(false)
    expect(rows(name).every((r) => r.classList.contains('vf-cut'))).toBe(true)
    expect(name.querySelector('.vf-more')!.textContent).toBe(`+${rows(name).length}`)
    expect(name.querySelector('.vf-more')!.getAttribute('title')).toContain('Alergie: penicilină')
  })

  it('не влез и «+N» — полоса уходит целиком; поток это не трогает', () => {
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? 999 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('vf-sl') ? 10 : 0
    })
    show({ 1: PAVEL })
    expect(strip(1, 'b').classList.contains('vf-off')).toBe(true)
    expect(flow(1).classList.contains('vf-off')).toBe(false)
  })

  it('без рисков и пояснений строки имени полосы нет: пустая оставила бы черту за именем', () => {
    show({ 1: { ...PAVEL, anam: true, risks: [], denies: null } })
    expect(blk(1).querySelector(':scope > b > .vf-sl')).toBeNull()
    expect(strip(1, 'small')).not.toBeNull()
  })

  it('перемер с нуля: на новой модели прежние «+N», спрятанное и сжатое сняты', () => {
    stub()
    show({ 1: PAVEL })
    const a = blk(1)
    vi.restoreAllMocks()
    fitFacts(a)
    expect(a.querySelector('.vf-cut, .vf-shrink, .vf-off')).toBeNull()
    expect(a.querySelector('.vf-more.on')).toBeNull()
  })
})

describe('давность прошлого визита словами', () => {
  it('дни, недели, месяцы, годы — с румынским числом', () => {
    expect([0, 1, 5, 13, 14, 42, 59, 60, 75, 364, 365, 800, 7400].map(ago)).toEqual([
      'azi', 'ieri', 'acum 5 zile', 'acum 13 zile', 'acum 2 săpt.', 'acum 6 săpt.',
      'acum 8 săpt.', 'acum 2 luni', 'acum 3 luni', 'acum 12 luni', 'acum un an',
      'acum 2 ani', 'acum 20 de ani'])
  })
})
