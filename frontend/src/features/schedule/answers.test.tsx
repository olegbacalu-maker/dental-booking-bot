import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { allowMotion } from '../../test/motion'
import {
  ANSWER_MAX, ANSWER_MS, answerDay, answerKey, answerKeys, dropSeenLate, newAnswers, newPlaces, placeKeys, shortWhen,
  stackAnswers, stackPlaces, type AnswerPlate, type Plate,
} from './answers'
import { AnswerToasts } from './AnswerToasts'
import type { DeskAnswer, DeskConfirm } from './desk'
import type { DeskEarlier, PlacePerson } from './waitlist'

/* Плашка «пациент ответил» (Premium, вид A): что новое, что старое, ночь, выключено, стопка,
   таймер. Новое — только разницей двух конвертов (`desk.answers`), как `fresh` и `moved`. */

const A = (id: number, call: 'ok' | 'cant', at = '2026-11-27T08:04:00Z', name = `Pacient ${id}`): DeskAnswer =>
  ({ id, pid: 100 + id, name, call, when: 'luni 30.11, 14:30', answer_at: at })

/** Ответ стопки — у плашки ответа. */
const aOf = (p: Plate | undefined): DeskAnswer => (p as AnswerPlate).a

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('answers: что всплывает', () => {
  it('первый показ (открыли главную, утро после ночных ответов) — ничего', () => {
    expect(newAnswers(null, [A(1, 'ok'), A(2, 'cant')])).toEqual([])
  })

  it('новое с прошлого опроса — по паре id + answer_at + call; прежнее не всплывает снова', () => {
    const prev = answerKeys([A(1, 'ok')])
    expect(newAnswers(prev, [A(1, 'ok'), A(2, 'cant')])).toEqual([A(2, 'cant')])
    expect(newAnswers(answerKeys([A(1, 'ok'), A(2, 'cant')]), [A(1, 'ok'), A(2, 'cant')])).toEqual([])
    // пациент передумал: тот же визит, другой ответ и время — новая плашка
    const changed = A(1, 'cant', '2026-11-27T09:00:00Z')
    expect(newAnswers(prev, [changed])).toEqual([changed])
    expect(answerKey(changed)).toBe('1|2026-11-27T09:00:00Z|cant')
  })

  it('`answers === null` (нет права, ссылки или галочки) — плашек нет, и память забывается', () => {
    expect(newAnswers(answerKeys([A(1, 'ok')]), null)).toEqual([])
    expect(answerKeys(null)).toBeNull()
    // галочку включили снова: следующий конверт — снова «первый показ», старое не выплёскивается
    expect(newAnswers(answerKeys(null), [A(1, 'ok'), A(2, 'ok')])).toEqual([])
  })

  it(`стопка не больше ${ANSWER_MAX}: новая снизу, лишняя сверху уходит; новый ответ того же визита заменяет прежний`, () => {
    let s: Plate[] = stackAnswers([], [A(1, 'ok'), A(2, 'cant')])
    s = stackAnswers(s, [A(3, 'ok')])
    expect(s.map((p) => aOf(p).id)).toEqual([1, 2, 3])
    s = stackAnswers(s, [A(4, 'cant')])
    expect(s.map((p) => aOf(p).id)).toEqual([2, 3, 4])
    s = stackAnswers(s, [A(3, 'cant', '2026-11-27T10:00:00Z')])
    expect(s.map((p) => [aOf(p).id, aOf(p).call])).toEqual([[2, 'cant'], [4, 'cant'], [3, 'cant']])
  })

  it('день визита — из списка обзвона, где он стоит; нет — null', () => {
    const day = (date: string, ids: number[]): DeskConfirm => ({
      day: '', date, n: ids.length, n_ok: 0, n_left: 0,
      items: ids.map((id) => ({ id, pid: id, time: '10:00', name: '', phone: '', doctor: '', service: '',
        call: '', call_at: '', call_by: '' })),
    })
    const lists = [day('2026-11-27', [1]), day('2026-11-30', [2])]
    expect(answerDay(A(2, 'ok'), lists)).toBe('2026-11-30')
    expect(answerDay(A(1, 'ok'), lists)).toBe('2026-11-27')
    expect(answerDay(A(9, 'ok'), lists)).toBeNull()
  })
})

describe('AnswerToasts: вид A и таймер', () => {
  const plates = (...a: DeskAnswer[]) => stackAnswers([], a)

  it('строка вида A: имя и день визита жирно, хвост словом; «Nu poate veni» — трубка и класс cant', () => {
    render(<AnswerToasts plates={plates(A(1, 'cant', undefined, 'Popescu Ana'), A(2, 'ok', undefined, 'Rotaru Mihai'))}
      onOpen={() => {}} onGone={() => {}} />)
    const rows = Array.from(document.querySelectorAll('.toastbox.dp-ans .banner.dp-ans-t'))
    expect(rows.map((r) => r.textContent)).toEqual([
      'Popescu Ana · luni 30.11, 14:30 — nu poate veni',
      'Rotaru Mihai · luni 30.11, 14:30 — a confirmat',
    ])
    expect(rows[0]!.classList.contains('cant')).toBe(true)
    expect(rows[1]!.classList.contains('cant')).toBe(false)
    // значки — наши SVG (Icon), не знаки Windows
    expect(rows.every((r) => r.querySelector('.dp-ans-open svg'))).toBe(true)
  })

  it('«Întârzie»: минуты словом, висит, крестик говорит журналу «Am văzut»; у «Nu poate veni» крестик молчит', () => {
    vi.useFakeTimers()
    const onSeen = vi.fn()
    const onGone = vi.fn()
    const late = { ...A(1, 'ok', undefined, 'Rusu Ion'), late: 20 }
    render(<AnswerToasts plates={plates(late, A(2, 'cant'))} onOpen={() => {}} onGone={onGone} onSeen={onSeen} />)
    const row = document.querySelector('[data-appt="1"]') as HTMLElement
    expect([row.textContent, row.classList.contains('late')]).toEqual(['Rusu Ion · luni 30.11, 14:30 — întârzie ~20 min', true])
    act(() => { vi.advanceTimersByTime(60_000) })
    expect(onGone).not.toHaveBeenCalled()
    fireEvent.click(document.querySelector('[data-appt="2"] .t-x')!)
    expect(onSeen).not.toHaveBeenCalled()
    fireEvent.click(row.querySelector('[aria-label="Am văzut"]')!)
    expect(onSeen).toHaveBeenCalledWith(late, 20)
    expect(onGone).toHaveBeenCalledTimes(2)
  })

  it('опоздание закрыли в другом месте — его плашка уходит сама, чужие стоят', () => {
    const late = { ...A(1, 'ok'), late: 20 }
    const s = plates(late, A(2, 'cant'))
    expect(dropSeenLate(s, [late, A(2, 'cant')])).toBe(s)
    expect(dropSeenLate(s, [A(1, 'ok'), A(2, 'cant')]).map((p) => aOf(p).id)).toEqual([2])
    // то же нажатие без минут — не новый ответ: «a confirmat» после крестика не всплывает
    expect(newAnswers(answerKeys([late]), [A(1, 'ok')])).toEqual([])
    // «Vin» и опоздание одной секунды — два разных ответа
    expect(newAnswers(answerKeys([A(1, 'ok')]), [late])).toEqual([late])
  })

  it('пусто — ничего в разметке', () => {
    render(<AnswerToasts plates={[]} onOpen={() => {}} onGone={() => {}} />)
    expect(document.querySelector('.dp-ans')).toBeNull()
  })

  it(`«Vin» уходит сама через ${ANSWER_MS / 1000} с (сперва гаснет), «Nu poate veni» висит до крестика`, () => {
    vi.useFakeTimers()
    allowMotion()
    const onGone = vi.fn()
    const p = plates(A(1, 'cant'), A(2, 'ok'))
    render(<AnswerToasts plates={p} onOpen={() => {}} onGone={onGone} />)
    act(() => { vi.advanceTimersByTime(ANSWER_MS - 1) })
    expect(document.querySelector('.dp-ans-w.out')).toBeNull()
    act(() => { vi.advanceTimersByTime(1) })
    expect(document.querySelector('[data-appt="2"]')!.closest('.dp-ans-w')!.classList.contains('out')).toBe(true)
    expect(onGone).not.toHaveBeenCalled()                          // гаснет ступень, потом уходит
    act(() => { vi.advanceTimersByTime(1000) })
    expect(onGone).toHaveBeenCalledWith(p[1]!.key)
    expect(onGone).toHaveBeenCalledTimes(1)
    act(() => { vi.advanceTimersByTime(60_000) })                  // «Nu poate veni» висит
    expect(onGone).toHaveBeenCalledTimes(1)
    fireEvent.click(document.querySelector('[data-appt="1"] .t-x')!)
    act(() => { vi.advanceTimersByTime(1000) })
    expect(onGone).toHaveBeenLastCalledWith(p[0]!.key)
  })

  it('без движения — уходит сразу, без затухания', () => {
    vi.useFakeTimers()
    const onGone = vi.fn()
    const p = plates(A(2, 'ok'))
    render(<AnswerToasts plates={p} onOpen={() => {}} onGone={onGone} />)
    act(() => { vi.advanceTimersByTime(ANSWER_MS) })
    expect(onGone).toHaveBeenCalledWith(p[0]!.key)
  })

  it('нажатие на плашку открывает визит и убирает плашку', () => {
    const onOpen = vi.fn()
    const onGone = vi.fn()
    const p = plates(A(7, 'cant'))
    render(<AnswerToasts plates={p} onOpen={onOpen} onGone={onGone} />)
    fireEvent.click(document.querySelector('.dp-ans-open')!)
    expect(onOpen).toHaveBeenCalledWith(aOf(p[0]))
    expect(onGone).toHaveBeenCalledWith(p[0]!.key)
  })
})

/* Плашки о местах (Premium, «Locuri eliberate»): просьба места ссылкой и автоперенос — из разницы
   двух конвертов `desk.earlier`, в ту же стопку, по правилам первого показа ответов. */
describe('answers: плашки о местах', () => {
  const who = (appt: number, name: string, state?: 'want' | 'sent', at = '14:32'): PlacePerson => ({
    appt, pid: appt + 100, q: 1, name, phone: '', now: 'marți 08.12, 10:00',
    ...(state ? { sms: { state, at, why: '', why_text: '' } } : {}),
  })
  const E = (people: PlacePerson[], auto = false): DeskEarlier => ({
    n: 1, n_wait: 1, waiting: [],
    places: [{ id: 5, doctor_id: 'd1', doctor: 'Dr. Test', when: 'joi 03.12, 14:00', date: '2026-12-03', time: '14:00',
      minutes: 30, cause: 'cancel', n: people.length, people }],
    moved: auto ? [{ id: 6, pid: 107, appt: 7, name: 'Rotaru Mihai', doctor: 'Dr. Test', to: 'vineri 04.12, 09:30',
      date: '2026-12-04', from: 'luni 07.12, 10:00', by: 'automat' }] : [],
  })

  it('первый показ — ничего; плашки выключены (`answers === null`) — память забывается', () => {
    expect(newPlaces(null, E([who(1, 'Popescu Ana', 'want')], true))).toEqual([])
    expect(placeKeys(E([who(1, 'Popescu Ana', 'want')]), false)).toBeNull()
  })

  it('новое: просьба места (нажатие ссылкой) и автоперенос; SMS без ответа — не новость', () => {
    const prev = placeKeys(E([who(1, 'Popescu Ana', 'sent')]), true)
    const got = newPlaces(prev, E([who(1, 'Popescu Ana', 'want')], true))
    expect(got.map((x) => [x.p.kind, x.p.name])).toEqual([['want', 'Popescu Ana'], ['auto', 'Rotaru Mihai']])
    expect(got[1]!.p).toMatchObject({ appt: 7, date: '2026-12-04' })
    // тот же конверт ещё раз — пусто
    expect(newPlaces(placeKeys(E([who(1, 'Popescu Ana', 'want')], true), true),
      E([who(1, 'Popescu Ana', 'want')], true))).toEqual([])
    // в стопку — к ответам, снизу
    const s = stackPlaces(stackAnswers([], [A(1, 'ok')]), got)
    expect(s.map((p) => p.key)).toEqual([answerKey(A(1, 'ok')), got[0]!.key, got[1]!.key])
  })

  it('«joi 03.12, 14:00» → «joi 14:00»; иное — как есть', () => {
    expect(shortWhen('joi 03.12, 14:00')).toBe('joi 14:00')
    expect(shortWhen('mâine')).toBe('mâine')
  })

  it('вид: просьба — будильник, янтарь, висит до крестика, щелчок — раздел мест; автоперенос — уходит сам', () => {
    vi.useFakeTimers()
    const onPlace = vi.fn()
    const onGone = vi.fn()
    const got = newPlaces(new Set(), E([who(1, 'Popescu Ana', 'want')], true))
    render(<AnswerToasts plates={got} onOpen={() => {}} onPlace={onPlace} onGone={onGone} />)
    const rows = Array.from(document.querySelectorAll('.toastbox.dp-ans .banner.dp-ans-t'))
    expect(rows.map((r) => r.textContent)).toEqual([
      'Popescu Ana · vrea locul de joi 14:00 (SMS)',
      'Rotaru Mihai · programare mutată automat pe vineri 09:30',
    ])
    expect(rows[0]!.classList.contains('cant')).toBe(true)
    expect(rows[1]!.classList.contains('cant')).toBe(false)
    expect(rows[0]!.querySelector<HTMLElement>('.dp-ans-open')!.title).toBe('Deschide locurile')
    expect(rows[1]!.querySelector<HTMLElement>('.dp-ans-open')!.title).toBe('Deschide vizita')
    act(() => { vi.advanceTimersByTime(ANSWER_MS) })
    expect(onGone).toHaveBeenCalledTimes(1)
    expect(onGone).toHaveBeenCalledWith(got[1]!.key)
    fireEvent.click(rows[0]!.querySelector('.dp-ans-open')!)
    expect(onPlace).toHaveBeenCalledWith(got[0])
  })
})
