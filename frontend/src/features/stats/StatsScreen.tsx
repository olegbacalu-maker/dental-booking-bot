import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { motionOk } from '../../utils/motion'
import { t } from '../../utils/i18n'
import { StatsBoard } from './StatsBoard'
import { stats, type StatsData } from './stats'

/* Здесь — владелец периода и данных; раскладка — `StatsBoard`.
   Всё, что несёт ЦИФРУ или её объяснение, приходит с сервера. */
const T = t('stats', {
  offline: 'Programul nu răspunde. Reîncercați.',
} as const)

interface Props {
  navigate?: (url: string) => void
}

/** Период — только из адреса, прочие хвосты в запрос не идут; пустой адрес — 7 дней по часам клиники. */
export const loadStats: RouteLoad<StatsData> = (signal, _p, q) =>
  stats.get(queryParam(q, 'from'), queryParam(q, 'to'), signal)


/** Адрес периода — СВЕЖИЙ query из двух границ: `msg=bad_period` и прочее
 *  не переносятся, иначе плашка отказа возвращалась бы на каждой F5. */
const periodUrl = (f: string, t2: string) => `/admin/stats?from=${f}&to=${t2}`

/** Сколько длится вход экрана: самая долгая анимация — проявление графика .75 с
 *  (panel.css › `.anim .spark`), плюс запас. */
const ENTER_MS = 1000

export function StatsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, leaveIfSignedOut } = useRouteLoad<StatsData>(navigate)
  /* Смена адреса — РОУТЕРОМ; `navigate` из пропсов — это уход на вход. */
  const routeTo = useNavigate()
  const [toast, setToast] = useState<ToastState | null>(null)
  /* Набранный в полях период — состояние ФОРМЫ, а не адреса. `sent` — данные,
     поверх которых сервер его принял: принятый период стоит в полях, пока
     роутер не принёс ответ для нового адреса, и уступает эху сервера вместе с
     ним, а не кадром раньше — поля не прыгают назад, на прежний период. */
  const [draft, setDraft] = useState<{ from: string; to: string; sent?: StatsData } | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  /* `anim` — на корне экрана, не документа: там его снимает главная, и вход не играл бы при переходе.
     Снимается, когда вход доиграл, — смена периода заново не играет. */
  const [live, setLive] = useState(motionOk)
  const ready = state.status === 'ready'
  useEffect(() => {
    if (!ready || !live) return
    const t = window.setTimeout(() => setLive(false), ENTER_MS)
    return () => window.clearTimeout(t)
  }, [ready, live])

  /* Адрес повторяет отбор (F5 и закладка — тот же период); `replace` — смена периода не копит «Назад». */
  function go(f: string, t2: string) {
    setDraft(null)
    void routeTo(periodUrl(f, t2), { replace: true })
  }

  async function apply(f: string, t2: string, over: StatsData) {
    /* Негодный период — отказ с причиной, а не молча другой. Проверка прямым запросом ДО перехода: переход
       с отказом увёл бы экран в «не загрузилось»; данные — загрузчиком по нормализованному периоду. */
    try {
      const r = await stats.get(f, t2)
      setDraft({ from: f, to: t2, sent: over })
      void routeTo(periodUrl(r.data.period.from, r.data.period.to), { replace: true })
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    }
  }

  if (state.status === 'leaving') return null
  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }
  if (state.status === 'loading') {
    return <section className="dp-react-root" aria-busy="true"><div className="fcard" /></section>
  }

  const d: StatsData = state.data
  const pick = draft && (!draft.sent || draft.sent === d)
    ? draft : { from: d.period.from, to: d.period.to }
  return (
    <section className={`dp-react-root${live ? ' anim' : ''}`}>
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
      <StatsBoard
        d={d}
        live={live}
        pick={pick}
        onPick={(f, t2) => setDraft({ from: f, to: t2 })}
        onPreset={go}
        onApply={() => { void apply(pick.from, pick.to, d) }}
        periodUrl={periodUrl}
      />
    </section>
  )
}
