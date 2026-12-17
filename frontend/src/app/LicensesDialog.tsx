import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { AppLink } from '../components/AppLink'
import { showDialog, useDialogLeave } from '../components/dialog'
import { Icon } from '../components/Icon'
import { LoadFailed } from '../components/LoadFailed'
import { defaultNavigate } from '../hooks/useLoad'
import { api, asApiError, loginUrl } from '../services/api'
import type { ApiError } from '../types/api'
import { fold } from '../utils/fold'

/* «Componente terțe» из окна «Despre»: чужие части программы и тексты их лицензий — с движка, интернет не нужен. */
const T = {
  title: 'Licențele componentelor terțe',
  close: 'Închide',
  intro: 'DentPilot folosește componente ale altor autori. Aici este lista lor, cu textul licenței fiecăreia.',
  find: 'Caută o componentă',
  none: 'Nu s-a găsit nimic.',
} as const

interface Part { name: string; version: string; license: string; url: string; text: number }
interface Group { key: string; title: string; parts: Part[] }

const idOf = (group: string, p: Part) => `${group}/${p.name}/${p.version}`

/** Ответ движка для окна; высота окна твёрдая, поэтому пустой кадр до ответа ничего не сдвигает. */
function useAnswer<T>(path: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const ctl = new AbortController()
    api.get<T>(path, { signal: ctl.signal }).then((r) => setData(r.data), (e: unknown) => {
      if (ctl.signal.aborted) return
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') defaultNavigate(loginUrl())
      else setError(err)
    })
    return () => ctl.abort()
  }, [path, attempt])
  return { data, error, retry: () => { setError(null); setAttempt((n) => n + 1) } }
}

/** Текст одной лицензии. */
function LicenseText({ path }: { path: string }) {
  const { data, error, retry } = useAnswer<{ text: string }>(path)
  if (error) return <LoadFailed error={error} onRetry={retry} />
  return <pre aria-busy={!data}>{data?.text}</pre>
}

export function LicensesDialog({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const { data, error, retry } = useAnswer<{ groups: Group[] }>('/licenses')
  const [find, setFind] = useState('')
  const [picked, setPicked] = useState('')
  const { leave } = useDialogLeave(ref, onClose)
  useEffect(() => showDialog(ref.current), [])

  const groups = useMemo(() => {
    const q = fold(find)
    return (data?.groups ?? [])
      .map((g) => ({ ...g, parts: g.parts.filter((p) => fold(`${p.name} ${p.license}`).includes(q)) }))
      .filter((g) => g.parts.length)
  }, [data, find])
  const rows = groups.flatMap((g) => g.parts.map((part) => ({ id: idOf(g.key, part), group: g.key, part })))
  const now = rows.find((r) => r.id === picked) ?? rows[0]

  /* в списке сотни строк: Tab проходит его одной остановкой, по строкам ходят стрелки */
  const step = (e: KeyboardEvent) => {
    const by = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (!by || !now) return
    e.preventDefault()
    const i = Math.min(rows.length - 1, Math.max(0, rows.indexOf(now) + by))
    setPicked(rows[i]?.id ?? '')
    list.current?.querySelectorAll<HTMLElement>('button')[i]?.focus()
  }

  /* onClose у React всплывает, в отличие от события браузера: без остановки закрылось бы и «Despre» под окном */
  return (
    <dialog ref={ref} className="dp-oss" aria-labelledby="dp-oss-t" onClose={(e) => { e.stopPropagation(); leave() }}>
      <div className="dlg-head">
        <span id="dp-oss-t">{T.title}</span>
        <button type="button" onClick={leave} aria-label={T.close}><Icon name="close" /></button>
      </div>
      <p className="dp-oss-intro">{T.intro}</p>
      {error ? <LoadFailed error={error} onRetry={retry} /> : (
        <div className="dp-oss-two" aria-busy={!data}>
          <div className="dp-oss-side">
            <input type="search" value={find} placeholder={T.find} aria-label={T.find}
              onChange={(e) => setFind(e.target.value)} />
            <div ref={list} className="dp-oss-list" onKeyDown={step}>
              {groups.map((g) => (
                <section key={g.key} aria-label={g.title}>
                  <h4>{g.title}<span>{g.parts.length}</span></h4>
                  {g.parts.map((p) => {
                    const id = idOf(g.key, p)
                    const on = id === now?.id
                    return (
                      <button key={id} type="button" className={on ? 'on' : ''} aria-pressed={on} tabIndex={on ? 0 : -1}
                        onClick={() => setPicked(id)}>
                        <b>{p.name}</b><span>{p.version}</span><small>{p.license}</small>
                      </button>
                    )
                  })}
                </section>
              ))}
              {data && !rows.length && <p className="dp-oss-none">{T.none}</p>}
            </div>
          </div>
          {now && (
            <div key={`${now.group}/${now.part.text}`} className="dp-oss-text" tabIndex={0} role="region"
              aria-label={`${now.part.name} ${now.part.version}`}>
              <h3>{now.part.name} {now.part.version}</h3>
              <p>
                {now.part.license}{' · '}
                <AppLink href={now.part.url} target="_blank" rel="noopener">
                  {now.part.url.replace(/^https:\/\/(www\.)?/, '').replace(/\/$/, '')}
                </AppLink>
              </p>
              <LicenseText path={`/licenses/${now.group}/${now.part.text}`} />
            </div>
          )}
        </div>
      )}
      <div className="dp-ask-btns">
        <button type="button" className="savebtn" onClick={leave}>{T.close}</button>
      </div>
    </dialog>
  )
}
