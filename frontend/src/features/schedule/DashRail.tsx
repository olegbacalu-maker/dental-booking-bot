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
import { freeSlots } from './free'
import { dm } from '../../utils/date'
import type { DashActions, DashAgenda, DashCanvasModel, DashMiniCal } from './dash'
import type { CallResult, Desk } from './desk'
import { CONTROL } from './move'

/* Правая колонка панели: мини-календарь, повестка, «Primul loc liber», списки
   стойки — по макету Олега (08.10, design/redesign-2026-10, промпт 1).

   ⛔ Порядок блоков — решение Олега (28.09 на показ: «поменял бы местами с
   Agenda zilei, поставил бы наверх»): календарь, повестка, потом стойка.
   Строка статистики дня снята (промпт: «единственное место со статистикой —
   Agenda zilei»): цифры живут в подзаголовке страницы и на плитке «Toate».
   ⭐ Списки стойки (De încasat, De confirmat, Plan fără programare) ОСТАЮТСЯ,
   хотя в макете их нет: это рабочие списки регистратуры (Олег 28.09: «очень
   нравится»), пустые не рисуются — в тихий день колонка ровно как макет.
   ⛔ Колокольчика и «Programări noi din bot» тут НЕТ: бот удалён 03.11.2026,
   и в конверте их тоже нет. */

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

/* Вид повестки: «compactă» — строка в одну линию (те же люди, что в сетке;
   карточка в 146 px на 1366 уводила списки стойки на два-три экрана вниз),
   «detaliată» — прежняя карточка с кнопками. Выбор помнит компьютер: удобство
   места, не данные клиники; без памяти — компактный. */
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
  /** Правая кнопка по строке повестки: то же меню, что у блока в сетке. */
  onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
  /** Отметка звонка в «De confirmat» — команда панели. */
  onCall: (id: number, result: CallResult) => void
  /** Что приехало прямо сейчас: этим строкам ставится `fresh` (C26.5.4). */
  fresh: ReadonlySet<number>
  /** У кого сменился статус в последнем конверте: строкам ставится `moved` (06.11). */
  moved?: ReadonlySet<number> | undefined
  /** Поток пациента (03.10): следующий статус одной кнопкой — команда панели. */
  onFlow: (id: number, to: FlowTo) => void
  /** Матрица кнопок исхода: из неё — слова статусов на вкладках потока. */
  actions: DashActions
  /** «Programează» у первого свободного часа — тот же диалог, что у ячейки. */
  onSlot: (dk: string, name: string, hour: string) => void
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
  { minical, agenda, canvas, desk, date, waitTick, busy, onCard, onCardMenu, onCall, fresh,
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
      <Agenda agenda={agenda} date={date} waitTick={waitTick} onCard={onCard}
        onCardMenu={onCardMenu} fresh={fresh} moved={moved} flow={flow} labels={labels}
        busy={busy} onFlow={onFlow} />
      <FreeCard canvas={canvas} today={agenda.today} date={date} waitTick={waitTick}
        desk={desk} busy={busy} onSlot={onSlot} />
      <DeskCard desk={desk} busy={busy} onCall={onCall} onStatus={onStatus} />
    </>
  )
}

/** Следующий шаг визита в списке «Toate» — та же стрелка, что у вкладок потока:
 *  записан → пришёл → в кабинете → завершён. ⛔ Слово кнопки — из матрицы
 *  сервера (`labels`), второго словаря статусов здесь нет. */
const NEXT_OF: Record<string, FlowTo> = { confirmed: 'waiting', waiting: 'arrived', arrived: 'done' }

/** Пустая пометка — одна ссылка на всех. */
const NO_MARKS: ReadonlySet<number> = new Set()

/** Пустой день — ДРУГОЕ дерево, а не пустой список: без счётчика, без списка
 *  и без ссылки «смотреть все». */
function Agenda(
  { agenda, date, waitTick, onCard, onCardMenu, fresh, moved, flow, labels, busy, onFlow }: {
    agenda: DashAgenda; date: string; waitTick: number
    onCard: (id: number) => void; onCardMenu?: ((id: number, x: number, y: number) => void) | undefined
    fresh: ReadonlySet<number>; moved: ReadonlySet<number>
    /** Вкладки потока над повесткой; null — чужой день, вкладок нет. */
    flow: Flow | null; labels: FlowLabels; busy: boolean; onFlow: (id: number, to: FlowTo) => void
  },
) {
  const [tab, setTab] = useState<FlowTab>('all')
  const [compact, setCompact] = useState(storedCompact)
  const pick = (on: boolean): void => { setCompact(on); rememberCompact(on) }
  if (!agenda.items.length) {
    return (
      <div className="agenda">
        <div className="ag-h"><b>{T.agenda}</b></div>
        <p className="hint dp-ag-empty">{T.empty}</p>
      </div>
    )
  }
  const t: FlowTab = flow ? tab : 'all'
  /* Сворачивается заголовком (12.10, слово Олега) и помнит это на компьютере;
     свёрнутая оставляет счётчик дня. Почему без прыжка — `Fold`. */
  return (
    <Fold id="agenda" className={`agenda${compact ? ' cmp' : ''}`} headClass="ag-h" defaultOpen={false} head={
      <>
        <b>{T.agenda}</b>
        <span>{agenda.count} {agenda.count === 1 ? T.one : T.many}</span>
        {/* Вид повестки — в шапке блока: под списком переключатель уезжал из-под
            курсора на высоту списка при каждом переключении. Щелчок по нему блок
            не сворачивает и высоту колонки не держит — это дело заголовка.
            У свёрнутого блока его нет (app.css). */}
        <span className="ag-view" role="group" aria-label={T.view}
          onClick={(e) => { e.preventDefault(); e.stopPropagation() }}>
          <button type="button" aria-pressed={compact} data-t={T.compact} onClick={() => pick(true)}>{T.compact}</button>
          <button type="button" aria-pressed={!compact} data-t={T.full} onClick={() => pick(false)}>{T.full}</button>
        </span>
      </>
    }>
      {flow && <FlowBar tab={t} onTab={setTab} flow={flow} total={agenda.count} labels={labels} />}
      {/* ⛔ `.ag-l` — СТАБИЛЬНЫЙ узел с ключами по id: список прокручивается
          (max-height), и пересоздание контейнера роняло бы прокрутку при
          каждом ответе канала. Старая страница возвращала scrollTop руками
          именно потому, что подмена innerHTML его теряла.
          ⚠️ На вкладке потока узел ПРЯЧЕТСЯ, а не снимается — по той же
          причине: прокрутка «Toate» переживает и переключение вкладок.
          ⛔ Прячется НЕВИДИМОСТЬЮ, а не `hidden`, и вкладка ложится поверх
          него в одной клетке сетки `.ag-stack` (09.10, Олег: «нажимаю A venit —
          прыгает страница»; замер на 1903×1033: блок 639 → 177 px, колонка
          под ним подскакивала, на короткой странице уезжала и прокрутка).
          Высота блока на любой вкладке — высота списка «Toate». */}
      <div className="ag-stack">
        {flow && t !== 'all' && (
          /* ключ по вкладке (06.11): другая вкладка — другой узел списка, и
             он проявляется; обновление канала узел не пересоздаёт */
          <FlowList key={t} kind={t} rows={flow[t]} labels={labels} busy={busy} onCard={onCard} onFlow={onFlow}
            moved={moved} />
        )}
        {/* `aria-hidden` — невидимый список и для читалки, и для запросов по роли */}
        <div className={`ag-l${t !== 'all' ? ' off' : ''}`} aria-hidden={t !== 'all' || undefined}>
        {closedLast(agenda.items).map((it) => {
          const wait = it.wait_since ? waitLabel(it.wait_since, waitTick) : null
          /* кнопка следующего шага — только СЕГОДНЯ: в чужом дне «пришёл»
             не значит ничего, там исходы ставят из карточки визита */
          const to = flow ? NEXT_OF[it.status] : undefined
          return (
            <div key={it.id}
              className={`ag-i${it.state === 'past' ? ' past' : ''}${it.status === 'done' ? ' done' : ''}`
                + (fresh.has(it.id) ? ' fresh' : '') + (moved.has(it.id) ? ' moved' : '')}
              data-appt={it.id}
              title={compact ? [it.service, it.comment && `${T.comment}: ${it.comment}`].filter(Boolean).join(' · ') : undefined}
              /* завершённый — серая полоса, не цвет услуги (09.10, как у блока сетки) */
              style={{ borderLeftColor: it.status === 'done' ? 'var(--text3)' : it.bar }}
              onClick={(e) => { noteOrigin(e.currentTarget); onCard(it.id) }}
              onContextMenu={(e) => { e.preventDefault(); onCardMenu?.(it.id, e.clientX, e.clientY) }}>
              <div className="ag-r">
                <span className="ag-t">{it.time}</span>
                <div className="ag-b">
                  {/* значок «есть комментарий» (03.10, просьба Олега), текст — подсказкой */}
                  <b>{it.name}{it.comment && (
                    <> <span className="ag-cmt" title={`${T.comment}: ${it.comment}`}>
                      <Icon name="chat" /></span></>
                  )}</b>
                  <small>{it.service}{it.room_id === CONTROL ? <b className="ag-ctl"> · {T.control}</b> : null}</small>
                  <div className="ag-chips">
                    {/* срочность — чип со значком, не только цветом (макет);
                        слово и класс плашки — с сервера */}
                    {it.badge.cls === 'bad'
                      ? <span className="chip urg"><Icon name="excl" />{it.badge.label}</span>
                      : <span className={`pl-badge ${it.badge.cls}`}>{it.badge.label}</span>}
                    {wait && <span className={`wait-min${wait.long ? ' long' : ''}`}>{wait.text}</span>}
                  </div>
                </div>
              </div>
              {/* Вторая кнопка — «Consultație» (09.10, слово Олега: зуб уже
                  стоит на блоке сетки, в повестке врачу нужнее запись приёма
                  этого визита): страница /admin/visit/{id}, «Înapoi» — в этот
                  же день панели. ⛔ Только у визита С ПАЦИЕНТОМ: у легаси-строки
                  без него приёму некуда писаться.
                  ⛔ Обе кнопки останавливают всплытие: строка кликабельна
                  целиком, и без этого одно нажатие делало бы два действия. */}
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
                  {/* «Anamneză» (09.10, слово Олега: «кнопку на главной возле
                      Consultație»): фиша на «Date pacient» с раскрытым опросником */}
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

/**
 * «Primul loc liber» (макет): по врачу — ближайший свободный целый час
 * показанного дня и кнопка «Programează», которая открывает ТОТ ЖЕ диалог,
 * что ячейка сетки, с врачом и часом. Внизу — касса дня (только тому, кому
 * положены деньги: `collect` иначе `null`).
 * ⚠️ Считается по канве на экране (`free.ts`), сегодня — от следующего
 * целого часа по часам КЛИНИКИ (`clinicNow`), а не устройства.
 */
function FreeCard({ canvas, today, date, waitTick, desk, busy, onSlot }: {
  canvas: DashCanvasModel; today: boolean; date: string; waitTick: number; desk: Desk; busy: boolean
  onSlot: (dk: string, name: string, hour: string) => void
}) {
  const now = today ? clinicNow(clinicTz(), new Date(waitTick)) : null
  const rows = canvas.empty ? [] : freeSlots(canvas, now)
  const cash = desk.collect
  if (!rows.length && !cash) return null
  return (
    <div className="dp-free">
      {/* врачи сворачиваются заголовком (12.10), касса под ними видна всегда:
          это другая строка, не «первое свободное место» */}
      {rows.length > 0 && (
        <Fold id="free" className="dp-free-f" head={<h2>{T.free}</h2>} defaultOpen={false}>
      {rows.map((r) => (
        <div key={r.dk} className="dp-free-row">
          <span className="av sm" style={{ borderColor: r.hue }}>{r.initials}</span>
          <div className="dp-free-b">
            <b>{r.name}</b>
            <small>{r.hour === null ? T.noFree : `${today ? T.today : dm(date)} ${r.hour}`}</small>
          </div>
          <button type="button" className="dp-free-btn" disabled={busy || r.hour === null}
            aria-label={`${T.book} ${r.name} ${r.hour ?? ''}`.trim()}
            onClick={() => { if (r.hour !== null) onSlot(r.dk, r.name, r.hour) }}>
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
