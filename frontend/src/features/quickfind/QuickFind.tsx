import { useCallback, useEffect, useRef, useState } from 'react'
import { useCommand } from '../../app/bridge'
import { isPlainClick } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { asApiError } from '../../services/api'
import { defaultNavigate } from '../../hooks/useLoad'
import { patients, type PatientRow } from '../patients/patients'

/* Поиск пациента поверх любого экрана (Ctrl+K): фиша посреди разговора, без перезагрузки. `position: fixed`
   накрывает окно из-под шапки — второй корень React не нужен (и запрещён). */

const T = {
  title: 'Căutare rapidă',
  ph: 'Nume sau telefon…',
  hint: 'Săgeți pentru a alege · Enter pentru a deschide · Esc pentru a închide',
  short: 'Scrieți cel puțin două caractere',
  none: 'Nimic găsit',
  busy: 'Se caută…',
  err: 'Programul nu răspunde',
  all: 'Toți pacienții',
} as const

const MIN = 2
const LIMIT = 8

interface Props {
  navigate?: (url: string) => void
  /** Шов для проверок: настоящая пауза делает их медленными и хрупкими. */
  debounceMs?: number
}

export function QuickFind({ navigate = defaultNavigate, debounceMs = 200 }: Props) {
  const [open, setOpen] = useState(false)

  /* Ctrl+K открывает откуда угодно. `preventDefault` обязателен: у браузера
     это своя команда (поиск в закладках у части сборок Chromium). */
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen(true)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
  /* «Caută pacient…» (Ctrl+F) меню окна Tauri — эта же накладка */
  useCommand('act:quickfind', () => setOpen(true))

  /* Закрыли — забываем ввод: следующий вызов начинается с чистого листа, а не
     с чужого запроса получасовой давности. Забывает РАЗМОНТИРОВАНИЕ накладки,
     а не сброс полей эффектом по `open`: такой сброс перечислял поля поимённо,
     и новое поле состояния пережило бы закрытие молча. */
  if (!open) return null
  return <Overlay navigate={navigate} debounceMs={debounceMs} onClose={() => setOpen(false)} />
}

interface OverlayProps {
  navigate: (url: string) => void
  debounceMs: number
  onClose: () => void
}

function Overlay({ navigate, debounceMs, onClose }: OverlayProps) {
  const [q, setQ] = useState('')
  /* Ответ помнит свой запрос: список виден всю паузу (иначе мигал бы на каждую букву), но открывать
     из него можно, только пока поле спрашивает то же, — иначе Enter открыл бы однофамильца. */
  const [found, setFound] = useState<{ asked: string; rows: PatientRow[] } | null>(null)
  const rows = found?.rows ?? null
  const fresh = found !== null && found.asked === q.trim()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [cur, setCur] = useState(0)
  const input = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    input.current?.focus()
  }, [])

  /* Короткий запрос не ищет, и прошлый ответ стирается сразу: «Ana» → «A» → «Ma» иначе держал бы
     ответ по «Ana» всю паузу, и Enter открыл бы фишу, которую никто не искал. */
  function onType(value: string) {
    const next = value.slice(0, 60)
    setQ(next)
    if (next.trim().length < MIN) {
      setFound(null)
      setBusy(false)
    }
  }

  /* Прошлый запрос ОТМЕНЯЕТСЯ: на медленной сети ответы приходят не по порядку, и список врал бы. */
  useEffect(() => {
    const text = q.trim()
    if (text.length < MIN) return
    const ac = new AbortController()
    const timer = setTimeout(() => {
      setBusy(true)
      setErr('')
      patients
        .page({ q: text, med: '', st: '', ch: '', dat: '', imp: '', sort: 'last',
                page: 1, per: LIMIT }, ac.signal)
        .then((r) => {
          setFound({ asked: text, rows: r.data.rows.slice(0, LIMIT) })
          setCur(0)
        })
        .catch((e) => {
          if (ac.signal.aborted) return
          setErr(asApiError(e).text || T.err)
          setFound({ asked: text, rows: [] })
        })
        .finally(() => {
          if (!ac.signal.aborted) setBusy(false)
        })
    }, debounceMs)
    return () => {
      clearTimeout(timer)
      ac.abort()
    }
  }, [q, debounceMs])

  /* Единственный вход в «открыть» — и Enter, и щелчок идут сюда, поэтому
     проверка свежести стоит здесь, а не у каждого. Несвежий список молчит:
     «дождаться ответа и открыть первого» значило бы открыть пациента,
     которого человек ещё не видел, — среди однофамильцев это и есть ошибка.
     Ответ придёт через долю секунды, второй Enter откроет уже его. */
  const go = useCallback((row: PatientRow) => {
    if (!fresh) return
    onClose()
    navigate(`/admin/patient/${row.id}`)
  }, [fresh, navigate, onClose])

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'Escape') {
      onClose()
      return
    }
    if (!rows || !rows.length) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setCur((i) => (i + 1) % rows.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setCur((i) => (i - 1 + rows.length) % rows.length)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      // Список мог смениться после нажатия: строки нет — не открывать «что-нибудь».
      const row = rows[cur]
      if (row) go(row)
    }
  }

  const short = q.trim().length > 0 && q.trim().length < MIN
  const allUrl = `/admin/search${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`
  return (
    <div className="dp-qf-back" onMouseDown={onClose}>
      <div
        className="dp-qf"
        role="dialog"
        aria-label={T.title}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="dp-qf-top">
          <Icon name="search" />
          {/* Подпись поля не та же, что у диалога: два узла с одним именем путают читалку. */}
          <input
            ref={input}
            value={q}
            onChange={(e) => onType(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={T.ph}
            aria-label={T.ph}
            autoComplete="off"
          />
          <span className="kbd">Esc</span>
        </div>

        {busy && <div className="dp-qf-note">{T.busy}</div>}
        {!busy && short && <div className="dp-qf-note">{T.short}</div>}
        {!busy && err && <div className="dp-qf-note dp-qf-err">{err}</div>}
        {!busy && !err && rows && !rows.length && (
          <div className="dp-qf-note">{T.none}</div>
        )}

        {!busy && !err && rows && rows.length > 0 && (
          <ul className="dp-qf-list">
            {rows.map((r, i) => (
              <li key={r.id}>
                <button
                  type="button"
                  className={i === cur ? 'on' : ''}
                  onMouseEnter={() => setCur(i)}
                  onClick={() => go(r)}
                >
                  <span className="dp-qf-ini">{r.initials}</span>
                  <span className="dp-qf-name">{r.name}</span>
                  {/* Телефон и врач — то, чем регистратура отличает двух
                      однофамильцев. Без них список красив и бесполезен. */}
                  <span className="dp-qf-sub">
                    {[r.phone, r.doctor].filter(Boolean).join(' · ')}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="dp-qf-foot">
          <span>{T.hint}</span>
          {/* Накладка вне дерева роутера, поэтому не `AppLink`: Ctrl и средняя кнопка — браузеру. */}
          <a href={allUrl}
             onClick={(e) => {
               if (!isPlainClick(e)) return
               e.preventDefault()
               onClose()
               navigate(allUrl)
             }}>
            {T.all}
          </a>
        </div>
      </div>
    </div>
  )
}
