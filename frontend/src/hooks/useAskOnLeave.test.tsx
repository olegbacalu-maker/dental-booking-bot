import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { BackupSettingsScreen, loadBackupSettings } from '../features/settings/BackupSettingsScreen'
import { ClinicSettingsScreen, loadClinicSettings } from '../features/settings/ClinicSettingsScreen'
import { HoursSettingsScreen, loadHoursSettings } from '../features/settings/HoursSettingsScreen'
import { loadSecuritySettings, SecuritySettingsScreen } from '../features/settings/SecuritySettingsScreen'
import { loadServicesSettings, ServicesSettingsScreen } from '../features/settings/ServicesSettingsScreen'
import { loadSmsSettings, SmsSettingsScreen } from '../features/settings/SmsSettingsScreen'
import { loadStockSettings, StockSettingsScreen } from '../features/stock/StockSettingsScreen'
import { screenRoute, type ScreenData } from './useRouteLoad'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../services/api')>()
  return { ...real, api: { get, post: vi.fn(), postForm: vi.fn() }, loginUrl: () => '/admin/login' }
})

const Q = 'Părăsiți pagina fără să le salvați?'
/* пока данные едут, поле на экране есть, но выключено: человек в него не напишет, а fireEvent — напишет */
const field = async (label: string | RegExp) => {
  const el = await screen.findByLabelText<HTMLInputElement>(label)
  await waitFor(() => expect(el.disabled).toBe(false))
  return el
}
const type = (label: string | RegExp, value: string) => async () => {
  fireEvent.change(await field(label), { target: { value } })
}

interface Case {
  name: string
  el: ReactElement
  load: ScreenData
  data: unknown
  /** Правка и возврат к прежнему: вернули как было — спрашивать не о чем. */
  edit: () => Promise<void>
  undo: () => Promise<void>
  what: string
}

const SMS = {
  available: true, offered: true, enabled: true, active: true, why: '', blocked: '',
  account: {
    balance: 42, from: 'DentPilot', sender: '', sender_state: 'none', sender_note: '', sender_until: '',
    packs: [], name_price: 0, name_days: 365, daily_cap: 300, used_today: 0,
  },
  settings: {
    day_before: { on: false, hour: 10, variant: 's' }, same_day: { on: false, hours: 2, variant: 's' },
    phone_line: false, recall: { on: false, variant: 's', auto: false },
  },
  options: { hours: [10], leads: [2], variants: [{ key: 's', label: 'S' }], recall_variants: [{ key: 's', label: 'S' }], recall_auto_daily: 20 },
  previews: {}, forecast: { visits: 0, month: 0, daily: 0, days_left: null }, low: null,
  counts: { queued: 0, today: 0, delivered: 0, failed: 0 }, last: { at: null, when: '', outcome: '', error_text: '' },
  can_order: true, clinic: { name: 'T', phone: '' }, support: { phone: '', email: '' },
}

const CASES: Case[] = [
  {
    name: 'Clinica', el: <ClinicSettingsScreen />, load: loadClinicSettings,
    data: { name: 'Test', phone: '1', address: { ro: '', ru: '' }, legal_name: '', idno: '' },
    edit: type('Telefon', '2'), undo: type('Telefon', '1'), what: 'Datele clinicii au modificări nesalvate.',
  },
  {
    name: 'Program', el: <HoursSettingsScreen />, load: loadHoursSettings,
    data: { days: [{ key: 'mon', label: 'Luni' }], hours: { mon: [9, 18] }, range: { min: 7, max: 21 } },
    edit: type('Luni: De la', '10'), undo: type('Luni: De la', '9'), what: 'Programul de lucru are modificări nesalvate.',
  },
  {
    name: 'Servicii', el: <ServicesSettingsScreen />, load: loadServicesSettings,
    data: { services: [], doctors: [], palette: {}, recalls: [0, 6] },
    edit: async () => {
      const add = await screen.findByRole<HTMLButtonElement>('button', { name: /Adaugă/ })
      await waitFor(() => expect(add.disabled).toBe(false))
      fireEvent.click(add)
      await type('Denumire (RO) 1', 'Albire')()
    },
    /* пустая добавленная строка — ещё не правка: сервер её не хранит */
    undo: type('Denumire (RO) 1', ''), what: 'Serviciile au modificări nesalvate.',
  },
  {
    name: 'Securitate: свой PIN', el: <SecuritySettingsScreen />, load: loadSecuritySettings,
    data: { users: [], roles: { medic: 'Medic' }, doctors: [], me: 'clinic', pin: { min: 4, max: 8 }, remote: null },
    edit: type('PIN actual', '1234'), undo: type('PIN actual', ''), what: 'PIN-ul sau conturile au modificări nesalvate.',
  },
  {
    name: 'Securitate: строка сотрудника', el: <SecuritySettingsScreen />, load: loadSecuritySettings,
    data: {
      users: [{ id: 'ana', name: 'Ana', role: 'medic', doctor_id: '', last_login: '' }],
      roles: { medic: 'Medic', receptie: 'Recepție' }, doctors: [], me: 'clinic', pin: { min: 4, max: 8 }, remote: null,
    },
    edit: type('rol ana', 'receptie'), undo: type('rol ana', 'medic'), what: 'PIN-ul sau conturile au modificări nesalvate.',
  },
  {
    name: 'SMS', el: <SmsSettingsScreen />, load: loadSmsSettings, data: SMS,
    edit: type('Telefon mobil', '069'), undo: type('Telefon mobil', ''), what: 'Pe pagină sunt date completate, dar netrimise.',
  },
  {
    name: 'Copie de rezervă', el: <BackupSettingsScreen />, load: loadBackupSettings,
    data: {
      min_pass: 8, filename: 'x.zip', remote: null,
      auto: { enabled: true, folder: 'D:\\Copii', last: { at: '', where: '' }, has_pass: true, pass_unreadable: false,
        local_at: '', local_error: '', ext_at: '', ext_error: '', ext_stale: false, stale_days: 3, keep: 7, alert: '' },
      restore: { local: [], archives: [], staged: null, pending: false, schema: 7 },
    },
    edit: async () => { fireEvent.change(await screen.findByDisplayValue('D:\\Copii'), { target: { value: 'E:\\' } }) },
    undo: async () => { fireEvent.change(await screen.findByDisplayValue('E:\\'), { target: { value: 'D:\\Copii' } }) },
    what: 'Dosarul și parola copiei au modificări nesalvate.',
  },
  {
    name: 'Stoc: дни', el: <StockSettingsScreen />, load: loadStockSettings,
    data: { prefs: { exp_days: 30, order_days: 14, tc_mode: 'confirmare' }, can: { settings: true }, suppliers: [], items: [] },
    edit: type('Zile expiră', '45'), undo: type('Zile expiră', '30'), what: 'Setările stocului au modificări nesalvate.',
  },
  {
    name: 'Stoc: поставщик', el: <StockSettingsScreen />, load: loadStockSettings,
    data: { prefs: { exp_days: 30, order_days: 14, tc_mode: 'confirmare' }, can: { settings: true }, suppliers: [], items: [] },
    edit: async () => {
      fireEvent.click(await screen.findByRole('button', { name: /Furnizor nou/ }))
      await type('Denumirea', 'Dental SRL')()
    },
    undo: type('Denumirea', ''), what: 'Setările stocului au modificări nesalvate.',
  },
]

afterEach(() => {
  cleanup()
  get.mockReset()
  vi.restoreAllMocks()
})

const unload = () => {
  const e = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(e)
  return e.defaultPrevented
}

describe('уход с раздела «Setări» с несохранённой правкой', () => {
  it.each(CASES)('$name: отказ оставляет экран, согласие уводит, без правки — без вопроса', async (c) => {
    get.mockImplementation((url: string) => (url.includes('techcards')
      ? Promise.reject(new Error('нет склада')) : Promise.resolve({ data: c.data, code: '', text: '', tone: 'ok' })))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const router = createMemoryRouter([
      screenRoute('/x', c.el, c.load), { path: '/admin/settings', element: <p>Hub setări</p> },
    ], { initialEntries: ['/x'] })
    render(<RouterProvider router={router} />)

    await c.edit()
    expect(unload()).toBe(true)
    act(() => { void router.navigate('/admin/settings') })
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(`${c.what} ${Q}`))
    expect(router.state.location.pathname).toBe('/x')

    await c.undo()
    expect(unload()).toBe(false)
    await c.edit().catch(() => undefined)
    confirm.mockReturnValue(true)
    act(() => { void router.navigate('/admin/settings') })
    expect(await screen.findByText('Hub setări')).toBeTruthy()
  })
})
