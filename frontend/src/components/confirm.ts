import { useSyncExternalStore } from 'react'

/* Вопрос перед необратимым — своим окном (`ConfirmHost`); `window.confirm` — только запасной путь без хоста.
   Вопрос один в каждый момент: новый `ask` до ответа закрывает прежний отказом. */

export interface AskOptions {
  /** Сам вопрос — с именем того, что удаляется: «Ștergeți documentul „X"?». */
  text: string
  title?: string
  /** Подпись кнопки согласия; по умолчанию «Da», у необратимого — «Șterge». */
  ok?: string
  cancel?: string
  /** Необратимое действие: красная кнопка, фокус на отказе. */
  danger?: boolean
  /** Пункты под вопросом — нумерованным списком (условия, которые читают до согласия). */
  items?: string[]
  /** Строка-факт под пунктами (числа клиники); пусто — строки нет. */
  note?: string
  /** Галочка согласия: пока не поставлена, кнопка согласия выключена. */
  agree?: string
  /** Мелкая строка под галочкой. */
  foot?: string
  /** Окно шире обычного: длинный текст условий. */
  wide?: boolean
  /** Ответов несколько: кнопка на каждый вместо одной кнопки согласия (`pick`). */
  choices?: Choice[]
}

export interface Choice {
  key: string
  label: string
}

export interface AskRequest extends AskOptions {
  id: number
}

let current: AskRequest | null = null
let resolveCurrent: ((v: string | null) => void) | null = null
let seq = 0
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((f) => f())
}

function open(o: AskOptions): Promise<string | null> {
  if (listeners.size === 0) {
    // хоста нет — окно браузера, чтобы действие не прошло без вопроса вовсе
    return Promise.resolve(window.confirm(o.text) ? '' : null)
  }
  settle(false)
  return new Promise<string | null>((resolve) => {
    current = { ...o, id: ++seq }
    resolveCurrent = resolve
    emit()
  })
}

/** Задать вопрос; `true` — человек согласился. Строка = только текст. */
export async function ask(opts: AskOptions | string): Promise<boolean> {
  return (await open(typeof opts === 'string' ? { text: opts } : opts)) !== null
}

/** Вопрос с выбором ответа: ключ нажатой кнопки, `null` — отказ; без хоста — `''` на согласие. */
export function pick(opts: AskOptions & { choices: Choice[] }): Promise<string | null> {
  return open(opts)
}

/** Если вопрос есть — спросить, и только по согласию выполнить. Для кнопок
 *  с серверным текстом (`a.confirm`): пустой вопрос = действовать сразу. */
export async function when(question: string, run: () => void): Promise<void> {
  if (!question || await ask(question)) run()
}

/** Кнопка статуса сервера: с выбором «кто» (`a.by`) — вопрос кнопками ответов, иначе как `when`. */
export async function whenAct(a: { to: string; confirm: string; by?: Choice[] | undefined },
  run: (to: string, by?: string) => void): Promise<void> {
  if (!a.by?.length) return when(a.confirm, () => run(a.to))
  const by = await pick({ text: a.confirm, choices: a.by })
  // без хоста выбора нет: `by` не уходит, сервер запишет «не сообщали»
  if (by !== null) {
    if (by) run(a.to, by)
    else run(a.to)
  }
}

/** Ответ на текущий вопрос (кнопка, Esc, закрытие окна). */
export function settle(v: boolean | string): void {
  const r = resolveCurrent
  current = null
  resolveCurrent = null
  if (r) {
    emit()
    r(v === false ? null : v === true ? '' : v)
  }
}

function subscribe(f: () => void): () => void {
  listeners.add(f)
  return () => { listeners.delete(f) }
}

/** Текущий вопрос — для хоста. */
export function useAsk(): AskRequest | null {
  return useSyncExternalStore(subscribe, () => current, () => null)
}
