import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ask, when } from './confirm'
import { ConfirmHost } from './ConfirmHost'

/* Окно подтверждения (01.10): вопрос с именем того, что удаляется, две
   кнопки, Esc = отказ, один вопрос за раз; без хоста — окно браузера, чтобы
   действие не прошло без вопроса вовсе. */

const dialog = () => document.querySelector('dialog.dp-ask') as HTMLDialogElement

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('ConfirmHost', () => {
  it('без хоста — окно браузера с тем же текстом', async () => {
    const spy = vi.spyOn(window, 'confirm').mockReturnValue(false)
    expect(await ask('Ștergeți?')).toBe(false)
    expect(spy).toHaveBeenCalledWith('Ștergeți?')
  })

  it('вопрос показан своим окном, согласие — true, кнопки по умолчанию', async () => {
    render(<ConfirmHost />)
    expect(dialog().open).toBe(false)
    const p = ask('Redeschideți programarea?')
    await waitFor(() => expect(dialog().open).toBe(true))
    expect(screen.getByText('Redeschideți programarea?')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Renunță' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Da' }))
    expect(await p).toBe(true)
    await waitFor(() => expect(dialog().open).toBe(false))
  })

  it('необратимое: красная кнопка «Șterge», заголовок, отказ — false', async () => {
    render(<ConfirmHost />)
    const p = ask({ title: 'Ștergerea datelor', text: 'Ștergeți documentul „rx.png"?', danger: true })
    await waitFor(() => expect(dialog().open).toBe(true))
    expect(screen.getByText('Ștergerea datelor')).toBeTruthy()
    expect(screen.getByText('Ștergeți documentul „rx.png"?')).toBeTruthy()
    const del = screen.getByRole('button', { name: 'Șterge' })
    expect(del.className).toContain('dp-ask-danger')
    /* фокус на отказе: Enter не удаляет случайно */
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Renunță' }))
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }))
    expect(await p).toBe(false)
  })

  it('своя подпись согласия и Esc (закрытие окна) = отказ', async () => {
    render(<ConfirmHost />)
    const p = ask({ text: 'Reluați?', ok: 'Reia' })
    await waitFor(() => expect(dialog().open).toBe(true))
    expect(screen.getByRole('button', { name: 'Reia' })).toBeTruthy()
    fireEvent(dialog(), new Event('close'))
    expect(await p).toBe(false)
  })

  it('новый вопрос до ответа закрывает прежний отказом', async () => {
    render(<ConfirmHost />)
    const first = ask('Unu?')
    await waitFor(() => expect(dialog().open).toBe(true))
    const second = ask('Doi?')
    expect(await first).toBe(false)
    expect(screen.getByText('Doi?')).toBeTruthy()
    expect(screen.queryByText('Unu?')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Da' }))
    expect(await second).toBe(true)
  })

  it('when: пустой вопрос действует сразу, непустой — только по согласию', async () => {
    render(<ConfirmHost />)
    const run = vi.fn()
    await when('', run)
    expect(run).toHaveBeenCalledTimes(1)
    const p = when('Sigur?', run)
    await waitFor(() => expect(dialog().open).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }))
    await p
    expect(run).toHaveBeenCalledTimes(1)
    const q = when('Sigur?', run)
    await waitFor(() => expect(dialog().open).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'Da' }))
    await q
    expect(run).toHaveBeenCalledTimes(2)
  })

  it('окно условий: пункты, строка чисел, галочка согласия; без галочки согласиться нельзя', async () => {
    render(<ConfirmHost />)
    const p = ask({ title: 'Mutare automată', text: 'Citiți situațiile.', items: ['Unu.', 'Doi.'],
      note: 'În ultimele 30 de zile: 6 pacienți.', agree: 'Am citit și accept', foot: 'Textul: ediția 1.',
      ok: 'Pornește', wide: true })
    await waitFor(() => expect(dialog().open).toBe(true))
    expect(dialog().classList.contains('wide')).toBe(true)
    expect([...dialog().querySelectorAll('ol.dp-ask-items li')].map((x) => x.textContent)).toEqual(['Unu.', 'Doi.'])
    expect(dialog().querySelector('.dp-ask-note svg')).toBeTruthy()
    expect(screen.getByText('Textul: ediția 1.')).toBeTruthy()
    const go = screen.getByRole('button', { name: 'Pornește' }) as HTMLButtonElement
    const agree = screen.getByLabelText('Am citit și accept') as HTMLInputElement
    // фокус — на галочке: Enter не соглашается за человека
    expect(document.activeElement).toBe(agree)
    expect(go.disabled).toBe(true)
    fireEvent.click(go)
    fireEvent.click(agree)
    expect(go.disabled).toBe(false)
    fireEvent.click(go)
    expect(await p).toBe(true)
    // следующий вопрос — снова без галочки
    const q = ask({ text: 'Iar?', agree: 'Am citit și accept', ok: 'Pornește' })
    await waitFor(() => expect(dialog().open).toBe(true))
    expect((screen.getByRole('button', { name: 'Pornește' }) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByLabelText('Am citit și accept') as HTMLInputElement).checked).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }))
    expect(await q).toBe(false)
  })

  it('без строки чисел и пунктов — окно без них', async () => {
    render(<ConfirmHost />)
    const p = ask({ text: 'Citiți.', agree: 'Am citit și accept', note: '' })
    await waitFor(() => expect(dialog().open).toBe(true))
    expect(dialog().querySelector('.dp-ask-note')).toBeNull()
    expect(dialog().querySelector('.dp-ask-items')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }))
    expect(await p).toBe(false)
  })
})
