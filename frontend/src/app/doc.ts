import { readShell, type ShellModel } from '../layouts/shell'

/** Документ адреса; разбор один на загрузку окна и переход: два разборщика разошлись бы молча, и переход показал бы не то, что F5. */

/** Голова документа: то, что оболочка сама не рисует, но от адреса зависит. */
export interface DocHead {
  title: string
  /** `<html data-style>` — стиль темы. */
  style: string
  /** `<html data-card>` — вид карточки визита на сетках (name | time). */
  card: string
  /** `<html data-odo>` — кнопка одонтограммы в блоке визита на сетках (on | hover | off). */
  odo: string
  /** `<html data-cols>` — врачей в ряд на сетках (auto | 3–6). */
  cols: string
  /** `<html data-fill>` — заливка плитки на сетках (service | status). */
  fill: string
  /** `<meta name="theme-color">` — цвет полосы окна. */
  themeColor: string
  /** `<style>` темы: переменные `:root`, посчитанные сервером. */
  themeCss: string
}

/** Что сервер положил в узел монтирования. */
export interface MountNode {
  /** `data-screen`: какой экран сервер отдал по ЭТОМУ адресу. */
  screen: string
  /** `data-params`: параметры экрана, посчитанные сервером (дата по умолчанию и т. п.). */
  params: Record<string, string>
  /** `data-shell`: модель оболочки; `null` — экран монтируется без оболочки. */
  shell: ShellModel | null
  /** Голова документа — только у узла, прочитанного ПЕРЕХОДОМ: первый кадр
   *  свою голову уже нарисовал. */
  head?: DocHead
}

export function readNode(host: HTMLElement): MountNode {
  // Параметры экрана (id врача и т. п.) сервер кладёт в data-params JSON-ом.
  let params: Record<string, string> = {}
  try {
    params = JSON.parse(host.dataset.params ?? '{}') as Record<string, string>
  } catch {
    console.error('DentPilot: data-params не разбирается', host.dataset.params)
  }
  return { screen: host.dataset.screen ?? 'unknown', params, shell: readShell(host) }
}

export function readHead(doc: Document): DocHead {
  return {
    title: doc.title,
    style: doc.documentElement.dataset.style ?? '',
    card: doc.documentElement.dataset.card ?? '',
    odo: doc.documentElement.dataset.odo ?? '',
    cols: doc.documentElement.dataset.cols ?? '',
    fill: doc.documentElement.dataset.fill ?? '',
    themeColor: doc.querySelector('meta[name="theme-color"]')?.getAttribute('content') ?? '',
    themeCss: doc.head.querySelector('style')?.textContent ?? '',
  }
}

/** Поставить голову нового адреса в окно: тему сохраняют и в настройках, и соседний документ уже несёт новую. */
export function applyHead(h: DocHead, doc: Document = document): void {
  if (doc.title !== h.title) doc.title = h.title
  if (h.style && doc.documentElement.dataset.style !== h.style) doc.documentElement.dataset.style = h.style
  if (h.card && doc.documentElement.dataset.card !== h.card) doc.documentElement.dataset.card = h.card
  if (h.odo && doc.documentElement.dataset.odo !== h.odo) doc.documentElement.dataset.odo = h.odo
  if (h.cols && doc.documentElement.dataset.cols !== h.cols) doc.documentElement.dataset.cols = h.cols
  if (h.fill && doc.documentElement.dataset.fill !== h.fill) doc.documentElement.dataset.fill = h.fill
  const meta = doc.querySelector('meta[name="theme-color"]')
  if (meta && h.themeColor && meta.getAttribute('content') !== h.themeColor) {
    meta.setAttribute('content', h.themeColor)
  }
  const css = doc.head.querySelector('style')
  if (css && css.textContent !== h.themeCss) css.textContent = h.themeCss
}

/**
 * Чем документ собран: адреса стилей и скриптов вместе с `?v=`. Разошлись у
 * двух документов — у них разный код (exe обновили, бандл пересобрали), и
 * новый адрес обязан открыться документом, иначе старый бандл жил бы до F5.
 */
export function assetsOf(doc: Document): string {
  return [...doc.querySelectorAll('link[rel="stylesheet"][href], script[src]')]
    .map((e) => e.getAttribute('href') ?? e.getAttribute('src'))
    .join(' ')
}
