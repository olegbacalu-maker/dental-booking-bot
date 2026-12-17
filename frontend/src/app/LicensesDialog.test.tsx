import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { allowMotion, endTransition } from '../test/motion'
import { ApiError } from '../types/api'
import { LicensesDialog } from './LicensesDialog'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../services/api')>(), api: { get },
}))

const part = (name: string, version: string, license: string, text: number) =>
  ({ name, version, license, url: `https://www.example.org/${name}/`, text })
const GROUPS = [
  { key: 'ui', title: 'Interfața programului', parts: [part('Inter', '4.1', 'OFL-1.1', 0), part('react', '19.3.0', 'MIT', 1)] },
  { key: 'engine', title: 'Motorul programului', parts: [part('Python', '3.14.6', 'PSF-2.0', 0)] },
]
const ok = (data: unknown) => Promise.resolve({ data, code: '', text: '', tone: 'ok' })

beforeEach(() => {
  get.mockImplementation((path: string) => ok(path === '/licenses' ? { groups: GROUPS } : { text: `text ${path}` }))
})
afterEach(() => { cleanup(); get.mockReset(); vi.unstubAllGlobals() })

const show = async () => {
  const onClose = vi.fn()
  render(<LicensesDialog onClose={onClose} />)
  await screen.findByRole('button', { name: /react/ })
  return onClose
}

describe('«Componente terțe»', () => {
  it('группы с числом частей, текст первой части открыт сразу', async () => {
    await show()
    const heads = [...document.querySelectorAll('.dp-oss-list h4')].map((h) => h.textContent)
    expect(heads).toEqual(['Interfața programului2', 'Motorul programului1'])
    await screen.findByText('text /licenses/ui/0')
  })

  it('нажатая часть показывает свой текст, версию и адрес — системным браузером', async () => {
    await show()
    fireEvent.click(screen.getByRole('button', { name: /react/ }))
    const pane = await screen.findByRole('region', { name: 'react 19.3.0' })
    await within(pane).findByText('text /licenses/ui/1')
    const link = within(pane).getByRole('link', { name: 'example.org/react' })
    expect(link.getAttribute('target')).toBe('_blank')
  })

  it('поиск по имени и по лицензии; пусто — так и сказано', async () => {
    await show()
    const find = screen.getByRole('searchbox', { name: 'Caută o componentă' })
    const names = () => [...document.querySelectorAll('.dp-oss-list b')].map((b) => b.textContent)
    fireEvent.change(find, { target: { value: 'PYT' } })
    expect(names()).toEqual(['Python'])
    fireEvent.change(find, { target: { value: 'ofl' } })
    expect(names()).toEqual(['Inter'])
    fireEvent.change(find, { target: { value: 'zzz' } })
    expect(screen.getByText('Nu s-a găsit nimic.')).toBeTruthy()
  })

  it('стрелки ходят по строкам, край списка не перескакивают', async () => {
    await show()
    const on = () => document.querySelector('.dp-oss-list button.on b')?.textContent
    const row = () => document.querySelector('.dp-oss-list button.on') as HTMLElement
    for (const want of ['react', 'Python', 'Python']) {
      fireEvent.keyDown(row(), { key: 'ArrowDown' })
      expect(on()).toBe(want)
    }
    expect(document.activeElement).toBe(row())
  })

  it('«Închide» и крестик: окно гаснет, хозяин узнаёт о закрытии один раз, после перехода', async () => {
    allowMotion()
    for (const at of [0, 1]) {
      const onClose = await show()
      const win = document.querySelector('dialog') as HTMLDialogElement
      fireEvent.click(screen.getAllByRole('button', { name: 'Închide' })[at] as HTMLElement)
      expect(win.open).toBe(false)
      expect(onClose).not.toHaveBeenCalled()
      endTransition(win, 'opacity')
      expect(onClose).toHaveBeenCalledTimes(1)
      cleanup()
    }
  })

  it('движок не ответил — причина и повтор', async () => {
    get.mockImplementationOnce(() => Promise.reject(new ApiError({ kind: 'network', detail: '' }, 'x')))
    render(<LicensesDialog onClose={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /Reîncearcă/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: /react/ })).toBeTruthy())
  })
})
