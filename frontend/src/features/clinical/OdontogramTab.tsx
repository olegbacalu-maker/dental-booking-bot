import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { AppLink } from '../../components/AppLink'
import type { ToastState } from '../../components/Toast'
import { asApiError } from '../../services/api'
import type { OclSave } from './OcluziaRecord'
import { OdontogramWorkbench } from './OdontogramWorkbench'
import { chart, type Odontogram } from './chart'

/* Модель едет С ФИШЕЙ (`initial`), чтобы дуга стояла в первом кадре; свой запрос — если не принесла.
   Свежая фиша — из ответа записи (`?card=1`): свой GET фиши — открытие, ложное «Fișa deschisă». */
const T = {
  loading: 'Se încarcă formula dentară…',
  failed: 'Formula dentară nu s-a încărcat.',
  open: 'Deschide formula detaliată',
} as const

interface Props {
  pid: number
  /** Режим ленты фиши (`?views=1`): свежая фиша в ответе записи — в нём же. */
  views: boolean
  say: (t: ToastState) => void
  onFail: (e: unknown) => void
  /** Зуб записан — свежая фиша из того же ответа (её тип знает фиша). */
  onChanged: (card: unknown) => void
  /** Просьба открыть зуб снаружи (кнопка номера в плане): объект с меткой,
      чтобы повторный клик по тому же зубу тоже выбрал его. */
  open?: { n: number; k: number } | null
  /** Модель, приехавшая с фишей (загрузчик); `null` — грузить самой. */
  initial?: Odontogram | null
  /** Зубы с несохранённой правкой — фише, у которой блокер ухода. */
  onDirty?: ((teeth: number[]) => void) | undefined
  /** форма прикуса для панели без зуба (её строит фиша) и просьба открыть её */
  ocluzie?: ((save: OclSave) => ReactNode) | undefined
  oclReq?: number | null
  onOclSeen?: (() => void) | undefined
}

export function OdontogramTab({ pid, views, say, onFail, onChanged, open = null, initial = null, onDirty, ocluzie, oclReq = null, onOclSeen }: Props) {
  const [got, setGot] = useState<{ pid: number; model: Odontogram | null; failed: boolean } | null>(null)
  /* Своё состояние (ответ записи, свой запрос) главнее засева; засев — только
     для ЭТОГО пациента: после перехода на другую фишу старый не годится. */
  const mine = got && got.pid === pid ? got : null
  const seeded = initial && initial.patient.id === pid ? initial : null
  const model = mine ? mine.model : seeded
  const failed = Boolean(mine?.failed)
  const replace = useCallback((m: Odontogram) => {
    const { card, ...fresh } = m
    setGot({ pid, model: fresh, failed: false })
    onChanged(card)
  }, [pid, onChanged])
  /* отказ — через ref: личность `onFail` меняется вслед за адресом, а запрос
     модели от неё зависеть не должен (иначе обрыв и повтор) */
  const onFailRef = useRef(onFail)
  useEffect(() => { onFailRef.current = onFail }, [onFail])
  const fail = useCallback((e: unknown) => onFailRef.current(asApiError(e)), [])

  useEffect(() => {
    if (seeded || (got && got.pid === pid)) return   // модель уже есть — запрос не нужен
    const ctl = new AbortController()
    chart.get(pid, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) setGot({ pid, model: r.data, failed: false }) },
      (e: unknown) => { if (!ctl.signal.aborted) { setGot({ pid, model: null, failed: true }); onFailRef.current(asApiError(e)) } },
    )
    return () => ctl.abort()
  }, [pid, seeded, got])

  const base = `/admin/patient/${pid}`
  if (failed) {
    return (
      <div className="fcard">
        <p className="hint dp-m0">{T.failed} <AppLink href={`${base}/odontograma`}>{T.open}</AppLink></p>
      </div>
    )
  }
  if (!model) return <div className="fcard dp-odo-wait" aria-busy="true"><p className="hint dp-m0">{T.loading}</p></div>
  return (
    <OdontogramWorkbench pid={pid} model={model} replace={replace} fail={fail} say={say} open={open}
      saveQuery={`?card=1${views ? '&views=1' : ''}`} embedded onDirty={onDirty} ocluzie={ocluzie} oclReq={oclReq} onOclSeen={onOclSeen} />
  )
}
