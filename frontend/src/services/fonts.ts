/** Шрифт — к первому кадру содержимого: иначе файл Inter, приехавший после данных, перекладывает показанный экран. */

/**
 * Буквы самого интерфейса. Он румынский, и его диакритика (ă, ș, ț) живёт в
 * подмножестве latin-ext — его экран просит всегда, даже когда в данных нет
 * ни одной такой буквы. Остальное (кириллицу русских имён) скажут данные.
 */
const UI_TEXT = 'Aa ĂăÂâÎîȘșȚț'

/**
 * Дольше не ждём. Шрифт, не приехавший за секунду, превратил бы «сдвиг» в
 * зависание экрана; тогда кадр рисуется запасным шрифтом — ровно то, что
 * `font-display:swap` делал и без ожидания.
 */
export const FONT_WAIT_MS = 1000

/** Ждёт файлы шрифта `body` под текст данных и буквы интерфейса; не отклоняется: шрифт — оформление. */
export function fontsFor(text: string, cap: number = FONT_WAIT_MS): Promise<void> {
  /* jsdom и старые движки FontFaceSet не знают — кадр не ждёт ничего. */
  const fonts = document.fonts as FontFaceSet | undefined
  if (!fonts || !document.body) return Promise.resolve()
  let wait: Promise<unknown>
  try {
    wait = fonts.load(`1em ${getComputedStyle(document.body).fontFamily}`, UI_TEXT + text)
  } catch {
    return Promise.resolve()
  }
  return new Promise<void>((done) => {
    const timer = setTimeout(done, cap)
    void wait.catch(() => undefined).then(() => {
      clearTimeout(timer)
      done()
    })
  })
}
