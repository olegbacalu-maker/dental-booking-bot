/** Единственная точка разговора с движком: иначе права, разбор конверта и 401 расползутся по экранам. */
import { ApiError, type ApiEnvelope, type ApiFailure, type Tone } from '../types/api'

/** Адреса относительные: на одном origin держатся кука samesite=lax, сверка Origin и `client_is_local()`. */
const API_ROOT = '/api'

const JSON_HEADERS = { 'Content-Type': 'application/json' } as const

export interface RequestOptions {
  signal?: AbortSignal
  /** Тело запроса. Сериализуется в JSON. */
  body?: unknown
  /** Файл(ы): multipart/form-data. Заголовок с boundary ставит браузер сам. */
  form?: FormData
  /** Файл телом запроса как есть: сервер читает его потоком, мимо временного каталога. */
  raw?: Blob
}

/**
 * Удачный ответ: данные плюс то, что сервер сказал словами. `text` — перевод
 * кода из MSG_BANNER, сделанный на сервере; экран показывает его как есть.
 */
export interface ApiResult<T> {
  data: T
  code: string
  text: string
  tone: Tone
}

const RAW_HEADERS = { 'Content-Type': 'application/octet-stream' } as const

async function send(method: 'GET' | 'POST', path: string, options: RequestOptions): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      method,
      credentials: 'same-origin',
      // редиректы не глотать: fetch сходил бы по 303 на вход и вернул 200 с формой — пустота вместо
      // «сессия истекла»; /api/* отвечает 401 сам, это страховка
      redirect: 'manual',
      ...(options.signal ? { signal: options.signal } : {}),
      ...(options.raw
        ? { headers: RAW_HEADERS, body: options.raw }
        : options.form
          ? { body: options.form }
          : options.body === undefined
            ? {}
            : { headers: JSON_HEADERS, body: JSON.stringify(options.body) }),
    })
  } catch (error) {
    // Движок не ответил. Программа при этом жива — падать нельзя.
    throw fail({ kind: 'network', detail: String(error) })
  }

  if (response.type === 'opaqueredirect' || response.status === 0) {
    throw fail({ kind: 'unauthenticated' })
  }
  return response
}

async function request<T>(
  method: 'GET' | 'POST',
  path: string,
  options: RequestOptions = {},
): Promise<ApiResult<T>> {
  const response = await send(method, path, options)
  const envelope = await readEnvelope<T>(response)

  if (response.ok && envelope?.ok) {
    return {
      data: envelope.data as T,
      code: envelope.code,
      text: envelope.text ?? '',
      tone: envelope.tone ?? 'ok',
    }
  }
  throw refusal(response, envelope)
}

/** Ответ-файл (книга отчёта): удача — тело как есть, отказ — тот же конверт со словами. */
async function download(path: string, raw: Blob): Promise<Blob> {
  const response = await send('POST', path, { raw })
  const type = response.headers.get('content-type') ?? ''
  if (response.ok && !type.includes('application/json')) return response.blob()
  throw refusal(response, await readEnvelope<unknown>(response))
}

function refusal<T>(response: Response, envelope: ApiEnvelope<T> | null): ApiError {
  const code = envelope?.code ?? ''
  const text = envelope?.text ?? ''
  switch (response.status) {
    case 401:
      return fail({ kind: 'unauthenticated' })
    case 403:
      return fail({ kind: 'forbidden', code, text })
    case 409:
      return fail({ kind: 'conflict', code, text,
        ...(envelope?.data !== undefined ? { data: envelope.data } : {}) })
    case 422:
      return fail({
        kind: 'validation',
        code,
        text,
        ...(envelope?.field ? { field: envelope.field } : {}),
        ...(envelope?.data !== undefined ? { data: envelope.data } : {}),
      })
    default:
      return fail({ kind: 'server', status: response.status, code, text })
  }
}

/** Тело может оказаться не-JSON: 500 от uvicorn приходит текстом. */
async function readEnvelope<T>(response: Response): Promise<ApiEnvelope<T> | null> {
  const type = response.headers.get('content-type') ?? ''
  if (!type.includes('application/json')) return null
  try {
    return (await response.json()) as ApiEnvelope<T>
  } catch {
    return null
  }
}

function fail(failure: ApiFailure): ApiError {
  return new ApiError(failure, describe(failure))
}

/** Что бы ни прилетело из await — ApiError. Чужое исключение считается сетью:
 *  программа жива, экран должен предложить повторить, а не упасть. */
export function asApiError(e: unknown): ApiError {
  return e instanceof ApiError
    ? e
    : new ApiError({ kind: 'network', detail: String(e) }, String(e))
}

/** Текст для лога и разработчика, не для клиники: человеку показывается `text` конверта от сервера. */
function describe(failure: ApiFailure): string {
  switch (failure.kind) {
    case 'unauthenticated':
      return 'session expired'
    case 'forbidden':
      return `forbidden: ${failure.code}`
    case 'validation':
      return `validation: ${failure.code}${failure.field ? ` (${failure.field})` : ''}`
    case 'conflict':
      return `conflict: ${failure.code}`
    case 'network':
      return `network: ${failure.detail}`
    case 'server':
      return `server ${failure.status}: ${failure.code}`
  }
}

/** Куда при 401: серверный экран входа (открывается и без бандла); `back` загрузчика — адрес перехода. */
export function loginUrl(back: string = window.location.pathname + window.location.search): string {
  return `/admin/login?next=${encodeURIComponent(back)}`
}

export const api = {
  get: <T>(path: string, options?: RequestOptions) =>
    request<T>('GET', path, options),
  post: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    request<T>('POST', path, { ...options, body }),
  postForm: <T>(path: string, form: FormData, options?: RequestOptions) =>
    request<T>('POST', path, { ...options, form }),
  postRaw: <T>(path: string, raw: Blob, options?: RequestOptions) =>
    request<T>('POST', path, { ...options, raw }),
  download,
}
