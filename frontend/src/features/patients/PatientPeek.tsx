import { useEffect, type MouseEvent, type RefObject } from 'react'
import { useProseLinks } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import type { PickRow } from '../schedule/PatientPick'

/* Разметка предпросмотра — с сервера (GET /api/patients/{id}/peek): сводка фиши его словами,
   все значения экранированы там. */
const T = {
  close: 'Închide',
  empty: 'Alegeți un pacient din listă pentru previzualizare — fără să părăsiți lista',
  loading: 'Se încarcă…',
} as const

export interface PeekState {
  id: number
  html: string | null
  /** Чья сводка в `html` — кого записывает её «Programează»; `null` — кнопки нет. */
  person?: PickRow | null
  error: string
  /** Сводка в пути: `html` — прежнего пациента (или `null`), стоит до ответа и не нажимается. */
  pending?: boolean
  /** Ответ задержался — пора сказать «Se încarcă…» словом. */
  slow?: boolean
  /** Высота прежней сводки: место держится, пока новая в пути. */
  keep?: number
}

/* Сколько держать содержимое закрытой панели, если её переход не сообщил о
   конце (движение выключено в системе): дольше самого выезда `--dur-slow`. */
const GHOST_MS = 400

interface Props {
  peek: PeekState | null
  /** Что показывает уезжающая панель узкого окна до конца выезда; на широком призрака нет. */
  ghost?: PeekState | null
  /** Панель уехала — призрака можно снять. */
  onGhostDone?: () => void
  onClose: () => void
  onBook: (p: PickRow) => void
  /** Узел панели: экран спрашивает у него, едет ли она при закрытии. */
  panel?: RefObject<HTMLElement | null>
}

export function PatientPeek({ peek, ghost = null, onGhostDone, onClose, onBook, panel }: Props) {
  /* Ссылки в прозе сервера («Editează», «Profil complet ›») — переходом, как AppLink: голые
     перезагружали бы документ. */
  const prose = useProseLinks()
  const leaving = peek === null && ghost !== null
  /* Призрака снимает и таймер, а не только конец перехода: без движения
     (`prefers-reduced-motion`, выезд без длительности) события не будет. */
  useEffect(() => {
    if (!leaving || !onGhostDone) return
    const t = window.setTimeout(onGhostDone, GHOST_MS)
    return () => window.clearTimeout(t)
  }, [leaving, onGhostDone])

  const shown = peek ?? ghost
  function click(e: MouseEvent<HTMLElement>) {
    if (shown?.person && (e.target as HTMLElement).closest('[data-book]')) onBook(shown.person)
    else prose(e)
  }
  let body
  if (!shown || (shown.pending && shown.html === null && !shown.slow)) {
    /* пусто — и первые мгновения первого щелчка: подсказка стоит, пока сводка
       в пути, а не меняется на «Se încarcă…» на один кадр */
    body = (
      <div className="pp-empty">
        <Icon name="eye" />
        <span>{T.empty}</span>
      </div>
    )
  } else if (shown.error) {
    body = <div className="pp-empty"><span>{shown.error}</span></div>
  } else if (shown.html === null) {
    body = <div className="pp-empty" style={{ minHeight: shown.keep }}><span>{T.loading}</span></div>
  } else {
    /* `inert` — у прежней сводки, пока новая в пути, и у призрака: ни щелчок,
       ни Tab не попадут в ссылки того, что уже не выбрано */
    const idle = shown.pending === true || leaving
    body = (
      <div onClick={click} inert={idle || undefined} aria-busy={shown.pending || undefined}
        dangerouslySetInnerHTML={{ __html: shown.html }} />
    )
  }
  return (
    <>
      <aside ref={panel} className={peek ? 'ppanel open' : 'ppanel'} aria-label="Previzualizare"
        onTransitionEnd={(e) => {
          if (leaving && e.target === e.currentTarget && e.propertyName === 'transform') onGhostDone?.()
        }}>
        <button type="button" className="pp-x" onClick={onClose} title={T.close}>
          <Icon name="close" />
        </button>
        <div>{body}</div>
      </aside>
      <div className={peek ? 'pp-veil on' : 'pp-veil'} onClick={onClose} />
    </>
  )
}
