import { useCallback, useEffect, useRef, useState } from 'react'
import { AppLink } from '../../components/AppLink'
import { when, whenAct } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { placeMenu, useMenuDismiss } from '../../components/menu'
import { splitActions } from './CardDialog'
import type { StatusAction, VisitCardView } from './day'
import { CALL_WORDS, type CallResult } from './desk'
import { FRESH_MS, freshComment } from './tray'
import { T as TRAY, WhenField, whenRows } from './TrayShelf'

/* Меню правой кнопки по записи; не единственный путь — то же есть в окне визита (касание, клавиатура).
   Кнопки исхода и вопросы — с сервера той же матрицей, что у окна: свой список разошёлся бы молча. */
const T = {
  fisa: 'Fișa pacientului',
  odo: 'Deschide odontograma',
} as const

export interface CardMenuAt {
  id: number
  x: number
  y: number
}

interface Props {
  at: CardMenuAt
  card: VisitCardView
  actions: StatusAction[]
  busy: boolean
  onStatus: (to: string, by?: string) => Promise<boolean>
  /** Отметка звонка — слова и правило `callable` те же, что у окна визита; после пункта меню закрывается. */
  onCall?: (result: CallResult) => Promise<boolean>
  onClose: () => void
  /** «Mută în altă zi»: визит — в лоток «De mutat»; `text` — комментарий, если его дописали в поле под пунктом,
   *  `was` — текст, с которого дописывали. */
  onMoveDay?: ((text?: string, was?: string) => void) | undefined
  /** Номер визита поля под «Mută în altă zi»: поле открывается на свежем комментарии, а не на том, что помнит экран. */
  wishId?: number | undefined
  /** «Copiază în altă zi»: в лоток ложится копия, визит остаётся как был. */
  onCopyDay?: (() => void) | undefined
  /** Меню закрыли мимо, а в поле под «Mută în altă zi» дописано: текст уходит комментарием, визит остаётся на месте. */
  onWish?: ((text: string, was: string) => void) | undefined
  /** Меню уходит: родитель держит его ещё ступень, вид — класс `out`. */
  leaving?: boolean | undefined
}

const WIDTH = 240
/* строка на экране 33,5 px: оценка ниже настоящей высоты выпускала длинное меню за низ окна */
const ROW = 34
/* поле (30 + 4) и подпись над ним (14 + 5) */
const WISH = 53
/* строка поля сверх первой: `line-height` текста в `.dp-wish-line` */
const WISH_LINE = 18

export function CardMenu({ at, card, actions, busy, onStatus, onCall, onClose, onMoveDay, onCopyDay, onWish, wishId,
  leaving = false }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const [base, setBase] = useState(card.comment)
  const [fresh, setFresh] = useState(wishId === undefined)
  useEffect(() => {
    if (wishId === undefined) return
    const ctl = new AbortController()
    void freshComment(wishId, ctl.signal).then((now) => {
      if (ctl.signal.aborted) return
      if (now !== null) setBase(now)
      setFresh(true)
    })
    const t = window.setTimeout(() => setFresh(true), FRESH_MS)
    return () => { ctl.abort(); window.clearTimeout(t) }
  }, [wishId])
  const [wish, setWish] = useState({ text: card.comment, was: card.comment })
  const keep = useCallback((text: string, was: string) => setWish({ text, was }), [])
  const sent = useRef(false)
  /* дописанное уходит дверью комментария; нетронутое поле комментарий не трогает */
  const moveDay = (text: string, was: string) => {
    sent.current = true
    if (text.trim() !== was.trim()) onMoveDay?.(text.trim(), was)
    else onMoveDay?.(undefined)
  }
  /* щелчок мимо, прокрутка и размер окна набранное сохраняют; бросает его только Esc */
  const leave = useCallback(() => {
    const text = wish.text.trim()
    if (!leaving && !sent.current && text !== wish.was.trim()) {
      sent.current = true
      onWish?.(text, wish.was)
    }
    onClose()
  }, [wish, leaving, onWish, onClose])
  useMenuDismiss(ref, leave, onClose)
  const fisa = card.pid !== null
  const { steps, neg, reopen } = splitActions(actions)
  const calls: { result: CallResult; label: string; icon: 'check' | 'phone-off' | 'undo' }[] =
    card.callable && onCall
      ? [
          ...(card.call !== 'ok' ? [{ result: 'ok' as const, label: CALL_WORDS.ok, icon: 'check' as const }] : []),
          ...(!card.call ? [{ result: 'noanswer' as const, label: CALL_WORDS.no, icon: 'phone-off' as const }] : []),
          ...(card.call ? [{ result: '' as const, label: CALL_WORDS.undo, icon: 'undo' as const }] : []),
        ]
      : []
  /* фиша и одонтограмма — два пункта под чертой; звонок — своей группой под исходами */
  const height = 40 + actions.length * ROW + (neg.length && steps.length ? 9 : 0)
    + (calls.length ? ROW * calls.length + 9 : 0)
    + (onMoveDay ? ROW + WISH + (whenRows(card.comment) - 1) * WISH_LINE : 0) + (onCopyDay ? ROW : 0)
    + (onMoveDay || onCopyDay ? 9 : 0)
    + (fisa ? ROW * 2 + 9 : 0) + 12
  const { left, top } = placeMenu(at.x, at.y, WIDTH, height)
  return (
    <div ref={ref} className={`dp-cmenu${leaving ? ' out' : ''}`} role="menu" aria-label={`${card.time} — ${card.name}`}
      aria-hidden={leaving || undefined} style={{ left, top, width: WIDTH }}>
      <div className="dp-cmenu-h">{card.time} — {card.name}</div>
      {/* порядок — как в ряду окна: следующий шаг первым и жирно, исключения — приглушённо под чертой;
          состав и порядок внутри групп — серверные */}
      {steps.map((a, i) => (
        <button
          key={a.to}
          type="button"
          role="menuitem"
          className={`dp-cmenu-i dp-cmenu-${a.cls}${i === 0 ? ' dp-cmenu-next' : ''}`}
          disabled={busy}
          onClick={() => { void whenAct(a, (to, by) => { void onStatus(to, by) }) }}
        >
          {a.label}
        </button>
      ))}
      {reopen && (
        <button type="button" role="menuitem" className="dp-cmenu-i dp-cmenu-b-reopen" disabled={busy}
          onClick={() => { void when(reopen.confirm, () => { void onStatus(reopen.to) }) }}>
          <Icon name="undo" /> {reopen.label}
        </button>
      )}
      {neg.length > 0 && (
        <>
          {steps.length > 0 && <div className="dp-cmenu-sep" />}
          {neg.map((a) => (
            <button
              key={a.to}
              type="button"
              role="menuitem"
              className={`dp-cmenu-i dp-cmenu-${a.cls} dp-cmenu-neg`}
              disabled={busy}
              onClick={() => { void whenAct(a, (to, by) => { void onStatus(to, by) }) }}
            >
              {a.label}
            </button>
          ))}
        </>
      )}
      {calls.length > 0 && onCall && (
        <>
          {actions.length > 0 && <div className="dp-cmenu-sep" />}
          {calls.map((c) => (
            <button key={c.result || 'undo'} type="button" role="menuitem"
              className={`dp-cmenu-i dp-cmenu-call${c.result ? ` ${c.result}` : ''}`} disabled={busy}
              onClick={() => { void onCall(c.result); onClose() }}>
              <Icon name={c.icon} /> {c.label}
            </button>
          ))}
        </>
      )}
      {(onMoveDay || onCopyDay) && (
        <>
          {(actions.length > 0 || calls.length > 0) && <div className="dp-cmenu-sep" />}
          {onMoveDay && (
            <>
              <button type="button" role="menuitem" className="dp-cmenu-i dp-cmenu-tray" disabled={busy}
                title={TRAY.moveOtherTip} onClick={() => moveDay(wish.text, wish.was)}>
                <Icon name="pin" /> {TRAY.moveOther}
              </button>
              <WhenField line value={base} busy={busy} wait={!fresh} onText={keep} onSave={moveDay} />
            </>
          )}
          {onCopyDay && (
            <button type="button" role="menuitem" className="dp-cmenu-i dp-cmenu-tray" disabled={busy} onClick={onCopyDay}>
              <Icon name="layers" /> {TRAY.copyOther}
            </button>
          )}
        </>
      )}
      {fisa && (
        <>
          {(actions.length > 0 || calls.length > 0 || onMoveDay || onCopyDay) && <div className="dp-cmenu-sep" />}
          <AppLink role="menuitem" className="dp-cmenu-i" href={`/admin/patient/${card.pid}/odontograma`} onClick={onClose}>
            <Icon name="tooth" /> {T.odo}
          </AppLink>
          <AppLink role="menuitem" className="dp-cmenu-i" href={`/admin/patient/${card.pid}`} onClick={onClose}>
            <Icon name="id" /> {T.fisa}
          </AppLink>
        </>
      )}
    </div>
  )
}
