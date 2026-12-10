import { useEffect, useState } from 'react'
import { day } from './day'

/* Галочка «SMS reminder» окон записи: отметка = НЕ отказ (`patients.sms_off`), показ — по номеру. Выбор
   переживает правку номера: согласие даёт тот, кто у стойки, а номер чаще правят опечаткой. */
const T = {
  label: 'SMS reminder',
} as const

/** Цифр в номере, с которых есть смысл спрашивать (как `bad_phone` сервера). */
const MIN_DIGITS = 6

export interface SmsBox {
  /** Рисовать ли галочку вообще. */
  on: boolean
  checked: boolean
  disabled: boolean
  set: (v: boolean) => void
  /** Добавка к телу записи — только тронутая галочка: пока номер не опознан, показанное включило бы SMS отказавшемуся. */
  field: { sms?: boolean }
}

/** `form` — флаг формы окна; нет флага — галочки нет. */
export function useSmsBox(form: boolean | undefined, phone: string, noPhone: boolean,
  delayMs = 250): SmsBox {
  const on = form === true
  const [pick, setPick] = useState<boolean | null>(null)
  const [seen, setSeen] = useState<{ digits: string; sms: boolean } | null>(null)
  const digits = phone.replace(/\D/g, '')
  const ask = on && !noPhone && digits.length >= MIN_DIGITS

  useEffect(() => {
    if (!ask) return
    const ctl = new AbortController()
    const timer = window.setTimeout(() => {
      day.smsOf(digits, ctl.signal).then(
        (r) => { if (!ctl.signal.aborted) setSeen({ digits, sms: r.data.sms }) },
        /* не ответил — показ остаётся «новый»; писать всё равно будет
           только тронутое */
        () => {},
      )
    }, delayMs)
    return () => { window.clearTimeout(timer); ctl.abort() }
  }, [ask, digits, delayMs])

  const known = seen !== null && seen.digits === digits ? seen.sms : true
  return {
    on,
    checked: !noPhone && (pick ?? known),
    disabled: noPhone,
    set: setPick,
    field: on && !noPhone && pick !== null ? { sms: pick } : {},
  }
}

export function SmsCheck({ box }: { box: SmsBox }) {
  if (!box.on) return null
  return (
    <label className="nophone">
      <input type="checkbox" checked={box.checked} disabled={box.disabled}
             onChange={(e) => box.set(e.target.checked)} /> {T.label}
    </label>
  )
}
