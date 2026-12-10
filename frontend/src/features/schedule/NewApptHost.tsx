import { useCallback, useEffect, useState } from 'react'
import { useLocation } from 'react-router'
import { useLingering } from '../../utils/motion'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { asApiError, loginUrl } from '../../services/api'
import { AddDialog } from './AddDialog'
import { day, type DayForm, type NewAppt } from './day'

/* «Programare nouă» вне дня журнала — окно оболочки поверх экрана, без перехода: смена адреса на фише
   перезапустила бы загрузчик и записала лишнее «открыл фишу». «Сегодня» формы решает сервер. */

const T = {
  see: 'Vezi în jurnal ›',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

interface Props {
  open: boolean
  onClose: () => void
  /** Уход на вход при 401 — документом; подменяется в проверках. */
  navigate?: (url: string) => void
}

/** Окно записи и плашка его ответа. Плашка живёт ДОЛЬШЕ окна: окно закрыто
 *  удачей, а «Programare adăugată» ещё висит. */
export function NewApptHost({ open, onClose, navigate = defaultNavigate }: Props) {
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])
  /* окно гаснет за ступень после закрытия: хозяин держит его ещё ступень */
  const { shown, leaving } = useLingering(open ? true : null)
  return (
    <>
      {/* стили окон записи живут под `.dp-react-root`, а оболочка монтирует окно вне экрана:
          без своего контейнера минуты и длительность рисуются голыми кнопками */}
      {shown
        ? <div className="dp-react-root"><NewApptWindow open={!leaving} onClose={onClose} onDone={setToast} navigate={navigate} /></div>
        : null}
      {toast ? <Toast {...toast} onClose={closeToast} /> : null}
    </>
  )
}

interface WindowProps {
  /** `false` — окно уже закрыто и гаснет: узел стоит ещё ступень */
  open: boolean
  onClose: () => void
  onDone: (t: ToastState) => void
  navigate: (url: string) => void
}

/** Смонтировано, пока окно открыто: каждое открытие — запись с чистого листа,
 *  как у окна дня журнала. */
function NewApptWindow({ open, onClose, onDone, navigate }: WindowProps) {
  /* фиша под окном — первая строка «Recenți»; в поле её не кладём: записывают другого */
  const here = Number(/^\/admin\/patient\/(\d+)/.exec(useLocation().pathname)?.[1]) || undefined
  const [got, setGot] = useState<{ date: string; form: DayForm } | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const ctl = new AbortController()
    day.get('', '', '', ctl.signal).then(
      (r) => {
        if (ctl.signal.aborted) return
        if (r.data.form) {
          setGot({ date: r.data.date, form: r.data.form })
          return
        }
        /* у «Toți medicii» форма есть всегда (`_day_model`); нет — ответ не тот */
        onDone({ tone: 'err', text: T.offline })
        onClose()
      },
      (e: unknown) => {
        if (ctl.signal.aborted) return
        const err = asApiError(e)
        if (err.failure.kind === 'unauthenticated') {
          navigate(loginUrl())
          return
        }
        onDone({ tone: 'err', text: err.text || T.offline })
        onClose()
      },
    )
    return () => ctl.abort()
  }, [onClose, onDone, navigate])

  const add = async (body: NewAppt, fail: (text: string, code?: string, data?: unknown) => void): Promise<boolean> => {
    setBusy(true)
    try {
      const r = await day.record(body)
      /* слово и тон — сервера: `ok_past` и `ok_other` предупреждают и висят */
      onDone({ tone: r.tone, text: r.text, link: { href: `/admin/all?date=${body.date}`, label: T.see } })
      return true
    } catch (e) {
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') navigate(loginUrl())
      else fail(err.text || T.offline, 'code' in err.failure ? err.failure.code : '',
        'data' in err.failure ? err.failure.data : undefined)
      return false
    } finally {
      setBusy(false)
    }
  }

  if (!got) return null
  return <AddDialog open={open} form={got.form} date={got.date} of="" busy={busy} onClose={onClose} onAdd={add}
                    here={here} />
}
