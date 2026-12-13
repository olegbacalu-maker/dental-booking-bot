import { useEffect, useRef, useState } from 'react'
import { settle, useAsk } from './confirm'
import { hideDialog, showDialog } from './dialog'
import { Icon } from './Icon'
import { useLingering } from '../utils/motion'

/* Окно подтверждения — одно на всё приложение (см. `confirm.ts`). Тот же
   `<dialog>`, что у карточки визита и фиши: панель, подложка, радиусы из
   panel.css. Фокус — на отказе у необратимого (Enter не удаляет случайно) и
   на согласии у обычного вопроса. Esc и закрытие окна — отказ. */
const T = {
  ok: 'Da',
  okDanger: 'Șterge',
  cancel: 'Renunță',
} as const

export function ConfirmHost() {
  const req = useAsk()
  /* окно гаснет за ступень — текст и кнопки стоят до конца, не пустеют */
  const { shown } = useLingering(req)
  const ref = useRef<HTMLDialogElement>(null)
  const okRef = useRef<HTMLButtonElement>(null)
  const noRef = useRef<HTMLButtonElement>(null)
  const agreeRef = useRef<HTMLInputElement>(null)
  /* галочка согласия — своя у каждого вопроса: новый вопрос начинается без неё */
  const [agreed, setAgreed] = useState<{ id: number; on: boolean }>({ id: 0, on: false })
  const ok = !shown?.agree || (agreed.id === shown.id && agreed.on)

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (req) {
      showDialog(d)
      ;(req.agree ? agreeRef : req.danger || req.choices ? noRef : okRef).current?.focus()
    } else {
      hideDialog(d)
    }
  }, [req])

  return (
    <dialog ref={ref} className={`dp-ask${shown?.wide ? ' wide' : ''}${shown?.choices ? ' pick' : ''}`} aria-labelledby="dp-ask-text"
      onClose={() => settle(false)}>
      {shown && (
        <>
          <div className="dp-ask-body">
            <span className={`dp-ask-ico${shown.danger ? ' danger' : ''}`}>
              <Icon name={shown.danger ? 'trash' : shown.agree ? 'info' : 'help'} />
            </span>
            <div className="dp-ask-txt">
              {shown.title && <b>{shown.title}</b>}
              <p id="dp-ask-text">{shown.text}</p>
              {shown.items && shown.items.length > 0 && (
                <ol className="dp-ask-items">{shown.items.map((x) => <li key={x}>{x}</li>)}</ol>
              )}
              {shown.note && <p className="dp-ask-note"><Icon name="stat" /><span>{shown.note}</span></p>}
              {shown.agree && (
                <label className="dp-ask-agree">
                  <input ref={agreeRef} type="checkbox" checked={agreed.id === shown.id && agreed.on}
                    onChange={(e) => setAgreed({ id: shown.id, on: e.target.checked })} />
                  {' '}<b>{shown.agree}</b>
                </label>
              )}
              {shown.foot && <small className="dp-ask-foot">{shown.foot}</small>}
            </div>
          </div>
          <div className="dp-ask-btns">
            <button ref={noRef} type="button" className="pl-btn" onClick={() => settle(false)}>
              {shown.cancel ?? T.cancel}
            </button>
            {shown.choices ? shown.choices.map((c) => (
              <button key={c.key} type="button" className="savebtn" onClick={() => settle(c.key)}>{c.label}</button>
            )) : (
              <button ref={okRef} type="button" className={`savebtn${shown.danger ? ' dp-ask-danger' : ''}`}
                disabled={!ok} onClick={() => { if (ok) settle(true) }}>
                {shown.ok ?? (shown.danger ? T.okDanger : T.ok)}
              </button>
            )}
          </div>
        </>
      )}
    </dialog>
  )
}
