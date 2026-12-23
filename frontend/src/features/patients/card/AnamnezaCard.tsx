import { useState, type FormEvent } from 'react'
import { AppLink } from '../../../components/AppLink'
import { Icon } from '../../../components/Icon'
import type { CardActions } from './actions'
import { patientCard, type Anamneza, type PatientCard } from './card'
import { printHref } from './print'
import { isTouched, overlay, rebase, staleOf, touch, touchedBody, UNTOUCHED, type Touched } from '../../../utils/touched'

/* Свёрнутая секция показывает САМО содержимое: врач смотрит на неё перед анестезией и раскрывать не будет.
   Черновик — у экрана фиши: вкладки размонтируются, и галочки до «Salvează» пропадали бы молча. */
const T = {
  title: 'Anamneză',
  risk: 'de reținut',
  noRisk: 'fără riscuri',
  none: 'necompletată',
  denies: 'Neagă afecțiunile din chestionar',
  filled: 'Completat:',
  notFilled: 'Nu a fost completată — întrebați pacientul înainte de tratament',
  print: 'Formular pentru pacient',
  form: 'Chestionar',
  unsaved: 'modificări nesalvate',
  save: 'Salvează anamneza',
} as const

/** Черновик опросника — тронутое, у своего пациента: экран переживает переход на фишу другого.
 *  `flags` — отмеченное и снятое человеком, прочие флажки — из записи. */
export interface AnDraft {
  pid: number
  flags: Record<string, boolean>
  texts: Touched
}

/** Есть ли в черновике то, чего нет в сохранённом анамнезе этой фиши. */
export function anDirty(draft: AnDraft | null, pid: number, an: Anamneza): boolean {
  return draft?.pid === pid && (Object.entries(draft.flags).some(([k, on]) => on !== an.flags.includes(k))
    || isTouched(draft.texts, an.texts))
}

interface Props {
  card: PatientCard
  a: CardActions
  draft: AnDraft | null
  onDraft: (d: AnDraft | null) => void
  /** Просьба показать опросник (кнопка «Anamneză» в шапке): раскрыть. */
  focusTick: number
}

export function AnamnezaCard({ card, a, draft, onDraft, focusTick }: Props) {
  const an = card.anamneza
  const opts = card.options
  const none = opts.anamneza_none
  const cur: AnDraft = draft?.pid === card.id ? draft : { pid: card.id, flags: {}, texts: UNTOUCHED }
  const flags = [...an.flags.filter((k) => cur.flags[k] !== false),
    ...Object.keys(cur.flags).filter((k) => cur.flags[k] && !an.flags.includes(k))]
  const texts = overlay(an.texts, cur.texts)
  /* «Niciuna…» и болезни исключают друг друга: другую сторону снимает тот же щелчок */
  const mark = (id: string, on: boolean) => {
    const next = { ...cur.flags }
    const put = (k: string, v: boolean) => { if (v === an.flags.includes(k)) delete next[k]; else next[k] = v }
    if (on) for (const k of flags) if ((k === none.id) !== (id === none.id)) put(k, false)
    put(id, on)
    onDraft({ ...cur, flags: next })
  }
  const dirty = anDirty(draft, card.id, an)
  /* раскрыт, пока опросник не собран — или когда его попросили из шапки
     (карточка монтируется уже с просьбой: вкладка была другой) */
  const [open, setOpen] = useState(!an.filled || focusTick > 0)
  /* повторная просьба раскрывает опросник ПРИ ОТРИСОВКЕ (правило хуков). Экран не подводится: `scrollIntoView`
     ставил заголовок под липкую шапку, а вкладки уводил за край. */
  const [seenTick, setSeenTick] = useState(focusTick)
  if (focusTick !== seenTick) {
    setSeenTick(focusTick)
    setOpen(true)
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const ids = Object.keys(cur.flags)
    const body = touchedBody(cur.texts)
    const off = ids.filter((k) => !cur.flags[k])
    const err = await a.act(() => patientCard.saveAnamneza(a.pid, a.views, ids.length
      ? { ...body, flags: ids.filter((k) => cur.flags[k]), was: { ...body.was, flags: off } } : body))
    const now = staleOf(err)
    if (now) {
      const theirs = Array.isArray(now.flags) ? now.flags.filter((k) => !(String(k) in cur.flags)) : []
      onDraft({ ...cur, texts: rebase(cur.texts, now),
        flags: { ...cur.flags, ...Object.fromEntries(theirs.map((k) => [String(k), false])) } })
    } else if (!err) onDraft(null)
  }

  const head = an.state === 'none'
    ? <span className="pill red">{T.none}</span>
    : an.state === 'risk'
      ? <span className="pill orange">{an.n_risk} {T.risk}</span>
      : <span className="pill green">{T.noRisk}</span>
  const chips = [
    ...(an.denies ? [{ icon: 'check' as const, text: T.denies, cls: 'none' }] : []),
    ...an.marked.map((m) => ({ icon: 'sos' as const, text: m, cls: '' })),
    ...an.free.map((f) => ({ icon: 'note' as const, text: `${f.label}: ${f.text.slice(0, 70)}`, cls: '' })),
  ]

  return (
    <div className="fcard" id="anamneza">
      <h3>{T.title} {head}{dirty && <span className="pill orange dp-unsaved">{T.unsaved}</span>}</h3>
      {chips.length > 0 && (
        <div className="anlist">
          {chips.map((c, i) => <span key={i} className={c.cls || undefined}><Icon name={c.icon} /> {c.text}</span>)}
        </div>
      )}
      <small className="hint dp-m0">
        {an.filled ? `${T.filled} ${an.when} · ${an.author || '—'}` : T.notFilled}
      </small>
      {/* Без target="_blank": окно программы отдаёт новое окно системному браузеру — там нет куки входа,
          и бланк просит PIN. Бланк печатается кнопкой и возвращает ссылкой. */}
      <AppLink className="anprint" href={printHref(card.id, 'anamneza/print', a.back)}>
        <Icon name="print" /> {T.print}
      </AppLink>
      <details className="anform" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary><Icon name="pen" /> {T.form}</summary>
        <form className="fform" onSubmit={onSubmit}>
          <div className="anbox">
            {opts.anamneza_flags.map((f) => (
              <label key={f.id}>
                <input type="checkbox" checked={flags.includes(f.id)}
                       onChange={(e) => mark(f.id, e.target.checked)} />
                {' '}{f.label}
              </label>
            ))}
            {/* ответ на весь список — последней строкой, на всю ширину */}
            <label className="annone">
              <input type="checkbox" checked={flags.includes(none.id)}
                     onChange={(e) => mark(none.id, e.target.checked)} />
              {' '}{none.label}
            </label>
          </div>
          {opts.anamneza_texts.map((t) => (
            <label key={t.id} className="dlab">{t.label}
              <textarea rows={2} maxLength={500} placeholder={t.placeholder} value={texts[t.id] ?? ''}
                        onChange={(e) => onDraft({ ...cur, texts: touch(cur.texts, t.id, e.target.value, an.texts[t.id] ?? '') })} />
            </label>
          ))}
          <button disabled={a.busy}><Icon name="save" /> {T.save}</button>
        </form>
      </details>
    </div>
  )
}
