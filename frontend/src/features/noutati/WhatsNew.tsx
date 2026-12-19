import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useCommand } from '../../app/bridge'
import { AppLink } from '../../components/AppLink'
import { showDialog, useDialogLeave } from '../../components/dialog'
import { Icon, iconName } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { defaultNavigate } from '../../hooks/useLoad'
import type { ShellModel } from '../../layouts/shell'
import { asApiError, loginUrl } from '../../services/api'
import type { ApiError } from '../../types/api'
import { t } from '../../utils/i18n'
import { roCount } from '../../utils/plural'
import { dateWords, noutati, whereLabel, type NoutEntry, type NoutItem, type NoutModel } from './noutati'

const T = t('noutati', {
  title: 'Ce e nou în DentPilot',
  leadOne: 'Programul a trecut la versiunea {v}. Ce s-a schimbat pentru dumneavoastră:',
  leadFew: 'Programul a trecut la versiunea {v}. Cel mai important din ultimele {n} versiuni:',
  leadMany: 'Programul a trecut la versiunea {v}. Cel mai important din ultimele {n} de versiuni:',
  moreOne: 'Și încă o schimbare — în «Toate versiunile».',
  moreFew: 'Și încă {n} schimbări — în «Toate versiunile».',
  moreMany: 'Și încă {n} de schimbări — în «Toate versiunile».',
  all: 'Toate versiunile',
  ok: 'Am înțeles',
  close: 'Închide',
  version: 'Versiunea',
  installed: 'instalată',
  versions: 'Versiunile programului',
  none: 'Nu sunt noutăți pentru dumneavoastră.',
} as const)

/* Окно не встаёт поверх открытого слоя (окно визита, меню, раскрытый выбор), «Ecran complet» и поля, в которое
   пишут: ждёт, пока они закроются. Секции с `aria-expanded` без всплывающего — не слой. */
const BUSY = 'dialog[open], [role="dialog"]:not(.dp-bell-pop), [role="menu"], .dp-full,'
  + ' [aria-haspopup][aria-expanded="true"], [role="combobox"][aria-expanded="true"]'
const FIELD = 'input, textarea, select, [contenteditable="true"]'
/** Первый взгляд — когда экран уже встал; дальше — раз в секунду, пока занято. */
export const FIRST_MS = 1200
export const WAIT_MS = 1000

export function free(): boolean {
  if (document.visibilityState === 'hidden' || document.querySelector(BUSY)) return false
  const a = document.activeElement
  return !(a instanceof HTMLElement && a.matches(FIELD))
}

type Mode = 'new' | 'all'

/** Окно «Ce e nou»: само — раз каждому после обновления; «Ajutor › Ce e nou în DentPilot» — с историей версий. */
export function WhatsNewHost({ m }: { m: ShellModel }) {
  const person = m.identity !== null
  const [model, setModel] = useState<NoutModel | null>(null)
  const [open, setOpen] = useState<Mode | null>(null)
  const [told, setTold] = useState(false)

  useEffect(() => {
    if (!person) return
    const ctl = new AbortController()
    noutati.get(false, ctl.signal).then((r) => setModel(r.data), () => { /* без ответа окна нет, меню остаётся */ })
    return () => ctl.abort()
  }, [person])

  const want = !!model?.show && !told && open === null
  useEffect(() => {
    if (!want) return
    let timer = 0
    const look = () => {
      if (free()) {
        setTold(true)
        setOpen('new')
      } else {
        timer = window.setTimeout(look, WAIT_MS)
      }
    }
    timer = window.setTimeout(look, FIRST_MS)
    return () => window.clearTimeout(timer)
  }, [want])

  useCommand('act:whatsNew', () => {
    setTold(true)
    setOpen('all')
  })

  /* любое закрытие — «увидел»: окно приходит один раз, а не до кнопки */
  const done = useCallback((next: Mode | null) => {
    if (model?.show) {
      setModel({ ...model, show: false })
      noutati.seen(model.version).then((r) => setModel(r.data), () => { /* отметка не дошла — окно придёт при следующем запуске */ })
    }
    setOpen(next)
  }, [model])

  if (!open) return null
  return <WhatsNewDialog key={open} mode={open} model={model} nav={m.nav} onClose={done} />
}

interface DialogProps {
  mode: Mode
  model: NoutModel | null
  nav: ShellModel['nav']
  onClose: (next: Mode | null) => void
}

function WhatsNewDialog({ mode, model, nav, onClose }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const next = useRef<Mode | null>(null)
  const { leave } = useDialogLeave(ref, () => onClose(next.current))
  useEffect(() => {
    showDialog(ref.current)
    /* фокус на главной кнопке, как у окна подтверждения: Enter закрывает, крестик без кольца */
    ref.current?.querySelector<HTMLElement>('.dp-nou-foot .savebtn')?.focus()
  }, [])
  const go = (to: Mode | null) => {
    next.current = to
    leave()
  }
  const title = mode === 'new' && model ? `${T.title} ${model.version}` : T.title
  return (
    <dialog ref={ref} className={`dp-nou${mode === 'all' ? ' all' : ''}`} aria-labelledby="dp-nou-t"
      onClose={() => go(next.current)}>
      <div className="dlg-head">
        <span id="dp-nou-t">{title}</span>
        <button type="button" onClick={() => go(null)} aria-label={T.close}><Icon name="close" /></button>
      </div>
      {mode === 'new' && model ? <Fresh model={model} nav={nav} go={go} /> : <History nav={nav} go={go} />}
    </dialog>
  )
}

function Fresh({ model, nav, go }: { model: NoutModel; nav: ShellModel['nav']; go: (to: Mode | null) => void }) {
  const n = model.unseen.length
  const lead = (n > 1 ? roCount(n, { one: T.leadFew, few: T.leadFew, many: T.leadMany }) : T.leadOne)
    .replace('{v}', model.version)
  return (
    <>
      <div className="dp-nou-body">
        <p className="dp-nou-lead">{lead}</p>
        {model.unseen.map((e) => (
          <section key={e.version} aria-label={`${T.version} ${e.version}`}>
            {n > 1 && <h3 className="dp-nou-ver">{e.version} · {dateWords(e.date)}</h3>}
            <Items items={e.items} nav={nav} go={go} />
          </section>
        ))}
        {model.more > 0 && (
          <p className="dp-nou-more">{roCount(model.more, { one: T.moreOne, few: T.moreFew, many: T.moreMany })}</p>
        )}
      </div>
      <div className="dp-nou-foot">
        <button type="button" className="dp-nou-lnk" onClick={() => go('all')}>
          {T.all} <Icon name="chev-r" />
        </button>
        <button type="button" className="savebtn" onClick={() => go(null)}>{T.ok}</button>
      </div>
    </>
  )
}

function Items({ items, nav, go, grid }: {
  items: NoutItem[]; nav: ShellModel['nav']; go: (to: Mode | null) => void; grid?: boolean
}) {
  return (
    <ul className={grid ? 'dp-nou-list grid' : 'dp-nou-list'}>
      {items.map((it) => {
        const where = whereLabel(it.where, nav)
        return (
          <li key={it.title} className="dp-nou-it">
            <span className="dp-nou-ico"><Icon name={iconName(it.icon)} /></span>
            <div>
              <b>{it.title}</b>
              <p>{it.text}</p>
              {where && (
                <AppLink href={it.where} className="dp-nou-where" onClick={() => go(null)}>
                  {where} <Icon name="chev-r" />
                </AppLink>
              )}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function useHistory() {
  const [data, setData] = useState<NoutModel | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const ctl = new AbortController()
    noutati.get(true, ctl.signal).then((r) => setData(r.data), (e: unknown) => {
      if (ctl.signal.aborted) return
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') defaultNavigate(loginUrl())
      else setError(err)
    })
    return () => ctl.abort()
  }, [attempt])
  return { data, error, retry: () => { setError(null); setAttempt((k) => k + 1) } }
}

function History({ nav, go }: { nav: ShellModel['nav']; go: (to: Mode | null) => void }) {
  const { data, error, retry } = useHistory()
  const [picked, setPicked] = useState('')
  const list = useRef<HTMLDivElement>(null)
  const rows: NoutEntry[] = data?.history ?? []
  const now = rows.find((e) => e.version === picked) ?? rows[0]

  /* по версиям ходят стрелки, Tab проходит список одной остановкой */
  const step = (e: KeyboardEvent) => {
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (!by || !now) return
    e.preventDefault()
    const i = Math.min(rows.length - 1, Math.max(0, rows.indexOf(now) + by))
    setPicked(rows[i]?.version ?? '')
    list.current?.querySelectorAll<HTMLElement>('button')[i]?.focus()
  }

  return (
    <>
      {error ? <LoadFailed error={error} onRetry={retry} /> : (
        <div className="dp-nou-two" aria-busy={!data}>
          <div ref={list} className="dp-nou-side" role="group" aria-label={T.versions} onKeyDown={step}>
            {rows.map((e) => {
              const on = e === now
              return (
                <button key={e.version} type="button" className={on ? 'on' : ''} aria-pressed={on}
                  tabIndex={on ? 0 : -1} onClick={() => setPicked(e.version)}>
                  <b>{e.version}</b>
                  {e.version === data?.version && <span className="dp-nou-tag">{T.installed}</span>}
                  <small>{dateWords(e.date)}</small>
                </button>
              )
            })}
          </div>
          <div className="dp-nou-pane" tabIndex={0} role="region" aria-label={now ? `${T.version} ${now.version}` : T.title}>
            {now ? (
              <>
                <h3>{T.version} {now.version}</h3>
                <p className="dp-nou-date">{dateWords(now.date)} · {now.main}</p>
                <Items items={now.items} nav={nav} go={go} grid />
              </>
            ) : data && <p className="dp-nou-none">{T.none}</p>}
          </div>
        </div>
      )}
      <div className="dp-nou-foot">
        <button type="button" className="savebtn" onClick={() => go(null)}>{T.close}</button>
      </div>
    </>
  )
}
