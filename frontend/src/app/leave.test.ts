import { afterEach, expect, it, vi } from 'vitest'
import { freshenOnLeave } from './leave'

afterEach(() => { vi.unstubAllGlobals() })

it('уход со страницы перечитывает её адрес мимо кэша и переживает закрытие документа', async () => {
  const fetch = vi.fn().mockRejectedValue(new TypeError('движок погас'))
  vi.stubGlobal('fetch', fetch)
  freshenOnLeave()
  // адрес берётся в момент ухода: роутер сменил его уже после загрузки документа
  window.history.pushState(null, '', '/admin/patient/7?views=1')
  expect(fetch).not.toHaveBeenCalled()
  window.dispatchEvent(new Event('pagehide'))
  expect(fetch).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/\/admin\/patient\/7\?views=1$/),
    { credentials: 'same-origin', cache: 'reload', redirect: 'manual', keepalive: true })
})
