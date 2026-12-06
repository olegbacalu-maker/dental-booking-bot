/* Шов каталога: подпись экрана становится текстом только здесь (разбор — docs/dentpilot-2/i18n.md). Ключ
   резолвится при обращении, а не на импорте: каталог приезжает скриптом страницы, порядок модулей любой. */

/** Плоский каталог: `нс.ключ` → перевод. Пусто у золотой локали. */
export type Catalog = Record<string, string>

declare global {
  interface Window {
    /** Каталог из инлайн-скрипта страницы; сегодня сервер его не кладёт — экраны на румынском. */
    DP_I18N?: Catalog
  }
}

/** Словарь экрана под каталогом, тип тот же; пустой перевод — как нет: кнопка без слова хуже румынской. */
export function t<T extends Record<string, string>>(ns: string, strings: T): T {
  return new Proxy(strings, {
    get(target, key, receiver) {
      if (typeof key !== 'string') return Reflect.get(target, key, receiver)
      const value = window.DP_I18N?.[`${ns}.${key}`]
      return typeof value === 'string' && value !== ''
        ? value
        : Reflect.get(target, key, receiver)
    },
  })
}
