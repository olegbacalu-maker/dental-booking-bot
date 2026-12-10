import { startTransition, useCallback, useEffect, useRef, useState } from 'react'
import type { ToastState } from '../../components/Toast'
import { asApiError } from '../../services/api'
import { PerioWorkbench } from './PerioWorkbench'
import { perio, type PerioModel } from './perio'
import { usePerio } from './usePerio'

/* Лист грузит себя сам: загрузчик фиши осмотр не носит — его GET пишет «Fișa deschisă». Пока едет
   ДРУГОЙ осмотр, прежний лист снят: цифра ушла бы в покинутую запись (как `leaving` на странице). */
const T = {
  loading: 'Se încarcă parodontograma…',
  failed: 'Parodontograma nu s-a încărcat.',
} as const

interface Props {
  pid: number
  /** осмотр из адреса фиши; null — самый свежий */
  exam: number | null
  /** сменить осмотр в адресе (replace); null — свежий */
  onExam: (id: number | null) => void
  say: (t: ToastState) => void
  onFail: (e: unknown) => void
  /** осмотр изменён на сервере: одонтограмма, приехавшая с фишей, его не знает — фиша снимает засев */
  onChanged?: () => void
  /** лист, приехавший с фишей: первый кадр без «Se încarcă…» и прыжка; не о том осмотре — не берётся */
  initial?: PerioModel | null
  /** несохранённое в листе (любой осмотр) — фише: её блокер спрашивает при
      уходе с вкладки и с фиши (у роутера блокер один на всех) */
  onDirty?: ((on: boolean) => void) | undefined
}

/** Засев о том ли осмотре, что в адресе: без номера — о самом свежем (его сервер
 *  и отдаёт по умолчанию; осмотры приходят свежими сверху). */
const fits = (m: PerioModel, pid: number, exam: number | null): boolean =>
  m.patient.id === pid && (m.exam?.id ?? null) === (exam === null ? (m.exams[0]?.id ?? null) : exam)

export function PerioTab({ pid, exam, onExam, say, onFail, onChanged, initial = null, onDirty }: Props) {
  /* `req` — осмотр, ДЛЯ КОТОРОГО модель на экране (запрошенный или отвечённый
     записью); расхождение с адресом = загрузка, и лист снят с экрана. Засев
     фиши — только как начальное состояние: дальше лист ведёт себя сам */
  const [got, setGot] = useState<{ pid: number; req: number | null; model: PerioModel | null; failed: boolean } | null>(
    () => (initial && fits(initial, pid, exam) ? { pid, req: exam, model: initial, failed: false } : null))
  const mine = got && got.pid === pid ? got : null
  const fresh = mine !== null && mine.req === exam
  const model = fresh ? mine.model : null
  const failed = fresh && Boolean(mine?.failed)
  /* сигнал «осмотр изменён» — через ref, по той же причине, что отказ ниже:
     его личность меняется вслед за данными фиши, а `replace` — нет */
  const onChangedRef = useRef(onChanged)
  useEffect(() => { onChangedRef.current = onChanged }, [onChanged])
  /* Ответ POST и адрес к ЕГО осмотру — ОДНОЙ отрисовкой: иначе кадр «модель нового осмотра при
     старом адресе» эффект принял бы за смену осмотра и послал лишний GET. */
  const replace = useCallback((m: PerioModel) => {
    const id = m.exam?.id ?? null
    startTransition(() => {
      setGot({ pid, req: id, model: m, failed: false })
      if (id !== exam) onExam(id)
    })
    onChangedRef.current?.()
  }, [pid, exam, onExam])
  /* отказ — через ref: личность `onFail` меняется вслед за адресом (хук
     загрузки фиши), а перезапуск эффекта по ней обрывал бы запрос и слал
     второй — лист ехал дважды на каждую смену осмотра */
  const onFailRef = useRef(onFail)
  useEffect(() => { onFailRef.current = onFail }, [onFail])
  const fail = useCallback((e: unknown) => onFailRef.current(asApiError(e)), [])
  const c = usePerio(pid, model, replace, fail, say)
  /* коробки черновиков живут здесь и умирают со сменой вкладки: о них знает
     блокер фиши, он же спрашивает на F5 и перед печатным листом */
  useEffect(() => { onDirty?.(c.unsaved) }, [c.unsaved, onDirty])
  useEffect(() => () => onDirty?.(false), [onDirty])

  useEffect(() => {
    if (fresh) return
    const ctl = new AbortController()
    perio.get(pid, exam, ctl.signal).then(
      (r) => { if (!ctl.signal.aborted) setGot({ pid, req: exam, model: r.data, failed: false }) },
      (e: unknown) => {
        if (!ctl.signal.aborted) { setGot({ pid, req: exam, model: null, failed: true }); onFailRef.current(asApiError(e)) }
      },
    )
    return () => ctl.abort()
  }, [pid, exam, fresh])

  const afterExam = () => undefined   // адрес уже сменил `replace`, той же отрисовкой

  if (failed) return <div className="fcard"><p className="hint dp-m0">{T.failed}</p></div>
  if (!model) return <div className="fcard dp-odo-wait" aria-busy="true"><p className="hint dp-m0">{T.loading}</p></div>
  return <PerioWorkbench pid={pid} model={model} c={c} goExam={onExam} afterExam={afterExam} embedded />
}
