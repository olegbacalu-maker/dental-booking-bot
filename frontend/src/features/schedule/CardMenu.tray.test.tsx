import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CardMenu } from './CardMenu'
import type { VisitCardView } from './day'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() } }
})

/* Двери лотка «De mutat» в меню правой кнопки: два пункта и поле «când dorește pacientul?» под первым. */
afterEach(() => { cleanup(); get.mockReset() })

describe('меню визита', () => {
  const card: VisitCardView = {
    name: 'Ion Popa', phone: '069000000', service: 'Consultație', doctor: 'Dr. Ana', time: '09:00', comment: 'sună mama',
    age: 41, status: 'confirmed', pid: 7, rec: false, call: '', callable: false, service_id: 'consult', service_edit: true,
  }
  const menu = (onMoveDay = vi.fn(), onCopyDay = vi.fn(), over: Partial<VisitCardView> = {}) => {
    const onClose = vi.fn()
    const onWish = vi.fn()
    render(<CardMenu at={{ id: 1, x: 10, y: 10 }} card={{ ...card, ...over }} actions={[]} busy={false}
      onStatus={() => Promise.resolve(true)} onClose={onClose} onMoveDay={onMoveDay} onCopyDay={onCopyDay} onWish={onWish} />)
    return { onMoveDay, onCopyDay, onClose, onWish }
  }
  const btn = (text: string) => Array.from(document.querySelectorAll<HTMLElement>('.dp-cmenu button'))
    .find((b) => b.textContent?.trim() === text)!
  const wish = () => document.querySelector<HTMLTextAreaElement>('.dp-cmenu .dp-wish-line textarea')!
  const TWO = 'Alergie la lidocaină\nSună după 17'

  it('поле меню открывается на свежем комментарии визита; дописанное уходит от него', async () => {
    get.mockResolvedValue({ data: { items: [{ id: 1, comment: 'NOU: alergie' }], gone: [] } })
    const onMoveDay = vi.fn()
    render(<CardMenu at={{ id: 1, x: 10, y: 10 }} card={card} actions={[]} busy={false} wishId={1}
      onStatus={() => Promise.resolve(true)} onClose={vi.fn()} onMoveDay={onMoveDay} onWish={vi.fn()} />)
    expect(wish().value).toBe('sună mama')
    expect(wish().readOnly).toBe(true)
    expect(get.mock.calls[0]?.[0]).toBe('/schedule/tray?ids=1')
    await waitFor(() => expect(wish().readOnly).toBe(false))
    expect(wish().value).toBe('NOU: alergie')
    fireEvent.click(btn('Mută în altă zi'))
    expect(onMoveDay).toHaveBeenLastCalledWith(undefined)
    fireEvent.change(wish(), { target: { value: 'NOU: alergie; joi' } })
    fireEvent.keyDown(wish(), { key: 'Enter' })
    expect(onMoveDay).toHaveBeenLastCalledWith('NOU: alergie; joi', 'NOU: alergie')
  })

  it('поле под «Mută în altă zi» открыто с прежним комментарием; нетронутое комментарий не трогает', () => {
    const { onMoveDay, onCopyDay } = menu()
    expect(wish().value).toBe('sună mama')
    fireEvent.click(btn('Mută în altă zi'))
    expect(onMoveDay).toHaveBeenCalledWith(undefined)
    fireEvent.click(btn('Copiază în altă zi'))
    expect(onCopyDay).toHaveBeenCalledTimes(1)
  })

  it('дописанное уходит вместе с пунктом — и по щелчку, и по Enter в поле', () => {
    const { onMoveDay } = menu()
    fireEvent.change(wish(), { target: { value: 'sună mama; după 10 ianuarie ' } })
    fireEvent.click(btn('Mută în altă zi'))
    expect(onMoveDay).toHaveBeenLastCalledWith('sună mama; după 10 ianuarie', 'sună mama')
    fireEvent.change(wish(), { target: { value: 'doar dimineața' } })
    fireEvent.keyDown(wish(), { key: 'Enter' })
    expect(onMoveDay).toHaveBeenLastCalledWith('doar dimineața', 'sună mama')
  })

  it('комментарий в две строки: поле держит переносы, дописанное в конец уходит с прежними строками', () => {
    const { onMoveDay } = menu(vi.fn(), vi.fn(), { comment: TWO })
    expect(wish().value).toBe(TWO)
    expect(wish().rows).toBe(2)
    fireEvent.click(btn('Mută în altă zi'))
    expect(onMoveDay).toHaveBeenLastCalledWith(undefined)
    fireEvent.change(wish(), { target: { value: `${wish().value} joi` } })
    fireEvent.keyDown(wish(), { key: 'Enter' })
    expect(onMoveDay).toHaveBeenLastCalledWith(`${TWO} joi`, TWO)
  })

  it('Shift+Enter — новая строка, не сохранение; прокрутка текста внутри поля меню не закрывает', () => {
    const { onMoveDay, onClose } = menu()
    fireEvent.keyDown(wish(), { key: 'Enter', shiftKey: true })
    expect(onMoveDay).not.toHaveBeenCalled()
    fireEvent.scroll(wish())
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.scroll(document)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('набранное не пропадает: щелчок мимо меню, размер окна и прокрутка страницы сохраняют его комментарием', () => {
    for (const leave of [() => fireEvent.pointerDown(document.body), () => fireEvent(window, new Event('resize')),
      () => fireEvent.scroll(document)]) {
      const { onWish, onClose, onMoveDay } = menu()
      fireEvent.change(wish(), { target: { value: 'sună mama; după 10 ianuarie ' } })
      leave()
      expect(onWish).toHaveBeenCalledWith('sună mama; după 10 ianuarie', 'sună mama')
      expect(onClose).toHaveBeenCalledTimes(1)
      /* в лоток визит при этом не уходит: его туда никто не клал; второй уход текст второй раз не шлёт */
      expect(onMoveDay).not.toHaveBeenCalled()
      leave()
      expect(onWish).toHaveBeenCalledTimes(1)
      cleanup()
    }
  })

  it('нетронутое поле при щелчке мимо ничего не пишет; Esc набранное бросает; отправленное пунктом второй раз не уходит', () => {
    const a = menu()
    fireEvent.pointerDown(document.body)
    expect(a.onWish).not.toHaveBeenCalled()
    expect(a.onClose).toHaveBeenCalledTimes(1)
    cleanup()
    const b = menu()
    fireEvent.change(wish(), { target: { value: 'doar dimineața' } })
    fireEvent.keyDown(wish(), { key: 'Escape' })
    expect(b.onWish).not.toHaveBeenCalled()
    expect(b.onClose).toHaveBeenCalledTimes(1)
    cleanup()
    const c = menu()
    fireEvent.change(wish(), { target: { value: 'doar dimineața' } })
    fireEvent.click(btn('Mută în altă zi'))
    fireEvent.pointerDown(document.body)
    expect(c.onMoveDay).toHaveBeenCalledWith('doar dimineața', 'sună mama')
    expect(c.onWish).not.toHaveBeenCalled()
  })

  it('у поля постоянная подпись — и когда в нём прежний комментарий; высота меню её считает', () => {
    const was = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 300 })
    render(<CardMenu at={{ id: 1, x: 10, y: 290 }} card={card} actions={[]} busy={false}
      onStatus={() => Promise.resolve(true)} onClose={() => {}} onMoveDay={vi.fn()} />)
    expect(wish().value).toBe('sună mama')
    expect(document.querySelector('.dp-cmenu .dp-wish-cap')?.textContent).toBe('Când dorește pacientul?')
    expect(wish().getAttribute('aria-label')).toBe('Când dorește pacientul?')
    /* заголовок 40 + пункт 34 + поле с подписью 53 + черта 9 + фиша 2 × 34 + 9 + низ 12 = 225: меню целиком в окне */
    expect((document.querySelector('.dp-cmenu') as HTMLElement).style.top).toBe('71px')
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: was })
  })

  it('без дверей лотка меню прежнее: ни пунктов, ни поля', () => {
    render(<CardMenu at={{ id: 1, x: 10, y: 10 }} card={card} actions={[]} busy={false}
      onStatus={() => Promise.resolve(true)} onClose={() => {}} />)
    expect(document.querySelector('.dp-cmenu-tray')).toBeNull()
    expect(document.querySelector('.dp-wish-line')).toBeNull()
    expect(document.querySelector('.dp-wish-cap')).toBeNull()
  })
})
