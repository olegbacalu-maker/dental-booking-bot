import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { beforeFull } from '../../app/full'
import { AppLink } from '../../components/AppLink'
import { noteOrigin } from '../../components/dialog'
import { useFlip } from '../../utils/flip'
import { Icon, iconName } from '../../components/Icon'
import { CELL_MIN, GRID_ZOOMS, clinicNow, clinicTz, focusHour, nowlineRows, onFold, useCardView, useFitAppts, useFitGrid,
  useGridZoom, useOdoButton, waitLabel, type OdoMode } from './dashFx'
import { whenWall } from './telWhen'
import type { DashAppt, DashBlock, DashCanvasModel, DashColumn } from './dash'
import type { IconName } from '../../components/icons'
import { CALL_WORDS } from './desk'
import type { VisitDoc, VisitFacts } from './day'
import { DocPen, FactCols, FactStrip } from './FactCols'
import { useTileFill } from './tileFill'
import { settleTile, useTileFx } from './tileFx'
import { freeSpans, hourLabel, spanAt, startIn, type FreeSpan } from './slot'
import { freeLabel, freeStart } from './free'
import { roomChip, splitName } from './docHead'
import { HoldTile } from './HoldTile'
import { LateMark } from './Late'
import { shownRange, useDocRow, useRowCap, type DocRow as RowState } from './docScroll'
import { DocRow } from './DocRow'
import { cellAtY, CONTROL, dragOf, dropMinute, endOf, hasControl, hhmm, laneEdges, lanesOf, mainLanes, ROOM_TAG_W, roomTag, type CellRect,
  type Drag, type Occupies, type Room, type Target } from './move'
import { CONTROL_EDGE_PX, controlLanes, isControlLane, laneAtCol, laneCss, laneVars, reach, spanAt as laneSpanAt, tileBox, wholeSpan,
  type LaneBox, type LaneSpan, type LaneTileAt, type LaneX } from './controlLanes'

/* Канва панели дня. Тащится любой блок с `movable` сервера: одни визиты отняли бы перенос блокировки обеда.
   Классы `.gridbody`, `.gcol`, `.gcell`, `.gappt`, `.nowline` держат перенос, пересчёт высоты и стенды. */

const T = {
  early: 'Vrea mai devreme',
  tel: (by: string, at: string) => `Scrisă de pe telefon: ${by ? `${by}, ` : ''}${at}`,
  empty: 'Zi liberă — clinica este închisă',
  closed: 'Închis',
  outside: 'în afara listei',
  off: 'inactiv',
  offHours: 'Nelucrător',
  offToday: 'nu lucrează azi',
  offDay: 'nu lucrează',
  one: 'programare',
  many: 'programări',
  minutes: 'minute de lucru',
  comment: 'Comentariu',
  trayTag: 'de mutat',
  trayTip: 'De mutat — programarea rămâne la ora ei până o puneți în altă zi',
  book: 'Programează',
  at: 'la',
  urgent: 'Urgent',
  odo: 'Deschide odontograma',
  noAppts: 'Nicio programare în această zi',
  room: 'Cabinetul',
  control: 'Control',
  ctlEdge: 'Control — a doua programare în paralel',
  rooms: 'Cabinetele',
  prev: 'Medicul anterior',
  next: 'Medicul următor',
  medici: 'Medici',
  of: 'din',
  onScreen: 'Medicii de pe ecran',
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
  /** Полка «De mutat» раскрыта под сеткой: час подгоняется на раскрытии и на сворачивании, сетка встаёт над полкой. */
  shelf?: boolean | undefined
  /** Чей ряд врачей помнит позицию прокрутки вбок: `dash` — главная (до конца дня клиники), `day` — «Programări». */
  row?: 'dash' | 'day' | undefined
  /** Слот строки заголовка экрана: туда канва рисует ряд лиц, пока врачи не влезают. */
  rowSlot?: HTMLElement | null | undefined
  /** Визиты, ждущие места в лотке «De mutat»: плитка бледная, время держит. */
  held?: ReadonlySet<number> | undefined
  /** Кнопка свёрнутого лотка: в полосе ряда врачей, а без полосы — в нижнем правом углу сетки. */
  tray?: React.ReactNode
}

/** Метка «de mutat» словом — плитке не уже и не ниже этого; меньшей — значок. */
export const TRAY_TAG_W = 150
export const TRAY_TAG_H = 50

/** Сколько горит колонка врача, выбранного в ряду лиц. */
const LIT_MS = 1000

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

/** Канва дня. Сетка — отдельным компонентом: выходной снимает её узлы, и слушатели с замерами обязаны уйти и встать с ними. */
export function DashCanvas(props: Props) {
  if (props.model.empty) {
    return <div className="gridcard dp-freeday">{T.empty}{props.tray ? <div className="gtray-foot">{props.tray}</div> : null}</div>
  }
  return <DayGrid {...props} />
}

function DayGrid({ model, rail, waitTick, lineTick, onCard, onCardMenu, onSlot, onNote,
  drag, hover, onDrag, onHover, onDrop, fresh, moved = NO_MARKS, vin = NO_MARKS, facts, emptyWord, refit: around, shelf = false,
  row = undefined, rowSlot = null, held = NO_MARKS, tray = null }: Props) {
  const refit = useMemo(() => [around, shelf], [around, shelf])
  const body = useRef<HTMLDivElement | null>(null)
  const scroller = useRef<HTMLDivElement | null>(null)
  const head = useRef<HTMLDivElement | null>(null)
  /* порядок клиники, не работающие сегодня — в конце: ряд с прокруткой останавливается на колонках одной ширины */
  const columns = useMemo(() => [...model.columns.filter((c) => !isStrip(c)), ...model.columns.filter(isStrip)],
    [model.columns])
  const work = useMemo(() => columns.filter((c) => !isStrip(c)).map((c) => c.key), [columns])
  const cap = useRowCap()
  const docs = useDocRow(scroller, head, work, columns.length - work.length, row ?? '', cap)
  const { k, colw } = docs.row
  const rolls = colw > 0
  const [lit, setLit] = useState({ i: -1, seq: 0 })
  useEffect(() => {
    if (lit.i < 0) return
    const t = window.setTimeout(() => setLit((was) => (was.seq === lit.seq ? { i: -1, seq: was.seq } : was)), LIT_MS)
    return () => window.clearTimeout(t)
  }, [lit])
  /* перемер — по тику, только пока ожидающие есть: «așteaptă N min» вписывается после замера;
     без них тик гонял бы мутации DOM вхолостую на неизменном дне */
  const waits = model.columns.some(
    (c) => c.blocks.some((b) => b.kind === 'appt' && b.wait_since))
  const view = useCardView()
  const odo = useOdoButton()
  const [zoom, setZoom] = useGridZoom()
  const scale = GRID_ZOOMS[zoom] ?? GRID_ZOOMS[0]
  const keep = useRef<number | null>(null)
  useFitGrid(body, rail, model.hours.length, scale.cell, keep, refit, rolls)
  /* смена режима: час посреди окна запоминается до перекладки и остаётся посреди окна после */
  useEffect(() => beforeFull(() => { keep.current = midOf(body.current) }), [])
  const cellH = useCellPx(body, rail, model.hours.length, scale.cell, refit, rolls)
  const colPx = useColPx(body, `${model.columns.map((c) => (isStrip(c) ? 's' : 'c')).join('')}${colw}`)
  /* `fresh`, `moved` и `vin` меняют className блока без новой модели — и стёрли бы ступени; после `refit` колонки
     другой ширины — ступени тоже; `cellH` и `colPx` вторым рендером меняют высоту Control и метку кабинета */
  useFitAppts(body, waits ? waitTick : 0, model, view, fresh, moved, zoom, vin, odo, refit, `${colw}|${cellH}|${colPx}`)
  /* блок, сменивший место, доезжает сдвигом: только transform, ступень сжатия не трогает */
  useFlip(body, model, '.gappt', '--dur', settleTile)
  /* отклик блоков на курсор и перенос, очередь появления на открытии дня */
  useTileFx(body, model.date)
  const whole = useWhole(drag !== null)
  /* час под фокусом заняли целиком (запись на весь час с клавиатуры): выключенная кнопка отдала бы фокус документу */
  useLayoutEffect(() => {
    const a = document.activeElement
    if (a instanceof HTMLButtonElement && a.disabled && a.classList.contains('gcell') && body.current?.contains(a)) focusHour(a)
  }, [model])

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
  const first = docs.first
  const canPrev = rolls && docs.at > 0
  const canNext = rolls && docs.at < docs.last
  const nameAt = (i: number) => splitName(columns[i]?.name ?? '').last
  /* с конца ряда шаг назад ставит первым врача последнего экрана: полосы урезали его или увели за край */
  const prevName = nameAt(docs.at - 1)

  return (
    <div className={`gridcard${rolls ? ' rolls' : ''}`}
      style={rolls ? { '--colw': `${colw}px` } as React.CSSProperties : undefined}>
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
        <div className="ghbox">
          <div className="ghrow" ref={head}>
            {columns.map((col, i) => (
              <DocCard key={col.key} col={col} date={model.date} hours={hourList} from={from} today={today}
                edge={canPrev && i === first ? 'l' : canNext && i === Math.min(first + k, work.length) - 1 ? 'r' : ''}
                lit={lit.i === i} />
            ))}
          </div>
          {canPrev && (
            <button type="button" className="grow-arr l" aria-label={T.prev} title={`${T.prev}: ${prevName}`}
              onClick={() => docs.step(-1)}><Icon name="chev-l" /></button>
          )}
          {canNext && (
            <button type="button" className="grow-arr r" aria-label={T.next} title={`${T.next}: ${nameAt(first + k)}`}
              onClick={() => docs.step(1)}><Icon name="chev-r" /></button>
          )}
        </div>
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
        <div className="gsbox">
          <div className={`gscroll${drag ? ' held' : ''}`} ref={scroller}>
            {columns.map((col, ci) => {
              if (isStrip(col)) {
                const { last, first } = splitName(col.name)
                return (
                  <div key={col.key} className={`gcol strip${lit.i === ci ? ' lit' : ''}`} aria-hidden="true"
                    {...(col.id ? { 'data-dk': col.id } : {})}>
                    <span className="gc-strip">{`${last} ${first}`.trim()} · {today ? T.offToday : T.offDay}</span>
                  </div>
                )
              }
              /* у врача с несколькими кабинетами свободное, щелчок и бросок считаются внутри дорожки */
              const rooms = col.rooms ?? NO_ROOMS
              const n = rooms.length > 1 ? rooms.length : 1
              const ctl = hasControl(rooms)
              const mains = mainLanes(rooms).length
              const edges = laneEdges(rooms)
              /* у врача с Control колонка делится по времени: где плитки совпали — 52/48, иначе Control — кромка */
              const geo = ctl && model.base_min !== null
                ? ctlGeo(col.blocks, rooms, cellH, model.base_min, model.hours.length, whole) : null
              const realBy = lanesOf(col.blocks, rooms)
              const seenBy = lanesOf(drawn(col.blocks, geo), rooms)
              return (
              <div key={col.key} className={`gcol${lit.i === ci ? ' lit' : ''}`} {...(col.id ? { 'data-dk': col.id } : {})}
                {...(n > 1 ? { 'data-lanes': n } : {})}
                {...(ctl ? { 'data-ctl': '' } : {})}
                {...(drag && col.id ? dropZone(col.id, drag.grab ?? 0, scale.snap, rooms, onHover, onDrop, geo) : {})}>
                {geo && <CtlLanes geo={geo} base={model.base_min ?? 0} />}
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
                  /* «+ Programare» — только на свободном отрезке часа: подсказка меряет НАРИСОВАННЫЕ блоки (короткий
                     дотянут ниже своей длины), а «занят ли час» и минута записи — настоящие минуты. */
                  const real = realBy.map((lane) => freeSpans(lane, h))
                  const seen = seenBy.map((lane) => freeSpans(lane, h))
                  const li = seen.findIndex((s) => s.length > 0)
                  const first = li >= 0 ? seen[li]![0] : undefined
                  const frame = first && geo ? geo.frame(h, first.from, li, first) : null
                  const low = first ? thin(frame?.free ?? first, scale.cell || CELL_MIN) : ''
                  return (
                    <button key={h} type="button" data-h={h} data-hh={hh}
                      data-free={!first ? 'none' : n === 1 && first.to - first.from === 60 ? 'all' : 'part'}
                      {...(low ? { 'data-thin': low } : {})}
                      {...(frame?.edge ? { 'data-edge': '' } : {})}
                      className="gcell"
                      style={first ? (frame ? frameVars(frame.free, frame.box) : spanVars(first, li, edges)) : undefined}
                      aria-label={`${T.book} ${col.name} ${T.at} ${hh}`}
                      disabled={real.every((s) => !s.length)}
                      onMouseMove={geo
                        ? (e) => aimCtl(e.currentTarget, e.clientX, e.clientY, real, seen, h, geo, rooms)
                        : n > 1 || (seen[0]?.length ?? 0) > 1
                          ? (e) => aim(e.currentTarget, e.clientX, e.clientY, seen, edges) : undefined}
                      onClick={(e) => {
                        const at = e.detail ? minuteIn(e.currentTarget, e.clientY) : null
                        /* дорожка под щелчком; в занятой и с клавиатуры — первая свободная */
                        let lane = !e.detail || n < 2 ? -1
                          : geo ? geo.laneAt(e.currentTarget, e.clientX, h * 60 + (at ?? 0))
                            : laneIn(e.currentTarget, e.clientX, edges)
                        if (ctl) lane = ctlLane(lane, real, rooms)
                        else if (lane < 0 || !real[lane]?.length) lane = real.findIndex((s) => s.length > 0)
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
                    ...(n > 1 && dropLane
                      ? geo ? laneCss(geo.whole.lanes[Number(dropLane)]!) : laneBox(Number(dropLane), edges) : {}),
                  }} />
                )}
                {col.blocks.map((b) => {
                  const at = geo?.place(b)
                  const w = at ? at.w.f * (colPx - 8) + at.w.px : (colPx - 8) / Math.max(1, b.of) - 2
                  const tall = ((at?.hmin ?? b.height * 60) / 60) * cellH - 6
                  const mark = !held.has(b.id) ? '' : colPx <= 0 || (w >= TRAY_TAG_W && tall >= TRAY_TAG_H) ? 'tag' : 'ico'
                  return <Block key={b.id} block={b} waitTick={waitTick} dk={col.id ?? ''} held={mark}
                    box={at?.box} hmin={at?.hmin}
                    onCard={onCard} onCardMenu={onCardMenu} onNote={onNote} onDrag={onDrag}
                    fresh={fresh.has(b.id)} moved={moved.has(b.id)} vin={vin.has(b.id)}
                    tagged={mains > 1 && (colPx <= 0 || w >= ROOM_TAG_W)} odo={odo}
                    /* полоса Control места у основной дорожки не отнимает: факты — пока основная одна; лист
                       бланков едет в блоке — у любой дорожки и на любой сетке */
                    facts={mains > 1 || (b.kind === 'appt' && b.room_id === CONTROL) ? undefined : facts?.[String(b.id)]}
                    docs={b.kind === 'appt' ? b.docs : undefined} date={model.date} />
                })}
              </div>
              )
            })}
          </div>
          {drag && canPrev && <RowEdge dir={-1} name={prevName} step={docs.step} />}
          {drag && canNext && <RowEdge dir={1} name={nameAt(first + k)} step={docs.step} />}
        </div>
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
      {rolls ? <RowBar docs={docs} n={work.length} total={columns.length} tray={tray} />
        : tray ? <div className="gtray-foot">{tray}</div> : null}
      {rolls && rowSlot && createPortal(
        <DocRow columns={columns} n={work.length} docs={docs} box={rowSlot} hours={hourList} today={today} from={from}
          onLit={(i) => setLit((was) => ({ i, seq: was.seq + 1 }))} />, rowSlot)}
    </div>
  )
}

/** Полсекунды с визитом в руке над краем ряда — ряд сдвигается на одну колонку, и дальше, пока визит над краем. */
const EDGE_MS = 500

/** Край ряда, пока визит в руке: имя того, кто за краем; бросить сюда нельзя — только подержать. */
function RowEdge({ dir, name, step }: { dir: -1 | 1; name: string; step: (d: number) => void }) {
  const timer = useRef<number | null>(null)
  const stop = () => {
    if (timer.current !== null) window.clearInterval(timer.current)
    timer.current = null
  }
  useEffect(() => stop, [])
  return (
    <div className={`grow-edge ${dir < 0 ? 'l' : 'r'}`} title={name}
      onDragEnter={() => { if (timer.current === null) timer.current = window.setInterval(() => step(dir), EDGE_MS) }}
      onDragLeave={stop} onDrop={stop}>
      <span><Icon name={dir < 0 ? 'chev-l' : 'chev-r'} /><b>{name}</b></span>
    </div>
  )
}

/** Своя полоса ряда внизу, липкая к низу окна: родная ушла бы под край окна вместе с концом сетки. */
function RowBar({ docs, n, total, tray }: { docs: RowState; n: number; total: number; tray: React.ReactNode }) {
  const track = useRef<HTMLDivElement | null>(null)
  const held = useRef(false)
  const { first, at, last, go, row: { k } } = docs
  const [x, y] = shownRange(first, k, n, total, docs.end)
  const label = `${T.medici} ${x}–${y} ${T.of} ${total}`
  const width = (k / (k + last)) * 100
  /* бегунок едет transform-ом, в долях своей ширины: `left` двигал раскладку на каждом шаге ряда */
  const shift = last ? ((at / last) * (100 - width) / width) * 100 : 0
  const stopOf = (cx: number) => {
    const r = track.current?.getBoundingClientRect()
    if (!r || r.width <= 0) return at
    const thumb = (r.width * width) / 100
    const f = (cx - r.left - thumb / 2) / Math.max(1, r.width - thumb)
    return Math.round(Math.max(0, Math.min(1, f)) * last)
  }
  const keys: Record<string, number> = { ArrowLeft: at - 1, ArrowRight: at + 1, PageUp: at - k, PageDown: at + k,
    Home: 0, End: last }
  return (
    <div className="grow-bar">
      <span className="grow-n">{label}</span>
      <div className="grow-track" ref={track} role="slider" tabIndex={0} aria-label={T.onScreen}
        aria-valuemin={1} aria-valuemax={last + 1} aria-valuenow={at + 1} aria-valuetext={label}
        onPointerDown={(e) => {
          held.current = true
          e.currentTarget.setPointerCapture?.(e.pointerId)
          go(stopOf(e.clientX), true)
        }}
        onPointerMove={(e) => { if (held.current) go(stopOf(e.clientX), true) }}
        onPointerUp={() => { held.current = false }}
        onPointerCancel={() => { held.current = false }}
        onKeyDown={(e) => {
          const to = keys[e.key]
          if (to === undefined) return
          e.preventDefault()
          go(to)
        }}>
        <i style={{ width: `${width}%`, transform: `translateX(${shift}%)` }} />
      </div>
      {tray}
    </div>
  )
}

/** Блоки колонки с длиной, какой они НАРИСОВАНЫ: короткий визит дотянут ниже
 *  своих минут, и ячейка под хвостом щелчка не получит. */
function drawn(blocks: DashBlock[], geo: CtlGeo | null = null): Occupies[] {
  return blocks.map((b) => {
    const t = geo?.tiles.get(b.id)
    return {
      id: b.id, min: b.min, busy: b.busy,
      dur: t && geo!.ctlTile(b) ? t.to - t.from : Math.max(b.dur || 60, Math.round(b.height * 60)),
      ...(b.kind === 'appt' && b.room_id !== undefined ? { room_id: b.room_id } : {}),
    }
  })
}

const NO_ROOMS: readonly Room[] = []

/** Геометрия колонки врача с Control на этот рендер: отрезки по времени, место плитки, дорожка под курсором. */
interface CtlGeo {
  spans: LaneSpan[]
  tiles: Map<number, LaneTileAt>
  /** Весь день делением: по нему решают бросок и его рамка. */
  whole: LaneSpan
  ctlTile: (b: DashBlock) => boolean
  /** `w` — ширина плитки в краях `LaneX` (f·W + px), для решений по пикселям. */
  place: (b: DashBlock) => { box: { left: string; width: string }; w: LaneX; hmin?: number }
  laneAt: (el: HTMLElement, x: number, min: number) => number
  /** Рамка дорожки `lane` в минуту `at` часа `h`; `free` — часть свободного отрезка, где вся она ведёт туда же. */
  frame: (h: number, at: number, lane: number, s: FreeSpan) => { box: LaneBox; edge: boolean; free: FreeSpan } | null
}

function ctlGeo(blocks: DashBlock[], rooms: readonly Room[], cellPx: number, base: number, hours: number,
  whole: boolean): CtlGeo {
  const day = { from: base, to: base + hours * 60 }
  const m = controlLanes(blocks, rooms, cellPx, day)
  const all = wholeSpan(rooms, day)
  const spans = whole ? [all] : m.spans
  const spanOf = (min: number) => (whole ? 0 : laneSpanAt(spans, Math.min(Math.max(min, day.from), day.to - 1)))
  const ctlTile = (b: DashBlock) => b.kind === 'appt' && b.room_id === CONTROL
  return {
    spans, tiles: m.tiles, whole: all, ctlTile,
    place: (b) => {
      const t = m.tiles.get(b.id)
      const span = spans[t ? (whole ? 0 : t.span) : spanOf(b.min)] ?? all
      const tb = tileBox(span, b.col, b.of)
      const box = laneCss(tb)
      const w = { f: tb.to.f - tb.from.f, px: tb.to.px - tb.from.px - 2 }
      return t && ctlTile(b) ? { box, w, hmin: t.to - t.from } : { box, w }
    },
    laneAt: (el, x, min) => {
      const r = el.getBoundingClientRect()
      const span = spans[spanOf(min)]
      return span && r.width > 0 ? laneAtCol(span, x - r.left, r.width) : -1
    },
    frame: (h, at, lane, s) => {
      const i = spanOf(h * 60 + at)
      const span = spans[i]
      const box = span?.lanes[lane]
      if (!span || !box) return null
      const r = reach(spans, i, lane)
      return { box, edge: isControlLane(box) && !span.split,
        free: { from: Math.max(s.from, r.from - h * 60), to: Math.min(s.to, r.to - h * 60) } }
    },
  }
}

/** Высота часа в пикселях: при подгоне под окно её знает только CSS (`useFitGrid` ставит `--cell`), оттого и зависимости
 *  те же: полоса ряда (`foot`) меняет час, а слушатели окна и колонки обязаны стоять после слушателей `useFitGrid`. */
function useCellPx(body: React.RefObject<HTMLDivElement | null>, rail: React.RefObject<HTMLDivElement | null>,
  hours: number, fixed: number, refit: unknown, foot: boolean): number {
  const [px, setPx] = useState(fixed || CELL_MIN)
  useLayoutEffect(() => {
    const read = () => {
      const v = parseFloat(body.current?.style.getPropertyValue('--cell') ?? '')
      if (v > 0) setPx(v)
    }
    read()
    window.addEventListener('resize', read)
    const off = onFold(rail, read)
    return () => {
      window.removeEventListener('resize', read)
      off()
    }
  }, [body, rail, hours, fixed, refit, foot])
  return fixed || px
}

/** Ширина колонки врача с кабинетами (они одной ширины); 0 — не измерена, метки кабинетов остаются. */
function useColPx(body: React.RefObject<HTMLDivElement | null>, layout: string): number {
  const [px, setPx] = useState(0)
  /* число колонок и полосы выходных врачей меняют ширину колонок при том же окне */
  useLayoutEffect(() => {
    const read = () => setPx(body.current?.querySelector<HTMLElement>('.gcol[data-lanes]')?.clientWidth ?? 0)
    read()
    const el = body.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [body, layout])
  return px
}

/* дорожка Control встаёт целиком кадром позже хвата: в сам миг хвата плитка под курсором и её копия не меняются */
function useWhole(on: boolean): boolean {
  const [whole, setWhole] = useState(false)
  useEffect(() => {
    if (!on) return
    const id = requestAnimationFrame(() => setWhole(true))
    return () => { cancelAnimationFrame(id); setWhole(false) }
  }, [on])
  return on && whole
}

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

function frameVars(s: FreeSpan, box: LaneBox): React.CSSProperties {
  return { '--ft': s.from / 60, '--fb': 1 - s.to / 60, ...laneVars(box) } as React.CSSProperties
}

/* Занятая основная дорожка уступает свободной основной, но не Control: туда ведёт только щелчок по самой Control. */
function ctlLane(lane: number, real: FreeSpan[][], rooms: readonly Room[]): number {
  if (lane >= 0 && (rooms[lane]?.control || real[lane]?.length)) return lane
  const free = rooms.findIndex((r, i) => !r.control && (real[i]?.length ?? 0) > 0)
  return free >= 0 ? free : Math.max(0, rooms.findIndex((r) => !r.control))
}

/* `aim` колонки с Control: рамка — свободное место дорожки под самой мышью. Ближайший отрезок не годится: у плитки,
   дотянутой ниже своих минут, он показал бы соседнее время, а щелчок считает по настоящим минутам. */
function aimCtl(el: HTMLElement, x: number, y: number, real: FreeSpan[][], seen: FreeSpan[][], h: number, geo: CtlGeo,
  rooms: readonly Room[]): void {
  const at = minuteIn(el, y)
  if (at === null) return
  const lane = ctlLane(geo.laneAt(el, x, h * 60 + at), real, rooms)
  const s = (seen[lane] ?? []).find((v) => at >= v.from && at < v.to)
  const f = s ? geo.frame(h, at, lane, s) : null
  el.toggleAttribute('data-mute', !f)
  el.toggleAttribute('data-edge', !!f?.edge)
  if (f?.edge) el.title = T.ctlEdge
  else el.removeAttribute('title')
  if (!f) return
  el.style.setProperty('--ft', String(f.free.from / 60))
  el.style.setProperty('--fb', String(1 - f.free.to / 60))
  for (const [k, v] of Object.entries(laneVars(f.box))) el.style.setProperty(k, String(v))
  const low = thin(f.free, el.offsetHeight)
  if (low) el.dataset.thin = low
  else delete el.dataset.thin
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

/** Кромка Control вне совпадений и линии между кабинетами — по отрезкам времени колонки. */
function CtlLanes({ geo, base }: { geo: CtlGeo; base: number }) {
  return (
    <>
      {geo.spans.map((s) => {
        const v = { top: `calc(${(s.from - base) / 60}*var(--cell))`, height: `calc(${(s.to - s.from) / 60}*var(--cell))`,
          '--ctl-edge': `${CONTROL_EDGE_PX}px` } as React.CSSProperties
        const ctl = s.lanes.find(isControlLane)
        return (
          <span key={s.from} className={`gctl-span${s.split ? ' split' : ''}`} aria-hidden="true" style={v}>
            {ctl && <i className="gctl-edge" style={laneCss(ctl, 0)} />}
            {s.lanes.slice(1).map((l) => (isControlLane(l) ? null
              : <i key={l.room} className="glane-line" style={{ left: laneCss(l, 0).left }} />))}
          </span>
        )
      })}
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
  onHover: (key: string) => void, onDrop: (t: Target) => void, geo: CtlGeo | null) {
  const n = rooms.length > 1 ? rooms.length : 1
  const edges = laneEdges(rooms)
  /* у врача с Control бросок решается по дорожке целиком: она видна, пока визит в руке */
  const lane = (e: React.DragEvent<HTMLDivElement>) => {
    if (n < 2) return -1
    if (!geo) return laneIn(e.currentTarget, e.clientX, edges)
    const r = e.currentTarget.getBoundingClientRect()
    return r.width > 0 ? laneAtCol(geo.whole, e.clientX - r.left, r.width) : -1
  }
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
function DocCard({ col, date, hours, from, today, edge = '', lit = false }: {
  col: DashColumn; date: string; hours: number[]; from: number; today: boolean
  /** под стрелкой ряда: содержимое шапки отступает от неё */
  edge?: 'l' | 'r' | ''
  /** врача только что выбрали в ряду лиц */
  lit?: boolean
}) {
  const pct = col.occupancy ? Math.min(col.occupancy.pct, 100) : 0
  const href = col.id ? `/admin/doctor/${col.id}?date=${date}` : ''
  const face = col.photo ? <img src={col.photo} alt="" /> : col.initials
  const rooms = col.rooms ?? NO_ROOMS
  const { last, first } = splitName(col.name)
  const visits = `${col.count} ${col.count === 1 ? T.one : T.many}`
  const tip = [col.title || col.name, col.spec, col.off && !col.orphan ? T.off : '', visits].filter(Boolean).join(' · ')
  if (isStrip(col)) {
    return (
      <div className={`gh-doc strip${lit ? ' lit' : ''}`} title={`${col.name} · ${today ? T.offToday : T.offDay}`}>
        <span className="av" style={{ borderColor: col.hue }}>{face}</span>
      </div>
    )
  }
  const chip = roomChip(rooms)
  const { at, text: free } = freeLabel(col, hours, from, today)
  return (
    <div className={`gh-doc${edge ? ` arr-${edge}` : ''}${lit ? ' lit' : ''}`} title={tip}>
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
              {today && col.id && !col.orphan && <LateMark dk={col.id} who={last} blocks={col.blocks} now={from} />}
            </small>
            {col.relink && <Relink relink={col.relink} date={date} />}
          </div>
        </div>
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
  { block, waitTick, dk, onCard, onCardMenu, onNote, onDrag, fresh, moved, vin, tagged, odo, facts, docs, date, box, hmin, held }:
  {
    block: DashBlock; waitTick: number; dk: string
    /** Ждёт места в лотке: `tag` — метка словом, `ico` — плитке слова не уместить. */
    held: '' | 'tag' | 'ico'
    /** Место в колонке с Control (`ctlGeo`); нет — равные доли `col`/`of`. */
    box?: { left: string; width: string } | undefined
    /** Нарисованная длина плитки Control в минутах: не ниже читаемой высоты. */
    hmin?: number | undefined
    onCard: (id: number) => void; onNote: (id: number) => void
    onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
    onDrag: (d: Drag | null) => void
    fresh: boolean
    moved: boolean
    vin: boolean
    /** Метка кабинета: у врача с кабинетами и плитки не уже `ROOM_TAG_W`. */
    tagged: boolean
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
  const height = hmin !== undefined ? hmin / 60 : block.height
  const tight = height < 0.5
  const place = box ?? {
    left: `calc(${block.col}*(100% - 8px)/${block.of} + 4px)`,
    width: `calc((100% - 8px)/${block.of} - 2px)`,
  }
  /* проценты отступа блока считаются от колонки, как и его ширина: голова фактов меряется от ширины блока */
  const pos = {
    top: `calc(${block.top}*var(--cell) + ${tight ? 1 : 2}px)`,
    height: `calc(${height}*var(--cell) - ${tight ? 2 : 6}px)`,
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

  if (block.kind === 'note' && block.hold) {
    return <HoldTile block={{ ...block, hold: block.hold }} pos={pos} fx={fx} grab={grab} onOpen={onNote} />
  }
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
    date={date} vin={vin} held={held}
    /* у плитки полосы метка кабинета лишняя: «C» уже в строке времени */
    room={tagged && block.room_id !== CONTROL ? block.room ?? '' : ''} odo={odo} />
}


function ApptBlock(
  { block, pos, waitTick, onCard, onCardMenu, grab, fx, facts, docs, date, room, odo, vin, held }: {
    block: DashAppt; pos: React.CSSProperties; waitTick: number
    vin: boolean
    held: '' | 'tag' | 'ico'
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
     влезет ли имя) и у ответа самого пациента: это сигнал стойке */
  const cant = block.status === 'confirmed' && block.call === 'cant'
  /* завершённый — приглушённый, без цвета категории: цвет — про то, что визита ждут; вместо слова — галочка */
  const done = block.status === 'done'
  /* свой ответ пациента назван всегда; отметка стойки «confirmat» слова не получает — место нужно имени */
  const late = block.status === 'confirmed' ? block.late : undefined
  const said: { cls: string; icon: IconName; text: string; tip: string } | null = late
    ? { cls: 'late', icon: 'clock', text: CALL_WORDS.lateMin.replace('{n}', String(late.min)), tip: CALL_WORDS.late.replace('{n}', String(late.min)) }
    : cant ? { cls: 'cant', icon: 'phone-off', text: CALL_WORDS.cantDone, tip: CALL_WORDS.cantSms }
      : block.status === 'confirmed' && block.call === 'ok' && block.call_via === 'sms'
        ? { cls: 'pok', icon: 'check', text: CALL_WORDS.okSmsDone, tip: CALL_WORDS.okSms } : null
  const tel = block.tel ? T.tel(block.tel.by, whenWall(block.tel.at, clinicNow(clinicTz(), new Date()).day)) : ''
  const word = block.status === 'confirmed' || done ? '' : block.status_label
  const wait = block.wait_since ? waitLabel(block.wait_since, waitTick) : null
  const bg = done ? 'var(--line2)' : block.bg
  const bar = done ? 'var(--grey)' : block.bar
  /* «După stare»: стадия — атрибутом, не классом (класс стёр бы ступени замера); цвет красит panel.css */
  const stage = useTileFill() === 'status' ? block.fill ?? '' : ''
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
      data-appt={block.id} data-st={block.status} data-fill={stage || undefined} data-tray={held ? '' : undefined}
      data-tel={tel && block.status === 'confirmed' ? '' : undefined}
      style={{ ...pos, ...(stage ? {} : { background: bg,
        '--bar': bar, '--tile': bg }) } as React.CSSProperties}
      title={[block.title, tel, said?.tip, block.comment ? `${T.comment}: ${block.comment}` : '', held ? T.trayTip : ''].filter(Boolean).join('\n')}
      onClick={(e) => { noteOrigin(e.currentTarget); onCard(block.id) }}
      onContextMenu={(e) => { e.preventDefault(); onCardMenu?.(block.id, e.clientX, e.clientY) }}
      {...grab}>
      {real > 0 && <i className="gtail" style={{ top: `${real}%` }} />}
      {/* обе раскладки сразу, вид выбирает panel.css по `<html data-card>` */}
      <span className="gl1">
        {block.room_id === CONTROL && <span className="groom gctl-tag" title={T.control}>C</span>}
        <span className="gtm">{block.time}<span className="gte">–{endOf(block.time, block.dur)}</span></span>
        {ck}
        {urgent && <span className="chip urg"><Icon name="excl" />{T.urgent}</span>}
        {said && (
          <span className={`stat said s-${said.cls}`}>
            <Icon name={said.icon} /><span>{late && <span className="g-lead">{CALL_WORDS.lateLead}</span>}{said.text}</span>
          </span>
        )}
        {word && <span className={`stat s-${block.status}`}>{word}</span>}
        {wait && <span className={`wait-min${wait.long ? ' long' : ''}`}>{wait.text}</span>}
      </span>
      {ico && <span className="stt"><Icon name={iconName(ico)} /></span>}
      {/* значок «есть комментарий»: текст — в подсказке блока и в карточке */}
      <b data-t={block.time}>{nest(<>{room &&<span className="groom" title={`${T.room} ${room}`}>{roomTag(room)}</span>}{nm}{block.earlier?.on && <> <span className="g-early" title={T.early}><Icon name="alarm" /></span></>}{tel && <> <span className="g-tel" role="img" aria-label={tel}><Icon name="mobile" /></span></>}{block.source === 'bot' && <> <Icon name="bot" /></>}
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
      {/* метка лотка стоит абсолютно, а состояние — атрибутом: класс стёр бы ступени замера */}
      {held && <i className={`gtray${held === 'ico' ? ' ico' : ''}`} aria-hidden="true"><Icon name="pin" />{held === 'tag' && T.trayTag}</i>}
    </div>
  )
}
