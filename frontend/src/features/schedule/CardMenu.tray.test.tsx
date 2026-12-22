import { cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CardMenu } from './CardMenu'
import type { VisitCardView } from './day'

/* Двери лотка «De mutat» в меню правой кнопки: два пункта и поле «când dorește pacientul?» под первым. */
afterEach(cleanup)

describe('меню визита', () => {
  const card: VisitCardView = {
    name: 'Ion Popa', phone: '069000000', service: 'Consultație', doctor: 'Dr. Ana', time: '09:00', comment: 'sună mama',
    age: 41, status: 'confirmed', pid: 7, rec: false, call: '', callable: false, service_id: 'consult', service_edit: true,
  }
  const menu = (onMoveDay = vi.fn(), onCopyDay = vi.fn(), over: Partial<VisitCardView> = {}) => {
    const onClose = vi.fn()
    render(<CardMenu at={{ id: 1, x: 10, y: 10 }} card={{ ...card, ...over }} actions={[]} busy={false}
      onStatus={() => Promise.resolve(true)} onClose={onClose} onMoveDay={onMoveDay} onCopyDay={onCopyDay} />)
    return { onMoveDay, onCopyDay, onClose }
  }
  const btn = (text: string) => Array.from(document.querySelectorAll<HTMLElement>('.dp-cmenu button'))
    .find((b) => b.textContent?.trim() === text)!
  const wish = () => document.querySelector<HTMLTextAreaElement>('.dp-cmenu .dp-wish-line textarea')!
  const TWO = 'Alergie la lidocaină\nSună după 17'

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
    expect(onMoveDay).toHaveBeenLastCalledWith('sună mama; după 10 ianuarie')
    fireEvent.change(wish(), { target: { value: 'doar dimineața' } })
    fireEvent.keyDown(wish(), { key: 'Enter' })
    expect(onMoveDay).toHaveBeenLastCalledWith('doar dimineața')
  })

  it('комментарий в две строки: поле держит переносы, дописанное в конец уходит с прежними строками', () => {
    const { onMoveDay } = menu(vi.fn(), vi.fn(), { comment: TWO })
    expect(wish().value).toBe(TWO)
    expect(wish().rows).toBe(2)
    fireEvent.click(btn('Mută în altă zi'))
    expect(onMoveDay).toHaveBeenLastCalledWith(undefined)
    fireEvent.change(wish(), { target: { value: `${wish().value} joi` } })
    fireEvent.keyDown(wish(), { key: 'Enter' })
    expect(onMoveDay).toHaveBeenLastCalledWith(`${TWO} joi`)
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

  it('без дверей лотка меню прежнее: ни пунктов, ни поля', () => {
    render(<CardMenu at={{ id: 1, x: 10, y: 10 }} card={card} actions={[]} busy={false}
      onStatus={() => Promise.resolve(true)} onClose={() => {}} />)
    expect(document.querySelector('.dp-cmenu-tray')).toBeNull()
    expect(document.querySelector('.dp-wish-line')).toBeNull()
  })
})
