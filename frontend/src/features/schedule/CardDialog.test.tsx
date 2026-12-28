import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CardDialog } from './CardDialog'
import { ConfirmHost } from '../../components/ConfirmHost'
import type { ServiceOption, StatusAction, VisitCardView } from './day'
import type { NextAsk } from './next'
import { ApiError } from '../../types/api'

/* Окно визита в две колонки со шкалой: исходы — матрица СЕРВЕРА, окно делит её по КЛАССУ кнопки;
   «можно ли» сменить процедуру тоже решает сервер. Отказ печатается В ОКНЕ. */

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() } }
})

const OPTIONS: ServiceOption[] = [
  { id: 'consult', label: 'Consultație' },
  { id: 'pain', label: 'Durere acută' },
  { id: 'long', label: 'Tratament lung' },
]

/* Копия серверной матрицы `core/visits._ACT_BUTTONS` — слова и классы те же,
   что печатает `all_status_actions`. */
const ASK_REOPEN = 'Redeschideți programarea (înapoi la «programată»)?'
const ASK_CANCEL = 'Anulați programarea? Ea dispare din grila zilei; o puteți redeschide din «Lista zilei».'
const REOPEN: StatusAction = { to: 'confirmed', cls: 'b-reopen', label: 'Redeschide', confirm: ASK_REOPEN }
const BY = [{ key: 'pacient', label: 'A anulat pacientul' }, { key: 'clinica', label: 'A anulat clinica' }]
const MATRIX: Record<'confirmed' | 'waiting' | 'arrived' | 'done' | 'noshow' | 'cancelled', StatusAction[]> = {
  confirmed: [
    { to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
    { to: 'arrived', cls: 'b-arrived', label: 'În cabinet', confirm: '' },
    { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' },
    { to: 'noshow', cls: 'b-noshow', label: 'Nu a venit', confirm: '' },
    { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: ASK_CANCEL, by: BY },
  ],
  waiting: [
    { to: 'arrived', cls: 'b-arrived', label: 'În cabinet', confirm: '' },
    { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' },
    { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: ASK_CANCEL, by: BY },
  ],
  arrived: [
    { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' },
    { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: ASK_CANCEL, by: BY },
  ],
  done: [REOPEN], noshow: [REOPEN], cancelled: [REOPEN],
}

function card(over: Partial<VisitCardView> = {}): VisitCardView {
  return {
    time: '09:00', name: 'Ion Popa', service: 'Consultație', doctor: 'Dr. Activ Doi',
    phone: '069000000', age: 41, comment: '', status: 'confirmed', pid: 7, rec: false,
    call: '', callable: false, service_id: 'consult', service_edit: true, ...over,
  }
}

const onClose = vi.fn()
const ok = async () => true

interface ShowOpts {
  actions?: StatusAction[]
  ladder?: StatusAction[]
  note?: string
  onService?: (sid: string, fail: (t: string) => void) => Promise<boolean>
  onDuration?: (minutes: number, fail: (t: string) => void) => Promise<boolean>
  onStatus?: (to: string) => Promise<boolean>
  onComment?: (text: string, was?: string, fail?: (t: string) => void) => Promise<boolean>
  onCall?: (result: '' | 'ok' | 'noanswer') => Promise<boolean>
  onLateSeen?: (minutes: number) => Promise<boolean>
  onMove?: () => void
  onNext?: (ask: NextAsk) => void
  busy?: boolean
}

function show(c: VisitCardView, o: ShowOpts = {}) {
  return render(<CardDialog open id={1} card={c} actions={o.actions ?? []} note={o.note ?? ''}
    back="/admin/all" busy={o.busy ?? false} onClose={onClose}
    onComment={o.onComment ?? ok} onStatus={o.onStatus ?? ok}
    {...(o.onService ? { onService: o.onService } : {})}
    {...(o.onDuration ? { onDuration: o.onDuration } : {})}
    {...(o.onCall ? { onCall: o.onCall } : {})}
    {...(o.onLateSeen ? { onLateSeen: o.onLateSeen } : {})}
    {...(o.onMove ? { onMove: o.onMove } : {})}
    {...(o.onNext ? { onNext: o.onNext } : {})}
    {...(o.ladder ? { ladder: o.ladder } : {})} />)
}

const q = (sel: string) => document.querySelector(sel)
const texts = (sel: string) => Array.from(document.querySelectorAll(sel)).map((b) => b.textContent?.trim())
const pen = () => q('dialog button[aria-label="Schimbă procedura"]') as HTMLButtonElement | null
const picker = () => q('dialog form.dp-card-svc select[aria-label="Procedura"]') as HTMLSelectElement | null
const options = () => Array.from(picker()?.options ?? []).map((o) => [o.value, o.textContent, o.disabled])
const svcBtn = () => Array.from(document.querySelectorAll('dialog form.dp-card-svc button'))
  .find((b) => b.textContent?.trim() === 'Schimbă') as HTMLButtonElement
const svcCancel = () => Array.from(document.querySelectorAll('dialog form.dp-card-svc button'))
  .find((b) => b.textContent?.trim() === 'Renunță') as HTMLButtonElement
const banner = () => q('dialog form[aria-label="Procedura"] .banner.err')?.textContent ?? ''
const btn = (word: string) => Array.from(document.querySelectorAll('dialog button'))
  .find((b) => b.textContent?.trim() === word) as HTMLButtonElement
const area = () => q('dialog textarea') as HTMLTextAreaElement
const saveBtn = () => Array.from(document.querySelectorAll('dialog .dp-card-cmt button'))
  .find((b) => b.textContent?.includes('Salvează comentariul')) as HTMLButtonElement | undefined

beforeEach(() => {
  get.mockResolvedValue({ data: { service_id: 'consult', options: OPTIONS }, code: '', text: '',
    tone: 'ok' })
})
afterEach(() => { cleanup(); onClose.mockClear(); get.mockReset(); vi.restoreAllMocks() })

describe('окно визита: ряд исходов', () => {
  const foot = () => ({
    next: texts('dialog .dp-card-side .dp-card-next'),
    steps: texts('dialog .dp-card-side .dp-card-step:not(.reopen)'),
    reopen: texts('dialog .dp-card-step.reopen'),
    neg: texts('dialog .dp-card-neg button'),
  })

  it('programată: следующий шаг — одна большая кнопка, ступени контуром, исключения тихой строкой', () => {
    show(card(), { actions: MATRIX.confirmed })
    expect(foot()).toEqual({ next: ['A venit'], steps: ['În cabinet', 'Finalizat'], reopen: [],
      neg: ['Nu a venit', 'Anulează'] })
    /* цветных кнопок ряда нет — ни одной `.bstat` в окне */
    expect(document.querySelectorAll('dialog .bstat').length).toBe(0)
  })

  it('a venit → «În cabinet» крупно; în cabinet → «Finalizat» крупно; «Anulează» остаётся тихой', () => {
    show(card({ status: 'waiting' }), { actions: MATRIX.waiting })
    expect(foot()).toEqual({ next: ['În cabinet'], steps: ['Finalizat'], reopen: [], neg: ['Anulează'] })
    cleanup()
    show(card({ status: 'arrived' }), { actions: MATRIX.arrived })
    expect(foot()).toEqual({ next: ['Finalizat'], steps: [], reopen: [], neg: ['Anulează'] })
  })

  it('закрытый визит (finalizat, nu a venit, anulat): только «Redeschide» контуром', () => {
    for (const st of ['done', 'noshow', 'cancelled'] as const) {
      show(card({ status: st }), { actions: MATRIX[st] })
      expect(foot()).toEqual({ next: [], steps: [], reopen: ['Redeschide'], neg: [] })
      cleanup()
    }
  })

  it('надгробие: кнопок не прислали — ни ряда, ни тихой строки', () => {
    show(card(), { actions: [], note: 'Programarea nu mai există.' })
    expect(q('dialog .dp-card-next, dialog .dp-card-step')).toBeNull()
    expect(q('dialog .dp-card-neg')).toBeNull()
    expect(q('dialog .banner.err')?.textContent).toBe('Programarea nu mai există.')
  })

  it('«Anulează» спрашивает, кто отменил: выбранный ответ уходит вторым аргументом и закрывает окно', async () => {
    const onStatus = vi.fn(async () => true)
    render(<ConfirmHost />)
    show(card(), { actions: MATRIX.confirmed, onStatus })
    await act(async () => {
      fireEvent.click(Array.from(document.querySelectorAll('dialog .dp-card-neg button'))
        .find((b) => b.textContent === 'Anulează') as HTMLButtonElement)
    })
    const ask = document.querySelector('dialog.dp-ask') as HTMLDialogElement
    await waitFor(() => expect(ask.open).toBe(true))
    await act(async () => {
      fireEvent.click(Array.from(ask.querySelectorAll('button')).find((b) => b.textContent === 'A anulat clinica')!)
    })
    await waitFor(() => expect(onStatus).toHaveBeenCalledWith('cancelled', 'clinica'))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('следующий шаг и ступень шлют свой `to` без вопроса; «Anulează» и «Redeschide» — с серверным словом', async () => {
    const onStatus = vi.fn(async () => true)
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    show(card(), { actions: MATRIX.confirmed, onStatus })
    await act(async () => { fireEvent.click(q('dialog .dp-card-next') as HTMLButtonElement) })
    expect(onStatus).toHaveBeenLastCalledWith('waiting', undefined)
    await act(async () => { fireEvent.click(q('dialog .dp-card-step') as HTMLButtonElement) })
    expect(onStatus).toHaveBeenLastCalledWith('arrived', undefined)
    expect(ask).not.toHaveBeenCalled()
    await act(async () => {
      fireEvent.click(Array.from(document.querySelectorAll('dialog .dp-card-neg button'))
        .find((b) => b.textContent === 'Anulează') as HTMLButtonElement)
    })
    expect(ask).toHaveBeenLastCalledWith(ASK_CANCEL)
    expect(onStatus).toHaveBeenCalledTimes(2)       // отказ в вопросе — запроса нет
    cleanup()
    show(card({ status: 'done' }), { actions: MATRIX.done, onStatus })
    await act(async () => { fireEvent.click(q('dialog .dp-card-step.reopen') as HTMLButtonElement) })
    expect(ask).toHaveBeenLastCalledWith(ASK_REOPEN)
    expect(onStatus).toHaveBeenCalledTimes(2)
  })

  it('деление — по классу сервера: незнакомый класс — ступень, а не исключение', () => {
    show(card(), { actions: [{ to: 'waiting', cls: 'b-wait', label: 'A venit', confirm: '' }] })
    expect(foot()).toEqual({ next: ['A venit'], steps: [], reopen: [], neg: [] })
  })

  it('пока команда в полёте — все кнопки исхода заперты', () => {
    show(card(), { actions: MATRIX.confirmed, busy: true })
    expect(Array.from(document.querySelectorAll('dialog .dp-card-next, dialog .dp-card-step, dialog .dp-card-neg button'))
      .every((b) => (b as HTMLButtonElement).disabled)).toBe(true)
  })
})

describe('окно визита: факты, ссылки, звонок, комментарий', () => {
  it('факты — таблицей «Procedura / Medic», возраст и телефон — в шапке; ссылки — кнопки списка действий', () => {
    show(card())
    expect(Array.from(document.querySelectorAll('dialog .dp-card-facts > div'))
      .map((r) => [r.querySelector('dt')?.textContent, r.querySelector('dd')?.textContent]))
      .toEqual([['Procedura', 'Consultație'], ['Medic', 'Dr. Activ Doi']])
    expect(q('dialog .dlg-head .dp-card-t')?.textContent).toBe('09:00 — Ion Popa41 ani · 069000000')
    expect(Array.from(document.querySelectorAll('dialog .dp-card-acts a.dp-card-act'))
      .map((a) => [a.getAttribute('href'), a.textContent?.trim()]))
      .toEqual([['/admin/patient/7', 'Fișa pacientului'], ['/admin/visit/1?back=%2Fadmin%2Fall', 'Completează consultația']])
  })

  it('«Mută» — чип рядом со ссылками, только когда экран дал перенос; у надгробия — нет, в полёте — заперт', () => {
    const moveBtn = () => q('dialog .dp-card-acts button.dp-card-move') as HTMLButtonElement | null
    show(card())
    expect(moveBtn()).toBeNull()
    cleanup()

    const onMove = vi.fn()
    show(card(), { onMove })
    expect(texts('dialog .dp-card-acts > *')).toEqual(['Fișa pacientului', 'Completează consultația', 'Mută'])
    fireEvent.click(moveBtn()!)
    expect(onMove).toHaveBeenCalledTimes(1)
    cleanup()

    /* запись без фиши: ссылок нет, а перенести её можно */
    show(card({ pid: null }), { onMove })
    expect(texts('dialog .dp-card-acts > *')).toEqual(['Mută'])
    cleanup()

    show(card(), { onMove, note: 'Programarea nu mai există.' })
    expect(moveBtn()).toBeNull()
    cleanup()

    show(card(), { onMove, busy: true })
    expect(moveBtn()?.disabled).toBe(true)
  })

  it('дневник заполнен — «Consultația»; без пациента — ссылок нет вовсе', () => {
    show(card({ rec: true }))
    expect(texts('dialog .dp-card-acts a')[1]).toBe('Consultația')
    cleanup()
    show(card({ pid: null }))
    /* без пациента и без переноса делать нечего — нет и подписи «Acțiuni» */
    expect(document.querySelectorAll('dialog .dp-card-acts').length).toBe(0)
    expect(q('dialog [role="group"][aria-label="Acțiuni"]')).toBeNull()
    expect(area()).toBeTruthy()
  })

  it('кнопка сохранения комментария — только у ТРОНУТОГО поля; сохранение закрывает окно, отказ — нет', async () => {
    let answer = false
    const onComment = vi.fn(async () => answer)
    show(card({ comment: 'vechi' }), { onComment })
    expect(saveBtn()).toBeUndefined()
    fireEvent.change(area(), { target: { value: 'vechi' } })     // то же слово — не правка
    expect(saveBtn()).toBeUndefined()
    fireEvent.change(area(), { target: { value: 'nou' } })
    expect(saveBtn()).toBeTruthy()
    await act(async () => { fireEvent.click(saveBtn() as HTMLButtonElement) })
    expect(onComment).toHaveBeenCalledWith('nou')
    expect(onClose).not.toHaveBeenCalled()
    expect(area().value).toBe('nou')
    answer = true
    await act(async () => { fireEvent.click(saveBtn() as HTMLButtonElement) })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('набранный комментарий уходит вместе с исходом: текст с прежним значением, затем статус, окно закрыто', async () => {
    const log: string[] = []
    const onComment = vi.fn(async () => { log.push('comment'); return true })
    const onStatus = vi.fn(async (to: string) => { log.push(to); return true })
    show(card({ comment: 'vechi' }), { actions: MATRIX.confirmed, onComment, onStatus })
    fireEvent.change(area(), { target: { value: 'alergie la latex' } })
    await act(async () => { fireEvent.click(btn('A venit')) })
    expect(log).toEqual(['comment', 'waiting'])
    expect(onComment).toHaveBeenCalledWith('alergie la latex', 'vechi', expect.any(Function))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('отказ комментария исход не отменяет: статус ушёл, окно с текстом и словами отказа осталось', async () => {
    const onComment = vi.fn(async (_t: string, _w?: string, fail?: (t: string) => void) => {
      fail?.('Comentariul a fost schimbat'); return false
    })
    const onStatus = vi.fn(async () => true)
    show(card({ comment: 'vechi' }), { actions: MATRIX.confirmed, onComment, onStatus })
    fireEvent.change(area(), { target: { value: 'nou' } })
    await act(async () => { fireEvent.click(btn('A venit')) })
    expect(onStatus).toHaveBeenCalledWith('waiting', undefined)
    expect(onClose).not.toHaveBeenCalled()
    expect(area().value).toBe('nou')
    expect(document.querySelector('.dp-card-cmt [role=alert]')?.textContent).toBe('Comentariul a fost schimbat')
  })

  it('отказ исхода комментарий не теряет: он записан, повторный щелчок его не шлёт второй раз', async () => {
    const onComment = vi.fn(async () => true)
    show(card({ comment: 'vechi' }), { actions: MATRIX.confirmed, onComment, onStatus: async () => false })
    fireEvent.change(area(), { target: { value: 'nou' } })
    await act(async () => { fireEvent.click(btn('A venit')) })
    await act(async () => { fireEvent.click(btn('A venit')) })
    expect(onComment).toHaveBeenCalledTimes(1)
    expect(area().value).toBe('nou')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('«Mută» с набранным комментарием сперва пишет его; отказ — остаёмся в окне', async () => {
    let answer = false
    const onComment = vi.fn(async () => answer)
    const onMove = vi.fn()
    show(card(), { onComment, onMove })
    fireEvent.change(area(), { target: { value: 'nou' } })
    await act(async () => { fireEvent.click(btn('Mută')) })
    expect(onMove).not.toHaveBeenCalled()
    answer = true
    await act(async () => { fireEvent.click(btn('Mută')) })
    expect(onMove).toHaveBeenCalledTimes(1)
    expect(onComment).toHaveBeenCalledTimes(2)
  })

  it('приехавший комментарий пересевает ЧИСТОЕ поле (кнопки нет); тронутое остаётся с кнопкой', () => {
    const r = show(card({ comment: 'a' }))
    r.rerender(<CardDialog open id={1} card={card({ comment: 'b' })} actions={[]} back="/admin/all"
      busy={false} onClose={onClose} onComment={ok} onStatus={ok} />)
    expect(area().value).toBe('b')
    expect(saveBtn()).toBeUndefined()
    fireEvent.change(area(), { target: { value: 'al meu' } })
    r.rerender(<CardDialog open id={1} card={card({ comment: 'c' })} actions={[]} back="/admin/all"
      busy={false} onClose={onClose} onComment={ok} onStatus={ok} />)
    expect(area().value).toBe('al meu')
    expect(saveBtn()).toBeTruthy()
  })

  it('сегмент звонка: щелчок ставит отметку, горит отмеченный, щелчок по горящему СНИМАЕТ (= «Anulează bifa»)', async () => {
    const onCall = vi.fn(async () => true)
    const seg = () => Array.from(document.querySelectorAll('dialog .dp-card-call .dp-card-seg-b')) as HTMLButtonElement[]
    show(card({ callable: true }), { onCall })
    expect(seg().map((b) => [b.textContent?.trim(), b.getAttribute('aria-pressed')]))
      .toEqual([['Confirmat', 'false'], ['Nu răspunde', 'false']])
    await act(async () => { fireEvent.click(seg()[0] as HTMLButtonElement) })
    expect(onCall).toHaveBeenLastCalledWith('ok')
    expect(onClose).not.toHaveBeenCalled()                       // окно остаётся открытым
    cleanup()
    show(card({ callable: true, call: 'ok' }), { onCall })
    expect(seg().map((b) => [b.getAttribute('aria-pressed'), b.classList.contains('on')]))
      .toEqual([['true', true], ['false', false]])
    await act(async () => { fireEvent.click(seg()[0] as HTMLButtonElement) })
    expect(onCall).toHaveBeenLastCalledWith('')
    await act(async () => { fireEvent.click(seg()[1] as HTMLButtonElement) })
    expect(onCall).toHaveBeenLastCalledWith('noanswer')
  })

  it('ответ пациента ссылкой (Premium): «Confirmat · pacient» горит со строкой «когда», звонок стойки — без неё', () => {
    const seg = () => Array.from(document.querySelectorAll('dialog .dp-card-call .dp-card-seg-b')) as HTMLButtonElement[]
    show(card({ callable: true, call: 'ok', call_via: 'sms', call_at: '27.11, 10:04' }), { onCall: ok })
    expect(seg().map((b) => [b.textContent?.trim(), b.getAttribute('aria-pressed')]))
      .toEqual([['Confirmat · pacient', 'true'], ['Nu răspunde', 'false']])
    expect(q('dialog .dp-card-when')!.textContent).toBe('pacientul a apăsat „Vin” · 27.11, 10:04')
    expect(q('dialog .dp-card-cant')).toBeNull()
    cleanup()
    // та же отметка звонком стойки — прежний вид: ни «· pacient», ни строки времени
    show(card({ callable: true, call: 'ok', call_via: '', call_at: '' }), { onCall: ok })
    expect(seg()[0]!.textContent?.trim()).toBe('Confirmat')
    expect(q('dialog .dp-card-when')).toBeNull()
  })

  it('«Nu poate veni · pacient»: сегмент не горит, жёлтая полоса с трубкой и словами; снятие — «Confirmat» или щелчок', async () => {
    const onCall = vi.fn(async () => true)
    const seg = () => Array.from(document.querySelectorAll('dialog .dp-card-call .dp-card-seg-b')) as HTMLButtonElement[]
    show(card({ callable: true, call: 'cant', call_via: 'sms', call_at: '27.11, 10:04' }), { onCall })
    expect(seg().map((b) => b.getAttribute('aria-pressed'))).toEqual(['false', 'false'])
    const bar = q('dialog .dp-card-cant') as HTMLElement
    expect(bar.getAttribute('role')).toBe('status')
    expect(bar.querySelector('svg')).toBeTruthy()
    expect(bar.querySelector('b')!.textContent).toBe('Nu poate veni · pacient')
    expect(bar.querySelector('span')!.textContent).toBe('pacientul a apăsat „Nu pot veni” · 27.11, 10:04. '
      + 'Sunați pacientul. Vizita rămâne în jurnal până o mutați sau o anulați.')
    expect(q('dialog .dp-card-when')).toBeNull()
    // стойка дозвонилась — обычная отметка звонком, ответ ссылкой перекрыт
    await act(async () => { fireEvent.click(seg()[0] as HTMLButtonElement) })
    expect(onCall).toHaveBeenLastCalledWith('ok')
    await act(async () => { fireEvent.click(seg()[1] as HTMLButtonElement) })
    expect(onCall).toHaveBeenLastCalledWith('noanswer')
    cleanup()
    // отметку сняли (канал принёс пусто) — полосы нет
    show(card({ callable: true, call: '', call_via: '', call_at: '' }), { onCall })
    expect(q('dialog .dp-card-cant')).toBeNull()
    expect(q('dialog .dp-card-when')).toBeNull()
  })

  it('«Întârzie»: полоса с минутами, часом нажатия и прежним часом визита; крестик «Am văzut» зовёт команду, окно стоит', async () => {
    const onLateSeen = vi.fn<(minutes: number) => Promise<boolean>>(async () => true)
    const late = { min: 20, at: '12.01, 13:38' }
    show(card({ time: '14:00', callable: true, call: 'ok', call_via: 'sms', call_at: '12.01, 13:38', late }), { onCall: ok, onLateSeen })
    const bar = q('dialog .dp-card-cant.late') as HTMLElement
    expect(bar.querySelector('b')!.textContent).toBe('Întârzie ~20 min · pacient')
    expect(bar.querySelector('span')!.textContent)
      .toBe('Pacientul a apăsat „Întârzii” · 12.01, 13:38. Ora vizitei rămâne 14:00.')
    await act(async () => { fireEvent.click(bar.querySelector('[aria-label="Am văzut"]') as HTMLButtonElement) })
    expect(onLateSeen.mock.calls).toEqual([[20]])
    expect(onClose).not.toHaveBeenCalled()
    cleanup()
    // визит уже не отметить звонком, а предупреждение стоит
    show(card({ callable: false, late }), { onCall: ok, onLateSeen })
    expect(q('dialog .dp-card-cant.late')).toBeTruthy()
    cleanup()
    show(card({ callable: true }), { onCall: ok, onLateSeen })
    expect(q('dialog .dp-card-cant.late')).toBeNull()
  })

  it('callable false, без колбэка или у надгробия — сегмента звонка нет', () => {
    show(card({ callable: false }), { onCall: ok })
    expect(q('dialog .dp-card-call')).toBeNull()
    cleanup()
    show(card({ callable: true }))
    expect(q('dialog .dp-card-call')).toBeNull()
    cleanup()
    show(card({ callable: true }), { onCall: ok, note: 'Programarea nu mai există.' })
    expect(q('dialog .dp-card-call')).toBeNull()
  })
})

describe('окно визита: смена процедуры', () => {
  it('список — ответ сервера для ЭТОГО визита; карандаш раскрывает его: нынешняя выбрана, без перемены отправлять нечего', async () => {
    show(card(), { onService: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    expect(get).toHaveBeenCalledWith('/schedule/appointments/1/service', expect.anything())
    expect(picker()).toBeNull()                                   // до карандаша списка на экране нет
    fireEvent.click(pen() as HTMLButtonElement)
    expect(options()).toEqual([['consult', 'Consultație', false], ['pain', 'Durere acută', false],
      ['long', 'Tratament lung', false]])
    expect(picker()?.value).toBe('consult')
    expect(svcBtn().disabled).toBe(true)
    expect(pen()).toBeNull()                                      // карандаш уступил место списку
  })

  it('сервер снял флаг (закрытый визит, врач в отпуске) — окно не спрашивает, карандаша нет', async () => {
    show(card({ status: 'done', service_edit: false }), { onService: ok })
    await act(async () => {})
    expect(get).not.toHaveBeenCalled()
    expect(pen()).toBeNull()
  })

  it('без колбэка экрана и у надгробия — не спрашивает и карандаша нет', async () => {
    show(card())
    await act(async () => {})
    cleanup()
    show(card(), { onService: ok, note: 'Programarea nu mai există — reîmprospătați pagina' })
    await act(async () => {})
    expect(get).not.toHaveBeenCalled()
    expect(pen()).toBeNull()
  })

  it('пустой список или отказ сети — карандаша нет, остальное окно живёт', async () => {
    get.mockResolvedValueOnce({ data: { service_id: 'consult', options: [] }, code: '', text: '',
      tone: 'ok' })
    show(card(), { onService: ok })
    await act(async () => {})
    expect(pen()).toBeNull()
    cleanup()
    get.mockRejectedValueOnce(new Error('offline'))
    show(card(), { onService: ok })
    await act(async () => {})
    expect(pen()).toBeNull()
    expect(area()).toBeTruthy()
  })

  it('нынешней услуги нет среди разрешённых — она первой строкой и не выбирается', async () => {
    show(card({ service: 'Albire veche', service_id: '' }), { onService: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    expect(options()[0]).toEqual(['', 'Albire veche', true])
    expect(picker()?.value).toBe('')
  })

  it('выбрали другую — уходит ключ услуги, удача закрывает окно', async () => {
    const onService = vi.fn(async () => true)
    show(card(), { onService })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    fireEvent.change(picker() as HTMLSelectElement, { target: { value: 'long' } })
    expect(svcBtn().disabled).toBe(false)
    await act(async () => { fireEvent.click(svcBtn()) })
    expect(onService).toHaveBeenCalledWith('long', expect.any(Function))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('«Renunță» прячет список и возвращает нетронутый выбор', async () => {
    show(card(), { onService: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    fireEvent.change(picker() as HTMLSelectElement, { target: { value: 'long' } })
    fireEvent.click(svcCancel())
    expect(picker()).toBeNull()
    expect(pen()).toBeTruthy()
    fireEvent.click(pen() as HTMLButtonElement)
    expect(picker()?.value).toBe('consult')
  })

  it('отказ сервера — словом в окне, окно открыто, выбор остаётся', async () => {
    const onService = vi.fn(async (_sid: string, fail: (t: string) => void) => {
      fail('Intervalul este deja ocupat la acest medic')
      return false
    })
    show(card(), { onService })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    fireEvent.change(picker() as HTMLSelectElement, { target: { value: 'long' } })
    await act(async () => { fireEvent.click(svcBtn()) })
    await waitFor(() => expect(banner()).toBe('Intervalul este deja ocupat la acest medic'))
    expect(onClose).not.toHaveBeenCalled()
    expect(picker()?.value).toBe('long')
    // другой выбор снимает слово прежнего отказа
    fireEvent.change(picker() as HTMLSelectElement, { target: { value: 'pain' } })
    expect(banner()).toBe('')
  })

  it('смена со второго рабочего места пересевает нетронутый выбор, тронутый — нет', async () => {
    const r = show(card(), { onService: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    r.rerender(<CardDialog open id={1} card={card({ service: 'Durere acută', service_id: 'pain' })}
      actions={[]} back="/admin/all" busy={false} onClose={onClose} onComment={ok}
      onStatus={ok} onService={ok} />)
    expect(picker()?.value).toBe('pain')
    fireEvent.change(picker() as HTMLSelectElement, { target: { value: 'long' } })
    r.rerender(<CardDialog open id={1} card={card({ service_id: 'consult' })}
      actions={[]} back="/admin/all" busy={false} onClose={onClose} onComment={ok}
      onStatus={ok} onService={ok} />)
    expect(picker()?.value).toBe('long')
    // тот же визит — список не спрашивается заново на каждой перерисовке
    expect(get).toHaveBeenCalledTimes(1)
  })
})

describe('окно визита: длительность', () => {
  const DURS = [5, 10, 15, 20, 30, 45, 60, 90, 120]
  const durPen = () => q('dialog button[aria-label="Schimbă durata"]') as HTMLButtonElement | null
  const durPicker = () => q('dialog form.dp-card-dur select[aria-label="Durată"]') as HTMLSelectElement | null
  const durBtn = (word: string) => Array.from(document.querySelectorAll('dialog form.dp-card-dur button'))
    .find((b) => b.textContent?.trim() === word) as HTMLButtonElement
  const durBanner = () => q('dialog form[aria-label="Durată"] .banner.err')?.textContent ?? ''
  const facts = () => q('dialog .dp-card-facts')?.textContent ?? ''
  const withDur = (over: Record<string, unknown> = {}) => {
    get.mockResolvedValue({ data: { service_id: 'consult', options: OPTIONS, dur: 30,
      dur_set: false, durations: DURS, dur_step: 5, dur_max: 240, ...over }, code: '', text: '', tone: 'ok' })
  }

  it('длительность — в строке фактов; карандаш раскрывает список сервера: нынешняя выбрана, без перемены отправлять нечего', async () => {
    withDur()
    show(card({ dur: 30 }), { onService: ok, onDuration: ok })
    await waitFor(() => expect(durPen()).toBeTruthy())
    expect(facts()).toContain('30 min')
    expect(durPicker()).toBeNull()
    fireEvent.click(durPen() as HTMLButtonElement)
    expect(Array.from(durPicker()?.options ?? []).map((o) => o.textContent))
      .toEqual(['5 min', '10 min', '15 min', '20 min', '30 min', '45 min', '60 min', '90 min', '120 min',
        'Altă durată…'])
    expect(durPicker()?.value).toBe('30')
    expect(durBtn('Schimbă').disabled).toBe(true)
  })

  it('«Altă durată…»: 35 уходит числом; не кратное 5 и выше потолка — кнопка выключена', async () => {
    withDur()
    const onDuration = vi.fn(async () => true)
    show(card({ dur: 30 }), { onService: ok, onDuration })
    await waitFor(() => expect(durPen()).toBeTruthy())
    fireEvent.click(durPen() as HTMLButtonElement)
    fireEvent.change(durPicker() as HTMLSelectElement, { target: { value: 'other' } })
    const inp = () => q('dialog form.dp-card-dur input.dp-dur-n') as HTMLInputElement
    expect(inp().value).toBe('30')
    for (const raw of ['37', '245', '']) {
      fireEvent.change(inp(), { target: { value: raw } })
      expect(durBtn('Schimbă').disabled).toBe(true)
      expect(q('dialog form.dp-card-dur .dp-dur-rule.bad')).toBeTruthy()
    }
    fireEvent.change(inp(), { target: { value: '35' } })
    expect(q('dialog form.dp-card-dur .dp-dur-rule.bad')).toBeNull()
    await act(async () => { fireEvent.click(durBtn('Schimbă')) })
    expect(onDuration).toHaveBeenCalledWith(35, expect.any(Function))
  })

  it('длительность вне быстрых значений (35) стоит первой строкой списка', async () => {
    withDur({ dur: 35 })
    show(card({ dur: 35 }), { onService: ok, onDuration: ok })
    await waitFor(() => expect(durPen()).toBeTruthy())
    fireEvent.click(durPen() as HTMLButtonElement)
    expect(durPicker()?.options[0]?.textContent).toBe('35 min')
    expect(durPicker()?.value).toBe('35')
  })

  it('выбрали 45 — уходит число минут, удача закрывает окно', async () => {
    withDur()
    const onDuration = vi.fn(async () => true)
    show(card({ dur: 30 }), { onService: ok, onDuration })
    await waitFor(() => expect(durPen()).toBeTruthy())
    fireEvent.click(durPen() as HTMLButtonElement)
    fireEvent.change(durPicker() as HTMLSelectElement, { target: { value: '45' } })
    await act(async () => { fireEvent.click(durBtn('Schimbă')) })
    expect(onDuration).toHaveBeenCalledWith(45, expect.any(Function))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('отказ сервера (сосед) — словом в окне, окно открыто, выбор остаётся', async () => {
    withDur()
    const onDuration = vi.fn(async (_m: number, fail: (t: string) => void) => {
      fail('Intervalul este deja ocupat la acest medic')
      return false
    })
    show(card({ dur: 30 }), { onService: ok, onDuration })
    await waitFor(() => expect(durPen()).toBeTruthy())
    fireEvent.click(durPen() as HTMLButtonElement)
    fireEvent.change(durPicker() as HTMLSelectElement, { target: { value: '60' } })
    await act(async () => { fireEvent.click(durBtn('Schimbă')) })
    await waitFor(() => expect(durBanner()).toBe('Intervalul este deja ocupat la acest medic'))
    expect(onClose).not.toHaveBeenCalled()
    expect(durPicker()?.value).toBe('60')
  })

  it('«Renunță» возвращает нетронутое; открыт всегда один список — процедура или длительность', async () => {
    withDur()
    show(card({ dur: 30 }), { onService: ok, onDuration: ok })
    await waitFor(() => expect(durPen()).toBeTruthy())
    fireEvent.click(durPen() as HTMLButtonElement)
    fireEvent.change(durPicker() as HTMLSelectElement, { target: { value: '90' } })
    fireEvent.click(pen() as HTMLButtonElement)                    // карандаш процедуры
    expect(durPicker()).toBeNull()
    expect(picker()).toBeTruthy()
    fireEvent.click(durPen() as HTMLButtonElement)
    expect(picker()).toBeNull()
    expect(durPicker()?.value).toBe('30')                          // выбор сброшен закрытием
    fireEvent.click(durBtn('Renunță'))
    expect(durPicker()).toBeNull()
    expect(durPen()).toBeTruthy()
  })

  it('длительность, заданная руками, — смена процедуры предупреждает, что её не тронет', async () => {
    withDur({ dur_set: true })
    show(card({ dur: 30 }), { onService: ok, onDuration: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    expect(q('dialog form.dp-card-svc .dp-card-kept')?.textContent)
      .toBe('Durata rămâne 30 min — aleasă manual.')
  })

  it('минуты услуги — в списке процедур («Consultație · 15 min»)', async () => {
    withDur({ options: [{ id: 'consult', label: 'Consultație', dur: 15 },
      { id: 'long', label: 'Tratament lung', dur: 120 }] })
    show(card({ dur: 15 }), { onService: ok, onDuration: ok })
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    expect(options().map((o) => o[1])).toEqual(['Consultație · 15 min', 'Tratament lung · 120 min'])
  })

  it('сервер снял флаг или нет колбэка — минуты видны, карандаша нет; нет поля — нет и строки', async () => {
    withDur()
    show(card({ dur: 30, status: 'done', service_edit: false }), { onService: ok, onDuration: ok })
    await act(async () => {})
    expect(facts()).toContain('30 min')
    expect(durPen()).toBeNull()
    cleanup()
    show(card({ dur: 30 }), { onService: ok })
    await act(async () => {})
    expect(durPen()).toBeNull()
    cleanup()
    show(card(), { onService: ok, onDuration: ok })
    await act(async () => {})
    expect(facts()).not.toContain('min')
    expect(durPen()).toBeNull()
  })
})

describe('окно визита: шкала и строка исхода', () => {
  const track = () => Array.from(document.querySelectorAll('dialog .dp-card-track li'))
    .map((li) => [li.firstChild?.textContent, li.className, li.querySelector('small')?.textContent])

  it('ступени — «Programat» и шаги матрицы; пройденные закрашены, текущая с ореолом, время — сервера', () => {
    show(card({ status: 'arrived', step_at: { waiting: '10:12', arrived: '10:21' } }),
      { actions: MATRIX.arrived, ladder: MATRIX.confirmed })
    expect(track()).toEqual([
      ['Programat', 'done', ''], ['A venit', 'done', '10:12'], ['În cabinet', 'done now', '10:21'], ['Finalizat', 'next', ''],
    ])
    expect(q('dialog .dp-card-track li[aria-current="step"]')?.firstChild?.textContent).toBe('În cabinet')
  })

  it('programată: текущая — «Programat»; без матрицы ступеней шкалы нет', () => {
    show(card(), { actions: MATRIX.confirmed, ladder: MATRIX.confirmed })
    expect(track().map((x) => x[1])).toEqual(['done now', 'next', '', ''])
    cleanup()
    show(card(), { actions: MATRIX.confirmed })
    expect(q('dialog .dp-card-track')).toBeNull()
  })

  it('отмена и неявка — строка исхода вместо шкалы: слово сервера с заглавной, когда, «Redeschide» в ней', () => {
    show(card({ status: 'cancelled', closed: { word: 'anulată de pacient', at: '12.12, 10:40' } }),
      { actions: MATRIX.cancelled, ladder: MATRIX.confirmed })
    expect(q('dialog .dp-card-track')).toBeNull()
    const line = q('dialog .dp-card-closed.cancelled') as HTMLElement
    expect(line.querySelector('span')?.textContent).toBe('Anulată de pacient · 12.12, 10:40')
    expect(texts('dialog .dp-card-closed .dp-card-step.reopen')).toEqual(['Redeschide'])
    /* «Redeschide» не повторяется справа */
    expect(q('dialog .dp-card-side .dp-card-step')).toBeNull()
    cleanup()
    show(card({ status: 'noshow', closed: { word: 'nu a venit', at: null } }),
      { actions: MATRIX.noshow, ladder: MATRIX.confirmed })
    expect(q('dialog .dp-card-closed.noshow span')?.textContent).toBe('Nu a venit')
  })

  it('завершённый — «Redeschide» справа, шкала целиком закрашена', () => {
    show(card({ status: 'done', step_at: { done: '11:05' } }), { actions: MATRIX.done, ladder: MATRIX.confirmed })
    expect(texts('dialog .dp-card-side .dp-card-step.reopen')).toEqual(['Redeschide'])
    expect(track().at(-1)).toEqual(['Finalizat', 'done now', '11:05'])
  })
})

describe('окно визита: шапка — только отметка звонка', () => {
  const pill = () => q('dialog .dlg-head .dp-card-pill')
  it('«Confirmat», «Confirmat · pacient», «Nu răspunde», «Nu poate veni · pacient»; без отметки пилюли нет', () => {
    const seen: (string | undefined)[][] = []
    for (const over of [{ call: 'ok' }, { call: 'ok', call_via: 'sms' }, { call: 'noanswer' }, { call: 'cant' }] as const) {
      show(card(over))
      seen.push([pill()?.className, pill()?.textContent?.trim()])
      cleanup()
    }
    expect(seen).toEqual([
      ['dp-card-pill ok', 'Confirmat'], ['dp-card-pill ok', 'Confirmat · pacient'],
      ['dp-card-pill no', 'Nu răspunde'], ['dp-card-pill no', 'Nu poate veni · pacient'],
    ])
    show(card())
    expect(pill()).toBeNull()
    /* единственная кнопка шапки — крестик: стенды жмут `.dlg-head button` */
    expect(document.querySelectorAll('dialog .dlg-head button').length).toBe(1)
  })
})

describe('окно визита: «Adaugă programare»', () => {
  const MODEL = {
    doctor: { dk: 'd2', name: 'Dr. Activ Doi' }, dur: 30, service: 'consult',
    person: { id: 7, name: 'Ion Popa', phone: '069000000', year: '1985', file_no: '', last: '' },
    targets: [{ weeks: 1, date: '2026-12-20', label: 'du 20.12' }, { weeks: 2, date: '2026-12-27', label: 'du 27.12' },
      { weeks: 4, date: '2027-01-10', label: 'du 10.01' }],
    booked: null, blocked: null,
  }
  const PLACE = { date: '2026-12-20', time: '09:00', found: true, shifted: false, note: [] }
  const add = () => Array.from(document.querySelectorAll('dialog .dp-card-act'))
    .find((b) => b.textContent?.trim() === 'Adaugă programare') as HTMLButtonElement | undefined
  beforeEach(() => {
    get.mockImplementation(async (path: string) => ({
      data: path.includes('/next/place') ? PLACE : path.endsWith('/next') ? MODEL : { service_id: 'consult', options: OPTIONS },
      code: '', text: '', tone: 'ok' }))
  })

  it('у живого визита с пациентом — первая в списке; блок недель встаёт на место списка, «Renunță» возвращает', async () => {
    const onNext = vi.fn()
    show(card(), { actions: MATRIX.confirmed, onNext })
    expect(texts('dialog .dp-card-acts > *')[0]).toBe('Adaugă programare')
    expect(get.mock.calls.some(([p]) => String(p).endsWith('/next'))).toBe(false)
    /* место раскрытого блока занято с открытия: заглушка в той же клетке, без кнопок и скрыта от чтеца */
    const ghost = q('dialog .dp-card-pile > .dp-card-ghost')
    expect([ghost?.getAttribute('aria-hidden'), ghost?.querySelector('button')]).toEqual(['true', null])
    await act(async () => { fireEvent.click(add()!) })
    await waitFor(() => expect(document.querySelectorAll('dialog .dp-card-wk').length).toBe(4))
    expect(q('dialog .dp-card-nx-h span')?.textContent).toBe('Programare nouă peste')
    /* список под блоком — та же клетка, недоступен и невидим */
    const list = q('dialog .dp-card-acts') as HTMLElement
    expect(list.hasAttribute('inert')).toBe(true)
    expect(list.getAttribute('aria-hidden')).toBe('true')
    expect(list.parentElement?.className).toBe('dp-card-pile')
    await act(async () => {
      fireEvent.click(Array.from(document.querySelectorAll('dialog .dp-card-wk')).find((b) => b.textContent?.includes('2 săptămâni'))!)
    })
    await waitFor(() => expect(onNext).toHaveBeenCalledWith({ id: 1, model: MODEL, place: PLACE }))
  })

  it('«Renunță» закрывает блок; без пациента, у надгробия и у завершённого кнопки нет', async () => {
    show(card(), { actions: MATRIX.confirmed, onNext: vi.fn() })
    await act(async () => { fireEvent.click(add()!) })
    await waitFor(() => expect(q('dialog .dp-card-nx-f')).toBeTruthy())
    await act(async () => {
      fireEvent.click(Array.from(document.querySelectorAll('dialog .dp-card-nx-f button'))
        .find((b) => b.textContent === 'Renunță') as HTMLButtonElement)
    })
    expect(q('dialog .dp-card-nx')).toBeNull()
    expect(q('dialog .dp-card-acts')?.hasAttribute('inert')).toBe(false)
    cleanup()
    for (const [c, note] of [[card({ pid: null }), ''], [card(), 'Programarea nu mai există.'],
      [card({ status: 'done' }), '']] as const) {
      show(c, { actions: [], onNext: vi.fn(), note })
      expect([add(), q('dialog .dp-card-ghost')]).toEqual([undefined, null])
      cleanup()
    }
  })

  it('отказ сервера — его слово в блоке, список остаётся под ним', async () => {
    get.mockImplementation(async (path: string) => {
      if (path.endsWith('/next')) throw new ApiError({ kind: 'conflict', code: 'next_closed', text: 'Nu se poate.' }, 'next_closed')
      return { data: { service_id: 'consult', options: OPTIONS }, code: '', text: '', tone: 'ok' }
    })
    show(card(), { actions: MATRIX.confirmed, onNext: vi.fn() })
    await act(async () => { fireEvent.click(add()!) })
    await waitFor(() => expect(q('dialog .dp-card-nx .banner.err')?.textContent).toBe('Nu se poate.'))
  })
})

describe('окно визита: строка лаборатории', () => {
  it('заказ к визиту — строкой слева; вся работа готова — зелёная', () => {
    show(card({ lab: [{ nr: 14, state: 'vine', due: '2026-12-20', work: 'Coroană', lab: 'Lab A' }] }))
    const row = q('dialog .dp-card-main .dp-card-lab') as HTMLElement
    expect(row.className).toBe('dp-card-lab')
    expect(row.textContent).toContain('Coroană')
    cleanup()
    show(card({ lab: [{ nr: 14, state: 'gata', due: '2026-12-10', work: 'Coroană', lab: 'Lab A' }] }))
    expect(q('dialog .dp-card-lab')?.className).toBe('dp-card-lab ok')
    cleanup()
    show(card())
    expect(q('dialog .dp-card-lab')).toBeNull()
  })
})
