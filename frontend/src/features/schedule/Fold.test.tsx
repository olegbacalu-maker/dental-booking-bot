import { afterEach, describe, expect, it, vi } from 'vitest'
import { FOLD_FREE, holdColumn } from './Fold'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

/** Колонка 1900 px с блоком до 800 px в окне 1080 px, сетка рядом — до 1000 px. */
function column(scrollY: number): { rail: HTMLElement; head: HTMLElement; free: ReturnType<typeof vi.fn> } {
  document.body.innerHTML = '<div class="dash"><div class="dashmain"></div><div class="rail"><details><summary>x</summary></details></div></div>'
  const rail = document.querySelector<HTMLElement>('.rail')!
  Object.defineProperty(rail, 'offsetHeight', { configurable: true, value: 1900 })
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: 1080 })
  Object.defineProperty(window, 'scrollY', { configurable: true, value: scrollY })
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const bottom = this === rail ? 1900 : this.closest('.rail') ? 800 : 1000
    return { left: 0, top: 0, width: 300, height: bottom, right: 300, bottom, x: 0, y: 0, toJSON: () => ({}) }
  })
  vi.stubGlobal('requestAnimationFrame', (run: FrameRequestCallback) => { run(0); return 0 })
  const free = vi.fn()
  rail.addEventListener(FOLD_FREE, free)
  return { rail, head: rail.querySelector('summary')!, free }
}

describe('удержанная высота правой колонки', () => {
  it('страница наверху — колонка отпущена сразу и говорит об этом сетке', () => {
    const { rail, head, free } = column(0)
    holdColumn(head)
    expect(rail.style.minHeight).toBe('')
    expect(free).toHaveBeenCalledTimes(1)
  })

  it('страница прокручена, блок выше низа окна — колонка держит высоту до прокрутки наверх', () => {
    const { rail, head, free } = column(400)
    holdColumn(head)
    expect(rail.style.minHeight).toBe('1900px')
    expect(free).not.toHaveBeenCalled()
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 })
    window.dispatchEvent(new Event('scroll'))
    expect(rail.style.minHeight).toBe('')
    expect(free).toHaveBeenCalledTimes(1)
  })
})
