import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../types/api'
import { CardDialog } from './CardDialog'
import type { DayForm, StatusAction, VisitCardView } from './day'
import { copyText, type NextAsk, type NextBooked, type NextModel, type NextPlace, type WaHint, type WaText } from './next'
import { NextVisit } from './NextVisit'

/* Окно визита: блок следующего визита у завершённой записи и чип «Copiază
   pentru WhatsApp» у будущей.
   Кому блок и кнопка, дни-цели, место и текст решает СЕРВЕР: окно спрашивает
   их при открытии (`…/next`, `…/next/place`, `…/wa`) и только раскладывает. */

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() } }
})

const REOPEN: StatusAction = { to: 'confirmed', cls: 'b-reopen', label: 'Redeschide', confirm: '' }
const LIVE: StatusAction[] = [
  { to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
  { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' },
]

const MODEL: NextModel = {
  doctor: { dk: 'd2', name: 'Dr. Elena Rusu' }, dur: 45, service: 'consult',
  person: { id: 7, name: 'Ana Popescu', phone: '069112233', year: '1992', file_no: '', last: '28.11.2026' },
  targets: [{ weeks: 1, date: '2026-12-05', label: 'sâ 05.12' }, { weeks: 2, date: '2026-12-12', label: 'sâ 12.12' },
    { weeks: 4, date: '2026-12-26', label: 'sâ 26.12' }],
  booked: null, blocked: null,
}
const BOOKED: NextBooked = { id: 31, date: '2026-12-10', when: 'joi, 10 decembrie 2026, 10:00',
  doctor: 'Dr. Elena Rusu', mine: true }
const PLACE: NextPlace = {
  date: '2026-12-12', time: '10:00', found: true, shifted: false,
  note: [{ t: 'Următoarea vizită, peste 2 săptămâni după cea din 28.11.2026. ', b: false },
    { t: 'sâmbătă, 12 decembrie', b: true }, { t: ' — primul loc liber la Dr. Elena Rusu: ', b: false },
    { t: '10:00', b: true }, { t: ' (09:00 este ocupat).', b: false }],
}
const WA: WaText = {
  text: 'Bună ziua! Vă așteptăm la Clinica Zâmbet Dent joi, 10 decembrie, la ora 14:30.\nAdresa: str. Ștefan cel Mare 12\nTelefon: +373 79 123 456',
  lang: 'ro',
}

const reply = <T,>(data: T) => ({ data, code: '', text: '', tone: 'ok' as const })
const refusal = (text: string) => new ApiError({ kind: 'conflict', code: 'next_off', text }, text)

/** Сеть по адресам: чего в карте нет — отказ, как у сервера без такого визита. */
function net(map: Record<string, unknown>) {
  get.mockImplementation((path: string) => {
    const hit = Object.keys(map).find((k) => path.endsWith(k))
    if (!hit) return Promise.reject(refusal('nu'))
    const v = map[hit]
    return v instanceof Error ? Promise.reject(v) : Promise.resolve(reply(v))
  })
}
const asked = (tail: string) => get.mock.calls.filter(([p]) => String(p).endsWith(tail)).length

type Card = VisitCardView & WaHint

function card(over: Partial<Card> = {}): Card {
  return {
    time: '14:00', name: 'Ana Popescu', service: 'Consultație', doctor: 'Dr. Elena Rusu',
    phone: '069112233', age: 34, comment: '', status: 'done', pid: 7, rec: false,
    call: '', callable: false, service_id: 'consult', service_edit: false, dur: 45, ...over,
  }
}

const onClose = vi.fn()
const onNext = vi.fn<(ask: NextAsk) => void>()
const onJournal = vi.fn<(b: NextBooked) => void>()
const yes = async () => true

interface Opts {
  actions?: StatusAction[]
  note?: string
  onStatus?: (to: string) => Promise<boolean>
  next?: boolean
  wa?: boolean
  busy?: boolean
}

function node(c: Card, o: Opts = {}) {
  return (
    <CardDialog open id={1} card={c} actions={o.actions ?? [REOPEN]} note={o.note ?? ''}
      back="/admin/all" busy={o.busy ?? false} onClose={onClose} onComment={yes}
      onStatus={o.onStatus ?? yes} wa={o.wa ?? false}
      {...(o.next === false ? {} : { onNext, onJournal })} />
  )
}
const show = (c: Card, o: Opts = {}) => render(node(c, o))

const q = (sel: string) => document.querySelector(sel)
const texts = (sel: string) => Array.from(document.querySelectorAll(sel)).map((b) => b.textContent?.trim())
const btn = (word: string) => Array.from(document.querySelectorAll('dialog button'))
  .find((b) => b.textContent?.trim().startsWith(word)) as HTMLButtonElement | undefined
const block = () => q('dialog .dp-card-nx')
const chip = () => q('dialog .dp-card-wa') as HTMLButtonElement | null
const chipSays = () => chip()?.querySelector('span[aria-hidden="false"]')?.textContent?.trim()

beforeEach(() => { net({ '/next': MODEL, 'place?weeks=2': PLACE, '/wa': WA }) })
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  onClose.mockClear(); onNext.mockClear(); onJournal.mockClear(); get.mockReset(); vi.restoreAllMocks()
  Reflect.deleteProperty(navigator, 'clipboard')
  Reflect.deleteProperty(document, 'execCommand')
})

describe('окно визита: следующий визит (блок у завершённой записи)', () => {
  it('завершённый визит с пациентом: блок спрошен у сервера — врач и длительность в шапке, под кнопкой её день', async () => {
    show(card())
    /* место под блок занято, пока ответ в пути: окно не подрастает кадром позже */
    expect(block()?.getAttribute('aria-busy')).toBe('true')
    await waitFor(() => expect(q('dialog .dp-card-nx-h')).not.toBeNull())
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/next', expect.anything())
    expect(q('dialog .dp-card-nx-h')?.textContent).toBe('Următoarea vizită pesteDr. Elena Rusu, 45 min')
    expect(texts('dialog .dp-card-wk b')).toEqual(['1 săptămână', '2 săptămâni', '4 săptămâni', 'altă dată…'])
    expect(texts('dialog .dp-card-wk small')).toEqual(['sâ 05.12', 'sâ 12.12', 'sâ 26.12', 'alegeți ziua'])
    /* открыт уже завершённым — тот же блок, тихий, без зелёной строки */
    expect(block()?.classList.contains('plain')).toBe(true)
    expect(q('dialog .dp-card-done')).toBeNull()
    expect(block()?.getAttribute('aria-busy')).toBeNull()
  })

  it('«Finalizat» в окне: окно НЕ закрывается — зелёная строка и блок; прочий исход закрывает, отказ — нет', async () => {
    const onStatus = vi.fn(yes)
    const { rerender } = show(card({ status: 'confirmed' }), { actions: LIVE, onStatus })
    expect(block()).toBeNull()
    expect(asked('/next')).toBe(0)
    await act(async () => { fireEvent.click(btn('Finalizat')!) })
    expect(onStatus).toHaveBeenCalledWith('done', undefined)
    expect(onClose).not.toHaveBeenCalled()
    /* строки нет, пока статус не приехал: её показывает завершённая запись, а не нажатие */
    expect(q('dialog .dp-card-done')).toBeNull()
    rerender(node(card(), { actions: [REOPEN], onStatus }))
    await waitFor(() => expect(texts('dialog .dp-card-wk b')).toHaveLength(4))
    expect(q('dialog .dp-card-done')?.textContent?.trim()).toBe('Vizită finalizată.')
    expect(block()?.classList.contains('plain')).toBe(false)
    expect(texts('dialog .dp-card-next, dialog .dp-card-step')).toEqual(['Redeschide'])
    /* возврат закрывает окно */
    await act(async () => { fireEvent.click(btn('Redeschide')!) })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('«A venit» закрывает окно; отказ «Finalizat» оставляет его без зелёной строки', async () => {
    const { unmount } = show(card({ status: 'confirmed' }), { actions: LIVE })
    await act(async () => { fireEvent.click(btn('A venit')!) })
    expect(onClose).toHaveBeenCalledTimes(1)
    unmount()
    onClose.mockClear()
    const { rerender } = show(card({ status: 'confirmed' }), { actions: LIVE, onStatus: async () => false })
    await act(async () => { fireEvent.click(btn('Finalizat')!) })
    rerender(node(card({ status: 'confirmed' }), { actions: LIVE }))
    expect(onClose).not.toHaveBeenCalled()
    expect(q('dialog .dp-card-done')).toBeNull()
  })

  it('кнопка недели: место спрошено у сервера и отдано экрану вместе с данными блока', async () => {
    show(card())
    await waitFor(() => expect(btn('2 săptămâni')).toBeDefined())
    await act(async () => { fireEvent.click(btn('2 săptămâni')!) })
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/next/place?weeks=2')
    expect(onNext).toHaveBeenCalledWith({ id: 1, model: MODEL, place: PLACE })
  })

  it('«altă dată…» — тот же вопрос с нулём недель; отказ сервера — словом в блоке, окна записи нет', async () => {
    net({ '/next': MODEL, 'place?weeks=0': { ...PLACE, time: '', found: false },
      'place?weeks=1': refusal('Medicul acestei vizite nu mai primește programări') })
    show(card())
    await waitFor(() => expect(btn('altă dată…')).toBeDefined())
    await act(async () => { fireEvent.click(btn('altă dată…')!) })
    expect(onNext).toHaveBeenCalledTimes(1)
    expect(onNext.mock.calls[0]![0].place.found).toBe(false)
    await act(async () => { fireEvent.click(btn('1 săptămână')!) })
    expect(onNext).toHaveBeenCalledTimes(1)
    expect(q('dialog .dp-card-nx .banner.err')?.textContent).toBe('Medicul acestei vizite nu mai primește programări')
  })

  it('у пациента уже есть будущая запись: она вместо кнопок — когда, к кому, «Deschide în jurnal» и тихое «Încă o programare»', async () => {
    net({ '/next': { ...MODEL, booked: BOOKED } })
    show(card())
    await waitFor(() => expect(q('dialog .dp-card-nx-has')).not.toBeNull())
    expect(q('dialog .dp-card-nx-has')?.textContent).toBe('Următoarea vizită: joi, 10 decembrie 2026, 10:00 · Dr. Elena Rusu')
    expect(texts('dialog .dp-card-wk b')).toEqual([])
    fireEvent.click(btn('Deschide în jurnal')!)
    expect(onJournal).toHaveBeenCalledWith(BOOKED)
    fireEvent.click(btn('Încă o programare')!)
    expect(texts('dialog .dp-card-wk b')).toHaveLength(4)
    /* блок стал выбором недели: кнопок записи под строкой больше нет, сама строка осталась */
    expect([btn('Încă o programare'), btn('Deschide în jurnal')]).toEqual([undefined, undefined])
    expect(q('dialog .dp-card-nx-has')).not.toBeNull()
  })

  it('только что завершили, а запись у пациента уже есть: блок тихий; «Încă o programare» возвращает приглашение', async () => {
    net({ '/next': { ...MODEL, booked: BOOKED } })
    const { rerender } = show(card({ status: 'confirmed' }), { actions: LIVE })
    await act(async () => { fireEvent.click(btn('Finalizat')!) })
    rerender(node(card(), { actions: [REOPEN] }))
    await waitFor(() => expect(q('dialog .dp-card-nx-has')).not.toBeNull())
    expect(q('dialog .dp-card-done')).not.toBeNull()
    expect(block()?.classList.contains('plain')).toBe(true)
    fireEvent.click(btn('Încă o programare')!)
    expect(block()?.classList.contains('plain')).toBe(false)
  })

  it('«Adaugă programare», затем «Finalizat»: у пациента с будущей записью блок тихий и снова ведёт в журнал', async () => {
    net({ '/next': { ...MODEL, booked: BOOKED } })
    const { rerender } = show(card({ status: 'confirmed' }), { actions: LIVE })
    fireEvent.click(btn('Adaugă programare')!)
    await waitFor(() => expect(texts('dialog .dp-card-wk b')).toHaveLength(4))
    await act(async () => { fireEvent.click(btn('Finalizat')!) })
    rerender(node(card(), { actions: [REOPEN] }))
    expect([block()?.classList.contains('plain'), !!btn('Deschide în jurnal'), q('dialog .dp-card-nx-f')])
      .toEqual([true, true, null])
  })

  it('визит завершили со второго места, пока «Adaugă programare» раскрыт: список действий снова доступен', async () => {
    net({ '/next': MODEL })
    const { rerender } = show(card({ status: 'confirmed' }), { actions: LIVE })
    fireEvent.click(btn('Adaugă programare')!)
    await waitFor(() => expect(texts('dialog .dp-card-wk b')).toHaveLength(4))
    rerender(node(card(), { actions: [REOPEN] }))
    expect([q('dialog .dp-card-acts')?.hasAttribute('inert'), q('dialog .dp-card-nx-f'),
      q('dialog .dp-card-nx-h span')?.textContent]).toEqual([false, null, 'Următoarea vizită peste'])
  })

  it('будущая запись не из журнала вошедшего (врач, чужая): названа, но открыть её негде', async () => {
    net({ '/next': { ...MODEL, booked: { ...BOOKED, mine: false } } })
    show(card())
    await waitFor(() => expect(q('dialog .dp-card-nx-has')).not.toBeNull())
    expect(btn('Deschide în jurnal')).toBeUndefined()
    expect(btn('Încă o programare')).toBeDefined()
  })

  it('врач в отпуске: кнопок нет, слово сервера — в блоке', async () => {
    net({ '/next': { ...MODEL, targets: [],
      blocked: { code: 'next_off', tone: 'warn', text: 'Medicul acestei vizite nu mai primește programări' } } })
    show(card())
    await waitFor(() => expect(q('dialog .dp-card-nx-off')).not.toBeNull())
    expect(q('dialog .dp-card-nx-off')?.textContent).toBe('Medicul acestei vizite nu mai primește programări')
    expect(texts('dialog .dp-card-wk b')).toEqual([])
    expect(q('dialog .dp-card-nx-h')).toBeNull()
  })

  it('не спрашивает и не рисует: экран не дал, запись не завершена, без пациента, надгробие', async () => {
    show(card(), { next: false })
    expect(block()).toBeNull()
    cleanup()
    show(card({ status: 'noshow' }))
    expect(block()).toBeNull()
    cleanup()
    show(card({ pid: null }))
    expect(block()).toBeNull()
    cleanup()
    show(card(), { note: 'Programarea nu mai există — reîmprospătați pagina' })
    expect(block()).toBeNull()
    await act(async () => {})
    expect(asked('/next')).toBe(0)
  })

  it('сервер отказал в блоке (обезличенная фиша) или не ответил — блока нет, остальное окно живёт', async () => {
    net({})
    show(card())
    await waitFor(() => expect(block()).toBeNull())
    expect(asked('/next')).toBe(1)
    expect(texts('dialog .dp-card-next, dialog .dp-card-step')).toEqual(['Redeschide'])
  })
})

describe('окно визита: «Copiază pentru WhatsApp»', () => {
  const live = () => card({ status: 'confirmed', callable: true })

  it('будущая запись с пациентом: текст получен при открытии, щелчок копирует готовую строку, «Copiat» — в чипе на 3 секунды', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    show(live(), { actions: LIVE, wa: true })
    /* чип стоит с первого кадра выключенным — ряд ссылок не перестраивается, когда текст приходит */
    expect(chip()?.disabled).toBe(true)
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/wa', expect.anything())
    expect(chipSays()).toBe('Copiază pentru WhatsApp')
    vi.useFakeTimers()
    await act(async () => { fireEvent.click(chip()!) })
    expect(writeText).toHaveBeenCalledWith(WA.text)
    expect(chipSays()).toBe('Copiat — lipiți în WhatsApp')
    expect(chip()?.classList.contains('strong')).toBe(true)
    expect(q('dialog .dp-card-wa-txt')).toBeNull()
    act(() => { vi.advanceTimersByTime(2900) })
    expect(chipSays()).toBe('Copiat — lipiți în WhatsApp')
    act(() => { vi.advanceTimersByTime(200) })
    expect(chipSays()).toBe('Copiază pentru WhatsApp')
    expect(asked('/wa')).toBe(1)
  })

  it('второй ПК по сети: `navigator.clipboard` нет — запасной путь, поле ВНУТРИ окна', async () => {
    let host: Element | null = null
    let copied = ''
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: vi.fn(() => {
        const a = document.activeElement as HTMLTextAreaElement
        host = a.closest('dialog')
        copied = a.value
        return true
      }),
    })
    show(live(), { actions: LIVE, wa: true })
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    await act(async () => { fireEvent.click(chip()!) })
    expect(copied).toBe(WA.text)
    expect(host).toBe(q('dialog'))
    expect(chipSays()).toBe('Copiat — lipiți în WhatsApp')
    /* временное поле убрано: в окне одно поле — комментарий */
    expect(document.querySelectorAll('dialog textarea')).toHaveLength(1)
  })

  it('буфер не дался ни одним путём: честное «Nu s-a copiat» и текст на виду, чтобы скопировать руками', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn(async () => { throw new Error('denied') }) }, configurable: true })
    Object.defineProperty(document, 'execCommand', { configurable: true, value: vi.fn(() => false) })
    show(live(), { actions: LIVE, wa: true })
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    await act(async () => { fireEvent.click(chip()!) })
    expect(chipSays()).toBe('Nu s-a copiat')
    expect(chip()?.classList.contains('bad')).toBe(true)
    expect(q('dialog .dp-card-wa-txt p')?.textContent).toBe(WA.text)
    expect(q('dialog .dp-card-wa-txt')?.getAttribute('role')).toBe('alert')
  })

  const NO_ADDR = 'Mesajul pleacă fără adresa clinicii — nu este completată. Directorul o adaugă în Setări › Clinica.'

  it('у клиники нет адреса: жёлтая строка — из карточки визита, с ПЕРВОГО кадра, раньше текста; окно не подрастает', async () => {
    show({ ...live(), wa_warn: NO_ADDR }, { actions: LIVE, wa: true })
    /* текст ещё в пути (чип выключен), а строка уже стоит целиком */
    expect(chip()?.disabled).toBe(true)
    expect(q('dialog .dp-card-warn b')?.textContent).toBe('Mesajul pleacă fără adresa clinicii')
    expect(q('dialog .dp-card-warn')?.textContent).toBe(NO_ADDR)
    const before = q('dialog .dlg-form')?.children.length
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    /* пришёл текст — ни одного нового узла в окне: состав тот же, что на первом кадре */
    expect(q('dialog .dlg-form')?.children.length).toBe(before)
    expect(q('dialog .dp-card-warn')?.textContent).toBe(NO_ADDR)
  })

  it('строки нет: адрес есть (ключа в карточке нет) — и после ответа о тексте она не появляется', async () => {
    show(live(), { actions: LIVE, wa: true })
    expect(q('dialog .dp-card-warn')).toBeNull()
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    expect(q('dialog .dp-card-warn')).toBeNull()
  })

  it('строки нет без чипа: экран не дал кнопку, надгробие, текст не пришёл — даже если ключ в карточке есть', async () => {
    show({ ...live(), wa_warn: NO_ADDR }, { actions: LIVE })
    expect(q('dialog .dp-card-warn')).toBeNull()
    cleanup()
    show({ ...live(), wa_warn: NO_ADDR }, { wa: true, note: 'Programarea nu mai există — reîmprospătați pagina' })
    expect(q('dialog .dp-card-warn')).toBeNull()
    cleanup()
    net({})
    show({ ...live(), wa_warn: NO_ADDR }, { actions: LIVE, wa: true })
    await waitFor(() => expect(chip()).toBeNull())
    expect(q('dialog .dp-card-warn')).toBeNull()
  })

  it('чипа нет: сервер снял `callable` (завершён, отменён, прошёл), без пациента, экран не дал, надгробие', async () => {
    show(card({ status: 'done', callable: false }), { wa: true })
    expect(chip()).toBeNull()
    cleanup()
    show(card({ status: 'confirmed', callable: true, pid: null }), { actions: LIVE, wa: true })
    expect(chip()).toBeNull()
    cleanup()
    show(live(), { actions: LIVE })
    expect(chip()).toBeNull()
    cleanup()
    show(live(), { wa: true, note: 'Programarea nu mai există — reîmprospătați pagina' })
    expect(chip()).toBeNull()
    await act(async () => {})
    expect(asked('/wa')).toBe(0)
  })

  it('текст не пришёл — чипа нет; пока команда в полёте — чип заперт', async () => {
    net({})
    show(live(), { actions: LIVE, wa: true })
    await waitFor(() => expect(chip()).toBeNull())
    cleanup()
    net({ '/wa': WA })
    show(live(), { actions: LIVE, wa: true, busy: true })
    await act(async () => {})
    expect(chip()?.disabled).toBe(true)
  })

  it('запись перенесли на другой час со второго рабочего места — текст спрошен заново', async () => {
    const { rerender } = show(live(), { actions: LIVE, wa: true })
    await waitFor(() => expect(chip()?.disabled).toBe(false))
    rerender(node(card({ status: 'confirmed', callable: true, time: '16:00' }), { actions: LIVE, wa: true }))
    await waitFor(() => expect(asked('/wa')).toBe(2))
  })
})

describe('copyText: буфер и запасной путь', () => {
  it('без `navigator.clipboard` и без `execCommand` — честное «нет», поле за собой убрано', async () => {
    expect(await copyText('abc')).toBe(false)
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('отказ `navigator.clipboard` не глотается: дальше пробуется запасной путь', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn(async () => { throw new Error('denied') }) }, configurable: true })
    const exec = vi.fn(() => true)
    Object.defineProperty(document, 'execCommand', { configurable: true, value: exec })
    expect(await copyText('abc')).toBe(true)
    expect(exec).toHaveBeenCalledWith('copy')
  })
})

describe('окно записи следующего визита (`NextVisit`)', () => {
  const FORM: DayForm = {
    doctors: [{ id: 'd2', name: 'Dr. Elena Rusu', spec: '' }, { id: 'd4', name: 'Dr. Ion Munteanu', spec: '' }],
    times: { d2: ['09:00', '10:00', '11:00'], d4: ['14:00'] },
    hours: ['09:00', '10:00', '11:00', '14:00'],
    services: [{ id: 'pain', label: 'Durere acută', dur: 30 }, { id: 'consult', label: 'Consultație', dur: 60 }],
    durations: [15, 30, 45, 60], dur_step: 5, dur_max: 240, step: 5,
    doctor: 'd4', time: '', birth_max: '2026-11-28',
  } as DayForm
  const ASK: NextAsk = { id: 1, model: MODEL, place: PLACE }
  const onAdd = vi.fn<(body: object) => Promise<boolean>>(async () => true)
  const onFail = vi.fn()

  const open = (ask: NextAsk = ASK) => render(
    <div className="dp-react-root">
      <NextVisit open ask={ask} of="" busy={false} onClose={onClose} onAdd={onAdd} onFail={onFail} />
    </div>)
  const field = (label: string) => q(`dialog [aria-label="${label}"]`) as HTMLSelectElement | HTMLInputElement

  beforeEach(() => {
    onAdd.mockClear(); onFail.mockClear()
    get.mockImplementation((path: string) => (String(path).includes('/schedule/day')
      ? Promise.resolve(reply({ date: /date=([\d-]+)/.exec(path)?.[1] ?? '', form: FORM }))
      : String(path).includes('/marks')
        ? Promise.resolve(reply({ noshow: [], late_cancel: [] }))
        : Promise.resolve(reply(null))))
  })

  it('окно открыто заполненным: заголовок, строка «откуда запись», день и час сервера, врач и услуга визита, фиша выбрана', async () => {
    open()
    await waitFor(() => expect(q('dialog.dp-adddlg')).not.toBeNull())
    /* форма спрошена на день ЗАПИСИ: часы врача через две недели — не сегодняшние */
    expect(String(get.mock.calls[0]![0])).toContain('date=2026-12-12')
    expect(q('dialog .dlg-head span')?.textContent?.trim()).toBe('Următoarea programare')
    expect(q('dialog .dp-addnote')?.textContent).toBe(PLACE.note.map((x) => x.t).join(''))
    expect(texts('dialog .dp-addnote b')).toEqual(['sâmbătă, 12 decembrie', '10:00'])
    expect((q('dialog input[type="date"]') as HTMLInputElement).value).toBe('2026-12-12')
    expect(field('Medic').value).toBe('d2')
    expect(field('Serviciu').value).toBe('consult')
    expect(q('dialog .dp-when')?.textContent).toContain('10:00')
    expect(q('dialog')?.textContent).toContain('Ana Popescu')
    /* день окна — день формы: второго вопроса о часах нет; второй запрос — счёт неявок выбранной фиши */
    expect(get.mock.calls.filter(([p]) => String(p).includes('/schedule/day'))).toHaveLength(1)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/schedule/patient/7/marks?date=2026-12-12&doctor=d2', expect.anything()))
  })

  it('длина визита не равна длине услуги (45 против 60) — уходит как заданная руками; запись — в фишу по номеру', async () => {
    open()
    await waitFor(() => expect(q('dialog.dp-adddlg form')).not.toBeNull())
    await act(async () => { fireEvent.submit(q('dialog.dp-adddlg form')!) })
    expect(onAdd).toHaveBeenCalledTimes(1)
    expect(onAdd.mock.calls[0]![0]).toMatchObject({
      date: '2026-12-12', time: '10:00', doctor: 'd2', service: 'consult', pid: 7, duration: 45 })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('длина визита равна длине услуги — длительность НЕ уходит: признак «задана руками» был бы ложью', async () => {
    open({ ...ASK, model: { ...MODEL, dur: 60 } })
    await waitFor(() => expect(q('dialog.dp-adddlg form')).not.toBeNull())
    await act(async () => { fireEvent.submit(q('dialog.dp-adddlg form')!) })
    expect(onAdd.mock.calls[0]![0]).not.toHaveProperty('duration')
    expect(onAdd.mock.calls[0]![0]).toMatchObject({ service: 'consult', pid: 7 })
  })

  it('услуги визита в форме нет (убрали из профиля) — первая услуга формы и длина визита руками', async () => {
    open({ ...ASK, model: { ...MODEL, service: 'gone', dur: 20 } })
    await waitFor(() => expect(q('dialog.dp-adddlg form')).not.toBeNull())
    await act(async () => { fireEvent.submit(q('dialog.dp-adddlg form')!) })
    expect(onAdd.mock.calls[0]![0]).toMatchObject({ service: 'pain', duration: 20 })
  })

  it('места не нашлось («altă dată…»): день сервера, час — первый час врача, строка просит выбрать', async () => {
    open({ ...ASK, place: { date: '2026-11-28', time: '', found: false, shifted: false,
      note: [{ t: 'Următoarea vizită după cea din 28.11.2026 — alegeți ziua și ora.', b: false }] } })
    await waitFor(() => expect(q('dialog.dp-adddlg')).not.toBeNull())
    expect((q('dialog input[type="date"]') as HTMLInputElement).value).toBe('2026-11-28')
    expect(q('dialog .dp-addnote')?.textContent).toBe('Următoarea vizită după cea din 28.11.2026 — alegeți ziua și ora.')
    expect(q('dialog .dp-when')?.textContent).toContain('09:00')
  })

  it('форма дня записи не пришла — окна нет, слово уходит экрану', async () => {
    get.mockRejectedValue(new ApiError({ kind: 'network', detail: '' }, ''))
    open()
    await waitFor(() => expect(onFail).toHaveBeenCalledWith('Programul nu răspunde. Reîncercați.'))
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(q('dialog')).toBeNull()
  })
})
