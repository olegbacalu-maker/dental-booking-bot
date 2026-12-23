/** Узел `#root` печатает сервер (`layout.react_shell`); экран выбирает роутер по адресу, `data-screen` —
 *  свидетель. Тема, иконки и тексты сообщений — серверные. */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter } from 'react-router'
import { App, appHydration, appRoutes } from './app/App'
import { installShellBridge } from './app/bridge'
import { readNode } from './app/doc'
import { freshenOnLeave } from './app/leave'
import './app/app.css'

const host = document.getElementById('root')

if (!host) {
  // Страница без узла — серверная: это норма, а не поломка. Молча выходим.
  console.debug('DentPilot: #root отсутствует — страница серверная')
} else {
  // Тот же разбор, что у документа нового адреса (`app/doc.ts`): два разборщика разошлись бы молча.
  // `null` — каркас печатает сервер.
  const node = readNode(host)
  // Бандл загрузился — заглушку сервера «интерфейс не загрузился» убираем: React монтируется в пустой узел.
  host.replaceChildren()
  // Узел отдаётся роутеру готовым: загрузчик корня не идёт за документом, который уже на экране,
  // и оболочка рисуется сразу.
  const router = createBrowserRouter(appRoutes(), { hydrationData: appHydration(node) })
  // Окно оболочки Tauri: меню, клавиши и «Despre» — только при
  // `window.dpShell`; в браузере (второй ПК, телефон) эта строка ничего не делает.
  installShellBridge(router, node.shell)
  freshenOnLeave()
  createRoot(host).render(
    <StrictMode>
      <App router={router} />
    </StrictMode>,
  )
}
