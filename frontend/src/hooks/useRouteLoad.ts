import { useCallback, useState, type ReactElement } from 'react'
import {
  useLoaderData, useNavigation, useRevalidator, type LoaderFunctionArgs, type Params,
  type RouteObject, type ShouldRevalidateFunction,
} from 'react-router'
import { asApiError, loginUrl, type ApiResult } from '../services/api'
import { fontsFor } from '../services/fonts'
import type { ApiError } from '../types/api'
import { defaultNavigate, type LoadState } from './useLoad'

/** Данные экрана грузит роутер: цикл `useLoad`, но запрос уходит при выборе маршрута, а не после отрисовки. */

/** Что экран просит у движка: путь и query текущего адреса, не узла — после перехода роутером адрес другой. */
export type RouteLoad<T> = (signal: AbortSignal, params: Params, search: URLSearchParams) =>
  Promise<ApiResult<T>>

/**
 * Загрузчик экрана и, если нужно, своё правило перезапуска. Правило нужно
 * тому экрану, который часть адреса обслуживает САМ, без полной перезагрузки
 * (фиша: `?views=1` приносит только ленту — полная перезагрузка писала бы в
 * журнал доступа лишнее «открыл фишу»).
 */
export type ScreenData = RouteLoad<unknown> | {
  load: RouteLoad<unknown>
  shouldRevalidate?: ShouldRevalidateFunction
}

/** Куда уводит отказ в праве: баннер `no_access` рисует оболочка документа, поэтому переход — документом. */
export const NO_ACCESS_URL = '/admin?msg=no_access'

/**
 * Правило для экрана, который смену query на том же пути обслуживает САМ:
 * загрузчик не перезапускается, повтор (тот же адрес) и другой путь — как
 * обычно. Поиск: сводка над списком — «один раз на открытие экрана»
 * (`/api/patients/summary`), а отбор тянет только страницу списка.
 */
export const searchChangeKeepsData: ShouldRevalidateFunction = ({ currentUrl, nextUrl, defaultShouldRevalidate }) =>
  currentUrl.pathname === nextUrl.pathname && currentUrl.search !== nextUrl.search
    ? false : defaultShouldRevalidate

/** Якорь адреса — окно поверх тех же данных: смена только якоря, и снятие тоже, загрузчик не перезапускает. */
export const hashChangeKeepsData: ShouldRevalidateFunction = ({ currentUrl, nextUrl, defaultShouldRevalidate }) =>
  currentUrl.pathname === nextUrl.pathname && currentUrl.search === nextUrl.search
    && currentUrl.hash !== nextUrl.hash
    ? false : defaultShouldRevalidate

/** Отдаёт `LoadState`, на отказе сервера не бросает — плашка с повтором остаётся экрану; ответ — с готовым шрифтом. */
export function routeLoader<T>(load: RouteLoad<T>, navigate: (url: string) => void = defaultNavigate) {
  return async ({ request, params }: LoaderFunctionArgs): Promise<LoadState<T>> => {
    const url = new URL(request.url)
    try {
      const r = await load(request.signal, params, url.searchParams)
      await fontsFor(JSON.stringify(r.data) ?? '')
      return { status: 'ready', data: r.data }
    } catch (e) {
      const err = asApiError(e)
      if (err.failure.kind === 'unauthenticated') {
        // вернуться — на адрес загрузчика, а не окна: при переходе окно ещё на прежнем
        navigate(loginUrl(url.pathname + url.search))
        return { status: 'leaving' }
      }
      // только отказ в праве: по другим 403 (`same_origin_post`) уводить с экрана нельзя; списка «маршруты
      // под правом» у клиента нет намеренно — `no_access` у загрузчика это и значит
      if (err.failure.kind === 'forbidden' && err.failure.code === 'no_access') {
        navigate(NO_ACCESS_URL)
        return { status: 'leaving' }
      }
      await fontsFor(err.text)
      return { status: 'failed', error: err }
    }
  }
}

/** Маршрут экрана: первый кадр — тот же экран; без `hydrateFallbackElement` на ожидание пропала бы оболочка. */
export function screenRoute(
  path: string, element: ReactElement, data?: ScreenData,
  navigate?: (url: string) => void,
): RouteObject {
  if (!data) return { path, element }
  const opts = typeof data === 'function' ? { load: data } : data
  const route: RouteObject = {
    path, element, hydrateFallbackElement: element,
    loader: routeLoader(opts.load, navigate),
  }
  if ('shouldRevalidate' in opts && opts.shouldRevalidate) route.shouldRevalidate = opts.shouldRevalidate
  return route
}

/**
 * Значение query так, как его читает СЕРВЕР: у Starlette при повторе
 * побеждает ПОСЛЕДНЕЕ, а `URLSearchParams.get` берёт первое. На адресе вида
 * `?date=A&date=B` страница после F5 и переход роутером показали бы разное.
 * Загрузчики читают query только так.
 */
export const queryParam = (q: URLSearchParams, name: string): string => q.getAll(name).at(-1) ?? ''

/** Целое из query (`?t=16`) или `null`: пусто, не число, дробь. */
export function intParam(q: URLSearchParams, name: string): number | null {
  const v = queryParam(q, name)
  const n = v ? Number(v) : null
  return Number.isInteger(n) ? n : null
}

const LOADING = { status: 'loading' } as const

/**
 * Данные экрана из загрузчика маршрута — с тем же набором, что у `useLoad`:
 * повтор, подмена ответом POST и уход на вход при 401.
 */
export function useRouteLoad<T>(navigate: (url: string) => void = defaultNavigate, { keep = false }: {
  /** Повтор держит прежние данные на экране (`reloading` — идёт повтор): экран, чьи команды состояния не
      возвращают и перечитываются повтором, иначе гас бы до пустого меню на каждой команде. */
  keep?: boolean
} = {}) {
  /* `undefined` — роутер ещё рисует первый кадр (`hydrateFallbackElement`). */
  const data = useLoaderData() as LoadState<T> | undefined
  const { state: rv, revalidate } = useRevalidator()
  /* Подмена после POST и «уходим» — поверх ответа загрузчика и только до нового: иначе повтор принёс бы
     свежее, а экран показывал бы прежнюю подмену. */
  const [own, setOwn] = useState<LoadState<T> | null>(null)
  const [base, setBase] = useState(data)
  if (base !== data) {
    setBase(data)
    setOwn(null)
  }

  /* во время повтора роутер держит прежние данные до ответа, а экран обязан показать загрузку */
  const shown = own ?? data
  const state: LoadState<T> = data === undefined || (rv === 'loading' && !(keep && shown?.status === 'ready'))
    ? LOADING : shown!
  /* Идёт переход роутером (другой адрес, новый ответ загрузчика ещё не пришёл).
     На экране пока ПРЕЖНИЕ данные; экран, которому их нельзя править в этот
     миг (осмотр пародонтограммы), сам решает показать загрузку. */
  const pending = useNavigation().state === 'loading'

  const retry = useCallback(() => { void revalidate() }, [revalidate])

  const replace = useCallback((d: T) => setOwn({ status: 'ready', data: d }), [])

  /** Отказ действия (POST): 401 уводит на вход, остальное — вызывающему. */
  const leaveIfSignedOut = useCallback((err: ApiError): boolean => {
    if (err.failure.kind !== 'unauthenticated') return false
    setOwn({ status: 'leaving' })
    navigate(loginUrl())
    return true
  }, [navigate])

  return { state, pending, reloading: rv === 'loading', retry, replace, leaveIfSignedOut }
}
