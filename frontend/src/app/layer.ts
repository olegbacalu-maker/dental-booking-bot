/* Панель колокольчика стоит в DOM и закрытой — её открытость говорит кнопка (`aria-expanded`).
   Раскрытая часть страницы без всплывающего (полка «De mutat») — не слой: клавиши экрана при ней живы. */
const LAYER = 'dialog[open], [role="dialog"]:not(.dp-bell-pop), [role="menu"],'
  + ' [aria-haspopup][aria-expanded="true"], [role="combobox"][aria-expanded="true"]'

/** Открыт ли поверх экрана слой — окно, меню, раскрытый выбор: клавиши экрана тогда его. */
export const layerOpen = (): boolean => document.querySelector(LAYER) !== null
