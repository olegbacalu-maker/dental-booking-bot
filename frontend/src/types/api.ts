/** Конверт ответов /api/* строит сервер; `text` — перевод `code` оттуда же. Клиент показывает `text`
 *  и кодов не переводит: второй словарь назвал бы один статус разными словами. */
export type Tone = 'ok' | 'err' | 'warn'

export interface ApiEnvelope<T = unknown> {
  ok: boolean
  /** Код из MSG_BANNER — источник истины на сервере. Пустой у тихого успеха. */
  code: string
  /** Текст кода для человека. Пустой, если кода нет или его нет в словаре. */
  text: string
  tone: Tone
  /** Какое поле формы виновато, если ok = false и это отказ валидации. */
  field?: string
  data?: T
}

/** Почему запрос не удался. Разбор по причинам, а не по коду числом. */
export type ApiFailure =
  /** 401 — не вошёл или сессия истекла. Текста нет: человек уходит на вход. */
  | { kind: 'unauthenticated' }
  /** 403 — вошёл, но роль не пускает (PERMS на сервере) или чужой Origin. */
  | { kind: 'forbidden'; code: string; text: string }
  /** 422 — не прошла проверка. `field` называет поле формы; `data` — что
   *  сервер приложил к отказу (вход из сети: кого выбирать, `login_pick`). */
  | { kind: 'validation'; code: string; text: string; field?: string; data?: unknown }
  /** 409 — конфликт: занятый слот, дубль пациента, запись уже уехала. */
  | { kind: 'conflict'; code: string; text: string; data?: unknown }
  /** Сеть, таймаут, оборванный ответ. Программа продолжает работать. */
  | { kind: 'network'; detail: string }
  /** Движок ответил 500 или чем-то, чего контракт не предусматривает. */
  | { kind: 'server'; status: number; code: string; text: string }

export class ApiError extends Error {
  readonly failure: ApiFailure

  constructor(failure: ApiFailure, message: string) {
    super(message)
    this.name = 'ApiError'
    this.failure = failure
  }

  /** Код MSG_BANNER, если он есть. */
  get code(): string {
    return 'code' in this.failure ? this.failure.code : ''
  }

  /** Текст сервера для человека; пустой там, где сервера не было (сеть)
   *  или он ответил не словами (500 текстом от uvicorn). */
  get text(): string {
    return 'text' in this.failure ? this.failure.text : ''
  }

  /** Поле формы, которое отверг сервер. */
  get field(): string | undefined {
    return this.failure.kind === 'validation' ? this.failure.field : undefined
  }

  /** Данные, приложенные к отказу 422 (`undefined` — не прикладывали). */
  get data(): unknown {
    return this.failure.kind === 'validation' ? this.failure.data : undefined
  }
}
