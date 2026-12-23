import { cleanup, fireEvent, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import type { BackupData, ClinicBy, SecurityData, SettingsChanges } from './settings'
import { BackupSettingsScreen, loadBackupSettings } from './BackupSettingsScreen'
import { openScreen } from '../../test/openScreen'
import { loadSecuritySettings, SecuritySettingsScreen } from './SecuritySettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})

const SEC: SecurityData = {
  users: [
    { id: 'clinic', name: 'Director', role: 'director', doctor_id: '', last_login: '13.08.2026 14:02' },
    { id: 'ana', name: 'Ana R', role: 'receptie', doctor_id: '', last_login: '' },
  ],
  roles: { director: 'Director', receptie: 'Recepție', medic: 'Medic' },
  doctors: [{ id: 'd2', name: 'Dr. Doi' }],
  me: 'clinic',
  pin: { min: 4, max: 8 },
  remote: null,
}
/* Экран открыт из сети: подсказка сервера вместо кнопок `auth.LOCAL_ONLY`. */
const REMOTE = { code: 'only_local', tone: 'warn',
  text: 'Această acțiune se face doar pe calculatorul principal al clinicii' }
/* Выбор директора «Setările clinicii le schimbă»: перечни — короткие выдуманные, экран их не знает. */
const CLINIC_BY: ClinicBy = {
  title: 'Setările clinicii le schimbă', value: 'director',
  options: [{ value: 'director', label: 'Doar directorul' }, { value: 'receptie', label: 'Directorul și recepția' }],
  opens: ['Clinica', 'Servicii'], stays: ['Stare sistem', 'Licența'],
  note: 'Comenzile SMS rămân la director.', remote: null,
}
/* «Modificări în setări»: готовые строки летописи сервера, свежие первыми; данные выдуманные. */
const CHANGES: SettingsChanges = {
  days: 90, cut: false,
  rows: [
    { id: 12, at: '04.12.2026 10:15', who: 'Ana R', text: 'Servicii, „Igienizare”: preț: „1100 MDL” (înainte: „1000 MDL”)' },
    { id: 7, at: '02.12.2026 18:40', who: 'Director', text: 'Setările clinicii le schimbă: Directorul și recepția' },
  ],
}


const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })

const open = (navigate?: (url: string) => void) => openScreen(
  '/admin/settings/security', '/admin/settings/security',
  <SecuritySettingsScreen {...(navigate ? { navigate } : {})} />, loadSecuritySettings, navigate)

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  vi.restoreAllMocks()
})

describe('SecuritySettingsScreen', () => {
  it('учётки: имя, id, последний вход, роль и врач в строке', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    open()
    expect(await screen.findByText('Director')).toBeTruthy()
    expect(await screen.findByText(/13.08.2026 14:02/)).toBeTruthy()
    expect(screen.getByText(/id: ana/)).toBeTruthy()
    expect((screen.getByLabelText('rol ana') as HTMLSelectElement).value).toBe('receptie')
    expect((screen.getByLabelText('medic clinic') as HTMLSelectElement).value).toBe('')
    expect(screen.getByText(/ultima intrare: —/)).toBeTruthy()
  })

  it('из сети: учётки только читаются, свой PIN меняется', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, remote: REMOTE }))
    open()
    expect(await screen.findByText(/doar pe calculatorul principal/)).toBeTruthy()
    expect(screen.getByText('Ana R')).toBeTruthy()
    expect(screen.getByRole('cell', { name: 'Recepție' })).toBeTruthy()
    expect(screen.queryByLabelText('rol ana')).toBeNull()
    expect(screen.queryByRole('button', { name: /Șterge/ })).toBeNull()
    expect(screen.queryByLabelText('medic')).toBeNull()
    /* смена СВОЕГО PIN — не в LOCAL_ONLY: требует старый PIN */
    expect(screen.getByRole('button', { name: /Schimbă/ })).toBeTruthy()
  })

  it('смена PIN: шлёт три поля, показывает ответ, чистит форму', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockResolvedValueOnce(ok(undefined, 'ok_pin', 'PIN schimbat'))
    open()
    await screen.findByText('Director')
    fireEvent.change(screen.getByLabelText('PIN actual'), { target: { value: '4321' } })
    fireEvent.change(screen.getByLabelText('PIN nou (4–8 cifre)'), { target: { value: '5678' } })
    fireEvent.change(screen.getByLabelText('repetați'), { target: { value: '5678' } })
    fireEvent.click(screen.getByRole('button', { name: 'Schimbă' }))
    expect(await screen.findByText('PIN schimbat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/pin', { old_pin: '4321', new1: '5678', new2: '5678' })
    expect((screen.getByLabelText('PIN actual') as HTMLInputElement).value).toBe('')
  })

  it('смена PIN: отказ сервера словами', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_pin', text: 'PIN greșit' }, 'v'))
    open()
    await screen.findByText('Director')
    fireEvent.change(screen.getByLabelText('PIN actual'), { target: { value: '0000' } })
    fireEvent.change(screen.getByLabelText('PIN nou (4–8 cifre)'), { target: { value: '5678' } })
    fireEvent.change(screen.getByLabelText('repetați'), { target: { value: '5678' } })
    fireEvent.click(screen.getByRole('button', { name: 'Schimbă' }))
    expect(await screen.findByText('PIN greșit')).toBeTruthy()
  })

  it('правка строки: роль и новый PIN уезжают с id учётки, список подменяется ответом', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockResolvedValueOnce(ok({ ...SEC, users: [SEC.users[0]!, { ...SEC.users[1]!, role: 'medic', doctor_id: 'd2' }] }, 'ok_user', 'Cont salvat'))
    open()
    await screen.findByText('Director')
    fireEvent.change(await screen.findByLabelText('rol ana'), { target: { value: 'medic' } })
    fireEvent.change(screen.getByLabelText('medic ana'), { target: { value: 'd2' } })
    fireEvent.change(screen.getByLabelText('PIN ana'), { target: { value: '7777' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Salvează' })[1] as HTMLButtonElement)
    expect(await screen.findByText('Cont salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/users', { uid: 'ana', role: 'medic', doctor_id: 'd2', pin: '7777', was: { role: 'receptie', doctor_id: '' } })
    expect((screen.getByLabelText('PIN ana') as HTMLInputElement).value).toBe('')
  })

  it('только PIN — роль и врач не уходят; отказ оставляет набранное, строка после чужой правки свежая', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'dup_user', text: 'Parola este deja folosită' }, 'c'))
    post.mockResolvedValueOnce(ok({ ...SEC, users: [SEC.users[0]!, { ...SEC.users[1]!, role: 'medic' }] }, 'ok_user', 'Cont salvat'))
    open()
    await screen.findByText('Director')
    fireEvent.change(await screen.findByLabelText('PIN ana'), { target: { value: '7777' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Salvează' })[1] as HTMLButtonElement)
    expect(await screen.findByText('Parola este deja folosită')).toBeTruthy()
    expect((screen.getByLabelText('PIN ana') as HTMLInputElement).value).toBe('7777')
    fireEvent.click(screen.getAllByRole('button', { name: 'Salvează' })[1] as HTMLButtonElement)
    expect(await screen.findByText('Cont salvat')).toBeTruthy()
    expect(post).toHaveBeenLastCalledWith('/settings/users', { uid: 'ana', pin: '7777', was: {} })
    expect((screen.getByLabelText('rol ana') as HTMLSelectElement).value).toBe('medic')
  })

  it('новая учётка: id не спрашивают — уезжает new без uid, id приходит с сервера, форма чистится', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockResolvedValueOnce(ok({ ...SEC, users: [...SEC.users, { id: 'maria-pop', name: 'Maria Pop', role: 'receptie', doctor_id: '', last_login: '' }] }, 'ok_user', 'Cont salvat'))
    open()
    await screen.findByText('Director')
    expect(screen.queryByLabelText(/^id/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Nume și prenume'), { target: { value: 'Maria Pop' } })
    fireEvent.change(screen.getByLabelText('rol'), { target: { value: 'receptie' } })
    fireEvent.change(screen.getByLabelText('PIN 4–8 cifre'), { target: { value: '2222' } })
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă utilizator' }))
    expect(await screen.findByText('Cont salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/users', { new: true, name: 'Maria Pop', role: 'receptie', doctor_id: '', pin: '2222' })
    expect(screen.getByText(/id: maria-pop/)).toBeTruthy()
    expect((screen.getByLabelText('Nume și prenume') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('PIN 4–8 cifre') as HTMLInputElement).value).toBe('')
  })

  it('новая учётка врача: имя из каталога и не правится; «nu e medic» возвращает набранное', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockResolvedValueOnce(ok({ ...SEC, users: [...SEC.users, { id: 'dr-doi', name: 'Dr. Doi', role: 'medic', doctor_id: 'd2', last_login: '' }] }, 'ok_user', 'Cont salvat'))
    open()
    await screen.findByText('Director')
    const name = screen.getByLabelText('Nume și prenume') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'Maria' } })
    fireEvent.change(screen.getByLabelText('medic'), { target: { value: 'd2' } })
    expect(name.value).toBe('Dr. Doi')
    expect(name.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('medic'), { target: { value: '' } })
    expect(name.value).toBe('Maria')
    expect(name.disabled).toBe(false)
    fireEvent.change(screen.getByLabelText('medic'), { target: { value: 'd2' } })
    fireEvent.change(screen.getByLabelText('PIN 4–8 cifre'), { target: { value: '2222' } })
    fireEvent.click(screen.getByRole('button', { name: '+ Adaugă utilizator' }))
    expect(await screen.findByText('Cont salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/users', { new: true, name: 'Dr. Doi', role: 'medic', doctor_id: 'd2', pin: '2222' })
    expect(name.value).toBe('')
    expect((screen.getByLabelText('medic') as HTMLSelectElement).value).toBe('')
  })

  it('строка сотрудника: смена врача имя не меняет — имени в строке не правят', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockResolvedValueOnce(ok(SEC, 'ok_user', 'Cont salvat'))
    open()
    await screen.findByText('Director')
    fireEvent.change(await screen.findByLabelText('medic ana'), { target: { value: 'd2' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Salvează' })[1] as HTMLButtonElement)
    expect(await screen.findByText('Cont salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/users', { uid: 'ana', doctor_id: 'd2', was: { doctor_id: '' } })
  })

  it('удаление: подтверждение, POST по id, отказ «последний директор» словами', async () => {
    get.mockResolvedValueOnce(ok(SEC))
    post.mockRejectedValueOnce(new ApiError({ kind: 'conflict', code: 'last_dir', text: 'cel puțin un director' }, 'c'))
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    open()
    await screen.findByText('Director')
    fireEvent.click((await screen.findAllByRole('button', { name: 'Șterge' }))[0] as HTMLButtonElement)
    expect(await screen.findByText('cel puțin un director')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/users/clinic/delete', {})
    expect(window.confirm).toHaveBeenCalledWith('Ștergeți contul Director?')
  })

  it('секции нет (404): своя фраза', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 404, code: '', text: '' }, 'nf'))
    open()
    expect(await screen.findByText(/doar în ediția instalată/)).toBeTruthy()
  })

  it('нет выбора «Setările clinicii le schimbă» в модели — блока нет', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, clinic_by: null }))
    open()
    await screen.findByText('Director')
    expect(screen.queryByText('Ce schimbă recepția')).toBeNull()
    expect(screen.queryByRole('radiogroup')).toBeNull()
  })

  it('выбор директора: варианты и оба перечня — с сервера, отмечен записанный', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, clinic_by: CLINIC_BY }))
    open()
    const group = await screen.findByRole('radiogroup', { name: 'Setările clinicii le schimbă' })
    const radios = Array.from(group.querySelectorAll('input')) as HTMLInputElement[]
    expect(radios.map((r) => [r.value, r.checked, r.disabled])).toEqual(
      [['director', true, false], ['receptie', false, false]])
    expect(screen.getByText('Directorul și recepția')).toBeTruthy()
    expect(screen.getByText('Recepția deschide în Setări: Clinica, Servicii.')).toBeTruthy()
    expect(screen.getByText(/^Rămân doar la director: Stare sistem, Licența\. Comenzile SMS rămân/)).toBeTruthy()
  })

  it('выбор директора: шлёт значение, экран рисует ответ сервера, а не щелчок', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, clinic_by: CLINIC_BY }))
    post.mockResolvedValueOnce(ok({ ...SEC, clinic_by: { ...CLINIC_BY, value: 'receptie' } }, 'ok_set', 'Salvat'))
    open()
    const group = await screen.findByRole('radiogroup', { name: 'Setările clinicii le schimbă' })
    fireEvent.click(group.querySelectorAll('input')[1] as HTMLInputElement)
    expect(await screen.findByText('Salvat')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/security/clinic-by', { value: 'receptie' })
    expect((group.querySelectorAll('input')[1] as HTMLInputElement).checked).toBe(true)
  })

  it('выбор директора: отказ оставляет записанный вариант и говорит словами сервера', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, clinic_by: CLINIC_BY }))
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_set', text: 'Nu s-a salvat' }, 'v'))
    open()
    const group = await screen.findByRole('radiogroup', { name: 'Setările clinicii le schimbă' })
    fireEvent.click(group.querySelectorAll('input')[1] as HTMLInputElement)
    expect(await screen.findByText('Nu s-a salvat')).toBeTruthy()
    expect((group.querySelectorAll('input')[0] as HTMLInputElement).checked).toBe(true)
  })

  it('выбор директора из сети: только чтение, слова сервера вместо переключателя', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, remote: REMOTE, clinic_by: { ...CLINIC_BY, remote: REMOTE } }))
    open()
    const group = await screen.findByRole('radiogroup', { name: 'Setările clinicii le schimbă' })
    const radios = Array.from(group.querySelectorAll('input')) as HTMLInputElement[]
    expect(radios.every((r) => r.disabled)).toBe(true)
    expect(screen.getAllByText(/doar pe calculatorul principal/).length).toBeGreaterThan(1)
  })

  it('списка правок в модели нет (или null) — блока нет', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, changes: null }))
    open()
    await screen.findByText('Director')
    expect(screen.queryByText(/Modificări în setări/)).toBeNull()
    cleanup()
    get.mockResolvedValueOnce(ok(SEC))
    open()
    await screen.findByText('Director')
    expect(screen.queryByText(/Modificări în setări/)).toBeNull()
  })

  it('список правок: когда, кто, что — строками сервера и в его порядке', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, changes: CHANGES }))
    open()
    expect(await screen.findByRole('heading', { name: /Modificări în setări/ })).toBeTruthy()
    expect(screen.getByText(/ultimele 90 de zile\.$/)).toBeTruthy()
    const table = screen.getByRole('columnheader', { name: 'Ce s-a schimbat' }).closest('table') as HTMLTableElement
    const rows = Array.from(table.querySelectorAll('tbody tr')).map(
      (tr) => Array.from(tr.querySelectorAll('td')).map((td) => td.textContent))
    expect(rows).toEqual(CHANGES.rows.map((r) => [r.at, r.who, r.text]))
    expect(screen.queryByText(/Se arată/)).toBeNull()
  })

  it('список правок пуст — одна строка', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, changes: { ...CHANGES, rows: [] } }))
    open()
    expect(await screen.findByText('Nicio modificare în ultimele 90 de zile')).toBeTruthy()
    expect(screen.queryByRole('columnheader', { name: 'Ce s-a schimbat' })).toBeNull()
  })

  it('список правок длиннее, чем отдаёт сервер, — говорит, сколько показано', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, changes: { ...CHANGES, cut: true } }))
    open()
    expect(await screen.findByText('Se arată cele mai noi 2 modificări.')).toBeTruthy()
  })

  it('выбор директора: его строка в списке приходит с ответом, без перезагрузки', async () => {
    get.mockResolvedValueOnce(ok({ ...SEC, clinic_by: CLINIC_BY, changes: { ...CHANGES, rows: [] } }))
    post.mockResolvedValueOnce(ok({ ...SEC, clinic_by: { ...CLINIC_BY, value: 'receptie' }, changes: CHANGES },
      'ok_set', 'Salvat'))
    open()
    const group = await screen.findByRole('radiogroup', { name: 'Setările clinicii le schimbă' })
    expect(screen.getByText('Nicio modificare în ultimele 90 de zile')).toBeTruthy()
    fireEvent.click(group.querySelectorAll('input')[1] as HTMLInputElement)
    expect(await screen.findByText('Setările clinicii le schimbă: Directorul și recepția')).toBeTruthy()
    expect(screen.queryByText('Nicio modificare în ultimele 90 de zile')).toBeNull()
  })
})

describe('BackupSettingsScreen', () => {
  it('форма выгрузки бьёт в серверный маршрут обычным POST, порог пароли с сервера', async () => {
    get.mockResolvedValueOnce(ok<BackupData>({
      min_pass: 10, filename: 'dentpilot-backup.zip',
      auto: { enabled: true, folder: '', last: { at: '', where: '' }, has_pass: false, pass_unreadable: false, local_at: '', local_error: '',
        ext_at: '', ext_error: '', ext_stale: false, stale_days: 3, keep: 7, alert: '' },
      restore: { local: [], archives: [], staged: null, pending: false, schema: 1 },
      remote: null,
    }))
    openScreen('/admin/settings/backup', '/admin/settings/backup', <BackupSettingsScreen />, loadBackupSettings)
    expect(await screen.findByRole('button', { name: /Exportă arhiva/ })).toBeTruthy()
    const form = document.querySelector('form[action]') as HTMLFormElement
    expect(form.getAttribute('action')).toBe('/admin/backup/export')
    expect(form.getAttribute('method')).toBe('post')
    const pw = await screen.findByLabelText('parolă (min. 10 caractere)') as HTMLInputElement
    expect(pw.minLength).toBe(10)
    expect(pw.name).toBe('parola')
    expect(post).not.toHaveBeenCalled()
  })
})
