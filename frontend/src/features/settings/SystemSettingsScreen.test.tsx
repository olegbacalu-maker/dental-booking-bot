import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import type { SystemData, SystemNotices, SystemUpdate, SystemUpdateOnly, SystemUpdaters } from './settings'
import { openScreen } from '../../test/openScreen'
import { loadSystemSettings, SystemSettingsScreen } from './SystemSettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках (§26). */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})

const FRESH: SystemData = {
  scope: 'full',
  remote: null,
  updaters: null,
  version: '1.28.0',
  db: 'SQLite (local, data/dental.db)',
  folder: { path: 'C:\\ProgramData\\DentPilot', hint: 'aici stau evidența, documentele și copiile de rezervă' },
  update: { state: 'fresh', icon: 'check', text: 'la zi', latest: '1.28.0', url: '' },
  channel: null,
  access: { icon: 'lock', text: 'PIN setat' },
  bitlocker: { tone: 'ok', icon: 'check', text: 'activ pe C:' },
  feedback: 'suport@dentpilot.md',
  privacy: '<p>Programul funcționează local.</p>',
  uninstall: { found: true, version: '1.28.0', stale: false, hive: 'HKLM' },
  backup: { tone: 'ok', daily: 'pornită', local: '17.10.2026 09:00', external: 'nealeasă (Setări › Copie de rezervă)',
    alert: '', href: '/admin/settings/backup' },
  autostart: null,
  notices: null,
}

/* Слова строки «Notificări Windows» приходят с сервера — здесь образцы четырёх
   состояний, как их отдаёт `core/notices`. */
const N_ON: SystemNotices = {
  state: 'on', why: '', centre: true, icon: 'check', tone: 'ok', settings: false, test: null,
  text: 'pornite — notificările apar lângă ceas',
  sub: 'Lângă ceas programul anunță: o versiune nouă, licența care expiră.',
}
const N_OFF: SystemNotices = {
  ...N_ON, state: 'off', why: 'app', icon: 'excl', tone: 'warn', settings: true,
  text: 'oprite pentru DentPilot în setările Windows',
  sub: 'Programul nu poate anunța nimic lângă ceas. Porniți-le în Setări Windows › Sistem › Notificări › DentPilot.',
}
const N_QUIET: SystemNotices = {
  ...N_ON, state: 'quiet', why: 'fullscreen', icon: 'excl', tone: 'warn',
  text: 'acum fără banner — fereastra programului este pe tot ecranul',
  sub: 'Notificările ajung doar în centrul de notificări Windows.',
}
const N_UNKNOWN: SystemNotices = {
  ...N_ON, state: 'unknown', icon: 'info', tone: 'mute',
  text: 'necunoscut — Windows nu a răspuns',
  sub: 'Programul nu a putut afla dacă notificările sunt pornite.',
}
const WAIT = { state: 'wait', tone: 'mute', icon: 'clock', lead: 'Se așteaptă răspunsul Windows…', text: '', pending: true }
const T_OK = { state: 'banner', tone: 'ok', icon: 'check', lead: 'Windows a afișat notificarea',
  text: 'lângă ceas — la 15:04.', pending: false }
const T_QUIET = { state: 'quiet', tone: 'warn', icon: 'excl', lead: 'Trimisă la 15:04, dar fără banner',
  text: '— fereastra programului este pe tot ecranul. O găsiți în centrul de notificări Windows.', pending: false }
const T_OFF = { state: 'off', tone: 'warn', icon: 'excl', lead: 'Windows nu a primit notificarea',
  text: '— notificările DentPilot sunt oprite. Porniți-le și încercați din nou.', pending: false }
const TEST_BTN = /Trimite o notificare de test/
const WIN_BTN = /Deschide setările Windows/
const systemGets = () => get.mock.calls.filter((c) => c[0] === '/settings/system').length

/* Слушателей окна ставит пассивный эффект: строка уже на экране, а он ещё в очереди, и посланное раньше него
   событие не слышит никто. `act` чужую очередь не сбрасывает — ждём саму подписку. Звать до открытия экрана. */
function windowListeners() {
  const add = vi.spyOn(window, 'addEventListener')
  const has = (type: string) => add.mock.calls.some((c) => c[0] === type)
  return { has, ready: (type: string) => waitFor(() => expect(has(type)).toBe(true)) }
}

const AUTO_LABEL = 'Pornește DentPilot odată cu Windows'
const LAN_HINT = 'Accesul din rețea este pornit: fără această bifă, după repornirea calculatorului '
  + 'telefoanele și celelalte calculatoare nu deschid jurnalul până nu pornește cineva programul.'

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })

const open = (navigate?: (url: string) => void, pollMs = 1500, returnMs = 1200) => openScreen(
  '/admin/settings/system', '/admin/settings/system',
  <SystemSettingsScreen pollMs={pollMs} returnMs={returnMs} {...(navigate ? { navigate } : {})} />,
  loadSystemSettings, navigate)

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
  vi.restoreAllMocks()
  delete window.dpShell
})

describe('SystemSettingsScreen', () => {
  it('состояние: версия, база, ПУТЬ к папке данных и проза о приватности', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn())
    expect(await screen.findByText('v1.28.0')).toBeTruthy()
    expect(screen.getByText('SQLite (local, data/dental.db)')).toBeTruthy()
    /* Единственное место, где директор сверяет, КУДА программа пишет.
       Путь целиком, а не «%ProgramData%»: сокращение глазами не сверить. */
    expect(screen.getByText('C:\\ProgramData\\DentPilot')).toBeTruthy()
    expect(screen.getByText(/aici stau evidența/)).toBeTruthy()
    expect(screen.getByText('PIN setat')).toBeTruthy()
    expect(screen.getByText('Programul funcționează local.')).toBeTruthy()
    /* Канал stable строки не даёт вовсе. */
    expect(screen.queryByText('Canal actualizări')).toBeNull()
  })

  it('можно обновиться одним кликом: запуск остаётся ФОРМОЙ на старый маршрут', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      update: { state: 'self', icon: 'refresh', text: 'disponibilă 1.29.0', latest: '1.29.0', url: '' },
    }))
    open(vi.fn())
    const btn = await screen.findByRole('button', { name: /Actualizează acum/ })
    /* Не fetch: маршрут отвечает целой страницей, которая обязана работать,
       когда бандла под ней уже нет. */
    expect(btn.closest('form')?.getAttribute('action')).toBe('/admin/update/run')
    expect(btn.closest('form')?.getAttribute('method')).toBe('post')
  })

  it('после клика кнопка занята и говорит, что идёт: второй клик невозможен', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      update: { state: 'self', icon: 'refresh', text: 'disponibilă 1.29.0', latest: '1.29.0', url: '' },
    }))
    open(vi.fn())
    const btn = await screen.findByRole('button', { name: /Actualizează acum/ })
    /* Маршрут до ответа качает ~40 МБ: 20–60 секунд экран иначе молчит, и
       регистратура жмёт ещё раз. jsdom форму не отправляет — проверяем
       состояние после события submit. */
    fireEvent.submit(btn.closest('form')!)
    const busy = await screen.findByRole('button', { name: /Se pregătește actualizarea/ })
    expect((busy as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/Nu apăsați din nou/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Actualizează acum/ })).toBeNull()
  })

  it('«Ce aduce X»: описание новой версии под строкой обновления — у директора и у регистратуры с правом', async () => {
    const notes = { main: 'Ecran complet și grupuri de medici', items: [{ title: 'Ecran complet', text: 'Doar grila zilei.' }] }
    const up: SystemUpdate = { state: 'self', icon: 'refresh', text: 'disponibilă v1.29.0', latest: 'v1.29.0', url: '', notes }
    get.mockResolvedValueOnce(ok({ ...FRESH, update: up }))
    open(vi.fn())
    const block = (await screen.findByText('Ce aduce versiunea 1.29.0')).closest('section') as HTMLElement
    expect(block.closest('td')?.querySelector('.dp-upd-btn')).toBeTruthy()
    expect(block.textContent).toContain('Ecran complet — Doar grila zilei.')
    cleanup()
    get.mockResolvedValueOnce(ok({ scope: 'update', version: '1.28.0', update: up, remote: null } satisfies SystemUpdateOnly))
    open(vi.fn())
    expect(await screen.findByText('Ce aduce versiunea 1.29.0')).toBeTruthy()
    cleanup()
    get.mockResolvedValueOnce(ok({ ...FRESH, update: { ...up, notes: null } }))
    open(vi.fn())
    await screen.findByRole('button', { name: /Actualizează acum/ })
    expect(document.querySelector('.dp-nou-notes')).toBeNull()
  })

  it('файл не публикуется — только ссылка на релиз, без кнопки', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      update: { state: 'link', icon: 'refresh', text: 'disponibilă 1.29.0 — descărcați',
                latest: '1.29.0', url: 'https://example.invalid/r/1.29.0' },
    }))
    open(vi.fn())
    const link = await screen.findByRole('link', { name: /descărcați/ })
    expect(link.getAttribute('href')).toBe('https://example.invalid/r/1.29.0')
    expect(screen.queryByRole('button', { name: /Actualizează acum/ })).toBeNull()
  })

  it('«Verifică acum» меняет строку НА МЕСТЕ — второго запроса за состоянием нет', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    post.mockResolvedValueOnce(ok({
      ...FRESH,
      update: { state: 'link', icon: 'refresh', text: 'disponibilă 1.29.0 — descărcați',
                latest: '1.29.0', url: 'https://example.invalid/r/1.29.0' },
    }))
    open(vi.fn())
    await screen.findByText('la zi')
    fireEvent.click(screen.getByRole('button', { name: /Verifică acum/ }))
    expect(await screen.findByText(/disponibilă 1.29.0/)).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/system/check', {})
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('канал не stable виден намеренно: этот компьютер получает версии раньше клиник', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      channel: { name: 'beta (pre-lansări)',
                 warn: 'acest calculator vede versiunile ÎNAINTE de clinici',
                 note: ' · versiunea curentă din canal este pre-lansare' },
    }))
    open(vi.fn())
    expect(await screen.findByText('beta (pre-lansări)')).toBeTruthy()
    expect(screen.getByText(/ÎNAINTE de clinici/)).toBeTruthy()
    expect(screen.getByText(/pre-lansare/)).toBeTruthy()
  })

  it('BitLocker выключен — строка красная, как на старой странице', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      bitlocker: { tone: 'alarm', icon: 'ban', text: 'oprit — discul nu este criptat' },
    }))
    open(vi.fn())
    const cell = await screen.findByText(/discul nu este criptat/)
    expect(cell.className).toContain('dp-bl-alarm')
  })

  /* Запись «Программ и компонентов» лежит в HKLM, а программа идёт без повышения: экран показывает это
     ФАКТОМ и даёт кнопку, а не молчит и не показывает UAC сам. */
  it('версия сходится — ни строки, ни кнопки', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn())
    await screen.findByText('v1.28.0')
    expect(screen.queryByRole('button', { name: /Corectează/ })).toBeNull()
    expect(post).not.toHaveBeenCalled()
  })

  it('установка копированием — записи нет, чинить нечего', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      uninstall: { found: false, version: '', stale: false, hive: '' },
    }))
    open(vi.fn())
    await screen.findByText('v1.28.0')
    /* Предлагать «исправить» там, где записи не существует, значит звать
       человека чинить то, чего нет. */
    expect(screen.queryByRole('button', { name: /Corectează/ })).toBeNull()
  })

  it('версия отстала — названа СТАРАЯ, и кнопка просит права', async () => {
    get.mockResolvedValueOnce(ok({
      ...FRESH,
      uninstall: { found: true, version: '1.20.0', stale: true, hive: 'HKLM' },
    }))
    post.mockResolvedValueOnce(ok({
      ...FRESH,
      uninstall: { found: true, version: '1.28.0', stale: false, hive: 'HKLM' },
    }))
    const { container } = open(vi.fn())
    await screen.findByRole('button', { name: /Corectează/ })
    /* названа версия, ВИДНАЯ в Windows: её сверяют глазами со списком «Программ и компонентов»;
       текст разбит на узлы JSX — сверяется содержимое целиком */
    expect(container.textContent).toContain('scrie versiunea v1.20.0')
    expect(container.textContent).toContain('drepturi de administrator')
    expect(container.textContent).toContain('Datele clinicii nu sunt atinse')

    fireEvent.click(screen.getByRole('button', { name: /Corectează/ }))
    await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
      '/settings/system/uninstall-sync', {}))
    /* Итог окна UAC серверу не виден, поэтому экран верит только СВЕЖЕЙ
       модели: строка ушла — значит запись действительно поправлена. */
    await vi.waitFor(() =>
      expect(screen.queryByRole('button', { name: /Corectează/ })).toBeNull())
  })

  it('пуск с Windows: без оболочки строки нет вовсе (сервер, исходники, браузер)', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn())
    await screen.findByText('v1.28.0')
    expect(screen.queryByText('Pornire')).toBeNull()
    expect(screen.queryByLabelText(AUTO_LABEL)).toBeNull()
  })

  it('пуск с Windows: галочка стоит по ОТВЕТУ сервера (реестр), подсказка сети уходит со включением', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, autostart: { on: false, other: '', hint: LAN_HINT } }))
    post.mockResolvedValueOnce(ok({ ...FRESH, autostart: { on: true, other: '', hint: '' } }, 'ok_set'))
    open(vi.fn())
    const box = await screen.findByLabelText(AUTO_LABEL) as HTMLInputElement
    expect(box.checked).toBe(false)
    expect(screen.getByText(LAN_HINT)).toBeTruthy()
    fireEvent.click(box)
    expect(post).toHaveBeenCalledWith('/settings/autostart', { on: true })
    await vi.waitFor(() => expect((screen.getByLabelText(AUTO_LABEL) as HTMLInputElement).checked).toBe(true))
    expect(screen.queryByText(LAN_HINT)).toBeNull()
  })

  it('пуск с Windows: значение ведёт к другому exe — названо, галочка снята', async () => {
    const other = 'Acum Windows pornește alt DentPilot: "D:\\Vechi\\DentPilot.exe" --tray'
    get.mockResolvedValueOnce(ok({ ...FRESH, autostart: { on: false, other, hint: '' } }))
    open(vi.fn())
    expect(((await screen.findByLabelText(AUTO_LABEL)) as HTMLInputElement).checked).toBe(false)
    expect(screen.getByText(other)).toBeTruthy()
  })

  it('пуск с Windows: отказ Windows — плашка словами сервера, галочка на месте', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, autostart: { on: true, other: '', hint: '' } }))
    post.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 500, code: 'autostart_fail',
      text: 'Windows nu a permis schimbarea pornirii automate — reîncercați.' }, 's500'))
    open(vi.fn())
    const box = await screen.findByLabelText(AUTO_LABEL) as HTMLInputElement
    fireEvent.click(box)
    expect(await screen.findByText(/Windows nu a permis/)).toBeTruthy()
    expect((screen.getByLabelText(AUTO_LABEL) as HTMLInputElement).checked).toBe(true)
  })

  it('ответ пришёл ДО подтверждения UAC — экран перечитывает состояние, пока запись не поправлена', async () => {
    const stale = { found: true, version: '1.20.0', stale: true, hive: 'HKLM' }
    const fixed = { found: true, version: '1.28.0', stale: false, hive: 'HKLM' }
    /* загрузчик → запись старая; ответ кнопки — ЕЩЁ старая (окно только
       показано); дозор: раз старая, потом поправлена */
    let release: (v: ApiResult<SystemData>) => void = () => {}
    get.mockResolvedValueOnce(ok({ ...FRESH, uninstall: stale }))
    post.mockResolvedValueOnce(ok({ ...FRESH, uninstall: stale }))
    get.mockResolvedValueOnce(ok({ ...FRESH, uninstall: stale }))
    get.mockReturnValueOnce(new Promise<ApiResult<SystemData>>((r) => { release = r }))
    const { container } = open(vi.fn(), 0)
    fireEvent.click(await screen.findByRole('button', { name: /Corectează/ }))
    /* пока окно у человека — кнопка не даёт нажать второй раз, и это сказано */
    await vi.waitFor(() => expect(container.textContent).toContain('Se așteaptă confirmarea Windows'))
    expect((screen.getByRole('button', { name: /Corectează/ }) as HTMLButtonElement).disabled).toBe(true)
    /* второй круг дозора висит, пока человек в окне; подтвердил — запись
       поправлена, строка ушла ФАКТОМ, без смены страницы */
    await vi.waitFor(() => expect(get.mock.calls.filter((c) => c[0] === '/settings/system').length).toBe(3))
    release(ok({ ...FRESH, uninstall: fixed }))
    await vi.waitFor(() =>
      expect(screen.queryByRole('button', { name: /Corectează/ })).toBeNull())
    expect(container.textContent).not.toContain('Se așteaptă')
    expect(get.mock.calls.filter((c) => c[0] === '/settings/system').length).toBe(3)
  })
})

describe('SystemSettingsScreen: строка «Notificări Windows»', () => {
  it('без окна программы строки нет вовсе (сервер, исходники)', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn())
    await screen.findByText('v1.28.0')
    expect(screen.queryByText('Notificări Windows')).toBeNull()
    expect(screen.queryByRole('button', { name: TEST_BTN })).toBeNull()
  })

  it('четыре состояния: слова и подстрочник — сервера, кнопка проверки есть в каждом', async () => {
    for (const n of [N_ON, N_OFF, N_QUIET, N_UNKNOWN]) {
      get.mockResolvedValueOnce(ok({ ...FRESH, notices: n }))
      const { container } = open(vi.fn())
      expect(await screen.findByText('Notificări Windows')).toBeTruthy()
      expect(container.textContent).toContain(n.text)
      expect(container.textContent).toContain(n.sub)
      expect((screen.getByRole('button', { name: TEST_BTN }) as HTMLButtonElement).disabled).toBe(false)
      /* ответа проверки нет, пока её не нажимали */
      expect(screen.queryByRole('status')).toBeNull()
      cleanup()
    }
  })

  it('беда — янтарём всей строкой, «включены» — без янтаря', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_OFF }))
    open(vi.fn())
    expect((await screen.findByText(N_OFF.text)).className).toContain('dp-tone-amber')
    cleanup()
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_ON }))
    open(vi.fn())
    expect((await screen.findByText(N_ON.text)).className).not.toContain('dp-tone-amber')
  })

  it('«Deschide setările Windows» — только где сервер велел и только в окне программы', async () => {
    const send = vi.fn()
    /* браузер второго ПК: окна программы нет — кнопки нет, хотя уведомления выключены */
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_OFF }))
    open(vi.fn())
    await screen.findByText(N_OFF.text)
    expect(screen.queryByRole('button', { name: WIN_BTN })).toBeNull()
    cleanup()
    window.dpShell = { v: 1, version: '2.27.0', send }
    /* в окне программы, но чинить в «Параметрах» нечего (окно во весь экран) */
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_QUIET }))
    open(vi.fn())
    await screen.findByText(N_QUIET.text)
    expect(screen.queryByRole('button', { name: WIN_BTN })).toBeNull()
    cleanup()
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_OFF }))
    open(vi.fn())
    fireEvent.click(await screen.findByRole('button', { name: WIN_BTN }))
    /* команда окну, а не ссылка: `ms-settings:` страница открыть не может */
    expect(send).toHaveBeenCalledWith('win/notifications')
    expect(post).not.toHaveBeenCalled()
  })

  it('проверка: «ещё ждём», экран перечитывает сам — и говорит «показан» словами сервера', async () => {
    let release: (v: ApiResult<SystemData>) => void = () => {}
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_ON }))
    post.mockResolvedValueOnce(ok({ ...FRESH, notices: { ...N_ON, test: WAIT } }))
    /* первый круг — Windows ещё молчит; второй висит, пока баннер на экране */
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: { ...N_ON, test: WAIT } }))
    get.mockReturnValueOnce(new Promise<ApiResult<SystemData>>((r) => { release = r }))
    const { container } = open(vi.fn(), 0)
    fireEvent.click(await screen.findByRole('button', { name: TEST_BTN }))
    await vi.waitFor(() => expect(post).toHaveBeenCalledWith('/settings/notices/test', {}))
    const box = await screen.findByRole('status')
    expect(box.textContent).toContain(WAIT.lead)
    /* пока ждём — второй раз не нажать */
    expect((screen.getByRole('button', { name: TEST_BTN }) as HTMLButtonElement).disabled).toBe(true)
    await vi.waitFor(() => expect(systemGets()).toBe(3))
    release(ok({ ...FRESH, notices: { ...N_ON, test: T_OK } }))
    await vi.waitFor(() => expect(screen.getByRole('status').textContent).toContain(T_OK.lead))
    expect(container.textContent).toContain('lângă ceas — la 15:04.')
    expect(screen.getByRole('status').className).toContain('dp-tone-green')
    /* исход встал в тот же узел, что «ещё ждём»: место под ответ (`.dp-notice-test`, две строки)
       занято с первого кадра ожидания, и строки таблицы ниже не съезжают */
    expect(screen.getByRole('status')).toBe(box)
    /* исход назван — дозор остановился, кнопка снова живая */
    expect((screen.getByRole('button', { name: TEST_BTN }) as HTMLButtonElement).disabled).toBe(false)
    await new Promise((r) => setTimeout(r, 30))
    expect(systemGets()).toBe(3)
  })

  it('проверка: баннера не было — причина словами сервера, янтарём только начало', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_QUIET }))
    post.mockResolvedValueOnce(ok({ ...FRESH, notices: { ...N_QUIET, test: WAIT } }))
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: { ...N_QUIET, test: T_QUIET } }))
    open(vi.fn(), 0)
    fireEvent.click(await screen.findByRole('button', { name: TEST_BTN }))
    await vi.waitFor(() => expect(screen.getByRole('status').textContent).toContain(T_QUIET.lead))
    const line = screen.getByRole('status')
    expect(line.textContent).toContain('O găsiți în centrul de notificări Windows.')
    expect(line.className).not.toContain('dp-tone-green')
    expect(screen.getByText(T_QUIET.lead).closest('span')?.className).toContain('dp-tone-amber')
  })

  it('проверка: Windows не приняла — исход приходит сразу, без ожидания', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_OFF }))
    post.mockResolvedValueOnce(ok({ ...FRESH, notices: { ...N_OFF, test: T_OFF } }))
    open(vi.fn(), 0)
    fireEvent.click(await screen.findByRole('button', { name: TEST_BTN }))
    await vi.waitFor(() => expect(screen.getByRole('status').textContent).toContain(T_OFF.lead))
    expect(screen.getByRole('status').textContent).toContain('notificările DentPilot sunt oprite')
    /* исход уже назван — перечитывать нечего */
    await new Promise((r) => setTimeout(r, 30))
    expect(systemGets()).toBe(1)
  })

  it('отказ сервера на проверку — плашкой, строка на месте', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_ON }))
    post.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 500, code: '', text: '' }, 's500'))
    open(vi.fn(), 0)
    fireEvent.click(await screen.findByRole('button', { name: TEST_BTN }))
    expect(await screen.findByText('Programul nu răspunde. Reîncercați.')).toBeTruthy()
    expect(screen.getByText(N_ON.text)).toBeTruthy()
  })

  it('вышли из полного экрана (окно сменило размер) — строка перечитана и сменилась', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_QUIET }))
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_ON }))
    const listeners = windowListeners()
    open(vi.fn(), 0, 0)
    await screen.findByText(N_QUIET.text)
    await listeners.ready('resize')
    expect(systemGets()).toBe(1)
    fireEvent(window, new Event('resize'))
    expect(await screen.findByText(N_ON.text)).toBeTruthy()
    expect(screen.queryByText(N_QUIET.text)).toBeNull()
  })

  it('вернулись в окно программы (фокус) — состояние перечитано; без строки экран не перечитывает', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_ON }))
    get.mockResolvedValueOnce(ok({ ...FRESH, notices: N_OFF }))
    const listeners = windowListeners()
    open(vi.fn(), 0, 0)
    await screen.findByText(N_ON.text)
    await listeners.ready('focus')
    fireEvent(window, new Event('focus'))
    expect(await screen.findByText(N_OFF.text)).toBeTruthy()
    cleanup()
    get.mockReset()
    vi.mocked(window.addEventListener).mockClear()
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn(), 0, 0)
    await screen.findByText('v1.28.0')
    fireEvent(window, new Event('focus'))
    fireEvent(window, new Event('resize'))
    await new Promise((r) => setTimeout(r, 30))
    expect(systemGets()).toBe(1)
    /* событие могло опередить и лишнюю подписку — её не должно быть вовсе */
    expect([listeners.has('focus'), listeners.has('resize')]).toEqual([false, false])
  })
})

/* Выбор директора «Cine actualizează programul» и вид регистратуры, которой он дал
   обновлять. Варианты, подписи и строка под ними — слова сервера (`auth.UPD_LABEL`). */
const SELF: SystemUpdate = { state: 'self', icon: 'refresh', text: 'disponibilă 1.29.0', latest: '1.29.0', url: '' }
const REMOTE = { code: 'only_local', tone: 'warn', text: 'Doar de pe calculatorul programului.' }
const WHO: SystemUpdaters = {
  value: 'director',
  options: [{ value: 'director', label: 'Doar directorul' },
    { value: 'receptie', label: 'Recepția, fără aprobare' }],
  note: 'Contul ei Windows trebuie să fie administrator.',
  remote: null,
}
const LIMITED: SystemUpdateOnly = { scope: 'update', version: '1.28.0', update: SELF, remote: null }

describe('SystemSettingsScreen: кто обновляет программу', () => {
  it('директор: строка с двумя вариантами сервера, отмечен записанный', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, updaters: WHO }))
    open(vi.fn())
    const group = await screen.findByRole('radiogroup', { name: 'Cine actualizează programul' })
    const radios = group.querySelectorAll('input[type=radio]')
    expect(radios.length).toBe(2)
    expect((screen.getByLabelText('Doar directorul') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('Recepția, fără aprobare') as HTMLInputElement).checked).toBe(false)
    expect(screen.getByText(WHO.note)).toBeTruthy()
  })

  it('без права выбирать (или без людей) строки нет вовсе', async () => {
    get.mockResolvedValueOnce(ok(FRESH))
    open(vi.fn())
    await screen.findByText('v1.28.0')
    expect(screen.queryByRole('radiogroup')).toBeNull()
    expect(screen.queryByText('Cine actualizează programul')).toBeNull()
  })

  it('выбор уходит на сервер; отмечено то, что вернула СВЕЖАЯ модель', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, updaters: WHO }))
    post.mockResolvedValueOnce(ok({ ...FRESH, updaters: { ...WHO, value: 'receptie' } }, 'ok_set'))
    open(vi.fn())
    fireEvent.click(await screen.findByLabelText('Recepția, fără aprobare'))
    expect(post).toHaveBeenCalledWith('/settings/system/updaters', { value: 'receptie' })
    await vi.waitFor(() =>
      expect((screen.getByLabelText('Recepția, fără aprobare') as HTMLInputElement).checked).toBe(true))
    expect((screen.getByLabelText('Doar directorul') as HTMLInputElement).checked).toBe(false)
  })

  it('отказ сервера — плашкой, отмечен прежний вариант', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, updaters: WHO }))
    post.mockRejectedValueOnce(new ApiError({ kind: 'forbidden', code: 'only_local',
      text: REMOTE.text }, 'f403'))
    open(vi.fn())
    fireEvent.click(await screen.findByLabelText('Recepția, fără aprobare'))
    expect(await screen.findByText(REMOTE.text)).toBeTruthy()
    expect((screen.getByLabelText('Doar directorul') as HTMLInputElement).checked).toBe(true)
  })

  it('из сети: выбор выключен и сказано почему; кнопки обновления нет — слова сервера', async () => {
    get.mockResolvedValueOnce(ok({ ...FRESH, update: SELF, remote: REMOTE, updaters: { ...WHO, remote: REMOTE } }))
    open(vi.fn())
    const one = await screen.findByLabelText('Recepția, fără aprobare') as HTMLInputElement
    expect(one.disabled).toBe(true)
    expect(screen.queryByRole('button', { name: /Actualizează acum/ })).toBeNull()
    expect(screen.getAllByRole('note').map((n) => n.textContent)).toEqual([REMOTE.text, REMOTE.text])
  })

  it('регистратура «fără aprobare»: только версия и кнопка — ФОРМОЙ на тот же маршрут', async () => {
    get.mockResolvedValueOnce(ok(LIMITED))
    const { container } = open(vi.fn())
    const btn = await screen.findByRole('button', { name: /Actualizează acum/ })
    expect(btn.closest('form')?.getAttribute('action')).toBe('/admin/update/run')
    expect(btn.closest('form')?.getAttribute('method')).toBe('post')
    expect(screen.getByText('v1.28.0')).toBeTruthy()
    expect(container.querySelectorAll('tbody tr').length).toBe(2)
    /* остального сервер ей не отдаёт — и экран не рисует ни строк, ни прозы */
    for (const gone of ['Folderul cu date', 'Bază de date', 'Confidențialitate', 'Verifică acum',
      'Cine actualizează programul']) {
      expect(container.textContent).not.toContain(gone)
    }
  })

  it('регистратура: после клика кнопка занята — второй клик невозможен', async () => {
    get.mockResolvedValueOnce(ok(LIMITED))
    open(vi.fn())
    const btn = await screen.findByRole('button', { name: /Actualizează acum/ })
    fireEvent.submit(btn.closest('form')!)
    const busy = await screen.findByRole('button', { name: /Se pregătește actualizarea/ })
    expect((busy as HTMLButtonElement).disabled).toBe(true)
  })

  it('регистратура со второго ПК: вместо кнопки — слова сервера', async () => {
    get.mockResolvedValueOnce(ok({ ...LIMITED, remote: REMOTE }))
    open(vi.fn())
    expect(await screen.findByText(REMOTE.text)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Actualizează acum/ })).toBeNull()
  })

  it('регистратура: версия «la zi» — строка без кнопки', async () => {
    get.mockResolvedValueOnce(ok({ ...LIMITED, update: FRESH.update }))
    open(vi.fn())
    expect(await screen.findByText('la zi')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Actualizează acum/ })).toBeNull()
  })
})
