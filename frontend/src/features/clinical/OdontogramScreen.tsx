import { useCallback, useEffect, useState } from 'react'
import { useBlocker, useSearchParams } from 'react-router'
import { ask } from '../../components/confirm'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import {
  intParam, searchChangeKeepsData, useRouteLoad, type RouteLoad, type ScreenData,
} from '../../hooks/useRouteLoad'
import { useUnsavedPage } from '../../hooks/useUnsavedPage'
import { asApiError } from '../../services/api'
import { OdontogramWorkbench } from './OdontogramWorkbench'
import { chart, type Odontogram } from './chart'
import { unsavedTeeth } from './useChart'

/* Детальная одонтограмма на всю ширину: узкий сайдбар (rail=True) даёт сервер. Инструмент — в
   `OdontogramWorkbench`; здесь только загрузка, зуб из адреса и плашки. */
const T = {
  notFound: 'Fișa nu există sau a fost ștearsă.',
  offline: 'Programul nu răspunde. Reîncercați.',
  leaveOdo: 'Părăsiți formula dentară fără să le salvați?',
  leave: 'Părăsește',
} as const

interface Props {
  pid: number
  navigate?: (url: string) => void
}

/** Смена `?t=` (зуб в фокус) загрузчик не перезапускает: GET гонял бы ту же модель на каждый фокус. */
export const loadOdontogram: ScreenData = {
  load: ((signal, params) => chart.get(Number(params.pid), signal)) satisfies RouteLoad<Odontogram>,
  shouldRevalidate: searchChangeKeepsData,
}

export function OdontogramScreen({ pid, navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<Odontogram>(navigate)
  /* Зуб в фокус — из АДРЕСА (`?t=`), а не из узла документа: узел описывает адрес первой загрузки
     и после перехода без перезагрузки остался бы от чужого адреса. */
  const [q] = useSearchParams()
  const t = intParam(q, 't')
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  const say = useCallback((x: ToastState) => setToast(x), [])
  const fail = useCallback((e: unknown) => {
    const err = asApiError(e)
    if (!leaveIfSignedOut(err)) setToast({ tone: 'err', text: err.text || T.offline })
  }, [leaveIfSignedOut])
  const model = state.status === 'ready' ? state.data : null
  /* черновики зубов: рабочий стол сообщает, блокер — здесь, у владельца (у роутера один блокер
     на всех); смена `?t=` — не уход */
  const [dirty, setDirty] = useState<number[]>([])
  const onDirty = useCallback((t: number[]) => setDirty(t), [])
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    dirty.length > 0 && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    /* стол сообщает о черновиках эффектом: щелчок сразу после записи застаёт
       блокер с прежним списком — решает свежее состояние */
    if (dirty.length === 0) {
      blocker.proceed()
      return
    }
    void ask({ text: `${unsavedTeeth(dirty)} ${T.leaveOdo}`, ok: T.leave, danger: true }).then((yes) => {
      if (yes) blocker.proceed()
      else blocker.reset()
    })
  }, [blocker, dirty])
  /* F5, «Reîncarcă» окна оболочки и закрытие вкладки браузера */
  useUnsavedPage(dirty.length ? unsavedTeeth(dirty) : null)

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    const notFound = state.error.failure.kind === 'server' && state.error.failure.status === 404
    return (
      <section className="dp-react-root">
        <LoadFailed error={state.error} onRetry={retry} {...(notFound ? { text: T.notFound } : {})} />
      </section>
    )
  }
  if (!model) return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>

  return (
    <section className="dp-react-root">
      <OdontogramWorkbench pid={pid} model={model} replace={replace} fail={fail} say={say} initial={t} onDirty={onDirty} />
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
