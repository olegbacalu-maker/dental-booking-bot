import { useState } from 'react'
import { Icon } from '../../components/Icon'
import { t } from '../../utils/i18n'
import { roCount } from '../../utils/plural'
import type { NoutNotes } from './noutati'

const T = t('noutati', {
  head: 'Ce aduce versiunea {v}',
  allFew: 'Toate cele {n} noutăți',
  allMany: 'Toate cele {n} de noutăți',
  less: 'Mai puține',
} as const)

/** Пунктов сразу; остальные — кнопкой. */
export const NOTES_FIRST = 5

/** «Ce aduce X» в «Stare sistem»: до обновления директор видит, что получит, и решает, когда обновить. */
export function UpdateNotes({ notes, latest }: { notes: NoutNotes; latest: string }) {
  const [all, setAll] = useState(false)
  const n = notes.items.length
  const items = all ? notes.items : notes.items.slice(0, NOTES_FIRST)
  return (
    <section className="dp-nou-notes" aria-labelledby="dp-nou-notes-t">
      <b id="dp-nou-notes-t">{T.head.replace('{v}', latest.replace(/^[vV]/, ''))}</b>
      <p>{notes.main}</p>
      {n > 0 && (
        <ul>
          {items.map((it) => <li key={it.title}><b>{it.title}</b> — {it.text}</li>)}
        </ul>
      )}
      {n > NOTES_FIRST && (
        <button type="button" className="dp-nou-lnk" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? T.less : roCount(n, { one: T.allFew, few: T.allFew, many: T.allMany })}
          {' '}<Icon name={all ? 'caret-u' : 'caret-d'} />
        </button>
      )}
    </section>
  )
}
