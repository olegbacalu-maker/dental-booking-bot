import { useRef } from 'react'
import { when } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { useDialogFromOrigin } from '../patients/card/dialog'
import type { NoteView, StatusAction } from './day'

/* Заметка стойки целиком (в блоке и подсказке она обрезана) и её кнопка с сервера. Правки нет нигде
   в программе: текст пишется один раз при вставке, поле ввода обещало бы несуществующее правило. */
const T = {
  title: 'Notiță / blocare',
  close: 'Închide',
} as const

interface Props {
  open: boolean
  note: NoteView
  /** Кнопки по состоянию — с сервера, второго словаря нет. */
  actions: StatusAction[]
  /** Непусто — заметки больше нет: её убрали со второго рабочего места.
   *  Кнопок в этом случае не приходит вовсе (надгробие, как у карточки). */
  gone?: string
  busy: boolean
  onClose: () => void
  onStatus: (to: string) => Promise<boolean>
}

export function NoteDialog({ open, note, actions, gone = '', busy,
  onClose, onStatus }: Props) {
  const ref = useRef<HTMLDialogElement>(null)

  useDialogFromOrigin(ref, open)

  return (
    <dialog ref={ref} onClose={onClose}>
      <div className="dlg-head">
        <span><Icon name="note" /> {T.title}</span>
        <button type="button" onClick={onClose} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <div className="dlg-form">
        {gone && <div className="banner err" role="alert">{gone}</div>}
        <div className="dp-card-info">{note.time} · {note.dur}′</div>
        {/* текст, а не `<textarea>`: поле ввода — обещание правки */}
        <p className="dp-note-text">{note.text}</p>
      </div>
      <div className="dlg-status">
        {actions.map((a) => (
          <form key={a.to} onSubmit={(e) => {
            e.preventDefault()
            void when(a.confirm, () => { void onStatus(a.to) })
          }}>
            <button className={`bstat ${a.cls}`} disabled={busy}>
              {a.cls === 'b-reopen' ? <><Icon name="undo" /> </> : null}{a.label}
            </button>
          </form>
        ))}
      </div>
    </dialog>
  )
}
