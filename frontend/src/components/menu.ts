import { useEffect, type RefObject } from 'react'

/**
 * Общее у контекстных меню (зуб в одонтограмме, карточка визита): как меню
 * закрывается и как вписывается в окно. Два меню с двумя копиями этого
 * разошлись бы молча — одно закрывалось бы прокруткой, другое нет.
 */

/** Закрыть по клику мимо, Esc, прокрутке и смене размера окна; `onEscape` — если Esc закрывает иначе, чем уход. */
export function useMenuDismiss(ref: RefObject<HTMLElement | null>, onClose: () => void,
  onEscape: () => void = onClose): void {
  useEffect(() => {
    /* закрывает нажатие мимо — pointerdown, а не mousedown: меню, открытое долгим нажатием пальца, иначе
       закрылось бы совместимым mousedown при отпускании */
    const down = (e: Event) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose()
    }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onEscape() }
    document.addEventListener('pointerdown', down)
    document.addEventListener('keydown', key)
    /* прокрутка внутри самого меню его места не сдвигает: многострочное поле листает свой текст */
    const scroll = (e: Event) => { if (!(e.target instanceof Node && ref.current?.contains(e.target))) onClose() }
    window.addEventListener('resize', onClose)
    window.addEventListener('scroll', scroll, true)
    return () => {
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('keydown', key)
      window.removeEventListener('resize', onClose)
      window.removeEventListener('scroll', scroll, true)
    }
  }, [ref, onClose, onEscape])
}

/** Место меню: у курсора, но целиком в окне. */
export function placeMenu(x: number, y: number, width: number, height: number): { left: number; top: number } {
  return {
    left: Math.max(4, Math.min(x, window.innerWidth - width - 4)),
    top: Math.max(4, Math.min(y, window.innerHeight - height - 4)),
  }
}
