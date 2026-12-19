import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { createRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashCanvas } from './DashCanvas'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'
import { clinicNow } from './dashFx'
import { LATE_AFTER_MIN, LATE_STEPS, lateList, lateNow, lateReach, lateStep, overOf, plusMin, type FlowRow,
  type LateSlot }
  from './flow'
import { FlowList } from './FlowTabs'
import { LateMark, useLateHere } from './Late'
import { allowMotion } from '../../test/motion'

/* «Anunță întârzierea»: кого задело опоздание врача и на сколько — правила, метка в шапке врача, окно, кнопка
   вкладки «În cabinet». Текст пациенту строит сервер (`…/wa?late=N`), окно его только копирует. */

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() } }
})

afterEach(() => {
  cleanup()
  get.mockReset()
  Reflect.deleteProperty(navigator, 'clipboard')
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const M = 60_000
const at = (h: number, m: number) => (h * 60 + m) * M
const hm = (h: number, m: number) => `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`

let seq = 0
function slot(h: number, m: number, dur: number, status = 'confirmed', over: Partial<LateSlot> = {}): LateSlot {
  seq += 1
  return { id: seq, lane: '', start: at(h, m), end: at(h, m) + dur * M, status, name: `P${seq}`, time: hm(h, m),
    phone: `0600000${seq}`, pid: seq, ...over }
}

describe('late: опоздание сейчас', () => {
  it('«+N» — та же арифметика, что у вкладки «În cabinet»: целые минуты за плановым концом', () => {
    expect(overOf(at(11, 30), at(11, 47) + 59_000)).toBe(17)
    expect(lateNow([slot(11, 0, 30, 'arrived')], at(11, 47))).toBe(17)
  })

  it('с порога «Întârzie»: меньше — врач идёт по плану, метки нет', () => {
    const s = [slot(11, 0, 30, 'arrived')]
    expect(lateNow(s, at(11, 30) + (LATE_AFTER_MIN - 1) * M)).toBe(0)
    expect(lateNow(s, at(11, 30) + LATE_AFTER_MIN * M)).toBe(LATE_AFTER_MIN)
  })

  it('в кабинете — последний заведённый: забытое «Finalizează» с утра не делает врача опоздавшим на час', () => {
    const s = [slot(9, 0, 30, 'arrived'), slot(11, 30, 60, 'arrived')]
    expect(lateNow(s, at(12, 10))).toBe(0)
  })

  it('не в кабинете — не опоздание: завершённый, пришедший, неявка', () => {
    const s = ['done', 'waiting', 'noshow', 'confirmed'].map((st) => slot(10, 0, 30, st))
    expect(lateNow(s, at(12, 0))).toBe(0)
  })

  it('ступень по умолчанию — первая не меньше опоздания; больше всех — последняя', () => {
    expect(lateStep(7)).toBe(10)
    expect(lateStep(20)).toBe(20)
    expect(lateStep(21)).toBe(30)
    expect(lateStep(500)).toBe(LATE_STEPS[LATE_STEPS.length - 1])
  })

  it('«12:50» + 25 — «13:15»', () => {
    expect(plusMin('12:50', 25)).toBe('13:15')
  })
})

describe('late: кого задело', () => {
  it('в списке — только ещё не пришедшие; пришедший — строкой «уже здесь», закрытые — нигде', () => {
    const cab = slot(11, 0, 30, 'arrived')
    const here = slot(11, 30, 30, 'waiting')
    const next = slot(12, 0, 30)
    const gone = [slot(12, 30, 30, 'cancelled'), slot(12, 30, 30, 'noshow'), slot(12, 30, 30, 'done')]
    const after = slot(12, 30, 30)
    const l = lateList([cab, here, next, ...gone, after], 20, at(11, 45))
    expect(l.rows.map((r) => r.slot.id)).toEqual([next.id, after.id])
    expect(l.here.map((s) => s.id)).toEqual([here.id])
  })

  it('задержка идёт по очереди и гаснет в окне: после окна — никого', () => {
    const cab = slot(11, 0, 30, 'arrived')
    const a = slot(11, 30, 30)
    const b = slot(12, 0, 30)
    const c = slot(12, 45, 30)
    const d = slot(14, 0, 30)
    const l = lateList([cab, a, b, c, d], 20, at(11, 50))
    expect(l.rows.map((r) => [r.slot.id, r.lag, r.at])).toEqual([[a.id, 20, '11:50'], [b.id, 20, '12:20'],
      [c.id, 5, '12:50']])
    expect(l.rest).toBe(1)
  })

  it('меньше порога «Întârzie» — не пишем, но очередь за ним всё равно сдвинута', () => {
    const cab = slot(11, 0, 30, 'arrived')
    const a = slot(11, 47, 30)
    const b = slot(12, 10, 30)
    const l = lateList([cab, a, b], 20, at(11, 40))
    expect(l.rows.map((r) => [r.slot.id, r.lag, r.at])).toEqual([[b.id, 10, '12:20']])
  })

  it('пришедший занимает врача: следующий за ним задет, хотя сам пришедший в список не входит', () => {
    const cab = slot(11, 0, 30, 'arrived')
    const here = slot(11, 30, 30, 'waiting')
    const next = slot(12, 0, 30)
    const l = lateList([cab, here, next], 15, at(11, 40))
    expect(l.rows.map((r) => [r.slot.id, r.at])).toEqual([[next.id, '12:15']])
  })

  it('два кабинета: очередь своя у каждого — опоздание в одном не задевает другой', () => {
    const cab = slot(11, 0, 30, 'arrived', { lane: 'r-1' })
    const mine = slot(11, 30, 30, 'confirmed', { lane: 'r-1' })
    const other = slot(11, 30, 30, 'confirmed', { lane: 'r-2' })
    const l = lateList([cab, mine, other], 20, at(11, 40))
    expect(l.rows.map((r) => r.slot.id)).toEqual([mine.id])
  })

  it('в кабинете никого (врач ещё не пришёл) — задержка от «сейчас» во всех дорожках', () => {
    const a = slot(12, 0, 30, 'confirmed', { lane: 'r-1' })
    const b = slot(12, 5, 30, 'confirmed', { lane: 'r-2' })
    const early = slot(11, 30, 30)
    const l = lateList([early, a, b], 30, at(11, 50))
    expect(l.rows.map((r) => [r.slot.id, r.lag])).toEqual([[a.id, 20], [b.id, 15]])
    expect(l.from).toBe('now')
  })

  it('приём идёт по плану, а врач задержится — задержка от планового конца приёма, не от «сейчас»', () => {
    const cab = slot(11, 30, 30, 'arrived')
    const next = slot(12, 0, 30)
    const l = lateList([cab, next], 20, at(11, 40))
    expect(lateNow([cab, next], at(11, 40))).toBe(0)
    expect(l.rows.map((r) => [r.slot.id, r.lag, r.at])).toEqual([[next.id, 20, '12:20']])
    expect(l.from).toBe('cab')
  })

  it('прошедший новый час пациенту не называют: ступень меньше опоздания задевает только тех, чей час впереди', () => {
    const cab = slot(10, 0, 30, 'arrived')
    const next = slot(10, 30, 30)
    const later = slot(11, 45, 30)
    const now = at(11, 30)
    expect(lateList([cab, next, later], 10, now).rows).toEqual([])
    expect(lateList([cab, next, later], 60, now).rows.map((r) => [r.slot.id, r.at]))
      .toEqual([[next.id, '11:30'], [later.id, '12:00']])
  })

  it('кого предупредить — при верхней ступени; все новые часы прошли (незакрытый с утра визит) — некого', () => {
    const s = [slot(10, 0, 30, 'arrived'), slot(10, 30, 30), slot(11, 15, 30)]
    expect(lateReach(s, at(11, 30))).toBe(true)
    expect(lateReach(s, at(12, 0))).toBe(true)
    expect(lateReach(s, at(12, 1))).toBe(false)
    expect(lateReach(s, at(22, 30))).toBe(false)
  })

  it('забытый с 10:00 приём в 14:00: пауза или отмеченные визиты гасят задержку; сплошь неотмеченная очередь — метка', () => {
    const cab = slot(10, 0, 30, 'arrived')
    const ahead = slot(14, 30, 30)
    const marked = [10, 11, 12, 13].map((h) => slot(h, 30, 30, 'done'))
    expect(lateReach([cab, ...marked, ahead], at(14, 0))).toBe(false)
    const chain = Array.from({ length: 8 }, (_, i) => slot(10, 30 + i * 30, 30))
    expect(lateReach([cab, ...chain], at(14, 0))).toBe(true)
    expect(lateNow([cab, ...chain], at(14, 0))).toBe(210)
  })

  it('врач не пришёл: предупредить есть кого, пока первый визит ближе верхней ступени', () => {
    const top = LATE_STEPS[LATE_STEPS.length - 1]!
    const s = [slot(14, 0, 30)]
    expect(lateReach(s, at(14, 0) - (top - 5) * M)).toBe(true)
    expect(lateReach(s, at(14, 0) - top * M)).toBe(false)
  })

  it('порядок списка — по времени визита, не по дорожке', () => {
    const c1 = slot(10, 0, 30, 'arrived', { lane: 'r-2' })
    const c2 = slot(10, 0, 30, 'arrived', { lane: 'r-1' })
    const x = slot(10, 40, 30, 'confirmed', { lane: 'r-2' })
    const y = slot(10, 30, 30, 'confirmed', { lane: 'r-1' })
    const l = lateList([c1, c2, x, y], 20, at(10, 35))
    expect(l.rows.map((r) => r.slot.id)).toEqual([y.id, x.id])
  })
})

/* ---- метка, окно, кнопка вкладки ---- */

const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const TODAY = clinicNow('', new Date(NOW)).day
const rail = createRef<HTMLDivElement>()

function appt(id: number, time: string, dur: number, status: string, over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {})
  : Extract<DashBlock, { kind: 'appt' }> {
  const [h = 0, m = 0] = time.split(':').map(Number)
  return {
    kind: 'appt', id, time, min: h * 60 + m, dur, busy: true, movable: true,
    top: 0, height: 1, col: 0, of: 1, title: time, name: `Pacient ${id}`, service: 'Consultație',
    phone: `06900000${id}`, status, status_label: status, urgent: false, source: 'manual',
    comment: '', comment_cut: '', age: null, doctor: 'Dr. Ion Rusu', pid: 100 + id, rec: false, call: '',
    callable: true, clickable: true, service_id: 'consult', service_edit: true,
    bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  }
}

function column(id: string, name: string, blocks: DashBlock[]): DashColumn {
  return {
    key: `k:${id}`, id, name, orphan: false, spec: '', off: false, hue: 'var(--teal)', photo: '', initials: 'IR',
    room: '1', phone: '', count: blocks.length, free: null, occupancy: { busy: 120, cap: 480, pct: 25 },
    title: name, cells: [true, true, true, true], blocks, relink: null,
  }
}

/* Rusu: в кабинете с 10:45 до 11:15, в 11:30 — «+15»; за ним пришедший, следующий, отменённый, визит без фиши */
const LATE_DAY: DashBlock[] = [
  appt(10, '10:45', 30, 'arrived'),
  appt(11, '11:15', 30, 'waiting'),
  appt(12, '11:45', 30, 'confirmed'),
  appt(13, '12:15', 30, 'cancelled'),
  appt(14, '12:15', 30, 'confirmed', { pid: null, phone: '', name: 'Fără Fișă' }),
]

function model(cols: DashColumn[], date = TODAY): DashCanvasModel {
  return {
    date, empty: false, base_min: 9 * 60, tight: false,
    hours: [9, 10, 11, 12].map((h) => ({ h, label: `${h}:00`, now: h === 11 })),
    bands: { top: null, bottom: null }, columns: cols,
  }
}

const show = (m: DashCanvasModel) => render(
  <DashCanvas model={m} rail={rail} waitTick={NOW} lineTick={NOW} onCard={vi.fn()} onSlot={vi.fn()}
    onNote={vi.fn()} drag={null} hover="" onDrag={vi.fn()} onHover={vi.fn()} onDrop={vi.fn()} fresh={new Set()} />)

const NAMES: Record<string, string> = { d2: 'Rusu', d3: 'Lungu' }
const head = (dk: string) => [...document.querySelectorAll<HTMLElement>('.gh-doc')]
  .find((h) => h.querySelector('.nm a')?.textContent === NAMES[dk])!

function texts(map: Record<string, string>) {
  get.mockImplementation((path: string) => {
    const hit = map[path]
    return hit ? Promise.resolve({ data: { text: hit, lang: 'ro' }, code: '', text: '', tone: 'ok' })
      : Promise.reject(new Error('nu'))
  })
}

describe('late: метка в шапке врача', () => {
  it('приём затянулся — «+15 min» у этого врача; у врача без опоздания — только значок под мышью', () => {
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY), column('d3', 'Dr. Ana Lungu', [appt(20, '12:00', 30, 'confirmed')])]))
    const mark = head('d2').querySelector('.dc-late') as HTMLElement
    expect(mark.textContent).toBe('+15 min')
    expect(mark.getAttribute('aria-label')).toBe('Medicul întârzie cu 15 min — anunțați pacienții următori')
    expect(head('d2').querySelector('.dc-late-ask')).toBeNull()
    expect(head('d3').querySelector('.dc-late')).toBeNull()
    expect(head('d3').querySelector('.dc-late-ask')?.getAttribute('aria-label'))
      .toBe('Anunță întârzierea pacienților următori')
  })

  it('забытое с утра «În cabinet»: по отметкам врач в кабинете — при визите через 45 минут ни значка, ни метки', () => {
    const forgot = [appt(30, '09:00', 30, 'arrived'), appt(31, '09:30', 30, 'waiting'), appt(32, '10:00', 30, 'done'),
      appt(33, '12:15', 30, 'confirmed')]
    show(model([column('d2', 'Dr. Ion Rusu', [appt(34, '12:15', 30, 'confirmed')]), column('d3', 'Dr. Ana Lungu', forgot)]))
    expect(head('d3').querySelector('.dc-late, .dc-late-ask')).toBeNull()
    expect(head('d2').querySelector('.dc-late-ask')).not.toBeNull()
  })

  it('не сегодня — ни метки, ни значка: опоздание бывает только сейчас', () => {
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)], '2026-09-20'))
    expect(document.querySelector('.dc-late, .dc-late-ask')).toBeNull()
  })
})

describe('late: окно «Anunță întârzierea»', () => {
  it('список — только ещё не пришедшие и пришедший строкой «на месте»; текст пациенту — с сервера, копия по щелчку', async () => {
    texts({ '/schedule/appointments/12/wa?late=15': 'Bună ziua! … în jurul orei 12:00.' })
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    const dlg = document.querySelector('dialog.dp-late') as HTMLDialogElement
    expect(dlg.querySelector('.dlg-head')?.textContent).toContain('Anunță întârzierea · Rusu')
    expect(dlg.querySelector('.lt-steps [aria-pressed="true"]')?.textContent).toBe('15 min')
    const rows = [...dlg.querySelectorAll('.lt-row')].map((r) => r.querySelector('.lt-t')?.textContent)
    expect(rows).toEqual(['11:15', '11:45', '12:15'])
    expect(dlg.querySelector('.lt-row.here')?.textContent).toContain('e în clinică — spuneți-i')
    expect(dlg.querySelectorAll('.lt-row')[2]?.textContent).toContain('fără fișă — sunați')
    expect(dlg.querySelectorAll('.lt-row')[1]?.querySelector('.lt-at')?.textContent).toBe('~12:00')
    expect(get.mock.calls.map(([p]) => p)).toEqual(['/schedule/appointments/12/wa?late=15'])
    const copy = dlg.querySelector('.lt-copy') as HTMLButtonElement
    await waitFor(() => expect(copy.disabled).toBe(false))
    expect(dlg.querySelector('.lt-msg p')?.textContent).toBe('Bună ziua! … în jurul orei 12:00.')
    await act(async () => { fireEvent.click(copy) })
    expect(writeText).toHaveBeenCalledWith('Bună ziua! … în jurul orei 12:00.')
    expect(copy.querySelector('span.on')?.textContent).toBe('Copiat')
  })

  it('другая ступень — новые часы и новый текст; уже полученный текст второй раз не спрашивается', async () => {
    texts({ '/schedule/appointments/12/wa?late=15': 'a', '/schedule/appointments/12/wa?late=30': 'b' })
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    const dlg = document.querySelector('dialog.dp-late') as HTMLDialogElement
    const step = (m: number) => [...dlg.querySelectorAll('.lt-steps button')].find((b) => b.textContent === `${m} min`)!
    fireEvent.click(step(30))
    expect(dlg.querySelectorAll('.lt-row')[1]?.querySelector('.lt-at')?.textContent).toBe('~12:15')
    fireEvent.click(step(15))
    await waitFor(() => expect(dlg.querySelector('.lt-msg p')?.textContent).toBe('a'))
    expect(get.mock.calls.map(([p]) => p)).toEqual(['/schedule/appointments/12/wa?late=15',
      '/schedule/appointments/12/wa?late=30'])
  })

  it('врача в кабинете нет (ещё не пришёл) — значок открывает окно «начинает через…», задержка от «сейчас»', () => {
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', [appt(20, '11:40', 30, 'confirmed'), appt(21, '13:00', 30, 'confirmed')])]))
    fireEvent.click(head('d2').querySelector('.dc-late-ask')!)
    const dlg = document.querySelector('dialog.dp-late') as HTMLDialogElement
    expect(dlg.querySelector('.lt-how')?.textContent).toBe('Medicul începe peste:nimeni în cabinet')
    expect([...dlg.querySelectorAll('.lt-row .lt-at')].map((e) => e.textContent)).toEqual(['~11:45'])
    expect(dlg.querySelector('.lt-note')?.textContent).toBe('Încă 1 pacient de azi nu e afectat: întârzierea se recuperează în pauză.')
  })

  it('сервер текста не дал (задержка длиннее самого долгого визита, сеть) — «sunați» вместо кнопки', async () => {
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    const row = document.querySelectorAll('dialog.dp-late .lt-row')[1] as HTMLElement
    await waitFor(() => expect(row.querySelector('.lt-copy')).toBeNull())
    expect(row.querySelector('.lt-nopid')?.textContent).toBe('fără mesaj — sunați')
  })

  it('на этой ступени задетых нет — слово вместо списка, место образца текста занято, но пусто', () => {
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', [appt(20, '10:45', 30, 'arrived'), appt(21, '12:00', 30, 'confirmed')])]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    const dlg = document.querySelector('dialog.dp-late') as HTMLDialogElement
    expect(dlg.querySelector('.lt-empty')?.textContent).toContain('Nimeni de anunțat')
    expect(dlg.querySelector('.lt-msg')?.classList.contains('off')).toBe(true)
    expect(get).not.toHaveBeenCalled()
  })
})

describe('late: уход окна', () => {
  const close = () => fireEvent.click(document.querySelector('dialog.dp-late .dlg-head button')!)

  it('без движения «Închide» снимает окно сразу', () => {
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    close()
    expect(document.querySelector('dialog.dp-late')).toBeNull()
  })

  it('с движением окно закрыто сразу, а стоит ещё ступень — гаснет, а не пропадает рывком', () => {
    allowMotion()
    vi.useFakeTimers()
    texts({})
    show(model([column('d2', 'Dr. Ion Rusu', LATE_DAY)]))
    fireEvent.click(head('d2').querySelector('.dc-late')!)
    close()
    const d = document.querySelector('dialog.dp-late') as HTMLDialogElement
    expect(d).toBeTruthy()
    expect(d.open).toBe(false)
    act(() => { vi.advanceTimersByTime(400) })
    expect(document.querySelector('dialog.dp-late')).toBeNull()
  })
})

describe('late: кнопка «Anunță» вкладки «În cabinet»', () => {
  const over: FlowRow = {
    it: { id: 10, time: '10:45', dur: 30, name: 'Pacient 10', service: 'Consultație', status: 'arrived',
      badge: { cls: 'cab', label: 'În cabinet' }, urgent: false, bar: 'var(--green)', state: 'current', clickable: true,
      patient_id: 110, wait_since: null, comment: '', doctor: 'Dr. Ion Rusu', doctor_id: 'd2', phone: '',
      start_ms: 0, end_ms: 0, end: '11:15', in_at: '10:45' },
    min: 15, long: false, left: 0, busy: null, next: null,
  }
  const tab = () => <FlowList kind="incab" rows={[over]} labels={{ waiting: 'A venit', arrived: 'În cabinet', done: 'Finalizat' }}
    busy={false} onCard={vi.fn()} onFlow={vi.fn()} />

  it('колонка врача на экране — кнопка есть и открывает окно его шапки', () => {
    texts({})
    render(<><LateMark dk="d2" who="Rusu" blocks={LATE_DAY} now={11 * 60 + 30} />{tab()}</>)
    fireEvent.click(document.querySelector('.fl-late')!)
    expect(document.querySelector('dialog.dp-late .dlg-head')?.textContent).toContain('Rusu')
  })

  it('ранний «În cabinet» того же кабинета — забытое «Finalizează»: кнопки у него нет, у последнего — есть', () => {
    const old: FlowRow = { ...over, it: { ...over.it, id: 9, time: '09:00', start_ms: 1, end: '09:30' }, min: 90 }
    const cur: FlowRow = { ...over, it: { ...over.it, start_ms: 2 } }
    render(<><LateMark dk="d2" who="Rusu" blocks={LATE_DAY} now={11 * 60 + 30} />
      <FlowList kind="incab" rows={[old, cur]} labels={{ waiting: 'A venit', arrived: 'În cabinet', done: 'Finalizat' }}
        busy={false} onCard={vi.fn()} onFlow={vi.fn()} /></>)
    expect(document.querySelector('.fl-row[data-appt="9"] .fl-late')).toBeNull()
    expect(document.querySelector('.fl-row[data-appt="10"] .fl-late')).toBeTruthy()
  })

  it('незакрытый с утра приём: вечером ни «+N min», ни значка, ни «Anunță» — предупреждать некого', () => {
    const day = [appt(30, '10:00', 30, 'arrived'), appt(31, '10:30', 30, 'confirmed'), appt(32, '11:15', 30, 'confirmed')]
    const row: FlowRow = { ...over, it: { ...over.it, id: 30, time: '10:00', end: '10:30' }, min: 720 }
    render(<><LateMark dk="d2" who="Rusu" blocks={day} now={22 * 60 + 30} />
      <FlowList kind="incab" rows={[row]} labels={{ waiting: 'A venit', arrived: 'În cabinet', done: 'Finalizat' }}
        busy={false} onCard={vi.fn()} onFlow={vi.fn()} /></>)
    expect(document.querySelector('.dc-late, .dc-late-ask, .fl-late')).toBeNull()
    expect(document.querySelector('.fl-row[data-appt="30"]')).toBeTruthy()
  })

  it('колонку врача скрыли выбором врачей — кнопки нет: она открыла бы пустоту', () => {
    render(tab())
    expect(document.querySelector('.fl-late')).toBeNull()
  })

  it('колонка ушла с экрана — врач снят с учёта', () => {
    const seen: boolean[] = []
    function Probe() {
      seen.push(useLateHere('d2'))
      return null
    }
    const { rerender } = render(<><LateMark dk="d2" who="Rusu" blocks={LATE_DAY} now={11 * 60 + 30} /><Probe /></>)
    expect(seen.at(-1)).toBe(true)
    rerender(<Probe />)
    expect(seen.at(-1)).toBe(false)
  })
})
