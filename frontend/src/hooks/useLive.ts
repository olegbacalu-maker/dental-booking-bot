import { useCallback, useEffect, useRef, useState } from 'react'
import { LIVE_MS, nextLive, pollLive, type LiveResult } from '../services/live'
import { loginUrl } from '../services/api'

/** Живой экран: первая загрузка и опрос — одним путём; решает `nextLive`, здесь — таймер, видимость, отпечаток. */
export type LiveStatus = 'loading' | 'ready' | 'failed' | 'stopped' | 'leaving'

export interface LiveState<T> {
  status: LiveStatus
  data: T | null
  /** Почему опрос прекращён. Пусто, пока он идёт. */
  reason: 'broken' | 'not-live' | null
}

/* Вне хука, чтобы ссылки были стабильными: иначе эффект перезапускался бы на
   каждый рендер. Подменяются в проверках — jsdom не умеет переходов. */
export const defaultNavigate = (url: string) => window.location.assign(url)
export const defaultReload = () => window.location.reload()
const never = () => false
const noop = () => { /* тик ещё не подписан */ }

/** Первый ответ канала от загрузчика маршрута — транспорт, а не второй путь: решает тот же `nextLive`. */
export interface LiveSeed<T> {
  path: string
  res: LiveResult<T>
}

export interface LiveOptions<T = unknown> {
  /** Засев загрузчика: применяется вместо первого запроса, ровно один раз.
   *  `'pending'` — загрузчик ещё бежит (кадр ожидания F5): своего запроса не
   *  слать, иначе первый кадр стоил бы ДВА одинаковых запроса. `null` —
   *  засева не будет (загрузчик отказал), канал грузит сам. */
  seed?: LiveSeed<T> | null | 'pending'
  /** Придержать применение новых данных — предикат, а не проп: признак ставится синхронно и читается в момент тика. */
  hold?: () => boolean
  /** Период опроса; отдельным параметром только ради проверок. */
  everyMs?: number
  navigate?: (url: string) => void
  reload?: () => void
}

export function useLive<T>(
  path: string,
  /* строкой, а не объектом: литерал вызывающего — новая ссылка на каждый рендер и перезапуск таймера */
  version: string,
  options: LiveOptions<T> = {},
) {
  const { hold = never, everyMs = LIVE_MS, seed = null,
    navigate = defaultNavigate, reload = defaultReload } = options
  /* Засев с данными — в первой отрисовке: пассивный эффект идёт после кадра, и панель мигала пустой.
     Прочее из засева (уход на вход, перезагрузка, остановка) — побочные действия, их разбирает эффект. */
  const [first] = useState(() => {
    if (seed && seed !== 'pending' && seed.path === path) {
      const act = nextLive(seed.res, { version }, false)
      if (act.do === 'apply') {
        return { state: { status: 'ready', data: act.data, reason: null } as LiveState<T>, tag: act.tag, seed }
      }
    }
    return { state: { status: 'loading', data: null, reason: null } as LiveState<T>, tag: '', seed: null }
  })
  const [state, setState] = useState<LiveState<T>>(first.state)
  const [attempt, setAttempt] = useState(0)
  /* Отпечаток, признаки и переходы — в ref: переходы приходят новой стрелкой на каждый рендер, и в зависимостях
     эффект пересоздавался бы с немедленным запросом — непрерывный опрос вместо раза в 12 с. */
  const tag = useRef(first.tag)
  const loaded = useRef(first.seed !== null)
  /* Свежесть состояния, а не порядок доставки: `sent` — последний выпущенный запрос, `fresh` — применённый.
     Иначе опоздавший тик кладёт докомандное состояние поверх свежего, и визит на 12 с пропадает с канвы. */
  const sent = useRef(first.seed ? 1 : 0)
  const fresh = useRef(first.seed ? 1 : 0)
  const ask = useRef<() => void>(noop)
  /* Какой засев уже применён: повтор после отказа (`attempt`) и перезапуск с
     тем же засевом обязаны идти в сеть, а не читать его второй раз. */
  const seeded = useRef<LiveSeed<T> | null>(first.seed)
  /* Засев лёг при первой отрисовке — первый тик подписки не нужен: данные
     уже на экране, следующий опрос — через период. Ровно один раз. */
  const restNow = useRef(first.seed !== null)
  const now = useRef({ hold, navigate, reload })
  useEffect(() => { now.current = { hold, navigate, reload } })

  useEffect(() => {
    /* Загрузчик ещё несёт первый ответ — подписка подождёт его (эффект
       перезапустится, когда засев приедет). */
    if (seed === 'pending') return
    const ctl = new AbortController()
    const timers: { id?: ReturnType<typeof setInterval> } = {}
    let stopped = false

    const finish = () => {
      stopped = true
      if (timers.id !== undefined) clearInterval(timers.id)
    }

    /* Один разбор на ответ из сети и на засев загрузчика: дверь одна. */
    const handle = (res: LiveResult<T>, mine: number) => {
      /* предикат читается здесь, в момент решения, а не при подписке */
      const act = nextLive(res, { version }, now.current.hold())
      switch (act.do) {
        case 'leave':
          finish()
          setState((s) => ({ ...s, status: 'leaving' }))
          now.current.navigate(loginUrl())
          return
        case 'reload':
          finish()
          now.current.reload()
          return
        case 'stop':
          finish()
          setState((s) => ({ ...s, status: 'stopped', reason: act.why }))
          return
        case 'apply':
          // ответ старее того, что на экране, — выбросить; порядок важен только здесь: «сессия кончилась»,
          // «новая версия» и «непонятный ответ» верны при любом обгоне
          if (mine <= fresh.current) return
          fresh.current = mine
          // отпечаток двигается только здесь, вместе с данными: иначе отказ применить (hold) потерял бы правку
          tag.current = act.tag
          loaded.current = true
          setState({ status: 'ready', data: act.data, reason: null })
          return
        case 'keep':
          if (loaded.current) return       // молчим: движок перезапускается
          // 204 при пустом отпечатке быть не должно; случился — пустой экран готовым не показывать:
          // сбрасываем отпечаток и ждём тика
          if (res.kind === 'ok') { tag.current = ''; return }
          // Первая загрузка не удалась: показать нечего, и молчать нельзя.
          setState((s) => (s.status === 'loading' ? { ...s, status: 'failed' } : s))
      }
    }

    const tick = async () => {
      if (stopped || document.hidden) return
      const mine = ++sent.current
      const res = await pollLive<T>(path, tag.current, ctl.signal)
      if (stopped || ctl.signal.aborted) return
      handle(res, mine)
    }

    const wake = () => { if (!document.hidden) void tick() }
    /* Немедленный тик наружу — тот же путь: отпечаток не трогает, данных не несёт. Поэтому команда
       и не возвращает состояния — иначе у экрана было бы два источника истины. */
    ask.current = () => { void tick() }

    /* засев загрузчика — вместо первого запроса: панель стоит в первом кадре перехода; чужой путь
       или уже применённый засев — обычный тик */
    if (restNow.current) {
      restNow.current = false
    } else if (seed && seed.path === path && seed !== seeded.current) {
      seeded.current = seed
      handle(seed.res, ++sent.current)
    } else {
      void tick()
    }
    timers.id = setInterval(() => void tick(), everyMs)
    document.addEventListener('visibilitychange', wake)
    return () => {
      finish()
      document.removeEventListener('visibilitychange', wake)
      ctl.abort()
    }
  }, [path, version, everyMs, attempt, seed])

  /** Повтор после неудачной ПЕРВОЙ загрузки. Отпечаток при этом не трогаем:
   *  данных на экране нет, и сравнивать не с чем. */
  const retry = useCallback(() => {
    loaded.current = false
    setState({ status: 'loading', data: null, reason: null })
    setAttempt((n) => n + 1)
  }, [])

  /** Спросить канал немедленно, после своей команды; больше хук наружу ничего не отдаёт: дверь состояния одна. */
  const refresh = useCallback(() => ask.current(), [])

  return { state, retry, refresh }
}
