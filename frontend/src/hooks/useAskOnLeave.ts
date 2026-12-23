import { useEffect } from 'react'
import { useBlocker } from 'react-router'
import { ask } from '../components/confirm'
import { useUnsavedPage } from './useUnsavedPage'

const T = {
  leaveAsk: 'Părăsiți pagina fără să le salvați?',
  leave: 'Părăsește',
} as const

/** Вопрос перед уходом с несохранённым: переход роутером и закрытие документа. `what` — первая фраза вопроса,
 *  `null` — спрашивать не о чем. Блокер у роутера один: экран со своим `useBlocker` этот хук не берёт. */
export function useAskOnLeave(what: string | null): void {
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    what !== null && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (what === null) {
      blocker.proceed()
      return
    }
    void ask({ text: `${what} ${T.leaveAsk}`, ok: T.leave, danger: true }).then((yes) => {
      if (yes) blocker.proceed()
      else blocker.reset()
    })
  }, [blocker, what])
  useUnsavedPage(what)
}
