import { useEffect, useRef } from 'react'
import { beforeFull } from '../../app/full'
import { AppLink } from '../../components/AppLink'
import { noteOrigin } from '../../components/dialog'
import { useFlip } from '../../utils/flip'
import { Icon, iconName } from '../../components/Icon'
import { CELL_MIN, GRID_ZOOMS, clinicNow, clinicTz, nowlineRows, useCardView, useFitAppts, useFitGrid, useOdoButton,
  useGridZoom, waitLabel, type OdoMode } from './dashFx'
import type { DashAppt, DashBlock, DashCanvasModel, DashColumn } from './dash'
import { CALL_WORDS } from './desk'
import type { VisitDoc, VisitFacts } from './day'
import { DocPen, FactCols, FactStrip } from './FactCols'
import { settleTile, useTileFx } from './tileFx'
import { freeSpans, hourLabel, spanAt, startIn, type FreeSpan } from './slot'
import { freeFrom, freeStart } from './free'
import { roomChip, splitName } from './docHead'
import { cellAtY, CONTROL, dragOf, dropMinute, endOf, hasControl, hhmm, laneEdges, lanesOf, mainLanes, roomTag, type CellRect,
  type Drag, type Occupies, type Room, type Target } from './move'

/* Канва панели дня. Тащится любой блок с `movable` сервера: одни визиты отняли бы перенос блокировки обеда.
   Классы `.gridbody`, `.gcol`, `.gcell`, `.gappt`, `.nowline` держат перенос, пересчёт высоты и стенды. */

const T = {
  early: 'Vrea mai devreme',
  empty: 'Zi liberă — clinica este închisă',
  closed: 'Închis',
  outside: 'în afara listei',
  off: 'inactiv',
  offHours: 'Nelucrător',
  full: 'complet',
  free: 'liber',
  freeNow: 'liber acum',
  offToday: 'nu lucrează azi',
  offDay: 'nu lucrează',
  one: 'programare',
  many: 'programări',
  minutes: 'minute de lucru',
  comment: 'Comentariu',
  book: 'Programează',
  at: 'la',
  urgent: 'Urgent',
  odo: 'Deschide odontograma',
  noAppts: 'Nicio programare în această zi',
  room: 'Cabinetul',
  control: 'Control',
  main: 'Principal',
  rooms: 'Cabinetele',
  zoom: 'Scara grilei',
  zoomIn: 'Mărește grila',
  zoomOut: 'Micșorează grila',
  noApptsHint: 'Alege un interval liber din calendar pentru a programa un pacient.',
} as const

/** Значок статуса — тот же словарь, что печатает сервер (`_STATUS_ICON`). */
const STATUS_ICON: Record<string, string> = {
  confirmed: 'clock', waiting: 'hourglass', arrived: 'checkin',
  done: 'check', noshow: 'ban',
}

interface Props {
  model: DashCanvasModel
  /** Рельс: `fitGrid` тянет сетку до низа его СОДЕРЖИМОГО. */
  rail: React.RefObject<HTMLDivElement | null>
  /** Метка времени для минут ожидания; меняется раз в минуту. */
  waitTick: number
  /** Метка времени для линии «сейчас»; меняется раз в 30 с. */
  lineTick: number
  /** Открыть карточку визита; у заметки карточки нет (`_collect_cards` её пропускает) — диалог у неё свой. */
  onCard: (id: number) => void
  /** Правая кнопка по визиту: меню исходов у курсора (окно: clientX/Y). */
  onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
  /** Открыть заметку стойки: полный текст и её единственная кнопка. */
  onNote: (id: number) => void
  /** Открыть пустой час: врач, его имя, «HH:00», минута щелчка (по делению
   *  масштаба) и кабинет дорожки — у врача с несколькими кабинетами. */
  onSlot: (dk: string, name: string, hour: string, minute: number, room?: string) => void
  /** Начало броска: `null` — бросок кончился. */
  drag: Drag | null
  /** Куда встанет визит, если бросить сейчас: «колонка|минута от полуночи|дорожка». */
  hover: string
  onDrag: (d: Drag | null) => void
  onHover: (key: string) => void
  onDrop: (t: Target) => void
  /** Что приехало прямо сейчас: этим блокам ставится `fresh`. */
  fresh: ReadonlySet<number>
  /** У кого сменился статус в последнем конверте — `moved`; экран без живого канала его не передаёт. */
  moved?: ReadonlySet<number> | undefined
  /** Кто только что ответил «Vin» ссылкой (Premium): на блоке на миг встаёт галочка. Пометка —
   *  из разницы двух конвертов, как `moved` (`fresh.ts › vinOf`). */
  vin?: ReadonlySet<number> | undefined
  /** Факты визита по id — только у дня ОДНОГО врача (колонки справа от имени); нет — блок как на главной. */
  facts?: Record<string, VisitFacts> | undefined
  /** Слово карточки «записей нет», когда показаны не все врачи дня. */
  emptyWord?: string | undefined
  /** Сменилось — раскладка вокруг сетки другая («Ecran complet»): час подгоняется заново. */
  refit?: unknown
}

const p2 = (n: number) => String(n).padStart(2, '0')

/** Пустая пометка — одна ссылка: новый `Set` на каждый рендер перезапускал бы
 *  перемер ступеней блоков. */
const NO_MARKS: ReadonlySet<number> = new Set()

/** Доля сетки посреди окна; вне сетки — `null`. */
function midOf(el: HTMLElement | null): number | null {
  const r = el?.getBoundingClientRect()
  const mid = r && r.height > 0 ? (window.innerHeight / 2 - r.top) / r.height : -1
  return mid >= 0 && mid <= 1 ? mid : null
}

export function DashCanvas({ model, rail, waitTick, lineTick, onCard, onCardMenu, onSlot, onNote,
  drag, hover, onDrag, onHover, onDrop, fresh, moved = NO_MARKS, vin = NO_MARKS, facts, emptyWord, refit }: Props) {
  const body = useRef<HTMLDivElement | null>(null)
  /* перемер — по тику, только пока ожидающие есть: «așteaptă N min» вписывается после замера;
     без них тик гонял бы мутации DOM вхолостую на неизменном дне */
  const waits = model.columns.some(
    (c) => c.blocks.some((b) => b.kind === 'appt' && b.wait_since))
  const view = useCardView()
  const odo = useOdoButton()
  const [zoom, setZoom] = useGridZoom()
  const scale = GRID_ZOOMS[zoom] ?? GRID_ZOOMS[0]
  const keep = useRef<number | null>(null)
  useFitGrid(body, rail, model.hours.length, scale.cell, keep, refit)
  /* смена режима: час посреди окна запоминается до перекладки и остаётся посреди окна после */
  useEffect(() => beforeFull(() => { keep.current = midOf(body.current) }), [])
  /* `fresh`, `moved` и `vin` меняют className блока без новой модели — и стёрли бы ступени; после `refit` колонки
     другой ширины — ступени тоже */
  useFitAppts(body, waits ? waitTick : 0, model, view, fresh, moved, zoom, vin, odo, refit)
  /* блок, сменивший место, доезжает сдвигом: только transform, ступень сжатия не трогает */
  useFlip(body, model, '.gappt', '--dur', settleTile)
  /* отклик блоков на курсор и перенос, очередь появления на открытии дня */
  useTileFx(body, model.empty ? '' : model.date)

  if (model.empty) {
    return (
      <div className="gridcard dp-freeday">{T.empty}</div>
    )
  }

  const at = clinicNow(clinicTz(), new Date(lineTick))
  const hourList = model.hours.map((h) => h.h)
  const rows = nowlineRows(hourList, model.date, at)
  const today = at.day === model.date
  const from = freeStart(model.date, at)
  /* Пустой день — ни одного ВИЗИТА (заметка стойки днём не считается);
     карточка лежит поверх сетки без событий мыши, ячейки под ней кликабельны. */
  const noAppts = !model.columns.some((c) => c.blocks.some((b) => b.kind === 'appt'))
  const pickZoom = (z: number) => {
    keep.current = midOf(body.current)
    setZoom(z)
  }
  /* подпись :05 легла бы на подпись самого часа — её деление остаётся линией */
  const marks: number[] = []
  for (let m = scale.marks; scale.marks && m < 60; m += scale.marks) if (m > 5) marks.push(m)
  const [dropDk, dropAt, dropLane] = drag && hover ? hover.split('|') : []

  return (
    <div className="gridcard">
      {/* `.gridcard` — overflow:clip, не hidden: иначе липкая шапка прилипала бы к карточке, а не к окну */}
      <div className={`gridhead${model.tight ? ' tight' : ''}`}>
        <div className="gh-time">
          <div className="gzoom" role="group" aria-label={T.zoom}>
            <button type="button" aria-label={T.zoomOut} title={T.zoomOut}
              disabled={zoom === 0} onClick={() => pickZoom(zoom - 1)}><Icon name="minus" /></button>
            <button type="button" aria-label={T.zoomIn} title={T.zoomIn}
              disabled={zoom === GRID_ZOOMS.length - 1} onClick={() => pickZoom(zoom + 1)}><Icon name="plus" /></button>
          </div>
        </div>
        {model.columns.map((col) => (
          <DocCard key={col.key} col={col} date={model.date} hours={hourList} from={from} today={today} />
        ))}
      </div>
      <Band band={model.bands.top} side="gb-top" />
      <div className="gridbody" data-day={model.date} data-zoom={zoom} ref={body}>
        <div className="gcol-time">
          {model.hours.map((h) => (
            <div key={h.h} className={h.now ? 'nowh' : undefined}>{h.label}
              {marks.map((m) => (
                <i key={m} className={m % 15 ? 'gm5' : undefined}
                  style={{ top: `${(m / 60) * 100}%` }}>:{p2(m)}</i>
              ))}
            </div>
          ))}
        </div>
        {model.columns.map((col) => {
          if (isStrip(col)) {
            const { last, first } = splitName(col.name)
            return (
              <div key={col.key} className="gcol strip" aria-hidden="true" {...(col.id ? { 'data-dk': col.id } : {})}>
                <span className="gc-strip">{`${last} ${first}`.trim()} · {today ? T.offToday : T.offDay}</span>
              </div>
            )
          }
          /* у врача с несколькими кабинетами свободное, щелчок и бросок считаются внутри дорожки */
          const rooms = col.rooms ?? NO_ROOMS
          const n = rooms.length > 1 ? rooms.length : 1
          /* у врача с дорожкой Control дорожки неравные: края — доли ширины колонки */
          const ctl = hasControl(rooms)
          const mains = mainLanes(rooms).length
          const edges = laneEdges(rooms)
          const realBy = lanesOf(col.blocks, rooms)
          const seenBy = lanesOf(drawn(col.blocks), rooms)
          /* щелчок по занятой основной дорожке ищет свободную среди ОСНОВНЫХ: в Control
             запись попадает только щелчком по самой полосе Control */
          const mainIdx = rooms.map((r, i) => (r.control ? -1 : i)).filter((i) => i >= 0)
          return (
          <div key={col.key} className="gcol" {...(col.id ? { 'data-dk': col.id } : {})}
            {...(n > 1 ? { 'data-lanes': n } : {})}
            {...(ctl ? { 'data-ctl': '' } : {})}
            {...(drag && col.id ? dropZone(col.id, drag.grab ?? 0, scale.snap, rooms, onHover, onDrop) : {})}>
            {ctl && <LaneLines edges={edges} rooms={rooms} />}
            {col.cells.map((open, i) => {
              /* закрытая — без `data-h` (куда не записать, туда не перенести): признак один на класс, data-h и
                 нажатие, иначе ячейка выглядит открытой и молчит; у сироты врача нет — `cells` пусты и у сервера */
              const h = model.hours[i]!.h
              const dk = open ? col.id : null
              if (!dk) {
                /* подпись «Nelucrător» — на ПЕРВОЙ ячейке закрытого ряда, а не
                   на каждой: ряд читается одним куском; у сироты ряда нет */
                const first = !col.orphan && (i === 0 || col.cells[i - 1] === true)
                return (
                  <div key={h} className="gcell off" aria-hidden="true">
                    {first && <span className="gc-off">{T.offHours}</span>}
                  </div>
                )
              }
              const hh = hourLabel(h)
              /* «+ Programare» — только на свободном отрезке часа. Подсказка меряет
                 отрезки по НАРИСОВАННЫМ блокам (короткий дотянут ниже своей длины), а
                 «занят ли час» и минута записи — по настоящим минутам. */
              const real = realBy.map((lane) => freeSpans(lane, h))
              const seen = seenBy.map((lane) => freeSpans(lane, h))
              const li = seen.findIndex((s) => s.length > 0)
              const first = li >= 0 ? seen[li]![0] : undefined
              const low = first ? thin(first, scale.cell || CELL_MIN) : ''
              return (
                <button key={h} type="button" data-h={h} data-hh={hh}
                  data-free={!first ? 'none' : n === 1 && first.to - first.from === 60 ? 'all' : 'part'}
                  {...(low ? { 'data-thin': low } : {})}
                  className="gcell" style={first ? spanVars(first, li, edges) : undefined}
                  aria-label={`${T.book} ${col.name} ${T.at} ${hh}`}
                  disabled={real.every((s) => !s.length)}
                  onMouseMove={n > 1 || (seen[0]?.length ?? 0) > 1
                    ? (e) => aim(e.currentTarget, e.clientX, e.clientY, seen, edges) : undefined}
                  onClick={(e) => {
                    const at = e.detail ? minuteIn(e.currentTarget, e.clientY) : null
                    /* дорожка под щелчком; в занятой и с клавиатуры — первая свободная */
                    let lane = e.detail && n > 1 ? laneIn(e.currentTarget, e.clientX, edges) : -1
                    if (ctl) {
                      if (lane < 0 || (!rooms[lane]?.control && !real[lane]?.length)) {
                        lane = mainIdx.find((i) => (real[i]?.length ?? 0) > 0) ?? mainIdx[0] ?? 0
                      }
                    } else if (lane < 0 || !real[lane]?.length) lane = real.findIndex((s) => s.length > 0)
                    /* основная дорожка врача с Control занята весь час — окно всё равно
                       открывается: оно скажет «nu are început liber» и предложит Control */
                    const busyMain = ctl && !rooms[lane]?.control
                    const m = startIn(real[lane] ?? [], at, scale.snap)
                      ?? (busyMain ? Math.floor((at ?? 0) / scale.snap) * scale.snap : null)
                    if (m === null) return
                    noteOrigin(e.currentTarget)
                    if (n > 1) onSlot(dk, col.name, hh, m, rooms[lane]?.id)
                    else onSlot(dk, col.name, hh, m)
                  }} />
              )
            })}
            {dropDk === col.id && dropAt && model.base_min !== null && drag && (
              <div className="gdrop" data-at={hhmm(Number(dropAt))} style={{
                top: `calc(${(Number(dropAt) - model.base_min) / 60}*var(--cell))`,
                height: `calc(${drag.dur / 60}*var(--cell))`,
                ...(n > 1 && dropLane ? laneBox(Number(dropLane), edges) : {}),
              }} />
            )}
            {col.blocks.map((b) => (
              <Block key={b.id} block={b} waitTick={waitTick} dk={col.id ?? ''}
                {...(ctl ? { edges } : {})}
                onCard={onCard} onCardMenu={onCardMenu} onNote={onNote} onDrag={onDrag}
                fresh={fresh.has(b.id)} moved={moved.has(b.id)} vin={vin.has(b.id)} lanes={mains > 1} odo={odo}
                /* полоса Control места у основной дорожки не отнимает: факты — пока основная одна; лист
                   бланков едет в блоке — у любой дорожки и на любой сетке */
                facts={mains > 1 || (b.kind === 'appt' && b.room_id === CONTROL) ? undefined : facts?.[String(b.id)]}
                docs={b.kind === 'appt' ? b.docs : undefined} date={model.date} />
            ))}
          </div>
          )
        })}
        {/* линии «сейчас» нет в модели (отпечаток канала); время — атрибутом: стенд считает мутации `.nowline`
            отдельно, а текст вложенного узла лёг бы в «мигание» */}
        {rows !== null
          && <div className="nowline" data-now={`${p2(at.hh)}:${p2(at.mm)}`}
            style={{ top: `calc(${rows}*var(--cell))` }} />}
        {noAppts && (
          <div className="dp-empty-day" aria-hidden="true">
            <div><b>{emptyWord ?? T.noAppts}</b><span>{T.noApptsHint}</span></div>
          </div>
        )}
      </div>
      <Band band={model.bands.bottom} side="gb-bot" />
    </div>
  )
}

/** Блоки колонки с длиной, какой они НАРИСОВАНЫ: короткий визит дотянут ниже
 *  своих минут, и ячейка под хвостом щелчка не получит. */
function drawn(blocks: DashBlock[]): Occupies[] {
  return blocks.map((b) => ({
    id: b.id, min: b.min, busy: b.busy,
    dur: Math.max(b.dur || 60, Math.round(b.height * 60)),
    ...(b.kind === 'appt' && b.room_id !== undefined ? { room_id: b.room_id } : {}),
  }))
}

const NO_ROOMS: readonly Room[] = []

function spanVars(s: FreeSpan, lane: number, edges: number[]): React.CSSProperties {
  return { '--ft': s.from / 60, '--fb': 1 - s.to / 60,
    '--fl': edges[lane] ?? 0, '--fr': 1 - (edges[lane + 1] ?? 1) } as React.CSSProperties
}

/** Дорожка под координатой по краям `edges` (у Control дорожки неравные). */
function laneIn(el: HTMLElement, x: number, edges: number[]): number {
  const r = el.getBoundingClientRect()
  const n = edges.length - 1
  if (r.width <= 0) return -1
  const f = (x - r.left) / r.width
  const i = edges.findIndex((e, k) => k > 0 && f < e) - 1
  return Math.max(0, Math.min(n - 1, i < 0 ? n - 1 : i))
}

function laneBox(lane: number, edges: number[]): React.CSSProperties {
  const n = edges.length - 1
  const a = edges[lane] ?? 0
  const w = (edges[lane + 1] ?? 1) - a
  /* равные дорожки — прежняя запись (её читают проверки), неравные — долями */
  if (Math.abs(w - 1 / n) < 1e-9 && Math.abs(a - lane / n) < 1e-9) {
    return { left: `calc(${lane}*(100% - 8px)/${n} + 4px)`, right: 'auto',
      width: `calc((100% - 8px)/${n} - 2px)` }
  }
  return { left: `calc(${a}*(100% - 8px) + 4px)`, right: 'auto',
    width: `calc(${w}*(100% - 8px) - 2px)` }
}

/** Линии между дорожками и подложка полосы Control (у колонки с Control). */
function LaneLines({ edges, rooms }: { edges: number[]; rooms: readonly Room[] }) {
  return (
    <>
      {rooms.map((r, i) => (r.control
        ? <i key={r.id} className="gctl-bg" aria-hidden="true"
            style={{ left: `${(edges[i] ?? 0) * 100}%` }} />
        : null))}
      {edges.slice(1, -1).map((e) => (
        <i key={e} className="glane-line" aria-hidden="true" style={{ left: `${e * 100}%` }} />
      ))}
    </>
  )
}

/** Низкий отрезок: слово подсказки не влезает — остаётся плюс или одна рамка. */
function thin(s: FreeSpan, cellPx: number): 'plus' | 'bar' | '' {
  const px = ((s.to - s.from) / 60) * cellPx - 6
  return px < 9 ? 'bar' : px < 18 ? 'plus' : ''
}

/** Минута часа (дробная) под координатой; `null` — ячейка без высоты (среда без раскладки). */
function minuteIn(el: HTMLElement, y: number): number | null {
  const r = el.getBoundingClientRect()
  if (r.height <= 0) return null
  return Math.max(0, Math.min(59.9, ((y - r.top) / r.height) * 60))
}

/* Рамка подсказки встаёт на свободный отрезок под курсором. Мимо React: это
   оформление наведения, и рендер на каждое движение мыши был бы лишним. */
function aim(el: HTMLElement, x: number, y: number, lanes: FreeSpan[][], edges: number[]): void {
  const at = minuteIn(el, y)
  const n = lanes.length
  let lane = n > 1 ? laneIn(el, x, edges) : 0
  if (lane < 0 || !lanes[lane]?.length) lane = lanes.findIndex((s) => s.length > 0)
  const s = at === null || lane < 0 ? null : spanAt(lanes[lane] ?? [], at)
  if (!s) return
  el.style.setProperty('--ft', String(s.from / 60))
  el.style.setProperty('--fb', String(1 - s.to / 60))
  el.style.setProperty('--fl', String(edges[lane] ?? 0))
  el.style.setProperty('--fr', String(1 - (edges[lane + 1] ?? 1)))
  const low = thin(s, el.offsetHeight)
  if (low) el.dataset.thin = low
  else delete el.dataset.thin
}

/**
 * Мишень переноса — вся КОЛОНКА, а минута начала ищется по координате среди
 * прямоугольников её открытых ячеек.
 *
 * Не на ячейке, и это не оптимизация: блок визита лежит ПОВЕРХ ячеек и
 * перехватывает событие, а ячейка ему сосед, а не родитель, — повесь
 * обработчик на ячейку, и бросок на соседний визит уходил бы в никуда.
 * Без `preventDefault` браузер не отдаёт `drop` вовсе. `dataTransfer` бывает
 * недоступен (и его нет у события, синтезированного проверкой), поэтому
 * указатель места стоит СНАРУЖИ этого условия.
 */
function dropZone(dk: string, grab: number, snap: number, rooms: readonly Room[],
  onHover: (key: string) => void, onDrop: (t: Target) => void) {
  const n = rooms.length > 1 ? rooms.length : 1
  const edges = laneEdges(rooms)
  const lane = (e: React.DragEvent<HTMLDivElement>) =>
    n > 1 ? laneIn(e.currentTarget, e.clientX, edges) : -1
  const at = (e: React.DragEvent<HTMLDivElement>) => {
    const rects: CellRect[] = Array.from(
      e.currentTarget.querySelectorAll<HTMLElement>('.gcell[data-h]'),
    ).map((el) => {
      const r = el.getBoundingClientRect()
      return { h: Number(el.dataset.h), top: r.top, height: r.height }
    })
    /* курсор обязан стоять над открытым часом: закрытое мишенью не бывает */
    return cellAtY(rects, e.clientY) ? dropMinute(rects, e.clientY, grab, snap) : null
  }
  return {
    onDragOver: (e: React.DragEvent<HTMLDivElement>) => {
      const min = at(e)
      if (min === null) { onHover(''); return }
      e.preventDefault()
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
      const li = lane(e)
      onHover(dk + '|' + min + (li >= 0 ? '|' + li : ''))
    },
    onDragLeave: () => onHover(''),
    onDrop: (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault()
      const min = at(e)
      const room = rooms[lane(e)]?.id
      if (min !== null) onDrop({ dk, min, ...(room ? { room } : {}) })
    },
  }
}

/** Полоска срезанного края. Стоит СНАРУЖИ `.gridbody`: внутри она сдвинула бы
 *  начало координат, от которого блоки считают `top`. */
function Band({ band, side }: { band: { from: string; to: string } | null; side: string }) {
  if (!band) return null
  return <div className={`gband ${side}`} title={`${T.closed} · ${band.from} - ${band.to}`} />
}

/** Не работает в этот день: ни приёмного часа, ни записи — колонка сжимается в полосу. */
function isStrip(col: DashColumn): boolean {
  return !col.orphan && col.blocks.length === 0 && !col.cells.some(Boolean)
}

/** Шапка колонки врача; полоса обрезана сотней только шириной: «130%» подсказки — единственный признак перебронирования. */
function DocCard({ col, date, hours, from, today }: {
  col: DashColumn; date: string; hours: number[]; from: number; today: boolean
}) {
  const pct = col.occupancy ? Math.min(col.occupancy.pct, 100) : 0
  const href = col.id ? `/admin/doctor/${col.id}?date=${date}` : ''
  const face = col.photo ? <img src={col.photo} alt="" /> : col.initials
  const rooms = col.rooms ?? NO_ROOMS
  const ctl = hasControl(rooms)
  const edges = ctl ? laneEdges(rooms) : []
  const { last, first } = splitName(col.name)
  const visits = `${col.count} ${col.count === 1 ? T.one : T.many}`
  const tip = [col.title || col.name, col.spec, col.off && !col.orphan ? T.off : '', visits].filter(Boolean).join(' · ')
  if (isStrip(col)) {
    return (
      <div className="gh-doc strip" title={`${col.name} · ${today ? T.offToday : T.offDay}`}>
        <span className="av" style={{ borderColor: col.hue }}>{face}</span>
      </div>
    )
  }
  const chip = roomChip(rooms)
  const at = freeFrom(col, hours, from)
  const free = col.off ? T.off : at === null ? T.full : today && at - from < 5 ? T.freeNow : `${T.free} ${hhmm(at)}`
  return (
    <div className={`gh-doc${ctl ? ' has-ctl' : ''}`} title={tip}>
      <div className={`dcard${col.off ? ' off' : ''}`}>
        <div className="dc-top">
          {href
            ? <AppLink className="av" href={href} tabIndex={-1} aria-hidden="true" style={{ borderColor: col.hue }}>{face}</AppLink>
            : <span className="av" style={{ borderColor: col.hue }}>{face}</span>}
          <div className="nm">
            {href ? <AppLink href={href}>{last}</AppLink> : <a>{last}</a>}
            <small className="dc-sub">
              {chip && !col.orphan && <span className="dc-room" title={`${rooms.length > 1 ? T.rooms : T.room} ${col.room ?? ''}`}>{chip}</span>}
              <span className="fn">{col.orphan ? T.outside : first}</span>
            </small>
            <small className="dc-load">
              <span className="mt" title={visits}>{col.orphan ? visits : col.count}</span>
              {!col.orphan && <span className={`dc-free${at === null ? ' full' : ''}`}>{free}</span>}
            </small>
            {col.relink && <Relink relink={col.relink} date={date} />}
          </div>
        </div>
        {/* подписи дорожек над колонкой: у врача с Control видно, где основная и где полоса */}
        {ctl && (
          <div className="dc-lanes" aria-hidden="true">
            {rooms.map((r, i) => (
              <span key={r.id} className={r.control ? 'ctl' : undefined}
                style={{ left: `${(edges[i] ?? 0) * 100}%`, width: `${((edges[i + 1] ?? 1) - (edges[i] ?? 0)) * 100}%` }}>
                {r.control ? T.control : r.id ? r.name : T.main}
              </span>
            ))}
          </div>
        )}
        {!col.orphan && (
          <div className="track"
            title={col.occupancy
              ? `${col.occupancy.busy} din ${col.occupancy.cap} ${T.minutes} · ${col.occupancy.pct}%` : undefined}>
            <i style={{ width: `${pct}%`, background: col.hue }} />
          </div>
        )}
      </div>
    </div>
  )
}

/** «Переприкрепить к врачу» — формой с 303: маршрут под HTML-охраной, `fetch` принял бы форму входа за успех. */
function Relink({ relink, date }: { relink: NonNullable<DashColumn['relink']>; date: string }) {
  return (
    <form method="post" action="/admin/relink" className="dp-relink">
      <input type="hidden" name="old_name" value={relink.name} />
      <input type="hidden" name="back" value={`/admin?date=${date}`} />
      <select name="dk">
        {relink.options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
      <button><Icon name="chev-r" /></button>
    </form>
  )
}

function Block(
  { block, waitTick, dk, onCard, onCardMenu, onNote, onDrag, fresh, moved, vin, lanes, odo, facts, docs, date, edges }:
  {
    block: DashBlock; waitTick: number; dk: string
    /** Края неравных дорожек (колонка с Control); нет — дорожки равные. */
    edges?: number[] | undefined
    onCard: (id: number) => void; onNote: (id: number) => void
    onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
    onDrag: (d: Drag | null) => void
    fresh: boolean
    moved: boolean
    vin: boolean
    lanes: boolean
    odo: OdoMode
    facts: VisitFacts | undefined
    docs: VisitDoc[] | undefined
    date: string
  },
) {
  /* `.gappt.fresh` живёт вне `.anim`: подсветка нужна на обновлениях канала, когда входные анимации выключены */
  const fx = (fresh ? ' fresh' : '') + (moved ? ' moved' : '') + (vin ? ' vin' : '')
  /* позиция — долями ячейки от сервера (`base_min`), не от индекса часа; у блока короче получаса зазор уже —
     при зазоре длинного от пяти минут не осталось бы ничего */
  const tight = block.height < 0.5
  const place = edges ? unequal(block.col, block.of, edges) : {
    left: `calc(${block.col}*(100% - 8px)/${block.of} + 4px)`,
    width: `calc((100% - 8px)/${block.of} - 2px)`,
  }
  /* проценты отступа блока считаются от колонки, как и его ширина: голова фактов меряется от ширины блока */
  const pos = {
    top: `calc(${block.top}*var(--cell) + ${tight ? 1 : 2}px)`,
    height: `calc(${block.height}*var(--cell) - ${tight ? 2 : 6}px)`,
    ...place,
    ...(facts ? { '--vf-w': place.width } : {}),
  } as React.CSSProperties

  /* тащится только `movable` сервера; у сироты `dk` пуст — второй замок: мишени у неё тоже нет */
  const grab = block.movable && dk
    ? {
        draggable: true,
        onDragStart: (e: React.DragEvent<HTMLElement>) => {
          const d = dragOf(block, dk)
          onDrag(d && { ...d, grab: e.clientY - e.currentTarget.getBoundingClientRect().top })
        },
        onDragEnd: () => onDrag(null),
      }
    : {}

  if (block.kind === 'note') {
    /* свой обработчик: ячейка блоку сосед, не родитель — клик ушёл бы в `.gcol`; и до ячейки он не доходит:
       «записать в этот час» поверх блокировки человек не нажимал */
    return (
      <div className={`gappt gnote${fx}`} data-appt={block.id} style={pos}
        title={block.title} onClick={(e) => { noteOrigin(e.currentTarget); onNote(block.id) }} {...grab}>
        <b><Icon name="note" /> {block.label}</b>
      </div>
    )
  }
  return <ApptBlock block={block} pos={pos} waitTick={waitTick} onCard={onCard}
    onCardMenu={onCardMenu} grab={grab} fx={fx + (block.room_id === CONTROL ? ' gctl' : '')} facts={facts} docs={docs}
    date={date} vin={vin}
    /* в полосе Control метка лишняя: полоса подписана в шапке, слово — в подсказке */
    room={lanes && block.room_id !== CONTROL ? block.room ?? '' : ''} odo={odo} />
}


/** Место блока в неравных дорожках: сервер даёт `col` из `of` равных долей
 *  (`canvas._lane_places`: дорожка × одновременные в ней), здесь — по краям. */
function unequal(col: number, of: number, edges: number[]): React.CSSProperties {
  const lanes = edges.length - 1
  const per = Math.max(1, Math.round(of / lanes))
  const i = Math.min(lanes - 1, Math.floor(col / per))
  const j = col - i * per
  const a = edges[i] ?? 0
  const w = ((edges[i + 1] ?? 1) - a) / per
  return { left: `calc(${a + j * w}*(100% - 8px) + 4px)`, width: `calc(${w}*(100% - 8px) - 2px)` }
}


function ApptBlock(
  { block, pos, waitTick, onCard, onCardMenu, grab, fx, facts, docs, date, room, odo, vin }: {
    block: DashAppt; pos: React.CSSProperties; waitTick: number
    vin: boolean
    onCard: (id: number) => void
    onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
    grab: Record<string, unknown>
    fx: string
    facts: VisitFacts | undefined
    docs: VisitDoc[] | undefined
    date: string
    room: string
    odo: OdoMode
  },
) {
  /* срочность — чипом со значком (читается и без подложки) и только у ждущего визита, как в повестке */
  const urgent = block.urgent && block.status === 'confirmed'
  const ico = urgent ? 'excl' : STATUS_ICON[block.status] ?? ''
  /* значок — через `iconName`, неизвестный не роняет экран; слово — только у не подтверждённого (место решает,
     влезет ли имя), кроме «nu poate veni» ответом ссылкой: это сигнал стойке */
  const cant = block.status === 'confirmed' && block.call === 'cant'
  /* завершённый — приглушённый, без цвета категории: цвет — про то, что визита ждут; вместо слова — галочка */
  const done = block.status === 'done'
  const word = cant ? CALL_WORDS.cantWord : block.status === 'confirmed' || done ? '' : block.status_label
  const wait = block.wait_since ? waitLabel(block.wait_since, waitTick) : null
  const bg = done ? 'var(--line2)' : block.bg
  const bar = done ? 'var(--grey)' : block.bar
  const ck = done && <span className="gck" role="img" aria-label={block.status_label} title={block.status_label}><Icon name="check" /></span>
  const sp = block.name.indexOf(' ')
  const nm = sp > 0
    ? <><span className="gsn">{block.name.slice(0, sp)}</span><span className="gfn">{block.name.slice(sp)}</span></>
    : block.name
  /* блок дотянут ниже своей длины — хвост под настоящим концом бледнее */
  const real = block.dur > 0 && block.height * 60 > block.dur + 0.5
    ? Math.round((block.dur / (block.height * 60)) * 100) : 0
  const pen = docs?.length && block.pid !== null ? <DocPen docs={docs} pid={block.pid} /> : null
  /* с полосой фактов или листом бланков строка — flex: имя и услуга одним узлом, иначе им не задать многоточие и
     наименьшую ширину */
  const nest = (n: React.ReactNode, on: unknown) => (on ? <span className="vf-nm">{n}</span> : n)
  return (
    <div className={`gappt${block.status === 'noshow' ? ' noshow' : ''}${done ? ' done' : ''}${urgent ? ' urg' : ''}${facts ? ' has-vf' : ''}${pen ? ' has-pen' : ''}${fx}`}
      data-appt={block.id} data-st={block.status}
      style={{ ...pos, background: bg,
        '--bar': bar, '--tile': bg } as React.CSSProperties}
      title={block.comment ? `${block.title}\n${T.comment}: ${block.comment}` : block.title}
      onClick={(e) => { noteOrigin(e.currentTarget); onCard(block.id) }}
      onContextMenu={(e) => { e.preventDefault(); onCardMenu?.(block.id, e.clientX, e.clientY) }}
      {...grab}>
      {real > 0 && <i className="gtail" style={{ top: `${real}%` }} />}
      {/* обе раскладки сразу, вид выбирает panel.css по `<html data-card>` */}
      <span className="gl1">
        <span className="gtm">{block.time}<span className="gte">–{endOf(block.time, block.dur)}</span></span>
        {ck}
        {urgent && <span className="chip urg"><Icon name="excl" />{T.urgent}</span>}
        {word && <span className={`stat s-${cant ? 'cant' : block.status}`}>{word}</span>}
        {wait && <span className={`wait-min${wait.long ? ' long' : ''}`}>{wait.text}</span>}
      </span>
      {ico && <span className="stt"><Icon name={iconName(ico)} /></span>}
      {/* значок «есть комментарий»: текст — в подсказке блока и в карточке */}
      <b data-t={block.time}>{nest(<>{fx.includes(' gctl') && <span className="groom gctl-tag" title={T.control}>C</span>}{room && <span className="groom" title={`${T.room} ${room}`}>{roomTag(room)}</span>}{nm}{block.earlier?.on && <> <span className="g-early" title={T.early}><Icon name="alarm" /></span></>}{block.source === 'bot' && <> <Icon name="bot" /></>}
        {block.comment && <> <Icon name="chat" /></>}</>, facts || pen)}{pen}{facts && <FactStrip x={facts} date={date} line="name" />}</b>
      <small>{nest(<><span className="gt">{block.time}{ck} · {block.dur}′ · </span>{block.service}</>, facts)}{facts && (
        <FactStrip x={facts} date={date} line="service" comment={block.comment} phone={block.phone} />)}</small>
      {facts && <FactCols x={facts} date={date} pid={block.pid} comment={block.comment} phone={block.phone} />}
      {/* только у визита с пациентом (иначе ссылка на `/None/`); клик не всплывает — блок кликабелен
          целиком; `draggable=false` — иначе браузер тащил бы ссылку вместо блока */}
      {odo !== 'off' && block.pid !== null && (
        <AppLink className={odo === 'hover' ? 'apact on-hov' : 'apact'} href={`/admin/patient/${block.pid}/odontograma`}
          aria-label={`${T.odo}: ${block.name}`} title={T.odo} draggable={false}
          onClick={(e) => e.stopPropagation()}>
          <Icon name="tooth" />
        </AppLink>
      )}
      {/* слой эффектов блока: блик при наведении и события статуса; оформление — panel.css › .gfx */}
      <i className="gfx" aria-hidden="true"><i /></i>
      {/* «Vin» ссылкой только что (пометка `vin`, таймер экрана): галочка в углу на миг. Стоит
          абсолютно — ни места, ни ступени блока не меняет */}
      {vin && <i className="gvin" title={CALL_WORDS.vinHint} aria-hidden="true"><Icon name="check" /></i>}
    </div>
  )
}
