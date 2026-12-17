import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { flushSync } from 'react-dom'
import { useCommand } from '../../app/bridge'
import { AppLink } from '../../components/AppLink'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import { Icon } from '../../components/Icon'
import { NoticeInline } from '../../components/Notice'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import {
  queryParam, searchChangeKeepsData, useRouteLoad, type RouteLoad, type ScreenData,
} from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { roCount } from '../../utils/plural'
import { NewApptHost } from '../schedule/NewApptHost'
import type { PickRow } from '../schedule/PatientPick'
import { NewPatientDialog } from './NewPatientDialog'
import { PatientPeek, type PeekState } from './PatientPeek'
import { PatientsTable } from './PatientsTable'
import {
  DEFAULT_FILTERS, filtersFromParams, filtersToQuery, isDirty, patients, sameFilters,
  type Filters, type PatientsPage, type PatientsSummary,
} from './patients'

/* Числа, врачи и каналы фильтра, статусы — с сервера; предпросмотр — его же разметкой (`_peek`). */
const T = {
  filters: 'Filtre pacienți',
  search: 'Caută pacient, telefon, e-mail…',
  doctor: 'Medic',
  status: 'Status',
  channel: 'Canal',
  sold: 'Sold',
  allDoctors: 'Toți medicii',
  noDoctor: '— fără medic —',
  allStatuses: 'Toate statusurile',
  allChannels: 'Toate canalele',
  anySold: 'Orice sold',
  debtOnly: 'Doar cu datorie',
  advanceOnly: 'Doar cu avans',
  reset: 'Resetează',
  resetTitle: 'Scoate toate filtrele',
  exportBtn: 'Exportă',
  exportTitle: 'Lista filtrată, ca registru Excel',
  importBtn: 'Importă',
  importTitle: 'Pacienți dintr-un fișier Excel sau CSV',
  onlyImport: 'Doar din importul',
  nCards: { one: '{n} fișă', few: '{n} fișe', many: '{n} de fișe' },
  undone: 'import anulat',
  showAll: 'Arată toți pacienții',
  add: 'Adaugă pacient',
  shownOne: 'afișat din',
  shownMany: 'afișați din',
  total: 'Total pacienți',
  peekGone: 'Fișa nu mai există.',
  peekFail: 'Nu am putut încărca fișa.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

interface Data {
  summary: PatientsSummary
  page: PatientsPage
  /** Отбор, на который ОТВЕЧАЕТ `page` (номер страницы — как его поправил сервер). */
  filters: Filters
  /** Поставлена запись: строки устарели, экран дочитывает их молча, прежние стоят до ответа. */
  stale?: boolean
}

interface Props {
  navigate?: (url: string) => void
  /** Пауза после буквы в поиске, мс; в проверках — 0. */
  debounceMs?: number
}

const KEYS = ['q', 'med', 'st', 'ch', 'dat', 'imp', 'sort', 'page', 'per'] as const

/** Предпросмотра нет и панель никуда не едет — одна ссылка на всех. */
const NO_PEEK: { peek: PeekState | null; ghost: PeekState | null } = { peek: null, ghost: null }
/** Сколько ждать сводку молча: дольше — панель говорит «Se încarcă…» словом. */
const PEEK_WAIT_MS = 150

/** Отбор из АДРЕСА правилом сервера (повтор ключа — последний, `q` обрезан); своей копии у экрана нет. */
export function filtersOf(q: URLSearchParams): Filters {
  const p: Record<string, string> = Object.fromEntries(KEYS.map((k) => [k, queryParam(q, k)]))
  return filtersFromParams({ ...p, q: (p.q ?? '').trim().slice(0, 60) })
}

const loadPatients: RouteLoad<Data> = async (signal, _p, q) => {
  const f = filtersOf(q)
  // Оба запроса РАЗОМ, и загрузчик ждёт оба: экран без сводки не рисуется
  const [s, p] = await Promise.all([patients.summary(signal), patients.page(f, signal)])
  return { ...p, data: { summary: s.data, page: p.data, filters: { ...f, page: p.data.page } } }
}

/** Сводка — раз на открытие экрана: смена отбора загрузчик не перезапускает, список экран дочитывает сам. */
export const loadPatientsSearch: ScreenData = { load: loadPatients, shouldRevalidate: searchChangeKeepsData }

export function PatientsSearchScreen({ navigate = defaultNavigate, debounceMs = 250 }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<Data>(navigate)
  const [params] = useSearchParams()
  const filters = useMemo(() => filtersOf(params), [params])
  const { pathname } = useLocation()
  const to = useNavigate()
  /* Набранное в поиске, но ещё не ушедшее в адрес (ждёт паузу). Это черновик
     ПОЛЯ, а не отбор: отбор — в адресе. `null` — черновика нет. */
  const [draft, setDraft] = useState<string | null>(null)
  const typed = draft === null ? null : draft.trim().slice(0, 60)
  /* Отказ дочитки: чтобы «занято» не висело после ошибки. */
  const [failedFor, setFailedFor] = useState<string | null>(null)

  const [toast, setToast] = useState<ToastState | null>(null)
  /* Предпросмотр и его «призрак» — ОДНИМ состоянием: закрытие решает оба разом, чистой функцией
     от прежнего значения. */
  const [pk, setPk] = useState<{ peek: PeekState | null; ghost: PeekState | null }>(NO_PEEK)
  const peek = pk.peek
  const panel = useRef<HTMLElement | null>(null)
  const [adding, setAdding] = useState(false)
  const [booking, setBooking] = useState<PickRow | null>(null)
  const closeBooking = useCallback(() => setBooking(null), [])
  const peekSeq = useRef(0)
  const closeToast = useCallback(() => setToast(null), [])

  const fail = useCallback((e: unknown) => {
    const err = asApiError(e)
    if (leaveIfSignedOut(err)) return
    setToast({ tone: 'err', text: err.text || T.offline })
  }, [leaveIfSignedOut])

  /* Отбор уходит в адрес РОУТЕРОМ: F5 и закладка открывают тот же список. `replace`: буквы и
     фильтры не копят шагов «Назад»; query — заново (без ?msg=). */
  const go = useCallback((f: Filters) => {
    void to(`${pathname}${filtersToQuery(f)}`, { replace: true })
  }, [to, pathname])

  /* Новая фиша открывается ПЕРЕХОДОМ по адресу сервера, а не документом:
     плашку «Pacient adăugat» несёт `?msg=` в адресе, её рисует оболочка. */
  const openCreated = useCallback((url: string) => { void to(url) }, [to])

  /* Любой переход несёт и набранное, но не ушедшее: щелчок по сортировке за
     миг до паузы не должен терять буквы. Явная смена q (сброс в таблице) —
     главнее набранного. */
  const commit = useCallback((next: Filters) => {
    if (next.q !== filters.q) {
      setDraft(null)
      go(next)
      return
    }
    go(typed === null ? next : { ...next, q: typed })
  }, [filters.q, typed, go])

  /* Буква ждёт паузу, потом — в адрес; выбор в фильтре идёт сразу (commit). */
  useEffect(() => {
    if (typed === null || typed === filters.q) return
    const timer = window.setTimeout(() => go({ ...filters, q: typed, page: 1 }), debounceMs)
    return () => window.clearTimeout(timer)
  }, [typed, filters, debounceMs, go])

  /* Адрес сменился, а список на экране отвечает прежнему отбору — дочитать
     ТОЛЬКО страницу списка; сводка остаётся. Прошлый запрос отменяется. */
  const data = state.status === 'ready' ? state.data : null
  const key = filtersToQuery(filters)
  useEffect(() => {
    if (!data || (!data.stale && sameFilters(data.filters, filters))) return
    const ctl = new AbortController()
    Promise.all([
      patients.page(filters, ctl.signal),
      data.stale ? patients.summary(ctl.signal).then((s) => s.data) : data.summary,
    ]).then(([r, summary]) => {
      if (ctl.signal.aborted) return
      if (r.data.page !== filters.page) {
        // сервер схлопнул страницу за пределом на последнюю — адрес за ним,
        // а список дочитается уже по поправленному адресу
        go({ ...filters, page: r.data.page })
        return
      }
      replace({ summary, page: r.data, filters })
    }, (e: unknown) => {
      if (ctl.signal.aborted) return
      setFailedFor(key)
      fail(e)
    })
    return () => ctl.abort()
  }, [data, filters, key, replace, fail, go])
  const busy = data !== null && !sameFilters(data.filters, filters) && failedFor !== key

  /* Ящик узкого окна уезжает со сводкой («призрак»); едет ли — по её `position`: порог один, в panel.css.
     Номер запроса двигается и здесь: ответ после закрытия открыл бы панель заново. */
  const closePeek = useCallback(() => {
    peekSeq.current += 1
    const el = panel.current
    const slides = el !== null && window.getComputedStyle(el).position === 'fixed'
    setPk((s) => ({
      peek: null,
      ghost: slides && s.peek && s.peek.html !== null && !s.peek.error
        ? { id: s.peek.id, html: s.peek.html, person: s.peek.person ?? null, error: '' } : null,
    }))
  }, [])
  const ghostDone = useCallback(() => setPk((s) => (s.ghost ? { ...s, ghost: null } : s)), [])

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      // Esc принадлежит открытому окну: закрыв и его, и панель, человек терял бы выбранную строку
      if (ev.key === 'Escape' && !document.querySelector('dialog[open]')) closePeek()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [closePeek])

  async function openPeek(id: number) {
    const seq = ++peekSeq.current
    /* Прежняя сводка стоит, пока новая в пути: иначе «Se încarcă…» вспыхивало бы на каждом щелчке;
       словом — только после `PEEK_WAIT_MS`. */
    setPk((s) => ({
      ghost: null,
      peek: { id, html: s.peek && !s.peek.error ? s.peek.html : null, error: '', pending: true },
    }))
    const slow = window.setTimeout(() => {
      if (seq !== peekSeq.current) return
      const keep = panel.current?.lastElementChild?.getBoundingClientRect().height ?? 0
      setPk((s) => (s.peek?.pending ? { ...s, peek: { ...s.peek, html: null, slow: true, keep } } : s))
    }, PEEK_WAIT_MS)
    try {
      const r = await patients.peek(id)
      if (seq !== peekSeq.current) return
      setPk({ ghost: null, peek: { id, ...r.data, error: '' } })
    } catch (e) {
      if (seq !== peekSeq.current) return
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      const gone = err.failure.kind === 'server' && err.failure.status === 404
      setPk({ ghost: null, peek: { id, html: null, error: gone ? T.peekGone : T.peekFail } })
    } finally {
      window.clearTimeout(slow)
    }
  }

  /* Сводка после записи — на месте прежней; отказ оставляет прежнюю. Разметка меняется целиком, и фокус,
     вернувшийся из окна на «Programează», ушёл бы вместе со старым узлом. */
  async function refreshPeek(id: number) {
    const seq = ++peekSeq.current
    const r = await patients.peek(id).catch(() => null)
    if (!r || seq !== peekSeq.current) return
    const held = panel.current?.contains(document.activeElement) && document.activeElement?.matches('[data-book]')
    flushSync(() => setPk({ ghost: null, peek: { id, ...r.data, error: '' } }))
    if (held) panel.current?.querySelector<HTMLElement>('[data-book]')?.focus({ preventScroll: true })
  }

  function booked() {
    setToast(null)
    if (data) replace({ ...data, stale: true })
    if (peek && !peek.pending) void refreshPeek(peek.id)
  }

  function set(next: Partial<Filters>) {
    commit({ ...filters, ...next, page: next.page ?? 1 })
  }

  /* Что видит человек: отбор адреса плюс набранное в поле — его и выгружает
     «Exportă» (кнопка и пункт меню окна Tauri — одна ссылка). */
  const cur = typed === null ? filters : { ...filters, q: typed }
  const exportUrl = `/admin/patients.xlsx${filtersToQuery(cur, false)}`
  /* Меню окна Tauri: «Exportă în Excel…» и «Pacient nou…» — эти же кнопки */
  /* из сети вся картотека файлом не отдаётся (`auth.LOCAL_ONLY`) */
  const remote = data?.page.remote ?? null
  useCommand('act:export', data !== null && !remote && (() => navigate(exportUrl)))
  useCommand('act:newPatient', data !== null && (() => setAdding(true)))

  /* Enter в поле — сразу, не дожидаясь паузы. */
  function onSearch(e: FormEvent) {
    e.preventDefault()
    if (typed !== null && typed !== filters.q) go({ ...filters, q: typed, page: 1 })
  }

  if (state.status === 'leaving') return null

  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }

  const dirty = isDirty(cur) || cur.sort !== 'last' || cur.per !== 20
  /* «12 afișați din 19 · +9 luna aceasta»: на экране — строки этой страницы,
     всего — первая карточка сводки (та же, что «Total pacienți»), рост за
     месяц — её подпись словами сервера. */
  const kpi = data?.summary.tiles[0]
  const shown = data?.page.rows.length ?? 0

  return (
    <section className="dp-react-root" aria-busy={data === null || busy}>
      {toast && <Toast {...toast} onClose={closeToast} />}
      {/* Первый `.nav` сетка `.content` кладёт в ряд с заголовком, `.sub` — под него
          (panel.css › .content>.nav); своего заголовка «Pacienți» у экрана нет. */}
      <div className="nav dp-pl-nav">
        {remote ? <NoticeInline n={remote} /> : (
          <AppLink className="dp-btn" href={exportUrl} title={T.exportTitle}>
            <Icon name="download" /> {T.exportBtn}
          </AppLink>
        )}
        {data?.page.can_import && !remote && (
          <AppLink className="dp-btn" href="/admin/patients/import" title={T.importTitle}>
            <Icon name="upload" /> {T.importBtn}
          </AppLink>
        )}
        <button type="button" className="dp-btn pri" onClick={() => setAdding(true)}>
          <Icon name="plus" /> {T.add}
        </button>
      </div>
      {kpi && (
        <div className="sub">
          <b>{shown}</b> {shown === 1 ? T.shownOne : T.shownMany} {kpi.value}
          {' · '}<span className="dp-pl-new" dangerouslySetInnerHTML={{ __html: kpi.foot }} />
        </div>
      )}
      <form className="dp-card dp-pl-filters" role="search" aria-label={T.filters} onSubmit={onSearch}>
        <label className="pl-search dp-pl-search">
          <Icon name="search" />
          <input
            name="q"
            value={draft ?? filters.q}
            onChange={(e) => setDraft(e.target.value.slice(0, 60))}
            placeholder={T.search}
            aria-label={T.search}
          />
        </label>
        <select className="dp-sel" aria-label={T.doctor} value={filters.med} onChange={(e) => set({ med: e.target.value })}>
          <option value="">{T.allDoctors}</option>
          <option value="-">{T.noDoctor}</option>
          {(data?.summary.doctors ?? []).map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
        <select className="dp-sel" aria-label={T.status} value={filters.st} onChange={(e) => set({ st: e.target.value })}>
          <option value="">{T.allStatuses}</option>
          {(data?.summary.statuses ?? []).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
        </select>
        <select className="dp-sel" aria-label={T.channel} value={filters.ch} onChange={(e) => set({ ch: e.target.value })}>
          <option value="">{T.allChannels}</option>
          {(data?.summary.channels ?? []).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <select className="dp-sel" aria-label={T.sold} value={filters.dat} onChange={(e) => set({ dat: e.target.value })}>
          <option value="">{T.anySold}</option>
          <option value="da">{T.debtOnly}</option>
          <option value="avans">{T.advanceOnly}</option>
        </select>
        {dirty && (
          <AppLink
            className="dp-btn ghost dp-pl-reset"
            href={pathname}
            title={T.resetTitle}
            onClick={(e) => { e.preventDefault(); setDraft(null); go(DEFAULT_FILTERS) }}
          >
            <Icon name="close" /> {T.reset}
          </AppLink>
        )}
      </form>
      {data?.page.import ? (
        <p className="dp-pl-only" role="status">
          <Icon name="upload" />
          {data.page.import.gone ? <span>{data.page.import.text}</span> : (
            <span>
              {T.onlyImport} <b>„{data.page.import.file}”</b> · {data.page.import.at}
              {' · '}{roCount(data.page.import.left ?? 0, T.nCards)}
              {data.page.import.undone ? ` · ${T.undone}` : ''}
            </span>
          )}
          <button type="button" className="dp-link" onClick={() => set({ imp: '' })}>{T.showAll}</button>
        </p>
      ) : null}
      <div className="dp-pl-grid">
        <div className="dp-card dp-pl-list">
          {data && (
            <PatientsTable
              page={data.page}
              summary={data.summary}
              filters={filters}
              selected={peek?.id ?? null}
              onFilters={commit}
              onPeek={(id) => { void openPeek(id) }}
              onBook={setBooking}
              onAdd={() => setAdding(true)}
            />
          )}
        </div>
        {/* Предпросмотр и KPI — правая колонка (шире 1400px); ниже колонка
            одна, предпросмотр — ящик, а KPI спрятан: те же числа в подписи. */}
        <PatientPeek peek={peek} ghost={pk.ghost} onGhostDone={ghostDone} onClose={closePeek}
          onBook={setBooking} panel={panel} />
        {kpi && (
          <div className="dp-card dp-pl-kpi">
            <span className="dp-pl-kpi-ic"><Icon name="users" /></span>
            <div className="dp-pl-kpi-v">
              <span>{T.total}</span>
              <b>{kpi.value}</b>
              <small dangerouslySetInnerHTML={{ __html: kpi.foot }} />
            </div>
          </div>
        )}
      </div>
      <NewApptHost open={booking !== null} person={booking} onClose={closeBooking} onBooked={booked} navigate={navigate} />
      <NewPatientDialog
        open={adding}
        doctors={data?.summary.clinic_doctors ?? []}
        onClose={() => setAdding(false)}
        navigate={openCreated}
        leaveIfSignedOut={leaveIfSignedOut}
      />
    </section>
  )
}
