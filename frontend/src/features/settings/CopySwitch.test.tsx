import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CopySwitch } from './CopySwitch'
import type { CopyState } from './phones'

const COPY: CopyState = {
  on: true, stare: 'la_zi', stale: false, notice: null, rekey: false, fise: 2418, total: 2418, failed: 0, missing: [], late: false, left: false, erased: null, need: null,
  at: { zi: '28.12.2026', ora: '10:19', ms: 1 },
}
const calls = { onSwitch: vi.fn(), onCheck: vi.fn(), onKeys: vi.fn() }
const show = (copy: Partial<CopyState>, props: { locked?: boolean; readonly?: boolean } = {}) =>
  render(<CopySwitch copy={{ ...COPY, ...copy }} locked={props.locked ?? false} readonly={props.readonly ?? false} refusal={null} account="/cont/x" {...calls} />)
const buttons = () => screen.queryAllByRole('button').map((b) => b.textContent?.trim())

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.restoreAllMocks()
})

describe('CopySwitch', () => {
  it('всё отправлено: время, число фиш, снимков нет', () => {
    show({})
    for (const t of ['Trimisă la 10:19', 'la zi', '2\u00a0418 fișe', 'tot atâtea ca în program', 'Radiografiile: nu',
      'Ultima trimitere: 28.12.2026, 10:19. Se trimite singură când calculatorul are internet.']) {
      expect(screen.getByText((_, el) => el?.textContent === t && el.children.length === 0)).toBeTruthy()
    }
    expect(buttons()).toEqual(['Verifică copia', 'Schimbă cheile'])
  })

  it('часть фиш не ушла: «столько же» не сказано, сказано сколько', () => {
    show({ failed: 1, fise: 2417 })
    expect(screen.queryByText('tot atâtea ca în program')).toBeNull()
    expect(screen.getByText(/^O fișă nu s-a putut trimite/)).toBeTruthy()
    cleanup()
    show({ failed: 21, fise: 2397 })
    expect(screen.getByText(/^21 de fișe nu s-au putut trimite/)).toBeTruthy()
  })

  it('не собрались день, заявки или касса: отдельной строкой, без кодов; собралось — строки нет', () => {
    const line = () => screen.queryAllByRole('status').map((e) => e.textContent)
    const tail = ' Pe telefon rămâne ce s-a trimis înainte. Scrieți-ne: contact@dentpilot.md.'
    const { rerender } = show({ missing: ['zi'] })
    expect(line()).toEqual([`Nu s-au putut trimite: programările din unele zile.${tail}`])
    const again = (copy: Partial<CopyState>) => rerender(<CopySwitch copy={{ ...COPY, ...copy }} locked={false} readonly={false} refusal={null} account={null} {...calls} />)
    again({ missing: ['zi', 'cereri', 'bani'], failed: 2 })
    expect(line()).toEqual([expect.stringMatching(/^2 fișe nu s-au putut trimite/),
      `Nu s-au putut trimite: programările din unele zile, cererile pacienților și banii încasați pe zi.${tail}`])
    again({ missing: ['clinica', 'idx'] })
    expect(line()).toEqual([`Nu s-au putut trimite: datele clinicii (medici, servicii, orar) și numele noi pentru căutare.${tail}`])
    again({ missing: ['ceva_nou', 'alte'] })
    expect(line()).toEqual([`Nu s-au putut trimite: unele modificări recente.${tail}`])
    again({ missing: [] })
    expect(line()).toEqual([])
    again({ missing: ['zi'], on: false, stare: 'oprita' })
    expect(line()).toEqual([])
  })

  it('сколько фиш на сервере, ещё не известно — числа и «столько же» нет', () => {
    show({ fise: null })
    expect(screen.getByText('Se compară cu programul')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/\d fișe|tot atâtea/)
  })

  it('связи нет — ни «la zi», ни «tot atâtea», хотя последнее известное состояние «догнала»', () => {
    show({ late: true })
    expect(screen.getByText('așteaptă internetul')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/la zi|tot atâtea/i)
  })

  it('стёрта — когда; не хватает согласия — сказано до нажатия', () => {
    show({ on: false, stare: 'oprita', at: null, erased: { zi: '28.12.2026', ora: '18:05', ms: 1 } })
    expect(screen.getByText('Copia a fost ștearsă de pe server la 28.12.2026, 18:05.')).toBeTruthy()
    cleanup()
    show({ on: false, stare: 'oprita', at: null, need: { code: 'no_acord', tone: 'warn', text: 'Mai întâi acordul' } })
    expect(screen.getByText('Mai întâi acordul')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Deschide contul' })).toBeTruthy()
    expect((screen.getByRole('switch') as HTMLInputElement).disabled).toBe(false)
  })

  it('отстаёт: «la zi» не сказано', () => {
    show({ stare: 'ramane', rekey: true })
    expect(screen.queryByText('la zi')).toBeNull()
    expect(screen.getByText(/^Cheile se schimbă\./)).toBeTruthy()
  })

  it('после перезапуска времени нет — и не выдумано', () => {
    show({ at: null })
    expect(screen.getByText('La zi')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/Trimisă la|Ultima trimitere/)
  })

  it('«Schimbă cheile» видна всегда, пока копия включена', () => {
    for (const stare of ['prima', 'ramane', 'la_zi', 'app_key_fail', 'quota']) {
      show({ stare })
      expect(buttons()).toContain('Schimbă cheile')
      cleanup()
    }
    show({ on: false, stare: 'oprita' })
    expect(buttons()).toEqual([])
  })

  it('файл ключей откатили: слова и «Schimbă cheile» — выше переключателя, одна', () => {
    show({ stare: 'stale_g', stale: true, notice: { code: 'stale_g', tone: 'err', text: 'Cheile copiei de pe acest calculator sunt vechi.' } })
    expect(buttons()).toEqual(['Schimbă cheile'])
    const key = screen.getByRole('button', { name: 'Schimbă cheile' })
    const after = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)
    expect(after(screen.getByRole('alert'), key)).toBe(true)
    expect(after(key, screen.getByRole('switch'))).toBe(true)
    expect(key.className).toContain('pri')
  })

  it('без согласия на вопрос ключи прежние', async () => {
    const asked = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    show({})
    const b = screen.getByRole('button', { name: 'Schimbă cheile' })
    fireEvent.click(b)
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(1))
    expect(asked.mock.calls[0]?.[0]).toMatch(/^Schimbați toate cheile\?/)
    await Promise.resolve()
    expect(calls.onKeys).not.toHaveBeenCalled()
    fireEvent.click(b)
    await waitFor(() => expect(calls.onKeys).toHaveBeenCalledTimes(1))
  })

  it('выключить — после вопроса, включить — сразу', async () => {
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    show({})
    fireEvent.click(screen.getByRole('switch'))
    await waitFor(() => expect(window.confirm).toHaveBeenCalledTimes(1))
    await Promise.resolve()
    expect(calls.onSwitch).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('switch'))
    await waitFor(() => expect(calls.onSwitch).toHaveBeenCalledWith(false))
    cleanup()
    calls.onSwitch.mockClear()
    show({ on: false, stare: 'oprita' })
    fireEvent.click(screen.getByRole('switch'))
    expect(calls.onSwitch).toHaveBeenCalledWith(true)
  })

  it('стирается — сказано словами; неоплаченная опция ведёт в кабинет', () => {
    show({ on: false, stare: 'se_sterge', at: null })
    expect(screen.getByText('Copia se șterge de pe server.')).toBeTruthy()
    cleanup()
    show({ stare: 'opt_neplatit', notice: { code: 'opt_neplatit', tone: 'warn', text: 'Plătiți' } })
    expect(screen.getByRole('link', { name: 'Deschide contul' }).getAttribute('href')).toBe('/cont/x')
  })
})
