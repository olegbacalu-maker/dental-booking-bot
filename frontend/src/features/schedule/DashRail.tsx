import { useState } from 'react'
import { Icon } from '../../components/Icon'
import { AppLink } from '../../components/AppLink'
import { noteOrigin } from '../../components/dialog'
import { clinicNow, clinicTz, waitLabel } from './dashFx'
import { DeskCard } from './DeskCard'
import { Fold } from './Fold'
import { closedLast, flowOf, type Flow } from './flow'
import { FlowBar, FlowList, flowLabels, type FlowLabels, type FlowTab, type FlowTo } from './FlowTabs'
import { MiniCal } from './MiniCal'
import { PlacesSection } from './Earlier'
import { freeSlots, freeStart } from './free'
import { dm } from '../../utils/date'
import type { DashActions, DashAgenda, DashAgendaHold, DashAgendaItem, DashCanvasModel, DashMiniCal } from './dash'
import { FILL, holdTip, holdWho } from './HoldTile'
import { CALL_WORDS, type CallResult, type Desk } from './desk'
import { CONTROL } from './move'

/* Правая колонка панели: мини-календарь, повестка, «Primul loc liber», списки стойки (пустые не рисуются).
   Цифры дня — в подзаголовке страницы и на вкладке «Toate», своей строки статистики у колонки нет. */

const T = {
  agenda: 'Agenda zilei',
  control: 'Control',
  empty: '— nicio programare —',
  all: 'Vezi toate programările ›',
  cons: 'Consultație',
  anam: 'Anamneză',
  comment: 'Comentariu',
  one: 'programare',
  many: 'programări',
  free: 'Primul loc liber',
  book: 'Programează',
  noFree: 'Fără intervale libere',
  today: 'azi',
  cash: 'Casa azi',
  casa: 'Raport de casă',
  mdl: 'MDL',
  view: 'Vedere',
  compact: 'compactă',
  full: 'detaliată',
} as const

/* «compactă» — строка в одну линию (карточка в 146 px на 1366 уводила стойку на экраны вниз), «detaliată» —
   карточка с кнопками; выбор помнит компьютер (удобство места), без памяти — компактный */
const VIEW_KEY = 'dp_ag_view'

function storedCompact(): boolean {
  try { return localStorage.getItem(VIEW_KEY) !== 'full' } catch { return true }
}

function rememberCompact(on: boolean): void {
  try { if (on) localStorage.removeItem(VIEW_KEY); else localStorage.setItem(VIEW_KEY, 'full') } catch { /* без памяти */ }
}

interface Props {
  minical: DashMiniCal
  agenda: DashAgenda
  /** Канва дня — из неё «Primul loc liber» и цвета врачей. */
  canvas: DashCanvasModel
  desk: Desk
  /** День экрана: ссылка «смотреть все» ведёт в список ЭТОГО дня. */
  date: string
  /** Метка времени для минут ожидания; меняется раз в минуту. */
  waitTick: number
  busy: boolean
  onCard: (id: number) => void
  /** Бронь без пациента: окно «Completează pacientul». */
  onHold?: ((id: number) => void) | undefined
  /** Правая кнопка по строке повестки: то же меню, что у блока в сетке. */
  onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
  /** Отметка звонка в «De confirmat» — команда панели. */
  onCall: (id: number, result: CallResult) => void
  /** Что приехало прямо сейчас: этим строкам ставится `fresh`. */
  fresh: ReadonlySet<number>
  /** У кого сменился статус в последнем конверте: строкам ставится `moved`. */
  moved?: ReadonlySet<number> | undefined
  /** Поток пациента: следующий статус одной кнопкой — команда панели. */
  onFlow: (id: number, to: FlowTo) => void
  /** Матрица кнопок исхода: из неё — слова статусов на вкладках потока. */
  actions: DashActions
  /** «Programează» у первого свободного часа — тот же диалог, что у ячейки. */
  onSlot: (dk: string, name: string, hour: string, minute: number) => void
  /** Исход визита прошлого дня из «Nefinalizate» — та же команда статуса. */
  onStatus?: ((id: number, to: string) => void) | undefined
  /** После «Mută» и крестика раздела «Locuri eliberate» — спросить канал. */
  onPlaces?: (() => void) | undefined
  /** Якорь адреса: `#locuri-eliberate` раскрывает раздел мест. */
  placesHash?: string | undefined
  /** Счётчик «Deschide locurile» плашки: каждый щелчок раскрывает раздел мест. */
  placesAsk?: number | undefined
}

export function DashRail(
  { minical, agenda, canvas, desk, date, waitTick, busy, onCard, onHold, onCardMenu, onCall, fresh,
    moved = NO_MARKS, onFlow, actions, onSlot, onStatus, onPlaces, placesHash = '', placesAsk = 0 }: Props,
) {
  // поток — только у СЕГОДНЯ: в чужом дне «опаздывает» и «ждёт» не значат ничего
  const flow = agenda.today ? flowOf(agenda.items, waitTick) : null
  const labels = flowLabels(actions)
  return (
    <>
      <MiniCal cal={minical} />
      {/* под календарём, а не над ним: календарь регистратуре нужнее */}
      <PlacesSection earlier={desk.earlier} busy={busy} onDone={() => onPlaces?.()} hash={placesHash} ask={placesAsk} />
      <Agenda agenda={agenda} date={date} waitTick={waitTick} onCard={onCard} onHold={onHold}
        onCardMenu={onCardMenu} fresh={fresh} moved={moved} flow={flow} labels={labels}
        busy={busy} onFlow={onFlow} />
      <FreeCard canvas={canvas} date={date} waitTick={waitTick}
        desk={desk} busy={busy} onSlot={onSlot} />
      <DeskCard desk={desk} busy={busy} onCall={onCall} onStatus={onStatus} />
    </>
  )
}

/** Следующий шаг визита в «Toate» — как у вкладок потока; слово кнопки — из матрицы сервера (`labels`). */
const NEXT_OF: Record<string, FlowTo> = { confirmed: 'waiting', waiting: 'arrived', arrived: 'done' }

/** Пустая пометка — одна ссылка на всех. */
const NO_MARKS: ReadonlySet<number> = new Set()

/** Пустой день — ДРУГОЕ дерево, а не пустой список: без счётчика, без списка
 *  и без ссылки «смотреть все». */
function Agenda(
  { agenda, date, waitTick, onCard, onHold, onCardMenu, fresh, moved, flow, labels, busy, onFlow }: {
    agenda: DashAgenda; date: string; waitTick: number
    onCard: (id: number) => void; onHold?: ((id: number) => void) | undefined; onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
    fresh: ReadonlySet<number>; moved: ReadonlySet<number>
    /** Вкладки потока над повесткой; null — чужой день, вкладок нет. */
    flow: Flow | null; labels: FlowLabels; busy: boolean; onFlow: (id: number, to: FlowTo) => void
  },
) {
  const [tab, setTab] = useState<FlowTab>('all')
  const [compact, setCompact] = useState(storedCompact)
  const pick = (on: boolean): void => { setCompact(on); rememberCompact(on) }
  const holds = agenda.holds ?? []
  if (!agenda.items.length && !holds.length) {
    return (
      <div className="agenda">
        <div className="ag-h"><b>{T.agenda}</b></div>
        <p className="hint dp-ag-empty">{T.empty}</p>
      </div>
    )
  }
  const t: FlowTab = flow ? tab : 'all'
  /* сворачивается заголовком и помнит это; свёрнутая оставляет счётчик дня; без прыжка — `Fold` */
  return (
    <Fold id="agenda" className={`agenda${compact ? ' cmp' : ''}`} headClass="ag-h" defaultOpen={false} head={
      <>
        <b>{T.agenda}</b>
        <span>{agenda.count} {agenda.count === 1 ? T.one : T.many}</span>
        {/* вид — в шапке: под списком переключатель уезжал из-под курсора; щелчок по нему блок не сворачивает */}
        <span className="ag-view" role="group" aria-label={T.view}
          onClick={(e) => { e.preventDefault(); e.stopPropagation() }}>
          <button type="button" aria-pressed={compact} data-t={T.compact} onClick={() => pick(true)}>{T.compact}</button>
          <button type="button" aria-pressed={!compact} data-t={T.full} onClick={() => pick(false)}>{T.full}</button>
        </span>
      </>
    }>
      {flow && <FlowBar tab={t} onTab={setTab} flow={flow} total={agenda.count} labels={labels} />}
      {/* `.ag-l` — постоянный узел: пересоздание роняло бы прокрутку на каждом ответе канала; на вкладке потока он
          невидим (не `hidden`), вкладка лежит поверх в `.ag-stack` — высота блока не прыгает */}
      <div className="ag-stack">
        {flow && t !== 'all' && (
          /* ключ по вкладке: другая вкладка — другой узел, и он проявляется; обновление канала узел не пересоздаёт */
          <FlowList key={t} kind={t} rows={flow[t]} labels={labels} busy={busy} onCard={onCard} onFlow={onFlow}
            moved={moved} />
        )}
        {/* `aria-hidden` — невидимый список и для читалки, и для запросов по роли */}
        <div className={`ag-l${t !== 'all' ? ' off' : ''}`} aria-hidden={t !== 'all' || undefined}>
        {withHolds(agenda.items, holds).map((it) => {
          if ('hold' in it) return <HoldRow key={it.id} it={it} busy={busy} fresh={fresh.has(it.id)} onOpen={onHold} />
          const wait = it.wait_since ? waitLabel(it.wait_since, waitTick) : null
          /* кнопка следующего шага — только СЕГОДНЯ: в чужом дне «пришёл»
             не значит ничего, там исходы ставят из карточки визита */
          const to = flow ? NEXT_OF[it.status] : undefined
          const late = it.status === 'confirmed' ? it.late : undefined
          const said = it.badge.by ? ` · ${it.badge.by}` : ''
          return (
            <div key={it.id}
              className={`ag-i${it.state === 'past' ? ' past' : ''}${it.status === 'done' ? ' done' : ''}`
                + (fresh.has(it.id) ? ' fresh' : '') + (moved.has(it.id) ? ' moved' : '')}
              data-appt={it.id}
              title={compact ? [it.service, it.comment && `${T.comment}: ${it.comment}`].filter(Boolean).join(' · ') : undefined}
              /* завершённый — серая полоса, не цвет услуги, как у блока сетки */
              style={{ borderLeftColor: it.status === 'done' ? 'var(--text3)' : it.bar }}
              onClick={(e) => { noteOrigin(e.currentTarget); onCard(it.id) }}
              onContextMenu={(e) => { e.preventDefault(); onCardMenu?.(it.id, e.clientX, e.clientY) }}>
              <div className="ag-r">
                <span className="ag-t">{it.time}</span>
                <div className="ag-b">
                  {/* значок «есть комментарий», текст — подсказкой */}
                  <b>{it.name}{it.comment && (
                    <> <span className="ag-cmt" title={`${T.comment}: ${it.comment}`}>
                      <Icon name="chat" /></span></>
                  )}</b>
                  <small>{it.service}{it.room_id === CONTROL ? <b className="ag-ctl"> · {T.control}</b> : null}</small>
                  <div className="ag-chips">
                    {/* срочность — чип со значком, не только цветом; слово и класс плашки — с сервера */}
                    {it.badge.cls === 'bad'
                      ? <span className="chip urg"><Icon name="excl" />{it.badge.label}</span>
                      /* в компактной строке две плашки вытеснили бы имя: опаздывающий и так придёт */
                      : !(compact && late) && (
                        <span className={`pl-badge ${it.badge.cls}`} title={compact && said ? it.badge.label + said : undefined}>
                          {it.badge.label}{!compact && said}</span>
                      )}
                    {late && (
                      <span className="ag-late" title={CALL_WORDS.lateDone.replace('{n}', String(late.min))}><Icon name="clock" />
                        <span className="g-lead">{CALL_WORDS.lateLead}</span>{CALL_WORDS.lateMin.replace('{n}', String(late.min))}</span>
                    )}
                    {wait && <span className={`wait-min${wait.long ? ' long' : ''}`}>{wait.text}</span>}
                  </div>
                </div>
              </div>
              {/* «Consultație» — запись приёма визита (зуб уже на блоке сетки), только у визита с пациентом;
                  обе кнопки гасят всплытие: строка кликабельна целиком */}
              {(to || it.patient_id !== null) && (
                <div className="ag-acts">
                  {to && (
                    <button type="button" className="savebtn ag-next" disabled={busy}
                      aria-label={`${labels[to]}: ${it.name}`}
                      onClick={(e) => { e.stopPropagation(); onFlow(it.id, to) }}>
                      {labels[to]}
                    </button>
                  )}
                  {it.patient_id !== null && (
                    <AppLink className="ag-odo" title={T.cons} href={`/admin/visit/${it.id}?back=${encodeURIComponent(`/admin?date=${date}`)}`}
                      onClick={(e) => e.stopPropagation()}>
                      <Icon name="med" /><span className="ag-lbl">{T.cons}</span>
                    </AppLink>
                  )}
                  {/* «Anamneză»: фиша на «Date pacient» с раскрытым опросником */}
                  {it.patient_id !== null && (
                    <AppLink className="ag-anam" title={T.anam} href={`/admin/patient/${it.patient_id}?tab=date&anamneza=1`}
                      onClick={(e) => e.stopPropagation()}>
                      <Icon name="note" /><span className="ag-lbl">{T.anam}</span>
                    </AppLink>
                  )}
                </div>
              )}
            </div>
          )
        })}
        </div>
      </div>
      <div className="ag-foot">
        <AppLink className="ag-all" href={`/admin/all?date=${date}`}>{T.all}</AppLink>
      </div>
    </Fold>
  )
}

/** Бронь — на своём часу среди незакрытых визитов: закрытые стоят внизу. */
function withHolds(items: DashAgendaItem[], holds: DashAgendaHold[]): (DashAgendaItem | OpenHold)[] {
  if (!holds.length) return closedLast(items)
  const open = holds.map((h): OpenHold => ({ ...h, status: 'confirmed' }))
  return closedLast<DashAgendaItem | OpenHold>([...items, ...open].sort((a, b) => a.start_ms - b.start_ms))
}

type OpenHold = DashAgendaHold & { status: 'confirmed' }

function HoldRow({ it, busy, fresh, onOpen }: {
  it: DashAgendaHold; busy: boolean; fresh: boolean; onOpen: ((id: number) => void) | undefined
}) {
  const open = (el: Element) => { noteOrigin(el); onOpen?.(it.id) }
  return (
    <div className={`ag-i dp-aghold${fresh ? ' fresh' : ''}`} data-appt={it.id} title={holdTip(it.hold)}
      onClick={(e) => open(e.currentTarget)}>
      <div className="ag-r">
        <span className="ag-t">{it.time}</span>
        <div className="ag-b">
          <b><Icon name="mobile" /> {it.name}</b>
          <small>{it.doctor} · {holdWho(it.hold)}</small>
        </div>
      </div>
      <div className="ag-acts">
        <button type="button" className="savebtn ag-next" disabled={busy} aria-label={`${FILL}: ${it.time}`} title={FILL}
          onClick={(e) => { e.stopPropagation(); open(e.currentTarget) }}>
          <Icon name="user" /><span className="ag-lbl">{FILL}</span>
        </button>
      </div>
    </div>
  )
}

/** «Primul loc liber»: свободный час врача по канве экрана, сегодня — по часам клиники; ниже — касса дня. */
function FreeCard({ canvas, date, waitTick, desk, busy, onSlot }: {
  canvas: DashCanvasModel; date: string; waitTick: number; desk: Desk; busy: boolean
  onSlot: (dk: string, name: string, hour: string, minute: number) => void
}) {
  const now = clinicNow(clinicTz(), new Date(waitTick))
  const rows = canvas.empty ? [] : freeSlots(canvas, freeStart(date, now))
  const cash = desk.collect
  if (!rows.length && !cash) return null
  return (
    <div className="dp-free">
      {/* врачи сворачиваются заголовком, касса под ними видна всегда: это не «первое свободное место» */}
      {rows.length > 0 && (
        <Fold id="free" className="dp-free-f" head={<h2>{T.free}</h2>} defaultOpen={false}>
      {rows.map((r) => (
        <div key={r.dk} className="dp-free-row">
          <span className="av sm" style={{ borderColor: r.hue }}>{r.initials}</span>
          <div className="dp-free-b">
            <b>{r.name}</b>
            <small>{r.hour === null ? T.noFree : `${now.day === date ? T.today : dm(date)} ${r.hour}`}</small>
          </div>
          <button type="button" className="dp-free-btn" disabled={busy || r.hour === null}
            aria-label={`${T.book} ${r.name} ${r.hour ?? ''}`.trim()}
            onClick={() => { if (r.hour !== null) onSlot(r.dk, r.name, `${r.hour.slice(0, 2)}:00`, Number(r.hour.slice(3))) }}>
            {T.book}
          </button>
        </div>
      ))}
        </Fold>
      )}
      {cash && (
        <div className="dk-cash">
          <span>{T.cash}: <b>{cash.cash.total_s} {T.mdl}</b>
            {cash.cash.parts.length > 0 && (
              <small> · {cash.cash.parts.map((p) => `${p.method} ${p.sum_s}`).join(' · ')}</small>
            )}
          </span>
          <AppLink className="dk-lnk" href={cash.casa_href}>{T.casa} ›</AppLink>
        </div>
      )}
    </div>
  )
}
