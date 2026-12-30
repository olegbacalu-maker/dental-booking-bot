import { createRef } from 'react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashCanvas } from './DashCanvas'
import { THIN_W, clinicNow } from './dashFx'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'
import type { Drag } from './move'

/* Канва панели дня; день собран из всего, обо что она спотыкается: сирота, кластер, заметка стойки, ожидающий,
   перебронированный врач, срезанные края и закрытый час в середине. */

const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const TODAY = clinicNow('', new Date(NOW)).day

const LONG_NOTE = 'Livrare materiale pentru cabinetul doi: freze, anestezic, manusi'

function appt(over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {})
  : Extract<DashBlock, { kind: 'appt' }> {
  return {
    kind: 'appt', id: 1, time: '09:00', min: 540, dur: 60, busy: true, movable: true,
    top: 0, height: 1, col: 0, of: 1, title: '09:00 · 60′ · Consultație · Ion Popa',
    name: 'Ion Popa', service: 'Consultație', phone: '069000000',
    status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual',
    comment: '', comment_cut: '', age: null,
    doctor: 'Dr. Ion', pid: 17, rec: false, call: '', callable: true, clickable: true,
    service_id: 'consult', service_edit: true,
    bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  }
}

function column(over: Partial<DashColumn> = {}): DashColumn {
  return {
    key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: 'Terapeut',
    off: false, hue: 'var(--teal)', photo: '', initials: 'DI',
    room: '12', phone: '069111111', count: 2, free: '11:00',
    occupancy: { busy: 240, cap: 480, pct: 50 }, title: 'Dr. Ion · 12 · 069111111',
    cells: [true, true, false, true], blocks: [], relink: null, ...over,
  }
}

const ORPHAN: DashColumn = {
  key: 'n:Dr. Vechi', id: null, name: 'Dr. Vechi', orphan: true, spec: '',
  off: true, hue: '#94A3B8', photo: '', initials: 'DV',
  count: 1, free: null, occupancy: null, title: '',
  cells: [false, false, false, false],
  blocks: [appt({ id: 9, time: '10:00', top: 1, height: 1, name: 'Pacient Pierdut' })],
  relink: { name: 'Dr. Vechi', options: [{ id: 'd2', name: 'Dr. Ion' }, { id: 'd3', name: 'Dr. Ana' }] },
}

const MODEL: DashCanvasModel = {
  date: TODAY, empty: false, base_min: 9 * 60, tight: false,
  hours: [
    { h: 9, label: '09:00', now: false },
    { h: 10, label: '10:00', now: false },
    { h: 11, label: '11:00', now: true },
    { h: 12, label: '12:00', now: false },
  ],
  bands: { top: { from: '07:00', to: '09:00' }, bottom: { from: '13:00', to: '19:00' } },
  columns: [
    column({
      blocks: [
        /* кластер: две пересекающиеся записи делят ширину */
        appt({ id: 1, col: 0, of: 2 }),
        appt({
          id: 2, col: 1, of: 2, time: '09:30', top: 0.5, height: 0.5,
          status: 'waiting', status_label: 'a venit', name: 'Maria Rusu',
          wait_since: NOW - 20 * 60_000,
        }),
        appt({
          id: 3, time: '11:00', top: 2, height: 1, urgent: true,
          service: 'Durere acută', name: 'Vasile Lupu',
        }),
        {
          kind: 'note', id: 4, time: '12:00', min: 720, dur: 60, busy: true,
          status: 'confirmed',
          movable: false, top: 3, height: 1, col: 0, of: 1,
          title: LONG_NOTE, text: `${LONG_NOTE} si doua truse`, label: LONG_NOTE.slice(0, 40),
        },
      ],
    }),
    column({
      key: 'k:d3', id: 'd3', name: 'Dr. Ana', spec: '', off: true, count: 5,
      free: null, occupancy: { busy: 624, cap: 480, pct: 130 },
      cells: [true, true, true, true], blocks: [],
    }),
    ORPHAN,
  ],
}

const rail = createRef<HTMLDivElement>()
const show = (model: DashCanvasModel = MODEL, drag: Drag | null = null, hover = '',
  fresh: ReadonlySet<number> = new Set()) =>
  render(<DashCanvas model={model} rail={rail} waitTick={NOW} lineTick={NOW}
    onCard={onCard} onSlot={onSlot} onNote={onNote}
    drag={drag} hover={hover} onDrag={onDrag} onHover={onHover} onDrop={onDrop}
    fresh={fresh} />)

/** Событие переноса с настоящей координатой: в jsdom нет `DragEvent`, и `fireEvent.drop` дал бы `clientY` нулём. */
const dragTo = (el: Element, type: 'dragover' | 'drop', clientY: number) =>
  fireEvent(el, new MouseEvent(type, { bubbles: true, cancelable: true, clientY }))

/* jsdom не считает геометрию: ряды подставляются по `data-h`, по 40 пикселей
   начиная со сотого. Без этого мишень переноса не проверить вовсе. */
function stubRects() {
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
    function rect(this: Element) {
      const h = (this as HTMLElement).dataset?.h
      const i = h === undefined ? -1 : [9, 10, 11, 12].indexOf(Number(h))
      const top = i < 0 ? 0 : 100 + i * 40
      return { top, height: i < 0 ? 0 : 40, bottom: top + 40,
        left: 0, right: 0, width: 0, x: 0, y: top, toJSON: () => ({}) } as DOMRect
    })
}

const cols = () => Array.from(document.querySelectorAll('.gscroll > .gcol'))
const cards = () => Array.from(document.querySelectorAll('.gridhead .gh-doc'))

const onCard = vi.fn()
const onSlot = vi.fn()
const onNote = vi.fn()
const onDrag = vi.fn()
const onHover = vi.fn()
const onDrop = vi.fn()

const DRAG: Drag = { id: 1, dk: 'd2', min: 540, dur: 60, nm: 'Ion Popa' }

afterEach(() => {
  cleanup()
  onCard.mockClear()
  onSlot.mockClear()
  onNote.mockClear()
  onDrag.mockClear()
  onHover.mockClear()
  onDrop.mockClear()
  vi.restoreAllMocks()
})

describe('канва панели — колонки, часы и геометрия', () => {
  it('ряды часов и метка ТЕКУЩЕГО часа приходят с сервера', () => {
    /* подсветка часа серверная: меняется раз в час — честное изменение состояния; линия — браузерная */
    show()
    const time = Array.from(document.querySelectorAll('.gcol-time > div'))
    expect(time.map((d) => d.textContent)).toEqual(['09:00', '10:00', '11:00', '12:00'])
    expect(time.filter((d) => d.className === 'nowh').map((d) => d.textContent))
      .toEqual(['11:00'])
  })

  it('закрытая ячейка НЕ несёт data-h: куда нельзя записать, туда нельзя и перенести', () => {
    show()
    const cells = Array.from(cols()[0]!.querySelectorAll('.gcell'))
    expect(cells.map((c) => c.className)).toEqual(['gcell', 'gcell', 'gcell off', 'gcell'])
    expect(cells.map((c) => c.getAttribute('data-h'))).toEqual(['9', '10', null, '12'])
  })

  it('открытая ячейка отдаёт врача и СВОЙ час, «HH:00»', () => {
    show()
    const cells = Array.from(cols()[0]!.querySelectorAll('.gcell'))
    fireEvent.click(cells[1] as HTMLElement)
    expect(onSlot).toHaveBeenCalledWith('d2', 'Dr. Ion', '10:00', 0)
  })

  it('закрытая ячейка молчит — признак ОДИН на вид и на нажатие', () => {
    /* Доступность действия выражает сам DOM: нет `data-h` — нет и мишени.
       Второго признака «кликабельна» не заводится: он разошёлся бы с первым, и
       ячейка выглядела бы открытой, ничего при этом не открывая. */
    show()
    const cells = Array.from(cols()[0]!.querySelectorAll('.gcell'))
    fireEvent.click(cells[2] as HTMLElement)
    expect(onSlot).not.toHaveBeenCalled()
  })

  it('«+ Programare» — только на свободном отрезке часа; час без старта выключен', () => {
    /* Колонка d2: 09:00 на час + 09:30 (кластер) — старта нет; 10 — пуст;
       11:00 на час — нет; 12 — заметка стойки, тоже нет. Подсказку рисует
       CSS по `data-free`, здесь проверяется признак и что выключенная ячейка
       не открывает окно слота с двумя занятыми временами. */
    show()
    const cells = Array.from(cols()[0]!.querySelectorAll('.gcell'))
    expect(cells.map((c) => c.getAttribute('data-free')))
      .toEqual(['none', 'all', null, 'none'])
    expect(cells.map((c) => c.hasAttribute('disabled')))
      .toEqual([true, false, false, true])
    fireEvent.click(cells[0] as HTMLElement)
    expect(onSlot).not.toHaveBeenCalled()
  })

  it('45 минут с :00 — свободен хвост часа; получас с :30 — верх; визит с прошлого часа — низ', () => {
    const m: DashCanvasModel = {
      ...MODEL,
      columns: [column({ blocks: [
        appt({ id: 1, time: '09:00', min: 540, dur: 45, height: 0.75 }),
        appt({ id: 2, time: '10:30', min: 630, dur: 30, top: 1.5, height: 0.5 }),
        appt({ id: 3, time: '11:30', min: 690, dur: 60, top: 2.5, height: 1 }),
      ] })],
    }
    show(m)
    const cells = Array.from(cols()[0]!.querySelectorAll<HTMLElement>('.gcell'))
    expect(cells.map((c) => c.getAttribute('data-free')))
      .toEqual(['part', 'part', null, 'part'])
    /* доли ячейки сверху и снизу — по ним CSS ставит рамку подсказки */
    expect(cells.map((c) => [c.style.getPropertyValue('--ft'), c.style.getPropertyValue('--fb')]))
      .toEqual([['0.75', '0'], ['0', '0.5'], ['', ''], ['0.5', '0']])
  })

  it('обе половины часа задеты, а дыра есть — ячейка открывает окно с минутой дыры', () => {
    /* 09:00 на 10 минут и 09:20 на 5: свободно 09:10–09:20 и с 09:25.
       Короткий одиночный блок нарисован до 09:35 (пол высоты) — подсказка
       меряет по нарисованному, а «занят ли час» — по настоящим минутам. */
    const m: DashCanvasModel = {
      ...MODEL,
      columns: [column({ blocks: [
        appt({ id: 1, time: '09:00', min: 540, dur: 10, height: 0.167 }),
        appt({ id: 2, time: '09:20', min: 560, dur: 5, top: 0.333, height: 0.25 }),
      ] })],
    }
    stubRects()
    show(m)
    const cell = cols()[0]!.querySelector<HTMLElement>('.gcell')!
    expect([cell.getAttribute('data-free'), cell.hasAttribute('disabled')]).toEqual(['part', false])
    /* с клавиатуры — первый свободный старт */
    fireEvent.click(cell)
    expect(onSlot).toHaveBeenLastCalledWith('d2', 'Dr. Ion', '09:00', 10)
    /* мышью в 09:12 (ряд 100–140, 108px): деление 09:00 занято — начало дыры */
    fireEvent.click(cell, { detail: 1, clientY: 108 })
    expect(onSlot).toHaveBeenLastCalledWith('d2', 'Dr. Ion', '09:00', 10)
    /* мышью в 09:50 — деление 09:45 */
    fireEvent.click(cell, { detail: 1, clientY: 133.4 })
    expect(onSlot).toHaveBeenLastCalledWith('d2', 'Dr. Ion', '09:00', 45)
  })

  it('короткий блок: узкий зазор, хвост ниже настоящей длины бледнее, время — для мелкой строки', () => {
    const m: DashCanvasModel = {
      ...MODEL,
      columns: [column({ blocks: [
        appt({ id: 1, time: '09:00', min: 540, dur: 5, height: 0.25 }),
        appt({ id: 2, time: '09:30', min: 570, dur: 30, top: 0.5, height: 0.5 }),
      ] })],
    }
    show(m)
    const one = document.querySelector<HTMLElement>('[data-appt="1"]')!
    const two = document.querySelector<HTMLElement>('[data-appt="2"]')!
    expect(one.style.height).toContain('2px')
    expect(two.style.height).toContain('6px')
    /* 5 минут из нарисованных 15 — треть высоты настоящая */
    expect(one.querySelector<HTMLElement>('.gtail')?.style.top).toBe('33%')
    expect(two.querySelector('.gtail')).toBeNull()
    expect(one.querySelector('b')?.getAttribute('data-t')).toBe('09:00')
  })

  it('геометрия блока — множители модели, а пиксель часа остаётся за CSS', () => {
    /* сравнивается смысл, не строка: jsdom нормализует `calc()`, и точный текст ломался бы от чужого нормализатора */
    show()
    const col = cols()[0]!
    const b1 = col.querySelector('[data-appt="1"]') as HTMLElement
    const b2 = col.querySelector('[data-appt="2"]') as HTMLElement
    const solo = col.querySelector('[data-appt="3"]') as HTMLElement

    expect(b2.style.top).toContain('var(--cell)')
    expect(b2.style.top).toContain('0.5')
    expect(b2.style.height).toContain('var(--cell)')
    /* кластер делит ширину: две из двух стоят рядом и уже одиночной */
    expect(b1.style.left).not.toBe(b2.style.left)
    expect(b1.style.width).toBe(b2.style.width)
    expect(solo.style.width).not.toBe(b1.style.width)
  })

  it('срезанные края — полоски СНАРУЖИ сетки, с часами в подсказке', () => {
    /* внутри `.gridbody` полоска сдвинула бы начало координат, от которого блоки считают `top` */
    show()
    const bands = Array.from(document.querySelectorAll('.gband'))
    expect(bands.map((b) => b.className))
      .toEqual(['gband gb-top', 'gband gb-bot'])
    expect(bands[0]!.getAttribute('title')).toBe('Închis · 07:00 - 09:00')
    expect(document.querySelector('.gridbody .gband')).toBeNull()
  })

  it('пустой день говорит словом, а не пустой сеткой', () => {
    show({ ...MODEL, empty: true, hours: [], columns: [], bands: { top: null, bottom: null } })
    expect(document.querySelector('.dp-freeday')?.textContent)
      .toBe('Zi liberă — clinica este închisă')
    expect(document.querySelector('.gridbody')).toBeNull()
  })

  it('больше четырёх колонок — шапка ужимается', () => {
    show()
    expect(document.querySelector('.gridhead')?.className).toBe('gridhead')
    cleanup()
    show({ ...MODEL, tight: true })
    expect(document.querySelector('.gridhead')?.className).toBe('gridhead tight')
  })
})

describe('канва панели — шапка врача', () => {
  it('число записей и «свободен с» — строкой под именем; другой день считается с начала', () => {
    show({ ...MODEL, date: '2026-09-21' })
    const first = cards()[0]!
    expect(first.querySelector('.mt')?.textContent).toBe('2')
    expect(first.querySelector('.mt')?.getAttribute('title')).toBe('2 programări')
    expect(first.querySelector('.dc-free')?.textContent).toBe('liber 10:00')
    expect(first.querySelector('.dc-free')?.className).toBe('dc-free')
    /* кольцо аватара — цветом врача, заливки нет */
    expect((first.querySelector('.av') as HTMLElement).style.borderColor).toBe('var(--teal)')
  })

  it('сегодня окна до конца приёма нет — «complet» приглушённо; выключенный врач — «inactiv»; свободен сейчас — «liber acum»', () => {
    /* 11:30: у d2 час 11 закрыт, в 12 — заметка стойки; записать к выключенному сервер не даст */
    show()
    const full = cards()[0]!
    expect(full.querySelector('.dc-free')?.textContent).toBe('complet')
    expect(full.querySelector('.dc-free')?.className).toBe('dc-free full')
    expect(cards()[1]!.querySelector('.dc-free')?.textContent).toBe('inactiv')
    cleanup()
    show({ ...MODEL, columns: [column({ cells: [true, true, true, true] })] })
    expect(cards()[0]!.querySelector('.dc-free')?.textContent).toBe('liber acum')
  })

  it('перебронированный день показывает 130%, а сотней обрезана только ПОЛОСА', () => {
    /* Это единственный признак, по которому директор увидит перебронирование:
       обрежь само число — и день на 130% станет неотличим от ровно полного. */
    show()
    const track = cards()[1]!.querySelector('.track')!
    expect(track.getAttribute('title')).toBe('624 din 480 minute de lucru · 130%')
    expect((track.querySelector('i') as HTMLElement).style.width).toBe('100%')
  })

  it('выключенный врач помечен, и его карточка приглушена', () => {
    show()
    expect(cards()[0]!.querySelector('.dcard')?.className).toBe('dcard')
    expect(cards()[1]!.querySelector('.dcard')?.className).toBe('dcard off')
  })

  it('фото — ссылка на страницу врача (как имя), вне обхода Tab и для читалки одна ссылка', () => {
    show()
    const first = cards()[0]!
    const av = first.querySelector('a.av') as HTMLAnchorElement
    const name = first.querySelector('.nm a') as HTMLAnchorElement
    expect(av.getAttribute('href')).toBe(name.getAttribute('href'))
    expect(av.getAttribute('href')).toMatch(/^\/admin\/doctor\/d2\?date=/)
    expect(av.getAttribute('tabindex')).toBe('-1')
    expect(av.getAttribute('aria-hidden')).toBe('true')
    expect(av.style.borderColor).toBe('var(--teal)')
    // сирота — без ссылки: врача в списке нет
    cleanup()
    show({ ...MODEL, columns: [ORPHAN] })
    expect(document.querySelector('.gh-doc a.av')).toBeNull()
    expect(document.querySelector('.gh-doc span.av')).toBeTruthy()
  })

  it('кабинет — чипом во второй строке; телефон и специальность — в подсказке шапки', () => {
    show({ ...MODEL, columns: [column({ rooms: [{ id: 'r-12', name: '12' }] })] })
    const sub = cards()[0]!.querySelector('.nm .dc-sub') as HTMLElement
    expect(sub.querySelector('.dc-room')?.textContent).toBe('C12')
    expect(sub.querySelector('.dc-room')?.getAttribute('title')).toBe('Cabinetul 12')
    expect(cards()[0]!.getAttribute('title')).toBe('Dr. Ion · 12 · 069111111 · Terapeut · 2 programări')
    cleanup()
    show({ ...MODEL, columns: [column({ room: '', rooms: [] })] })
    expect(cards()[0]!.querySelector('.dc-room')).toBeNull()
  })
})

describe('колонка-сирота — единственный вход в relink', () => {
  it('её визит ВИДЕН, и это главное: иначе час выглядел бы свободным', () => {
    /* только канва показывает записи врача, выпавшего из справочника: по модели дня он слился бы с живым */
    show()
    const orphan = cols()[2]!
    expect(orphan.querySelector('[data-appt="9"]')).toBeTruthy()
    expect(orphan.querySelector('[data-appt="9"] b')?.textContent).toContain('Pacient Pierdut')
  })

  it('в неё нельзя записать: ни data-dk у колонки, ни data-h у ячеек', () => {
    show()
    const orphan = cols()[2]!
    expect(orphan.getAttribute('data-dk')).toBeNull()
    expect(Array.from(orphan.querySelectorAll('.gcell')).map((c) => c.className))
      .toEqual(['gcell off', 'gcell off', 'gcell off', 'gcell off'])
  })

  it('и её ячейка не открывает диалог: мишень — это ПАРА «врач + час»', () => {
    /* Врача с таким именем в справочнике нет, и отправлять запись было бы
       некому: сервер отвечает такому ключу отказом. Здесь этого просто не
       случается — слота без врача не бывает. */
    show()
    fireEvent.click(cols()[2]!.querySelector('.gcell') as HTMLElement)
    expect(onSlot).not.toHaveBeenCalled()
  })

  it('форма переприкрепления — обычная, с 303, и несёт возврат на панель', () => {
    /* не fetch: маршрут под HTML-охраной отвечает редиректом — fetch принёс бы форму входа как «успех» */
    show()
    const form = cards()[2]!.querySelector('form') as HTMLFormElement
    expect(form.getAttribute('action')).toBe('/admin/relink')
    expect(form.getAttribute('method')).toBe('post')
    expect((form.querySelector('[name="old_name"]') as HTMLInputElement).value).toBe('Dr. Vechi')
    expect((form.querySelector('[name="back"]') as HTMLInputElement).value)
      .toBe(`/admin?date=${TODAY}`)
    expect(Array.from(form.querySelectorAll('option')).map((o) => o.textContent))
      .toEqual(['Dr. Ion', 'Dr. Ana'])
  })

  it('и она подписана «в afara listei» со счётчиком', () => {
    show()
    expect(cards()[2]!.querySelector('.dc-sub')?.textContent).toBe('în afara listei')
    expect(cards()[2]!.querySelector('.dc-load')?.textContent).toBe('1 programare')
    expect(cards()[2]!.querySelector('.track')).toBeNull()
    expect(cards()[2]!.querySelector('a')?.getAttribute('href')).toBeNull()
  })
})

describe('блок записи', () => {
  it('слово статуса печатается только у НЕ подтверждённого', () => {
    show()
    const col = cols()[0]!
    expect(col.querySelector('[data-appt="1"] .stw')).toBeNull()
    expect(col.querySelector('[data-appt="2"] .stat')?.textContent).toBe('a venit')
    expect(col.querySelector('[data-appt="2"] .stat')?.className).toBe('stat s-waiting')
  })

  it('минуты ожидания считает БРАУЗЕР по отметке сервера', () => {
    /* серверная строка с минутами меняла бы отпечаток канала каждую минуту — мигание на каждом опросе */
    show()
    const wait = cols()[0]!.querySelector('[data-appt="2"] .wait-min')
    expect(wait?.textContent).toBe('așteaptă 20 min')
    expect(wait?.className).toBe('wait-min long')
  })

  it('нажатие по заметке ведёт в ЕЁ диалог, а не в карточку визита', () => {
    /* и не в диалог пустого часа: ячейка блоку сосед, а «записать в этот час» поверх блокировки не нажимали */
    show()
    fireEvent.click(cols()[0]!.querySelector('[data-appt="4"]') as HTMLElement)
    expect(onNote).toHaveBeenCalledWith(4)
    expect(onCard).not.toHaveBeenCalled()
    expect(onSlot).not.toHaveBeenCalled()
  })

  it('заметка стойки — своим видом и ОБРЕЗКОМ, а полный текст остаётся в данных', () => {
    show()
    const note = cols()[0]!.querySelector('[data-appt="4"]')!
    expect(note.className).toBe('gappt gnote')
    const shown = note.querySelector('b')?.textContent ?? ''
    expect(shown).toContain(LONG_NOTE.slice(0, 40))
    expect(shown).not.toContain(LONG_NOTE.slice(0, 41))
    expect(note.getAttribute('title')).toBe(LONG_NOTE)
  })

  it('вид карточки: обе раскладки в разметке, без карандаша, бот — значком', () => {
    /* вид выбирает panel.css по `<html data-card>`: в разметке и интервал (.gtm), и начало с длительностью (.gt) */
    show({
      ...MODEL,
      columns: [column({ blocks: [
        appt({ id: 1, time: '09:00', dur: 60 }),
        appt({ id: 2, time: '11:30', dur: 45, top: 2.5, height: 0.75, source: 'bot' }),
      ] })],
    })
    const a = document.querySelector('[data-appt="1"]') as HTMLElement
    expect(a.querySelector('.gtm')?.textContent).toBe('09:00–10:00')
    expect(a.querySelector('small .gt')?.textContent).toBe('09:00 · 60′ · ')
    expect(a.querySelector('small')?.textContent).toBe('09:00 · 60′ · Consultație')
    expect(a.querySelector('b')?.textContent).toBe('Ion Popa')
    expect(a.querySelector('b svg')).toBeNull()
    /* цвет интервала — полоса услуги, переменной: затемняет её panel.css */
    expect(a.style.getPropertyValue('--bar')).toBe('var(--green)')
    const bot = document.querySelector('[data-appt="2"]') as HTMLElement
    expect(bot.querySelector('.gtm')?.textContent).toBe('11:30–12:15')
    expect(bot.querySelector('b svg')).toBeTruthy()
  })

  it('значок «есть комментарий» у имени и текст в подсказке блока', () => {
    show({
      ...MODEL,
      columns: [column({ blocks: [
        appt({ id: 1, comment: 'de sunat înapoi' }),
        appt({ id: 2, time: '11:00', top: 2 }),
      ] })],
    })
    const a = document.querySelector('[data-appt="1"]') as HTMLElement
    expect(a.querySelector('b svg')).toBeTruthy()
    expect(a.getAttribute('title')).toBe('09:00 · 60′ · Consultație · Ion Popa\nComentariu: de sunat înapoi')
    const b = document.querySelector('[data-appt="2"]') as HTMLElement
    expect(b.querySelector('b svg')).toBeNull()
    expect(b.getAttribute('title')).toBe('09:00 · 60′ · Consultație · Ion Popa')
  })

  it('смена вида карточки перемеряет ступени сжатия сама, без нового опроса', async () => {
    /* Голову чужого адреса кладёт оболочка ПОСЛЕ перемера блоков того же
       кадра. jsdom геометрию не считает — «не влез» подставлен зависящим от
       вида, чтобы проверка видела именно перемер на смене атрибута. */
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true,
      get() { return document.documentElement.dataset.card === 'time' ? 100 : 0 },
    })
    try {
      document.documentElement.dataset.card = 'name'
      show()
      const a = () => document.querySelector('[data-appt="1"]') as HTMLElement
      expect(a().classList.contains('slim')).toBe(false)
      await act(async () => { document.documentElement.dataset.card = 'time' })
      expect(a().classList.contains('slim')).toBe(true)
    } finally {
      delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight
      document.documentElement.removeAttribute('data-card')
    }
  })

  it('подсветка приехавшей записи не стирает ступень сжатия', () => {
    /* Ступени ставятся мимо React, а `fresh` React ставит и снимает БЕЗ новой
       модели — и, меняя className блока, переписывал его целиком: новая
       запись на открытом дне стояла в полном виде с обрезанной услугой до
       перелистывания дня. jsdom геометрию не считает — «не влез» подставлен:
       полный вид переполнен, сжатый влезает. */
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true,
      get(this: HTMLElement) { return this.classList.contains('slim') ? 0 : 100 },
    })
    try {
      const at = (fresh: ReadonlySet<number>) => (
        <DashCanvas model={MODEL} rail={rail} waitTick={NOW} lineTick={NOW}
          onCard={onCard} onSlot={onSlot} onNote={onNote}
          drag={null} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop}
          fresh={fresh} />)
      const { rerender } = render(at(new Set()))
      const a = () => document.querySelector('[data-appt="1"]') as HTMLElement
      expect(a().className).toBe('gappt slim duo')
      rerender(at(new Set([1])))
      expect(a().className).toBe('gappt fresh slim duo')
      rerender(at(new Set()))
      expect(a().className).toBe('gappt slim duo')
      /* та же история у пометки сменившегося статуса; `fresh` — один объект, иначе новый `Set` сам
         перезапускал бы перемер, и шаг зеленел бы без `moved` в зависимостях */
      const still: ReadonlySet<number> = new Set()
      const mv = (moved: ReadonlySet<number>) => (
        <DashCanvas model={MODEL} rail={rail} waitTick={NOW} lineTick={NOW}
          onCard={onCard} onSlot={onSlot} onNote={onNote}
          drag={null} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop}
          fresh={still} moved={moved} />)
      rerender(mv(new Set([1])))
      expect(a().className).toBe('gappt moved slim duo')
      rerender(mv(new Set()))
      expect(a().className).toBe('gappt slim duo')
      /* и у галочки «Vin»; `fresh` — один объект: новый `Set` на каждом рендере сам перезапускал бы перемер,
         и проверка зеленела бы без `vin` в зависимостях */
      const none: ReadonlySet<number> = new Set()
      const vn = (vin: ReadonlySet<number>) => (
        <DashCanvas model={MODEL} rail={rail} waitTick={NOW} lineTick={NOW}
          onCard={onCard} onSlot={onSlot} onNote={onNote}
          drag={null} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop}
          fresh={none} vin={vin} />)
      rerender(vn(new Set([1])))
      expect(a().className).toBe('gappt vin slim duo')
      expect(a().querySelector('.gvin svg')).toBeTruthy()
      rerender(vn(new Set()))
      expect(a().className).toBe('gappt slim duo')
      expect(a().querySelector('.gvin')).toBeNull()
    } finally {
      delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight
    }
  })

  it('неявка помечена классом, а срочный подтверждённый — своим значком', () => {
    show()
    const col = cols()[0]!
    expect(col.querySelector('[data-appt="3"] .stt')).toBeTruthy()
    cleanup()
    show({
      ...MODEL,
      columns: [column({ blocks: [appt({ id: 7, status: 'noshow', status_label: 'nu a venit' })] })],
    })
    expect(document.querySelector('[data-appt="7"]')?.className).toBe('gappt noshow')
  })
})

describe('перенос', () => {
  it('тащится то, что разрешил СЕРВЕР, и заметка НАРАВНЕ с визитом', () => {
    /* одни визиты молча отняли бы перенос блокировки обеда: её `movable` тоже серверное */
    show({
      ...MODEL,
      columns: [column({
        blocks: [
          appt({ id: 1, movable: true }),
          appt({ id: 2, time: '10:00', top: 1, movable: false, status: 'done' }),
          { kind: 'note', id: 3, time: '12:00', min: 720, dur: 60, busy: true,
            status: 'confirmed', movable: true, top: 3, height: 1, col: 0, of: 1,
            title: 'Pauză', text: 'Pauză de masă', label: 'Pauză de masă' },
        ],
      })],
    })
    const grab = (id: number) => document.querySelector(`[data-appt="${id}"]`)
      ?.getAttribute('draggable')
    expect([grab(1), grab(2), grab(3)]).toEqual(['true', null, 'true'])
  })

  it('из колонки-сироты не тащится: врача нет, и мишени у неё тоже нет', () => {
    show()
    expect(cols()[2]!.querySelector('[data-appt="9"]')?.getAttribute('draggable'))
      .toBeNull()
  })

  it('бросок ПОВЕРХ чужого визита попадает в ЕГО час, а не в никуда', () => {
    /* Блоки лежат поверх ячеек и приходятся им соседями: обработчик стоит на
       КОЛОНКЕ, а ячейка ищется перебором прямоугольников. */
    stubRects()
    show(MODEL, DRAG)
    const col = cols()[0]!
    dragTo(col, 'drop', 163)
    /* 163 — ряд 10:00 (140–180), 34 минуты: ближайшее деление обычного шага — 10:30 */
    expect(onDrop).toHaveBeenCalledWith({ dk: 'd2', min: 10 * 60 + 30 })
  })

  it('мишень ЕСТЬ только пока тащат, и только на открытом часе', () => {
    stubRects()
    show(MODEL, DRAG)
    const col = cols()[0]!
    dragTo(col, 'dragover', 145)
    expect(onHover).toHaveBeenCalledWith('d2|615')
    /* 11:00 у этой колонки закрыт — ячейки с `data-h` нет, и мишени тоже */
    onHover.mockClear()
    dragTo(col, 'dragover', 185)
    expect(onHover).toHaveBeenCalledWith('')
    expect(onDrop).not.toHaveBeenCalled()

    cleanup()
    onDrop.mockClear()
    /* ничего не тащат — колонка мишенью не становится вовсе */
    show(MODEL, null)
    dragTo(cols()[0]!, 'drop', 145)
    expect(onDrop).not.toHaveBeenCalled()
  })

  it('указатель места стоит в названной колонке, на названной минуте, длиной в визит', () => {
    show(MODEL, DRAG, 'd2|615')
    const mark = document.querySelectorAll<HTMLElement>('.gdrop')
    expect(mark.length).toBe(1)
    expect(mark[0]!.parentElement).toBe(cols()[0])
    expect(mark[0]!.getAttribute('data-at')).toBe('10:15')
    /* 10:15 при начале сетки в 09:00 — 1.25 часа сверху; визит на час */
    expect([mark[0]!.style.top, mark[0]!.style.height])
      .toEqual(['calc(1.25*var(--cell))', 'calc(1*var(--cell))'])
    cleanup()
    /* не тащат — указателя нет, что бы ни говорил `hover` */
    show(MODEL, null, 'd2|615')
    expect(document.querySelector('.gdrop')).toBeNull()
  })

  it('блок взят не за верх: время броска считается по ВЕРХУ блока', () => {
    stubRects()
    show(MODEL, { ...DRAG, grab: 20 })
    /* курсор 165, верх блока 145 — ряд 10:00, 7.5 минуты: на обычном шаге 10:15 */
    dragTo(cols()[0]!, 'drop', 165)
    expect(onDrop).toHaveBeenCalledWith({ dk: 'd2', min: 615 })
  })
})

describe('масштаб сетки', () => {
  const zoomIn = () => screen.getByRole('button', { name: 'Mărește grila' })
  const zoomOut = () => screen.getByRole('button', { name: 'Micșorează grila' })
  const body = () => document.querySelector<HTMLElement>('.gridbody')!
  afterEach(() => localStorage.clear())

  it('три шага: обычный подгоняется под окно, крупные — с подписями минут и своим часом', () => {
    show()
    expect(body().getAttribute('data-zoom')).toBe('0')
    expect(document.querySelectorAll('.gcol-time i').length).toBe(0)
    expect((zoomOut() as HTMLButtonElement).disabled).toBe(true)

    fireEvent.click(zoomIn())
    expect(body().getAttribute('data-zoom')).toBe('1')
    expect(body().style.getPropertyValue('--cell')).toBe('132px')
    expect(Array.from(document.querySelectorAll('.gcol-time div:first-child i'))
      .map((i) => i.textContent)).toEqual([':15', ':30', ':45'])

    fireEvent.click(zoomIn())
    expect(body().getAttribute('data-zoom')).toBe('2')
    expect(body().style.getPropertyValue('--cell')).toBe('204px')
    expect(document.querySelectorAll('.gcol-time div:first-child i').length).toBe(10)
    expect((zoomIn() as HTMLButtonElement).disabled).toBe(true)
  })

  it('выбор помнит компьютер: новая канва открывается на том же шаге, обычный — без записи', () => {
    show()
    fireEvent.click(zoomIn())
    expect(localStorage.getItem('dp_grid_zoom')).toBe('1')
    cleanup()
    show()
    expect(body().getAttribute('data-zoom')).toBe('1')
    fireEvent.click(zoomOut())
    expect(localStorage.getItem('dp_grid_zoom')).toBeNull()
  })

  it('мусор в памяти — обычный шаг', () => {
    localStorage.setItem('dp_grid_zoom', '7')
    show()
    expect(body().getAttribute('data-zoom')).toBe('0')
  })

  it('на крупном шаге щелчок и бросок липнут к 5 минутам', () => {
    localStorage.setItem('dp_grid_zoom', '1')
    stubRects()
    show(MODEL, { ...DRAG, grab: 20 })
    /* блок 10:00 взят за 20px и сдвинут на 3px: 10:05 */
    dragTo(cols()[0]!, 'drop', 163)
    expect(onDrop).toHaveBeenCalledWith({ dk: 'd2', min: 605 })
    /* щелчок в 10:37 (ряд 140–180) — 10:35 */
    const cell = cols()[0]!.querySelector<HTMLElement>('.gcell[data-h="10"]')!
    fireEvent.click(cell, { detail: 1, clientY: 165 })
    expect(onSlot).toHaveBeenLastCalledWith('d2', 'Dr. Ion', '10:00', 35)
  })
})

describe('линия «сейчас»', () => {
  it('стоит на своём часе и ТОЛЬКО на сегодняшнем дне', () => {
    show()
    const line = document.querySelector('.nowline') as HTMLElement
    expect(line).toBeTruthy()
    /* 11:30 при рядах 9,10,11,12 — третий ряд плюс половина */
    expect(line.style.top).toBe('calc(2.5*var(--cell))')

    cleanup()
    show({ ...MODEL, date: '2026-01-05' })
    expect(document.querySelector('.nowline')).toBeNull()
  })

  it('её в модели НЕТ, и высота часа не уезжает в состояние', () => {
    /* Множитель считает код, пиксель — CSS: ровно то же разделение, что у
       блоков. Отсюда и `calc(... * var(--cell))` вместо числа в пикселях. */
    show()
    expect((document.querySelector('.nowline') as HTMLElement).style.top)
      .toContain('var(--cell)')
    /* пиксель живёт в CSS-переменной, которую поставил замер, а не в дереве */
    const gb = document.querySelector('.gridbody') as HTMLElement
    expect(gb.style.getPropertyValue('--cell')).toMatch(/^\d+px$/)
  })
})

describe('кнопка одонтограммы в блоке визита', () => {
  /* Колонка врача с двумя кабинетами — дорожки: визит в первой, второй сосед. */
  const LANES: DashCanvasModel = {
    ...MODEL,
    columns: [column({
      rooms: [{ id: 'r-1', name: 'Cabinet 1' }, { id: 'r-2', name: 'Cabinet 2' }],
      room: 'Cabinet 1, Cabinet 2',
      blocks: [
        appt({ id: 21, room_id: 'r-1', room: 'Cabinet 1', name: 'Ion Popa' }),
        appt({ id: 22, col: 1, room_id: 'r-2', room: 'Cabinet 2', name: 'Ana Rusu' }),
        appt({ id: 23, time: '10:00', top: 1, height: 0.5, room_id: 'r-1', room: 'Cabinet 1',
          name: 'Fara Fisa', pid: null }),
      ],
    })],
  }
  const odo = (id: number) => document.querySelector(`[data-appt="${id}"] .apact`)
  const block = (id: number) => document.querySelector(`[data-appt="${id}"]`) as HTMLElement
  /* jsdom геометрию не считает: «не влез» подставлен — полный вид переполнен,
     сжатый влезает, и блок встаёт в `slim duo`, как короткий визит. */
  const squeezed = () => Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
    configurable: true,
    get(this: HTMLElement) { return this.classList.contains('slim') ? 0 : 100 },
  })
  const unsqueeze = () => { delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight }
  afterEach(() => { document.documentElement.removeAttribute('data-odo') })

  it('по умолчанию есть у визита с пациентом и ведёт в его одонтограмму; без пациента — нет', () => {
    show()
    expect(odo(1)?.getAttribute('href')).toBe('/admin/patient/17/odontograma')
    show(LANES)
    expect(odo(23)).toBeNull()
  })

  it('дорожка двух кабинетов: зуб у визита каждой дорожки, в полном и в сжатом виде', () => {
    show(LANES)
    expect(document.querySelector('.gcol[data-lanes="2"]')).not.toBeNull()
    expect([odo(21), odo(22)].every((a) => a?.getAttribute('href') === '/admin/patient/17/odontograma')).toBe(true)
    cleanup()
    squeezed()
    try {
      show(LANES)
      const a = document.querySelector('[data-appt="21"]') as HTMLElement
      expect(a.className).toBe('gappt slim duo')
      expect(odo(21)).not.toBeNull()
      expect(odo(22)).not.toBeNull()
    } finally {
      unsqueeze()
    }
  })

  it('клиника выключила (`<html data-odo="off">`): кнопки нет ни в обычной колонке, ни в дорожке, ни в сжатом виде', () => {
    document.documentElement.dataset.odo = 'off'
    show()
    expect(document.querySelectorAll('.apact')).toHaveLength(0)
    cleanup()
    show(LANES)
    expect(document.querySelectorAll('.apact')).toHaveLength(0)
    cleanup()
    squeezed()
    try {
      show(LANES)
      expect((document.querySelector('[data-appt="21"]') as HTMLElement).classList.contains('slim')).toBe(true)
      expect(document.querySelectorAll('.apact')).toHaveLength(0)
    } finally {
      unsqueeze()
    }
  })

  it('блок уже кнопки с полями (два визита рядом в узкой дорожке) несёт `thin` — CSS прячет там зуб', () => {
    /* jsdom ширины не знает: подставлена — узкий блок у визита 22, остальные широкие */
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get(this: HTMLElement) { return this.dataset.appt === '22' ? THIN_W - 1 : THIN_W },
    })
    try {
      show(LANES)
      expect((document.querySelector('[data-appt="22"]') as HTMLElement).classList.contains('thin')).toBe(true)
      expect((document.querySelector('[data-appt="21"]') as HTMLElement).classList.contains('thin')).toBe(false)
    } finally {
      delete (HTMLElement.prototype as { clientWidth?: number }).clientWidth
    }
  })

  it('«при наведении»: кнопка в разметке скрытым видом, её место отдано тексту; «всегда» держит место', () => {
    document.documentElement.dataset.odo = 'hover'
    show(LANES)
    expect(odo(21)?.className).toBe('apact on-hov')
    expect(odo(21)?.getAttribute('href')).toBe('/admin/patient/17/odontograma')
    expect(odo(23)).toBeNull()
    expect(block(21).classList.contains('odo-free')).toBe(true)
    cleanup()
    document.documentElement.dataset.odo = 'on'
    show(LANES)
    expect(odo(21)?.className).toBe('apact')
    expect(block(21).classList.contains('odo-free')).toBe(false)
    cleanup()
    document.documentElement.dataset.odo = 'off'
    show(LANES)
    expect(block(21).classList.contains('odo-free')).toBe(true)
  })

  it('нет мыши или есть сенсор — «при наведении» видна всегда и держит место; смена устройства ложится сразу', () => {
    const asked: string[] = []
    const subs = new Set<() => void>()
    let touch = true
    vi.stubGlobal('matchMedia', (q: string) => ({
      get matches() { asked.push(q); return q === '(hover: none), (any-pointer: coarse)' && touch },
      addEventListener: (_: string, f: () => void) => { subs.add(f) },
      removeEventListener: (_: string, f: () => void) => { subs.delete(f) },
    }))
    try {
      document.documentElement.dataset.odo = 'hover'
      show(LANES)
      expect(asked).toContain('(hover: none), (any-pointer: coarse)')
      expect(odo(21)?.className).toBe('apact')
      expect(block(21).classList.contains('odo-free')).toBe(false)
      touch = false
      act(() => { subs.forEach((f) => f()) })
      expect(odo(21)?.className).toBe('apact on-hov')
      expect(block(21).classList.contains('odo-free')).toBe(true)
      cleanup()
      /* выключенную сенсор не возвращает */
      touch = true
      document.documentElement.dataset.odo = 'off'
      show(LANES)
      expect(odo(21)).toBeNull()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('«при наведении» легла бы на лист бланков: место держится, затем кнопка меньше, затем её нет', () => {
    const rect = (left: number, top: number, w: number, h: number) => ({
      left, top, width: w, height: h, right: left + w, bottom: top + h, x: left, y: top, toJSON: () => '',
    })
    const real = HTMLElement.prototype.getBoundingClientRect
    const realSvg = SVGElement.prototype.getBoundingClientRect
    let drawn = rect(90, 30, 16, 16)
    let clear: (c: DOMTokenList) => boolean = () => true
    SVGElement.prototype.getBoundingClientRect = function (this: SVGElement) {
      return this.closest('.apact') ? drawn : rect(0, 0, 0, 0)
    }
    HTMLElement.prototype.getBoundingClientRect = function (this: HTMLElement) {
      if (this.classList.contains('apact')) return rect(80, 20, 36, 36)
      if (this.classList.contains('vf-pen')) return clear(this.closest('.gappt')!.classList) ? rect(60, 0, 16, 16) : rect(70, 10, 16, 16)
      return rect(0, 0, 0, 0)
    }
    const WITH_PEN = { ...LANES, columns: [{ ...LANES.columns[0]!, blocks: [
      appt({ id: 21, room_id: 'r-1', docs: [{ key: 'acord', state: 'none', sign: true }] })] }] } as DashCanvasModel
    const got = (free: (c: DOMTokenList) => boolean, mode = 'hover') => {
      clear = free
      document.documentElement.dataset.odo = mode
      show(WITH_PEN)
      expect(document.querySelector('.vf-pen')).not.toBeNull()
      const c = ['odo-free', 'odo-sm', 'thin'].filter((k) => block(21).classList.contains(k)).join(' ')
      cleanup()
      return c
    }
    try {
      expect(got(() => true)).toBe('odo-free')
      expect(got((c) => !c.contains('odo-free'))).toBe('')
      expect(got((c) => c.contains('odo-sm'))).toBe('odo-sm')
      expect(got(() => false)).toBe('odo-free odo-sm thin')
      /* «всегда» стоит без фона: в счёт рисунок зуба, а не поле кнопки; место и ступень те же */
      expect(got(() => false, 'on')).toBe('')
      drawn = rect(84, 24, 16, 16)
      expect(got(() => false, 'on')).toBe('odo-sm')
      /* не легла, но вплотную под листом */
      drawn = rect(74, 28, 16, 16)
      expect(got(() => false, 'on')).toBe('odo-sm')
      expect(got(() => true, 'on')).toBe('')
    } finally {
      HTMLElement.prototype.getBoundingClientRect = real
      SVGElement.prototype.getBoundingClientRect = realSvg
    }
  })

  it('смена выбора ложится на открытую канву без нового опроса и перемеряет ступени', async () => {
    /* место под зуб освобождается — «не влез» подставлен зависящим от
       атрибута, чтобы проверка видела именно перемер на его смене */
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true,
      get() { return document.documentElement.dataset.odo === 'off' ? 0 : 100 },
    })
    try {
      show(LANES)
      const a = () => document.querySelector('[data-appt="21"]') as HTMLElement
      expect(odo(21)).not.toBeNull()
      expect(a().classList.contains('slim')).toBe(true)
      await act(async () => { document.documentElement.dataset.odo = 'off' })
      expect(odo(21)).toBeNull()
      expect(a().classList.contains('slim')).toBe(false)
      await act(async () => { document.documentElement.dataset.odo = 'hover' })
      expect(odo(21)?.className).toBe('apact on-hov')
      expect(a().classList.contains('odo-free')).toBe(true)
      await act(async () => { document.documentElement.dataset.odo = 'on' })
      expect(odo(21)?.className).toBe('apact')
      expect(a().classList.contains('odo-free')).toBe(false)
    } finally {
      unsqueeze()
    }
  })
})

describe('заливка «După stare»', () => {
  afterEach(() => document.documentElement.removeAttribute('data-fill'))
  const STAGED: DashCanvasModel = {
    ...MODEL,
    columns: [column({
      blocks: [
        appt({ id: 31, fill: 'conf', urgent: true }),
        appt({ id: 32, time: '10:00', top: 1, status: 'done', status_label: 'finalizată', fill: 'fin' }),
      ],
    })],
  }
  const tile = (id: number) => document.querySelector(`[data-appt="${id}"]`) as HTMLElement

  it('по услуге (умолчание и прежний документ) — цвет услуги инлайном, стадии на плитке нет', () => {
    show(STAGED)
    expect(tile(31).hasAttribute('data-fill')).toBe(false)
    expect(tile(31).style.background).toBe('var(--green-soft)')
    expect(tile(31).style.getPropertyValue('--bar')).toBe('var(--green)')
    expect(tile(32).style.background).toBe('var(--line2)')
  })

  it('по стадии — атрибут стадии, цвета услуги инлайном нет; «Urgent» и галочка завершённого остаются', () => {
    document.documentElement.dataset.fill = 'status'
    show(STAGED)
    expect(tile(31).dataset.fill).toBe('conf')
    expect(tile(32).dataset.fill).toBe('fin')
    for (const id of [31, 32]) {
      expect(tile(id).style.background).toBe('')
      expect(tile(id).style.getPropertyValue('--bar')).toBe('')
      expect(tile(id).style.getPropertyValue('--tile')).toBe('')
    }
    expect(tile(31).classList.contains('urg')).toBe(true)
    expect(tile(32).classList.contains('done')).toBe(true)
    expect(tile(32).querySelector('.gck')).not.toBeNull()
  })

  it('смена выбора ложится на открытую канву без нового опроса', async () => {
    show(STAGED)
    await act(async () => { document.documentElement.dataset.fill = 'status' })
    expect(tile(31).dataset.fill).toBe('conf')
    expect(tile(31).style.background).toBe('')
    await act(async () => { document.documentElement.dataset.fill = 'service' })
    expect(tile(31).hasAttribute('data-fill')).toBe(false)
    expect(tile(31).style.background).toBe('var(--green-soft)')
  })

  it('визит без стадии (прежний сервер) и заметка стойки — как по услуге', () => {
    document.documentElement.dataset.fill = 'status'
    show()
    expect(tile(1).hasAttribute('data-fill')).toBe(false)
    expect(tile(1).style.background).toBe('var(--green-soft)')
    expect(document.querySelector('.gappt.gnote')?.hasAttribute('data-fill')).toBe(false)
  })
})

describe('блок визита: статус и слой эффектов для движения', () => {
  it('блок несёт статус записи (по нему играет событие статуса) и слой эффектов; у заметки слоя нет', () => {
    show()
    const waiting = document.querySelector<HTMLElement>('.gappt[data-appt="2"]')!
    expect(waiting.dataset.st).toBe('waiting')
    expect(document.querySelector<HTMLElement>('.gappt[data-appt="1"]')!.dataset.st).toBe('confirmed')
    const fx = waiting.querySelector(':scope > i.gfx')!
    expect(fx.getAttribute('aria-hidden')).toBe('true')
    /* блик — вложенный узел слоя; сам слой — последним, поверх текста */
    expect(fx.children).toHaveLength(1)
    expect(waiting.lastElementChild).toBe(fx)
    expect(document.querySelector('.gappt.gnote .gfx')).toBeNull()
  })

  it('слой эффектов не мешает нажатию: щелчок по блоку открывает карточку, по зубу — нет', () => {
    show()
    const block = document.querySelector<HTMLElement>('.gappt[data-appt="1"]')!
    fireEvent.click(block.querySelector('.gfx')!)
    expect(onCard).toHaveBeenCalledWith(1)
    onCard.mockClear()
    fireEvent.click(block.querySelector('.apact')!)
    expect(onCard).not.toHaveBeenCalled()
  })
})

describe('ряд врачей: потолок, стрелки, полоса, перенос через край', () => {
  /* jsdom ширины не знает: ряд «шириной» AREA, промежутка нет (стилей нет) — колонка ровно AREA / k */
  const AREA = 838
  const doc = (i: number) => column({ key: `k:x${i}`, id: `x${i}`, name: `Dr. Medic${i} Ion`, initials: `M${i}` })
  const strip = column({ key: 'k:off', id: 'off', name: 'Dr. Liber Ana', cells: [false, false, false, false] })
  const many = (n: number, extra: DashColumn[] = []): DashCanvasModel => ({
    ...MODEL, bands: { top: null, bottom: null },
    columns: [strip, ...Array.from({ length: n }, (_, i) => doc(i + 1)), ...extra],
  })
  const wide = (area = AREA) => vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get')
    .mockImplementation(function w(this: HTMLElement) { return this.classList.contains('gscroll') ? area : 0 })
  const showRow = (model: DashCanvasModel, row?: 'dash' | 'day', drag: Drag | null = null) => {
    const el = <DashCanvas model={model} rail={rail} waitTick={NOW} lineTick={NOW} onCard={onCard} onSlot={onSlot}
      onNote={onNote} drag={drag} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop} fresh={new Set()} row={row} />
    const r = render(el)
    return { ...r, again: (m: DashCanvasModel, d: Drag | null = drag) => r.rerender(
      <DashCanvas model={m} rail={rail} waitTick={NOW} lineTick={NOW} onCard={onCard} onSlot={onSlot}
        onNote={onNote} drag={d} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop} fresh={new Set()} row={row} />) }
  }
  const scroller = () => document.querySelector<HTMLElement>('.gscroll')!
  const headRow = () => document.querySelector<HTMLElement>('.ghrow')!
  /* прокрутка «доезжает» сразу и шлёт событие, как браузер после шага */
  const slide = () => {
    const sc = scroller()
    sc.scrollTo = ((o: ScrollToOptions) => {
      sc.scrollLeft = o.left ?? 0
      sc.dispatchEvent(new Event('scroll'))
    }) as typeof sc.scrollTo
  }
  const label = () => document.querySelector('.grow-n')?.textContent
  const firstShown = () => document.querySelector('.gh-doc.arr-l, .gh-doc.arr-r') && document.querySelector('.gh-doc.arr-l .nm a')?.textContent

  afterEach(async () => {
    const { forgetRows } = await import('./docScroll')
    forgetRows()
    vi.useRealTimers()
    document.documentElement.removeAttribute('data-cols')
  })

  it('не работающие сегодня — в конце ряда, остальные — порядком клиники', () => {
    wide(3000)
    showRow(many(3))
    expect(cols().map((c) => (c as HTMLElement).dataset.dk)).toEqual(['x1', 'x2', 'x3', 'off'])
    expect(cards().at(-1)!.classList.contains('strip')).toBe(true)
  })

  it('выбор клиники «Medici în rând» — потолок вместо COLS_MAX, но колонка не уже COL_MIN; меняется без новой модели', async () => {
    const spy = wide(1300)
    document.documentElement.dataset.cols = '3'
    showRow(many(8))
    expect(label()).toBe('Medici 1–3 din 9')
    expect(document.querySelector<HTMLElement>('.gridcard')!.style.getPropertyValue('--colw')).toBe(`${1300 / 3}px`)
    /* шесть влезают на 1300 — больше прежнего потолка */
    await act(async () => { document.documentElement.dataset.cols = '6' })
    expect(label()).toBe('Medici 1–6 din 9')
    await act(async () => { document.documentElement.dataset.cols = 'auto' })
    expect(label()).toBe('Medici 1–5 din 9')
    cleanup()
    /* на 838 шесть не влезают — видно, сколько влезает, сетка не сжимается */
    spy.mockRestore()
    wide()
    document.documentElement.dataset.cols = '6'
    showRow(many(8))
    expect(label()).toBe('Medici 1–4 din 9')
    expect(document.querySelector<HTMLElement>('.gridcard')!.style.getPropertyValue('--colw')).toBe(`${AREA / 4}px`)
  })

  it('все влезают — ни прокрутки, ни стрелок, ни полосы: экран как был', () => {
    wide()
    showRow(many(4))
    expect(document.querySelector('.gridcard')!.classList.contains('rolls')).toBe(false)
    expect(document.querySelector('.grow-arr, .grow-bar')).toBeNull()
  })

  it('не влезают — видно k колонок ширины --colw, стрелка вправо и полоса «Medici 1–4 din 9»', () => {
    wide()
    showRow(many(8))
    const card = document.querySelector<HTMLElement>('.gridcard')!
    expect(card.classList.contains('rolls')).toBe(true)
    expect(card.style.getPropertyValue('--colw')).toBe(`${AREA / 4}px`)
    expect(document.querySelector('.grow-arr.l')).toBeNull()
    expect(document.querySelector('.grow-arr.r')!.getAttribute('title')).toBe('Medicul următor: Medic5')
    expect(label()).toBe('Medici 1–4 din 9')
    expect(document.querySelector('.grow-track')!.getAttribute('aria-valuenow')).toBe('1')
  })

  it('стрелка — ровно одна колонка; шапка едет за телом, бегунок — transform-ом; второе нажатие до конца шага идёт от цели', () => {
    wide()
    showRow(many(8))
    const calls: number[] = []
    const sc = scroller()
    sc.scrollTo = ((o: ScrollToOptions) => { calls.push(o.left ?? 0) }) as typeof sc.scrollTo
    fireEvent.click(document.querySelector('.grow-arr.r')!)
    fireEvent.click(document.querySelector('.grow-arr.r')!)
    expect(calls).toEqual([AREA / 4, 2 * AREA / 4])
    act(() => {
      sc.scrollLeft = 2 * AREA / 4
      sc.dispatchEvent(new Event('scroll'))
    })
    expect(headRow().scrollLeft).toBe(2 * AREA / 4)
    expect(label()).toBe('Medici 3–6 din 9')
    const thumb = document.querySelector<HTMLElement>('.grow-track i')!
    expect(thumb.style.left).toBe('')
    expect(Number(/translateX\(([\d.]+)%\)/.exec(thumb.style.transform)?.[1])).toBeCloseTo(50)
    expect(firstShown()).toBe('Medic3')
    expect(document.querySelector('.gh-doc.arr-r .nm a')!.textContent).toBe('Medic6')
    expect(document.querySelector('.grow-arr.l')!.getAttribute('title')).toBe('Medicul anterior: Medic2')
  })

  /* выходной клиники снимает сетку с экрана: слушатель прокрутки обязан встать на новую, иначе колонки едут без шапки */
  it.each([['выходной → рабочий', false], ['рабочий → выходной → рабочий, врачи те же', true]] as const)(
    '%s: стрелка везёт и шапку, счётчик и ‹ меняются', (_path, opened) => {
      wide()
      const closed: DashCanvasModel = { ...MODEL, empty: true, hours: [], columns: [], bands: { top: null, bottom: null } }
      const day = many(8)
      const r = showRow(opened ? day : closed, 'day')
      if (opened) {
        slide()
        fireEvent.click(document.querySelector('.grow-arr.r')!)
        expect(label()).toBe('Medici 2–5 din 9')
        r.again(closed)
      }
      expect(document.querySelector('.dp-freeday')).not.toBeNull()
      expect(scroller()).toBeNull()
      r.again(day)
      const from = opened ? 1 : 0
      expect(label()).toBe(`Medici ${from + 1}–${from + 4} din 9`)
      slide()
      fireEvent.click(document.querySelector('.grow-arr.r')!)
      expect(scroller().scrollLeft).toBe((from + 1) * AREA / 4)
      expect(headRow().scrollLeft).toBe((from + 1) * AREA / 4)
      expect(label()).toBe(`Medici ${from + 2}–${from + 5} din 9`)
      expect(document.querySelector('.grow-arr.l')).not.toBeNull()
    })

  describe('шапку сдвинул браузер (фокус, поиск по странице)', () => {
    const at = (i: number) => i * AREA / 4
    const link = (i: number) => document.querySelectorAll<HTMLElement>('.ghrow > .gh-doc .nm a')[i]!
    const nudge = (left: number) => {
      headRow().scrollLeft = left
      headRow().dispatchEvent(new Event('scroll'))
    }
    /* плавный шаг едет отдельно от вызова: `calls` — куда послали, `arrive` — ряд доехал */
    const glide = () => {
      const sc = scroller()
      const calls: number[] = []
      sc.scrollTo = ((o: ScrollToOptions) => { calls.push(o.left ?? 0) }) as typeof sc.scrollTo
      return { calls, arrive: () => act(() => { sc.scrollLeft = calls.at(-1)!; sc.dispatchEvent(new Event('scroll')) }) }
    }

    it('фокус на врача за краем: ряд едет на остановку, где он последний, шапка — за рядом, а не за браузером', () => {
      wide()
      showRow(many(8), 'day')
      const g = glide()
      act(() => link(4).focus())
      expect(g.calls).toEqual([at(1)])
      act(() => nudge(at(2) + 40))
      expect(headRow().scrollLeft).toBe(0)
      expect(g.calls).toHaveLength(1)
      g.arrive()
      expect(headRow().scrollLeft).toBe(at(1))
      expect(label()).toBe('Medici 2–5 din 9')
    })

    it('фокус назад, за левый край, — врач встаёт первым; на видимого — ряд стоит', () => {
      wide()
      showRow(many(8), 'day')
      const g = glide()
      act(() => link(6).focus())
      g.arrive()
      expect(label()).toBe('Medici 4–7 din 9')
      act(() => link(4).focus())
      expect(g.calls).toHaveLength(1)
      act(() => link(2).focus())
      g.arrive()
      expect(g.calls).toEqual([at(3), at(2)])
      expect(label()).toBe('Medici 3–6 din 9')
      expect(headRow().scrollLeft).toBe(scroller().scrollLeft)
    })

    it('окно программы потеряло и вернуло фокус — ряд, который тем временем увели, стоит', () => {
      wide()
      showRow(many(8), 'day')
      const g = glide()
      act(() => link(0).focus())
      fireEvent.focusOut(link(0))
      act(() => { scroller().scrollLeft = at(3); scroller().dispatchEvent(new Event('scroll')) })
      fireEvent.focusIn(link(0))
      expect(g.calls).toEqual([])
      /* а настоящий уход и возврат фокуса — ведёт ряд */
      act(() => { link(0).blur(); link(0).focus() })
      expect(g.calls).toEqual([0])
    })

    it('сдвиг без фокуса: шапка сразу возвращается к колонкам, ряд едет в ту же сторону; свой сдвиг петли не даёт', () => {
      wide()
      showRow(many(8), 'day')
      const g = glide()
      act(() => nudge(at(1) + 30))
      expect(headRow().scrollLeft).toBe(0)
      expect(g.calls).toEqual([at(2)])
      g.arrive()
      act(() => { headRow().dispatchEvent(new Event('scroll')) })
      expect(g.calls).toHaveLength(1)
      act(() => nudge(at(1) + 30))
      g.arrive()
      expect(g.calls).toEqual([at(2), at(1)])
      expect(headRow().scrollLeft).toBe(at(1))
    })
  })

  it('полоса неработающего правее последнего экрана — ещё одна остановка: стрелка доводит до конца ряда', () => {
    wide()
    /* ширина содержимого: 8 колонок по AREA / 4 и полоса 36 */
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function w(this: HTMLElement) {
      return this.classList.contains('gscroll') ? 8 * AREA / 4 + 36 : 0
    })
    showRow(many(8))
    slide()
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'PageDown' }) })
    expect(label()).toBe('Medici 5–8 din 9')
    expect(document.querySelector('.grow-arr.r')!.getAttribute('title')).toBe('Medicul următor: Liber')
    act(() => { fireEvent.click(document.querySelector('.grow-arr.r')!) })
    expect(scroller().scrollLeft).toBe(4 * AREA / 4 + 36)
    expect(label()).toBe('Medici 5–9 din 9')
    expect(document.querySelector('.grow-arr.r')).toBeNull()
    expect(document.querySelector('.grow-arr.l')!.getAttribute('title')).toBe('Medicul anterior: Medic5')
    expect(document.querySelector('.grow-track')!.getAttribute('aria-valuenow')).toBe('6')
  })

  describe('конец ряда за несколькими полосами неработающих', () => {
    const W = AREA / 4
    /* полоса 36 px и промежуток 6: в jsdom промежутка нет, он — в ширине полосы */
    const STRIP = 42
    const off = (i: number) => column({ key: `k:off${i}`, id: `off${i}`, name: `Dr. Liber${i} Ana`, cells: [false, false, false, false] })
    /* `n` работающих и `s` полос; ряд доведён стрелками до конца */
    const toEnd = (n: number, s: number, slot: HTMLElement | null = null, swap: DashColumn | null = null) => {
      wide()
      vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function w(this: HTMLElement) {
        return this.classList.contains('gscroll') ? n * W + s * STRIP : 0
      })
      vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function w(this: HTMLElement) {
        return this.classList.contains('strip') ? STRIP : 0
      })
      const model = many(n, Array.from({ length: s - 1 }, (_, i) => off(i)))
      const el = <DashCanvas rail={rail} waitTick={NOW}
        model={{ ...model, columns: model.columns.map((x) => (x.id === swap?.id ? swap! : x)) }}
        lineTick={NOW} onCard={onCard} onSlot={onSlot} onNote={onNote} drag={null} hover="" onDrag={onDrag} onHover={onHover}
        onDrop={onDrop} fresh={new Set()} row="dash" rowSlot={slot} />
      render(el)
      slide()
      for (let i = 0; i < 20 && document.querySelector('.grow-arr.r'); i++) {
        act(() => { fireEvent.click(document.querySelector('.grow-arr.r')!) })
      }
      expect(scroller().scrollLeft).toBe((n - 4) * W + s * STRIP)
    }
    const slotOf = () => {
      const slot = document.body.appendChild(document.createElement('div'))
      slot.className = 'drow-slot'
      return slot
    }
    afterEach(() => { document.querySelectorAll('.drow-slot').forEach((s) => s.remove()) })

    it('врача, ушедшего за левый край, не называют ни подпись, ни рамка лиц, ни слова «pe ecran»', () => {
      const slot = slotOf()
      toEnd(7, 5, slot)
      expect(label()).toBe('Medici 5–12 din 12')
      expect(firstShown()).toBe('Medic5')
      const row = slot.querySelector<HTMLElement>('.drow-faces')!
      expect([row.style.getPropertyValue('--fr'), row.style.getPropertyValue('--k')]).toEqual(['4', '3'])
      expect(Array.from(slot.querySelectorAll('.drow-av')).map((f) => f.getAttribute('aria-label')!.endsWith(' · pe ecran')))
        .toEqual([false, false, false, false, true, true, true, false, false, false, false, false])
    })

    it('край колонки — мерка та же, что между остановками: видна меньше половины — врача нет', () => {
      toEnd(7, 2)
      expect(label()).toBe('Medici 4–9 din 9')
      cleanup()
      toEnd(7, 3)
      expect(label()).toBe('Medici 5–10 din 10')
    })

    it('шаг назад и память — прежние: последний экран работающих целиком', () => {
      toEnd(7, 5)
      expect(document.querySelector('.grow-arr.l')!.getAttribute('title')).toBe('Medicul anterior: Medic4')
      act(() => { fireEvent.click(document.querySelector('.grow-arr.l')!) })
      expect(scroller().scrollLeft).toBe(3 * W)
      expect(label()).toBe('Medici 4–7 din 12')
      cleanup()
      toEnd(7, 5)
      cleanup()
      wide()
      showRow(many(7), 'dash')
      expect(scroller().scrollLeft).toBe(3 * W)
    })

    describe('щелчок по метке «+N min» врача, урезанного у конца ряда', () => {
      const late = column({ key: 'k:x4', id: 'x4', name: 'Dr. Medic4 Ion', initials: 'M4', blocks: [
        appt({ id: 41, time: '10:45', min: 645, dur: 30, status: 'arrived', pid: 17 }),
        appt({ id: 42, time: '11:45', min: 705, dur: 30, status: 'confirmed', pid: 18, name: 'Ana Rusu' })] })
      const mark = () => document.querySelector<HTMLElement>('.ghrow .dc-late')!
      /* как браузер: нажатие, фокус в той же задаче, а щелчок — только если элемент не уехал из-под мыши */
      const mouse = (el: HTMLElement) => {
        const was = scroller().scrollLeft
        fireEvent.mouseDown(el)
        act(() => el.focus())
        const stays = scroller().scrollLeft === was
        fireEvent.mouseUp(stays ? el : el.closest('.gh-doc')!)
        fireEvent.click(stays ? el : el.closest('.gh-doc')!)
      }
      const open = () => document.querySelector('dialog.dp-late') !== null
      const cut = () => {
        toEnd(7, 1, null, late)
        expect(scroller().scrollLeft).toBe(3 * W + STRIP)
      }

      it.each([['с анимацией', false], ['без анимации', true]])('окно открывается с первого щелчка, ряд стоит (%s)', (_, still) => {
        vi.stubGlobal('matchMedia', () => ({ matches: still, addEventListener: () => {}, removeEventListener: () => {} }))
        cut()
        mouse(mark())
        expect(open()).toBe(true)
        expect(scroller().scrollLeft).toBe(3 * W + STRIP)
        vi.unstubAllGlobals()
      })

      it('после щелчка фокус с клавиатуры и возврат из окна ряд по-прежнему ведут', async () => {
        cut()
        mouse(mark())
        await act(async () => { await new Promise((r) => setTimeout(r)) })
        /* окно закрыто: браузер возвращает фокус метке сам, без нажатия по шапке */
        act(() => { mark().blur(); mark().focus() })
        expect(scroller().scrollLeft).toBe(3 * W)
      })

      it('нажатие по уже сфокусированной метке не отнимает ход у следующего Tab', async () => {
        cut()
        mouse(mark())
        fireEvent.mouseDown(mark())
        fireEvent.mouseUp(mark())
        await act(async () => { await new Promise((r) => setTimeout(r)) })
        act(() => document.querySelectorAll<HTMLElement>('.ghrow > .gh-doc .nm a')[2]!.focus())
        expect(scroller().scrollLeft).toBe(2 * W)
      })
    })

    it('на экране одни полосы — подпись с первой видимой, рамки лиц нет', () => {
      const slot = slotOf()
      toEnd(5, 22, slot)
      /* 22 полосы по 42 шире ряда 838: две первые — за левым краем */
      expect(label()).toBe('Medici 8–27 din 27')
      expect(slot.querySelector<HTMLElement>('.drow-frame')!.hidden).toBe(true)
    })
  })

  it('у конца ряда — последний экран с полосой неработающего, правой стрелки нет', () => {
    wide()
    showRow(many(8))
    slide()
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'End' }) })
    expect(scroller().scrollLeft).toBe(4 * AREA / 4)
    expect(label()).toBe('Medici 5–9 din 9')
    expect(document.querySelector('.grow-arr.r')).toBeNull()
  })

  it('полоса: стрелки клавиатуры, Home и щелчок ставят первым нужного врача', () => {
    wide()
    showRow(many(8))
    slide()
    const track = document.querySelector<HTMLElement>('.grow-track')!
    act(() => { fireEvent.keyDown(track, { key: 'ArrowRight' }) })
    expect(label()).toBe('Medici 2–5 din 9')
    act(() => { fireEvent.keyDown(track, { key: 'Home' }) })
    expect(label()).toBe('Medici 1–4 din 9')
    vi.spyOn(track, 'getBoundingClientRect').mockReturnValue(
      { left: 0, right: 400, width: 400, top: 0, bottom: 14, height: 14, x: 0, y: 0, toJSON: () => ({}) } as DOMRect)
    act(() => { fireEvent.pointerDown(track, { clientX: 400, pointerId: 1 }) })
    expect(label()).toBe('Medici 5–9 din 9')
  })

  it('позиция — ключ врача: новый врач в начале ряда не сдвигает первого; пропавший из дня — с первого', () => {
    wide()
    const { again } = showRow(many(8), 'day')
    slide()
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'ArrowRight' }) })
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'ArrowRight' }) })
    expect(firstShown()).toBe('Medic3')
    const fresh = many(8)
    again({ ...fresh, columns: [column({ key: 'k:x0', id: 'x0', name: 'Dr. Medic0 Ion' }), ...fresh.columns] })
    expect(firstShown()).toBe('Medic3')
    expect(scroller().scrollLeft).toBe(3 * AREA / 4)
    again({ ...fresh, columns: fresh.columns.filter((c) => c.key !== 'k:x3') })
    expect(scroller().scrollLeft).toBe(0)
    expect(label()).toBe('Medici 1–4 din 8')
  })

  it('опрос канала без перемен ряда не трогает: позиция ставится только при смене врачей или ширины', () => {
    wide()
    const { again } = showRow(many(8))
    slide()
    act(() => { fireEvent.click(document.querySelector('.grow-arr.r')!) })
    again(many(8))
    expect(scroller().scrollLeft).toBe(AREA / 4)
    expect(label()).toBe('Medici 2–5 din 9')
  })

  it('«Programări» помнит позицию между днями и экранами; главная — только до конца дня клиники', () => {
    wide()
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 19, 18, 0))
    const day = showRow(many(8), 'day')
    slide()
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'ArrowRight' }) })
    day.unmount()
    const dash = showRow(many(8), 'dash')
    slide()
    expect(label()).toBe('Medici 1–4 din 9')
    act(() => { fireEvent.keyDown(document.querySelector('.grow-track')!, { key: 'End' }) })
    dash.unmount()
    showRow(many(8), 'day')
    expect(label()).toBe('Medici 2–5 din 9')
    cleanup()
    showRow(many(8), 'dash')
    expect(label()).toBe('Medici 5–9 din 9')
    cleanup()
    vi.setSystemTime(new Date(2026, 11, 20, 8, 0))
    showRow(many(8), 'dash')
    expect(label()).toBe('Medici 1–4 din 9')
  })

  it('перенос через край: край — только с визитом в руке; полсекунды над ним — шаг, и дальше, пока визит там', () => {
    wide()
    vi.useFakeTimers()
    const { again } = showRow(many(8))
    slide()
    expect(document.querySelector('.grow-edge')).toBeNull()
    again(many(8), DRAG)
    expect(document.querySelector('.grow-edge.l')).toBeNull()
    const edge = document.querySelector<HTMLElement>('.grow-edge.r')!
    expect(edge.textContent).toBe('Medic5')
    expect(scroller().classList.contains('held')).toBe(true)
    fireEvent.dragEnter(edge)
    act(() => { vi.advanceTimersByTime(499) })
    expect(scroller().scrollLeft).toBe(0)
    act(() => { vi.advanceTimersByTime(1) })
    expect(label()).toBe('Medici 2–5 din 9')
    act(() => { vi.advanceTimersByTime(500) })
    expect(label()).toBe('Medici 3–6 din 9')
    fireEvent.dragLeave(document.querySelector('.grow-edge.r')!)
    act(() => { vi.advanceTimersByTime(2000) })
    expect(label()).toBe('Medici 3–6 din 9')
    expect(document.querySelector('.grow-edge.l')!.textContent).toBe('Medic2')
  })

  describe('ряд лиц в шапке главной (DocRow)', () => {
    const withSlot = (model: DashCanvasModel) => {
      const slot = document.body.appendChild(document.createElement('div'))
      slot.className = 'drow-slot'
      render(<DashCanvas model={model} rail={rail} waitTick={NOW} lineTick={NOW} onCard={onCard} onSlot={onSlot}
        onNote={onNote} drag={null} hover="" onDrag={onDrag} onHover={onHover} onDrop={onDrop} fresh={new Set()}
        row="dash" rowSlot={slot} />)
      return slot
    }
    const faces = (slot: HTMLElement) => Array.from(slot.querySelectorAll<HTMLElement>('.drow-av'))
    afterEach(() => { document.querySelectorAll('.drow-slot').forEach((s) => s.remove()) })

    it('ряд прокручивается — лица в слоте шапки: работающие, потом выходной; все влезают — ряда нет', () => {
      wide()
      const slot = withSlot(many(8))
      expect(faces(slot).map((f) => f.textContent)).toEqual(['M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8', 'DI'])
      expect(faces(slot).at(-1)!.classList.contains('off')).toBe(true)
      expect(slot.querySelector<HTMLElement>('.drow-faces')!.style.getPropertyValue('--k')).toBe('4')
      cleanup()
      const slot2 = withSlot(many(4))
      expect(slot2.querySelector('.drow')).toBeNull()
    })

    it('щелчок по лицу за краем — ряд встаёт так, что врач последний видимый; колонка и шапка горят секунду', () => {
      wide()
      vi.useFakeTimers()
      const slot = withSlot(many(8))
      slide()
      act(() => { fireEvent.click(faces(slot)[6]!) })
      expect(label()).toBe('Medici 4–7 din 9')
      expect(slot.querySelector<HTMLElement>('.drow-faces')!.style.getPropertyValue('--fr')).toBe('3')
      /* шапка — по имени, колонка — по ключу врача */
      const lit = () => Array.from(document.querySelectorAll<HTMLElement>('.lit'))
        .map((e) => e.dataset.dk ?? e.querySelector('.nm a')?.textContent)
      expect(lit()).toEqual(['Medic7', 'x7'])
      act(() => { vi.advanceTimersByTime(999) })
      expect(lit()).toHaveLength(2)
      /* второй щелчок до конца секунды — новая секунда другому врачу, прежний гаснет сразу */
      act(() => { fireEvent.click(faces(slot)[0]!) })
      expect(lit()).toEqual(['Medic1', 'x1'])
      act(() => { vi.advanceTimersByTime(999) })
      expect(lit()).toHaveLength(2)
      act(() => { vi.advanceTimersByTime(1) })
      expect(lit()).toEqual([])
      expect(label()).toBe('Medici 1–4 din 9')
    })

    it('выходной в ряду — конец ряда; его полоса тоже горит', () => {
      wide()
      vi.useFakeTimers()
      const slot = withSlot(many(8))
      slide()
      act(() => { fireEvent.click(faces(slot).at(-1)!) })
      expect(label()).toBe('Medici 5–9 din 9')
      expect(document.querySelector('.gcol.strip')!.classList.contains('lit')).toBe(true)
    })
  })
})

describe('визит с телефона сотрудника', () => {
  const one = (over: Parameters<typeof appt>[0]) => {
    show({ ...MODEL, columns: [column({ blocks: [appt(over)] })] })
    return document.querySelector('.gappt') as HTMLElement
  }
  const tel = { by: 'Ana', at: `${clinicNow('', new Date()).day}T07:05` }

  it('значок у имени, подсказка говорит кто и когда; контур — атрибутом, не классом', () => {
    const el = one({ tel })
    expect(el.querySelector('b .g-tel')?.getAttribute('aria-label')).toBe('Scrisă de pe telefon: Ana, azi, 07:05')
    expect(el.title).toContain('Scrisă de pe telefon: Ana, azi, 07:05')
    expect(el.hasAttribute('data-tel')).toBe(true)
    expect(el.className).not.toContain('tel')
  })

  it('пришедший пациент контура не держит, значок остаётся; у визита стойки ничего нет', () => {
    const el = one({ tel, status: 'waiting' })
    expect([el.hasAttribute('data-tel'), !!el.querySelector('.g-tel')]).toEqual([false, true])
    cleanup()
    const desk = one({})
    expect([desk.hasAttribute('data-tel'), !!desk.querySelector('.g-tel')]).toEqual([false, false])
  })
})
