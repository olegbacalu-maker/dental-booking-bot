import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../types/api'
import { CardDialog } from './CardDialog'
import type { VisitCardView } from './day'
import { LINK_WAIT_MS, copyLater } from './visitLink'

/* Ссылка на визит: код рождает только нажатие, ждём не дольше трёх секунд, отказ сети текста не отнимает. */

const { get, post, go } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), go: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post } }
})
vi.mock('../../hooks/useLoad', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../hooks/useLoad')>()
  return { ...real, defaultNavigate: go }
})

const OLD = 'Bună ziua! Vă așteptăm joi.'
const NEW = `${OLD}\nVizita dvs.: https://v.dentpilot.md/K7Q2MX`
const BACK = '/admin/all?date=2027-01-28'

const reply = (data: unknown) => ({ data, code: '', text: '', tone: 'ok' })
const linked = () => Promise.resolve(reply({ link: true, why: '', text: NEW }))
const bare = (why: string) => Promise.resolve(reply({ link: false, why, text: OLD }))
const closed = (text: string) => new ApiError({ kind: 'conflict', code: 'wa_closed', text }, text)
const card = (over: Partial<VisitCardView> = {}) => ({
  time: '15:30', name: 'Ana Popescu', service: 'Consultație', doctor: 'Dr. Elena Rusu', phone: '', age: 34, comment: '',
  status: 'confirmed', pid: 7, rec: false, call: '', callable: true, service_id: 'consult', service_edit: false, dur: 30, ...over,
}) as VisitCardView

const q = (s: string) => document.querySelector(s) as HTMLElement
const wa = () => q('.dp-card-wa')
const says = () => wa().querySelector('span[aria-hidden="false"]')?.textContent?.trim()
const ticket = () => q('.dp-card-talon')
const settle = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

async function open(page: boolean, over: Partial<VisitCardView> = {}, onComment = vi.fn(async () => true)) {
  get.mockResolvedValue(reply({ text: OLD, lang: 'ro', page }))
  render(<CardDialog open id={5} card={card(over)} actions={[]} back={BACK} busy={false} wa
    onClose={vi.fn()} onComment={onComment} onStatus={async () => true} onMove={vi.fn()} onTray={vi.fn()} />)
  await settle()
}
const press = async (b: HTMLElement) => { fireEvent.click(b); await settle() }

let clip: string
/** Буфер, который берёт обещание, как Edge; `ok = false` — у окна нет фокуса. */
function modernClipboard(ok = () => true) {
  const write = vi.fn(async ([item]: { data: Record<string, Promise<Blob>> }[]) => {
    const text = await (await item!.data['text/plain']!).text()
    if (!ok()) throw new DOMException('Document is not focused.', 'NotAllowedError')
    clip = text
  })
  vi.stubGlobal('ClipboardItem', class { data: unknown; constructor(d: unknown) { this.data = d } })
  Object.defineProperty(navigator, 'clipboard', { configurable: true,
    value: { write, writeText: vi.fn(async (t: string) => { if (!ok()) throw new Error('focus'); clip = t }) } })
  return write
}
/** Второй ПК по адресу сети: `navigator.clipboard` нет вовсе. */
function lanClipboard() {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined })
  document.execCommand = vi.fn(() => { clip = (document.activeElement as HTMLTextAreaElement).value; return true })
}

beforeEach(() => {
  vi.useFakeTimers()
  clip = ''
  for (const f of [get, post, go]) f.mockReset()
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true }
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false }
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  Reflect.deleteProperty(navigator, 'clipboard')
  Reflect.deleteProperty(document, 'execCommand')
})

describe('«Copiază pentru WhatsApp» со ссылкой', () => {
  it('открытие окна кода не рождает: до нажатия команд серверу нет', async () => {
    await open(true)
    expect(post).not.toHaveBeenCalled()
  })

  it('нажатие: обещание отдано буферу сразу, до ответа сети; копируется текст со ссылкой', async () => {
    const write = modernClipboard()
    let answer: (v: unknown) => void = () => {}
    post.mockReturnValue(new Promise((r) => { answer = r }))
    await open(true)
    fireEvent.click(wa())
    expect(write).toHaveBeenCalledTimes(1)
    expect(post).toHaveBeenCalledWith('/schedule/appointments/5/link')
    await settle()
    fireEvent.click(wa())
    expect(post).toHaveBeenCalledTimes(1)
    answer(reply({ link: true, why: '', text: NEW }))
    await settle()
    expect(clip).toBe(NEW)
    expect(says()).toBe('Copiat — lipiți în WhatsApp')
    expect(q('.dp-card-bare')).toBeNull()
  })

  it.each([['буфер берёт обещание', modernClipboard], ['второй ПК', lanClipboard]])(
    '%s: сеть молчит — через три секунды прежний текст и «Copiat fără link»', async (_n, clipboard) => {
      clipboard()
      post.mockReturnValue(new Promise(() => {}))
      await open(true)
      await press(wa())
      await settle(LINK_WAIT_MS - 100)
      expect(clip).toBe('')
      await settle(100)
      expect(clip).toBe(OLD)
      expect(says()).toBe('Copiat fără link')
      expect(q('.dp-card-bare').textContent).toBe('Mesajul s-a copiat, dar fără linkNu există legătură cu serverul DentPilot. '
        + 'Puteți lipi mesajul așa: ziua și ora sunt în el.')
    })

  it('программа не ответила — обещание буфера не отвергнуто, прежний текст скопирован', async () => {
    modernClipboard()
    post.mockRejectedValue(new ApiError({ kind: 'network', detail: '' }, ''))
    await open(true)
    await press(wa())
    expect([clip, says()]).toEqual([OLD, 'Copiat fără link'])
  })

  it.each([['буфер берёт обещание', modernClipboard], ['второй ПК', lanClipboard]])(
    '%s: визит закрыли, пока окно открыто, — в буфер не писали, текста для ручной копии нет', async (_n, clipboard) => {
      clipboard()
      clip = 'что было'
      post.mockRejectedValue(closed('Mesajul se copiază doar…'))
      await open(true)
      await press(wa())
      await settle(5000)
      expect(clip).toBe('что было')
      expect(q('.dp-card-linkno').textContent).toBe('Mesajul se copiază doar…')
      expect([q('.dp-card-bare'), q('.dp-card-wa-txt')]).toEqual([null, null])
    })

  it('на закрытом визите чип говорит «Nu s-a copiat»; удачное нажатие слово отказа снимает', async () => {
    modernClipboard()
    post.mockRejectedValueOnce(closed('Mesajul se copiază doar…'))
    await open(true)
    await press(wa())
    expect(says()).toBe('Nu s-a copiat')
    post.mockImplementation(linked)
    await press(wa())
    expect([clip, q('.dp-card-linkno')]).toEqual([NEW, null])
  })

  it('сервер ответил отказом — о связи ни слова', async () => {
    modernClipboard()
    post.mockReturnValue(bare('refused'))
    await open(true)
    await press(wa())
    expect(q('.dp-card-bare').textContent).not.toContain('legătură')
  })

  it('страница выключена — прежний текст сразу, без запроса и без предупреждения', async () => {
    modernClipboard()
    await open(false)
    await press(wa())
    expect(post).not.toHaveBeenCalled()
    expect([clip, says(), q('.dp-card-bare')]).toEqual([OLD, 'Copiat — lipiți în WhatsApp', null])
  })

  it('стойка ушла в другое окно — отказ виден, второе нажатие копирует готовый текст без сети', async () => {
    let focus = false
    modernClipboard(() => focus)
    post.mockImplementation(linked)
    await open(true)
    await press(wa())
    expect([clip, says()]).toEqual(['', 'Nu s-a copiat'])
    expect(q('.dp-card-wa-txt p').textContent).toBe(NEW)
    focus = true
    await press(wa())
    expect([clip, says(), post.mock.calls.length]).toEqual([NEW, 'Copiat — lipiți în WhatsApp', 1])
    expect(q('.dp-card-wa-txt')).toBeNull()
  })

  it('буфер молчит — не ждём вечно', async () => {
    modernClipboard()
    Object.assign(navigator.clipboard, { write: () => new Promise(() => {}), writeText: async () => { throw new Error('') } })
    let got: boolean | null = null
    void copyLater(Promise.resolve(NEW), document.body).then((x) => { got = x })
    await settle(5000)
    expect(got).toBe(false)
  })
})

describe('«Tipărește talonul»', () => {
  const sheet = (tail = '') => `/admin/visit/5/talon?${tail}back=${encodeURIComponent(BACK)}`

  it('код есть — лист тем же окном; набранный комментарий уходит раньше', async () => {
    post.mockImplementation(linked)
    const onComment = vi.fn(async () => { expect(go).not.toHaveBeenCalled(); return true })
    await open(true, {}, onComment)
    fireEvent.change(q('.dp-card-cmt textarea'), { target: { value: 'alergie' } })
    await press(ticket())
    expect(onComment).toHaveBeenCalledTimes(1)
    expect(go.mock.calls).toEqual([[sheet()]])
  })

  it.each(['off', 'gone'])('%s — лист без кода сразу', async (why) => {
    post.mockReturnValue(bare(why))
    await open(false)
    await press(ticket())
    expect(go.mock.calls).toEqual([[sheet('fara=1&')]])
  })

  it('режим чтения: программа отказала в записи, а печать открыта — лист без кода, без вопроса', async () => {
    post.mockRejectedValue(new ApiError({ kind: 'server', status: 423, code: 'license_readonly', text: 'x' }, 'x'))
    await open(false)
    await press(ticket())
    expect(go.mock.calls).toEqual([[sheet('fara=1&')]])
    expect(q('.dp-card-tkask')).toBeNull()
  })

  it('связи нет — вопрос, а не лист; «Reîncearcă» спрашивает снова, «Tipărește fără cod» печатает', async () => {
    post.mockReturnValue(new Promise(() => {}))
    await open(true)
    await press(ticket())
    await settle(LINK_WAIT_MS)
    expect(go).not.toHaveBeenCalled()
    expect(q('.dp-card-tkask').textContent).toContain('Nu există legătură cu serverul DentPilot. Talonul nu s-a tipărit.')
    const [again, plain] = [...document.querySelectorAll<HTMLElement>('.dp-card-tkask button')]
    await press(plain!)
    expect(go.mock.calls).toEqual([[sheet('fara=1&')]])
    expect(q('.dp-card-tkask')).toBeNull()
    post.mockReturnValue(bare('old'))
    await press(ticket())
    expect(q('.dp-card-tkask').textContent).not.toContain('legătură')
    post.mockImplementation(linked)
    await press(q('.dp-card-tkask button'))
    expect(again).toBeTruthy()
    expect(go).toHaveBeenLastCalledWith(sheet())
  })

  it('визит закрыли, пока окно открыто, — слово сервера о талоне, без вопроса и без листа', async () => {
    post.mockRejectedValue(closed('Talonul se tipărește doar…'))
    await open(true)
    await press(ticket())
    expect(post).toHaveBeenCalledWith('/schedule/appointments/5/link?ticket=1')
    expect(q('.dp-card-linkno').textContent).toBe('Talonul se tipărește doar…')
    expect([q('.dp-card-tkask'), go.mock.calls]).toEqual([null, []])
  })

  it('визит без пациента или закрытый — кнопки нет', async () => {
    await open(true, { callable: false })
    expect([ticket(), wa()]).toEqual([null, null])
  })

  it('«Mută» и «În altă zi» — в одном ряду', async () => {
    await open(true)
    expect([...q('.dp-card-pair').children].map((x) => x.textContent?.trim())).toEqual(['Mută', 'În altă zi'])
  })
})
