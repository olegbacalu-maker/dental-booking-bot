import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { AddDialog, type AddPreset } from './AddDialog'
import { day, type DayForm, type NewAppt } from './day'
import type { NextAsk } from './next'

/* Следующий визит по кнопке окна завершённого визита: обычное окно записи,
   открытое заполненным — тот же пациент, врач и длительность, день и час из
   ответа сервера. Всё можно поправить руками.

   Форма спрашивается на ДЕНЬ ЗАПИСИ (`GET /api/schedule/day`), а не берётся
   у экрана: у главной формы дня нет вовсе, а часы врача через две недели не
   обязаны совпадать с сегодняшними.

   Длительность подставляется, только когда она НЕ равна длительности услуги:
   подставленная считается «заданной руками», и смена процедуры её потом не
   перебивает. У визита обычной длины этот признак был бы ложью; у визита,
   которому длину меняли, он верен — её и переносим. */
const T = {
  title: 'Următoarea programare',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

interface Props {
  open: boolean
  ask: NextAsk
  /** Врач экрана (`''` — «Toți medicii»): форма спрашивается в том же составе. */
  of: string
  busy: boolean
  onClose: () => void
  onAdd: (body: NewAppt & { pid?: number },
    fail: (text: string, code?: string, data?: unknown) => void) => Promise<boolean>
  /** Форма дня записи не пришла: слово — в плашку экрана, окна нет. */
  onFail: (text: string) => void
}

export function NextVisit({ open, ask, of, busy, onClose, onAdd, onFail }: Props) {
  const [form, setForm] = useState<DayForm | null>(null)
  const at = ask.place.date
  /* экраны дают новые функции на каждый рендер: вопрос о форме — один на окно */
  const cb = useRef({ onClose, onFail })
  useEffect(() => { cb.current = { onClose, onFail } })

  useEffect(() => {
    const ctl = new AbortController()
    const giveUp = (text: string) => {
      cb.current.onFail(text)
      cb.current.onClose()
    }
    day.get(at, of, '', ctl.signal).then(
      (r) => {
        if (ctl.signal.aborted) return
        /* кривую дату сервер молча читает как сегодня — такой ответ не наш */
        if (r.data.form && r.data.date === at) setForm(r.data.form)
        else giveUp(T.offline)
      },
      (e: unknown) => { if (!ctl.signal.aborted) giveUp(asApiError(e).text || T.offline) },
    )
    return () => ctl.abort()
  }, [at, of])

  if (!form) return null
  const { model: m, place } = ask
  const svc = form.services.find((x) => x.id === m.service)
  const preset: AddPreset = {
    date: place.date,
    doctor: m.doctor.dk,
    pid: m.person.id,
    ...(place.time ? { time: place.time } : {}),
    ...(svc ? { service: svc.id } : {}),
    ...(svc && svc.dur === m.dur ? {} : { duration: m.dur }),
  }
  const note = (
    <span className="dp-nx-note">
      <Icon name="cal" />
      <span>{place.note.map((x, i) => (x.b ? <b key={i}>{x.t}</b> : <span key={i}>{x.t}</span>))}</span>
    </span>
  )
  return <AddDialog open={open} form={form} date={at} of={of} busy={busy} onClose={onClose} onAdd={onAdd}
                    preset={preset} title={T.title} note={note} person={m.person} />
}
