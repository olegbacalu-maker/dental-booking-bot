import { DashLab } from '../lab/DashLab'
import { DashStock } from '../stock/DashStock'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { CardDialog } from './CardDialog'
import { CardMenu, type CardMenuAt } from './CardMenu'
import { asApiError, type ApiResult } from '../../services/api'
import { pollLive } from '../../services/live'
import { ApiError } from '../../types/api'
import { dm, shift } from '../../utils/date'
import { defaultReload, useLive, type LiveSeed } from '../../hooks/useLive'
import { queryParam, useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { DashCanvas } from './DashCanvas'
import { DashRail } from './DashRail'
import { MoveDialog } from './MoveDialog'
import type { NextAsk } from './next'
import { NextVisit } from './NextVisit'
import { NoteDialog } from './NoteDialog'
import { Reschedule } from './Reschedule'
import { SlotDialog } from './SlotDialog'
import { clinicNow, clinicTz, useClockTick } from './dashFx'
import {
  canvasAppt, canvasBlocks, canvasColName, canvasDrag, canvasNote, canvasOpenHours, canvasOthers, canvasRooms,
  canvasRoomsOf, controlSlot, dash, livePath,
  type DashAppt, type DashModel, type DashNote,
} from './dash'
import type { Slot } from './slot'
import { freshOf, movedOf, readSeen, vinOf, writeSeen, FRESH_MS, MOVED_MS, VIN_MS } from './fresh'
import {
  answerDay, answerKeys, newAnswers, newPlaces, placeKeys, stackAnswers, stackPlaces, type Plate, type PlacePlate,
} from './answers'
import { AnswerToasts } from './AnswerToasts'
import type { DeskAnswer } from './desk'
import { useLastShown, useLingering, useOpening } from '../../utils/motion'
import { hhmm, sameSlot, type Drag, type Target } from './move'

/**
 * Панель дня (`/admin`) на React — C26.5.2.
 *
 * ⭐ Единственный ЖИВОЙ экран клиента: остальные освежаются переходом и
 * ответом действия, а этот обязан узнавать о брони со второго рабочего места
 * сам. Держит это `useLive`: канал данных, 204 «не менялось», отпечаток от
 * того же, что отправлено.
 * ⭐ Экран ПИШЕТ: карточка, пустой час, заметка и перенос отправляют команды
 * (C26.5.3-e и -f). Состояние после любой из них приезжает ОДНОЙ дверью —
 * каналом, — и локального мира расписания у React нет.
 * ⛔ Баннер `?msg=` обязан быть на ПЕРВОЙ отрисовке, а не после первого ответа
 * канала: на `/admin` приземляется `no_access` со всей программы. Он приезжает
 * моделью оболочки (B1, `frame.msg`) и этого экрана не касается.
 * ⭐ ДЕНЬ — из АДРЕСА, шапка — из ЭХА КАНАЛА (решение Олега 24.09). Пустой
 * `?date=` уходит в канал пустым и значит «сегодня сервера»: в полночь канал
 * сам приносит новый день вместе с его подписью. До 24.09 день и подпись ехали
 * параметрами узла, а узел описывает ДОКУМЕНТ, то есть момент загрузки:
 * вкладка, оставленная на ночь, утром опрашивала и показывала вчера.
 * ⭐ Канал упал — экран повторяет сам и даёт «Reîncarcă» (решение Олега 12.10).
 * ⚠️ Цена названа: шапка приходит вместе с панелью первым ответом канала, а не
 * первым кадром. Мигания нет — шапка не рисуется раньше данных, а приходит с
 * ними одним кадром.
 */
const T = {
  /* ⚠️ Слово взято у легаси (`MSG_BANNER["mv_gone"]`), а не придумано: та же
     ситуация там называется так же. Хвост «reîmprospătați pagina» убран —
     панель освежается сама, и советовать перезагрузку значило бы врать. */
  gone: 'Programarea nu mai există.',
  /* Шапка дня. ⚠️ Слова те же, что печатал `_date_nav`/`_day_tabs`: это не
     новый текст, а переезд существующего к своему экрану. */
  today: 'Azi',
  prevDay: 'Ziua precedentă',
  nextDay: 'Ziua următoare',
  period: 'Perioadă',
  day: 'Zi',
  week: 'Săptămâna',
  /* подзаголовок (08.10): «1 programare · 3% ocupare» */
  one: 'programare',
  many: 'programări',
  occ: 'ocupare',
  /* ⚠️ Слово СВОЁ, и это названо: у сервера его нет вовсе (снятие блокировки
     отвечает пустым кодом), а чужое — «Programarea nu mai există» — назвало бы
     заметку программой. */
  noteGone: 'Notița nu mai există.',
  /* отказ команды: ответа нет, а набранное в диалоге остаётся — повторить */
  offline: 'Programul nu răspunde. Reîncercați.',
  /* отказ канала (решение Олега 12.10): экран сам повторяет, кнопка — на
     случай, когда повтор не помогает (например, страница устарела) */
  down: 'Programul nu răspunde. Reîncercăm automat…',
  stopped: 'Panoul nu se mai actualizează singur. Reîncercăm automat…',
  reload: 'Reîncarcă',
  // запись ушла с экрана на другой день — те же слова, что у окна «Programare nouă»
  see: 'Vezi în jurnal ›',
} as const

/* Автоповтор упавшего канала. Короче периода опроса (12 с) намеренно: человек
   смотрит на отказ, а не на панель, и ждать ему нечего. Запрос — по
   127.0.0.1, повтор раз в пять секунд движку ничего не стоит. */
const RETRY_MS = 5_000

/* Два разных периода, как и в старом коде: линия «сейчас» — раз в 30 с,
   минуты ожидания — раз в минуту. Общий тик перерисовывал бы одно из них
   вдвое чаще нужного. */
const LINE_MS = 30_000
const WAIT_MS = 60_000

/**
 * Первый ответ канала — ЗАГРУЗЧИКОМ (B4, Олег на 1.31.2: «с любой страницы при
 * переходе на Dashboard та же проблема» — панель появлялась пустой и
 * заполнялась через круг по сети). Это не второй путь к данным: тот же
 * `pollLive` по тому же пути, ответ отдаётся `useLive` засевом и проходит
 * через тот же `nextLive`. Дальше — обычный опрос. Сессия кончилась —
 * загрузчик уводит на вход, как у всех экранов.
 */
export const loadDash: RouteLoad<LiveSeed<DashModel>> = async (signal, _p, q) => {
  const path = livePath(queryParam(q, 'date'))
  const res = await pollLive<DashModel>(path, '', signal)
  if (res.kind === 'signout') throw new ApiError({ kind: 'unauthenticated' }, 'signout')
  return { data: { path, res }, code: '', text: '', tone: 'ok' }
}

interface Props {
  /** Полная перезагрузка документа («Reîncarcă»). Подменяется в проверках —
   *  jsdom не умеет перезагрузок. */
  reload?: () => void
}

export function DashScreen({ reload = defaultReload }: Props = {}) {
  const at = useAddressDay()
  const navigate = useNavigate()
  /* Засев из загрузчика. Кадр ожидания (F5) — `'pending'`: канал ждёт, а не
     шлёт второй такой же запрос; загрузчик отказал — `null`: канал грузит сам,
     как и раньше, со своим отказом и повтором. */
  const { state: seedState } = useRouteLoad<LiveSeed<DashModel>>()
  const seed = seedState.status === 'ready' ? seedState.data
    : seedState.status === 'loading' ? 'pending' : null
  const rail = useRef<HTMLDivElement | null>(null)
  /* ⚠️ Вместе с номером хранится СНИМОК записи на момент клика — он и
     станет надгробием, если запись исчезнет. Снимок берётся в
     обработчике, а не в рендере: писать реф во время рендера нельзя, а
     `setState` в эффекте даёт каскад — оба запрещены линтом React, и оба
     запрещены по делу.
     ⭐ И показывает надгробие ровно то, что человек ОТКРЫВАЛ. */
  const [card, setCard] = useState<{ id: number; at: DashAppt } | null>(null)
  /* Меню по правой кнопке: номер записи и место у курсора. Надгробия у меню
     нет — исчезла запись, исчезло и меню: действовать не над чем. */
  const [menu, setMenu] = useState<CardMenuAt | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  /* ⛔ Надгробия у слота нет и не нужно: слот — не запись, а МЕСТО. Пока
     диалог открыт, час могли занять со второго рабочего места, и отвечает на
     это ОТКАЗ команды (`e`), а не исчезновение из конверта: своей проверки
     занятости на клиенте не заводится (`clash` — подсказка, сериализует
     сервер). Поэтому диалог живёт на трёх значениях клика и не смотрит в
     канву вовсе. */
  const [slot, setSlot] = useState<Slot | null>(null)
  /* Что приехало ПРЯМО СЕЙЧАС — номера, которых в прошлом конверте не было. */
  const [fresh, setFresh] = useState<ReadonlySet<number>>(NO_FRESH)
  /* У кого сменился статус в последнем конверте (06.11.2026): строка и блок
     на секунду подсвечиваются — видно, ЧТО изменилось, в том числе когда
     статус поставили с другого компьютера или планшета. */
  const [moved, setMoved] = useState<ReadonlySet<number>>(NO_FRESH)
  /* Кто только что ответил «Vin» ссылкой (Premium): галочка на блоке на миг — из разницы двух
     конвертов, как `moved`. */
  const [vin, setVin] = useState<ReadonlySet<number>>(NO_FRESH)
  /* Плашки «пациент ответил» (Premium, вид A): стопка внизу справа, новое — из разницы конвертов. */
  const [plates, setPlates] = useState<Plate[]>([])
  /* «Deschide locurile» плашки: каждый щелчок раскрывает раздел мест заново, даже при том же якоре. */
  const [placesAsk, setPlacesAsk] = useState(0)
  /* Окно визита другого дня, заказанное плашкой: откроется, когда канал принесёт тот день. */
  const [want, setWant] = useState<{ id: number; date: string } | null>(null)
  /* ⚠️ Со снимком, как у карточки, и по той же причине: заметку могли убрать
     со второго рабочего места, пока диалог открыт, — тогда на экране остаётся
     то, что человек ОТКРЫВАЛ, и слово о том, что этого больше нет. */
  const [note, setNote] = useState<{ id: number; at: DashNote } | null>(null)
  /* Перетаскивание (C26.5.3-f). ⛔ Между `dragstart` и `drop` живёт НАМЕРЕНИЕ,
     а не состояние: канва под курсором продолжает обновляться, и только на
     время самого броска хук придерживает применение — иначе приехавшие данные
     увезли бы блок из-под мыши. */
  const [drag, setDrag] = useState<Drag | null>(null)
  const [hover, setHover] = useState('')
  const [move, setMove] = useState<{ drag: Drag; target: Target } | null>(null)
  /* «Mută» окна визита: запись, снятая с канвы в момент нажатия */
  const [resched, setResched] = useState<Drag | null>(null)
  /* следующий визит: что окно завершённого визита отдало по кнопке блока */
  const [nextAsk, setNextAsk] = useState<NextAsk | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  /* ⛔ Признак «команда в полёте» ставится СИНХРОННО, рефом, и предикат
     читает его в момент тика: состояние доехало бы до хука кадром позже, а
     команда длиной в круг по 127.0.0.1 в этот кадр укладывается. */
  const flying = useRef(false)
  /* ⚠️ Версия — та, с которой загружена ЭТА страница: разошлась с ответом,
     значит exe обновили под открытой вкладкой, и новые данные нельзя
     вклеивать в старый код — вкладка перезагрузится сама. */
  const version = document.body.dataset.v ?? ''
  /* ⛔ `hold` держит ровно два случая, и оба недолгие: команда в полёте и
     ИДУЩИЙ бросок. Открытый диалог сюда не входит — иначе рабочее место с
     забытой открытой карточкой перестало бы узнавать о бронях, оставаясь
     живым НА ВИД (ровно `panel.js`, от которого уходим).
     ⚠️ Предикат над рефами, а не булев проп: проп доезжает до хука кадром
     позже, а бросок и круг по 127.0.0.1 в этот кадр укладываются. */
  const dragging = useRef(false)
  const startDrag = useCallback((d: Drag | null) => {
    /* ⚠️ Реф ставится В ОБРАБОТЧИКЕ, а не в рендере: писать реф во время
       рендера нельзя, а состояние доехало бы до предиката кадром позже — как
       раз к моменту, когда данные уже увезли бы блок из-под мыши. */
    dragging.current = d !== null
    setDrag(d)
  }, [])
  /* повод колокольчика «loc liber» ведёт сюда якорем: раздел мест раскрывается сам */
  const { hash } = useLocation()
  const { state, retry, refresh } = useLive<DashModel>(
    livePath(at), version,
    { hold: () => flying.current || dragging.current, seed })
  /* ⭐ Автоповтор отказа (решение Олега 12.10). Повтор — ТОТ ЖЕ путь, что
     кнопка «Reîncearcă» до него: `retry` сбрасывает состояние и заново
     подписывает канал. Не помог — отказ вернётся, и эффект поставит
     следующий таймер; ожил — экран станет панелью сам, без участия человека.
     ⚠️ Таймер на смене признака, а не интервал: повтор переводит экран в
     загрузку, признак гаснет и чистит таймер, и два повтора внахлёст
     невозможны. */
  const down = state.status === 'failed' || state.status === 'stopped'
  useEffect(() => {
    if (!down) return
    const t = setTimeout(retry, RETRY_MS)
    return () => clearTimeout(t)
  }, [down, retry])
  const lineTick = useClockTick(LINE_MS)
  const waitTick = useClockTick(WAIT_MS)

  /* ⛔ Смена дня под открытым экраном — полночь на адресе без даты — это
     «перезагрузка страницы», как у дня (решение Олега 24.09 для формы записи):
     диалоги прежнего дня закрываются, и набранное в них на новый день не
     переезжает. Оставь их — и карточка вчерашней записи назвала бы её
     исчезнувшей (в конверте нового дня её нет), а пустой час или перенос
     записали бы на НОВЫЙ день то, что набирали для прежнего.
     ⚠️ Поправка во время отрисовки, а не эффектом: `setState` в эффекте даёт
     каскад — тот же приём, что в `useRouteLoad`. */
  const onDay = state.data?.date ?? ''
  const [day, setDay] = useState(onDay)
  if (onDay !== day) {
    setDay(onDay)
    if (day !== '' && onDay !== '') {
      setCard(null)
      setNote(null)
      setSlot(null)
      setMove(null)
      setResched(null)
      setNextAsk(null)
    }
  }
  /* Плашка ответа про визит другого дня (завтра): адрес уже сменён, окно открывается, когда
     приехал тот день. Поправка во время отрисовки, как смена дня выше (и ПОСЛЕ неё: смена дня
     закрывает окна прежнего, а это окно — уже нового). Визита в том дне нет — молча ничего. */
  if (want && state.data && state.data.date === want.date) {
    const a = findAppt(state.data, want.id)
    setWant(null)
    if (a) setCard({ id: want.id, at: a })
  }

  /* ⛔ Класс `anim` снимается ЗДЕСЬ, и снимать его больше некому. Ставит его
     каркас всякой странице (`core/layout.py`), а снимал единственный —
     `apply()` живого опроса `panel.js`, который на React-странице не
     запускается вовсе. Оставь как есть — и `.anim .ag-i`, `.anim .spark`,
     `.anim .statbar>div` переигрывали бы входную анимацию на КАЖДОМ новом
     узле, приехавшем каналом, вечно. Сцена этого не поймала бы: анимация CSS
     мутацией DOM не является.
     ⚠️ На ПЕРВОМ обновлении, а не на первой отрисовке, и это буквальный
     перенос старого поведения: у легаси первая отрисовка серверная и
     анимируется, а снимает класс первый же `apply`, то есть первое
     ИЗМЕНЕНИЕ. Сними на первой — и анимация входа оборвалась бы на середине.
     ⚠️ Сравнение по ссылке, а не счётчик: `StrictMode` (`main.tsx`) зовёт
     эффекты дважды, и счётчик добрался бы до двух на первой же отрисовке. */
  const shown = useRef<DashModel | null>(null)
  /* Память дня для подсветки приехавшего. ⛔ В ПЕРВЫЙ раз читается из
     хранилища — её мог оставить легаси-экран этой же вкладки, и ключ у них
     общий; дальше ведётся здесь.
     ⛔ Память — НА ДЕНЬ, как и ключ хранилища. В полночь адрес без даты
     приносит новый день, и снимок прошлого дня подсветил бы весь новый как
     «только что приехал». Другой день читается из хранилища: первый его
     показ не подсвечивает ничего. */
  const seen = useRef<{ day: string; ids: string[] } | null>(null)
  /* Статусы прошлого конверта — для подсветки сменившегося. ⛔ Только в
     памяти экрана и НА ДЕНЬ: первый показ дня (и возврат на главную с другого
     экрана) сравнивать не с чем и не подсвечивает ничего. */
  const statuses = useRef<{ day: string; map: Map<string, string> } | null>(null)
  /* Отметки звонка прошлого конверта (с каналом) — для галочки «Vin»; на день, как `statuses`. */
  const calls = useRef<{ day: string; map: Map<string, string> } | null>(null)
  /* Ключи ответов прошлого конверта (`desk.answers`). ⛔ Только в памяти экрана: первый показ —
     `null`, и ночные ответы не всплывают. `desk` — про сегодня, не про день листания: день не важен. */
  const answered = useRef<Set<string> | null>(null)
  /* Ключи новостей о местах прошлого конверта (`desk.earlier`) — по тем же правилам. */
  const placed = useRef<Set<string> | null>(null)
  useEffect(() => {
    const d = state.data
    if (!d || shown.current === d) return
    if (shown.current) document.documentElement.classList.remove('anim')
    shown.current = d
    const ids = idsOf(d)
    const was = seen.current?.day === d.date ? seen.current.ids : readSeen(d.date)
    seen.current = { day: d.date, ids }
    writeSeen(d.date, ids)
    /* ⛔ Подсветка родится ТОЛЬКО здесь, из разницы двух конвертов. Никакое
       локальное действие её не ставит: «приехало» — это то, что сказал канал,
       а не то, что мы сами сделали минуту назад. */
    const got = freshOf(was, ids)
    if (got.length) setFresh(new Set(got.map(Number)))
    /* ⛔ И «сменился статус» — оттуда же, из разницы двух конвертов: своя
       команда состояния не несёт, чужая приходит опросом, и обе видны
       одинаково. Опрос без изменений (204) сюда не доходит вовсе. */
    const now = statusOf(d)
    const before = statuses.current?.day === d.date ? statuses.current.map : null
    statuses.current = { day: d.date, map: now }
    const turned = movedOf(before, now)
    if (turned.length) setMoved(new Set(turned.map(Number)))
    /* «Vin» ссылкой — оттуда же: отметка стала `ok` каналом `sms` */
    const cNow = callOf(d)
    const cBefore = calls.current?.day === d.date ? calls.current.map : null
    calls.current = { day: d.date, map: cNow }
    const yes = vinOf(cBefore, cNow)
    if (yes.length) setVin(new Set(yes.map(Number)))
    /* плашки ответа: только новое с прошлого опроса */
    const list = d.desk.answers
    const fresher = newAnswers(answered.current, list)
    answered.current = answerKeys(list)
    if (fresher.length) setPlates((p) => stackAnswers(p, fresher))
    /* плашки о местах — включены вместе с плашками ответа: та же галочка «Anunță pe ecran» */
    const on = list != null
    const gotPlaces = newPlaces(placed.current, d.desk.earlier)
    placed.current = placeKeys(d.desk.earlier, on)
    if (gotPlaces.length && on) setPlates((p) => stackPlaces(p, gotPlaces))
    if (!on) setPlates((p) => (p.length ? [] : p))
  }, [state.data])

  /* ⛔ Пометку снимает ТАЙМЕР, а не `animationend`: под
     `prefers-reduced-motion` анимации нет вовсе, события не будет, и пометка
     осталась бы навсегда. У легаси её не снимали никогда — там узел умирал при
     первой же подмене, а здесь он живёт, и залипшая пометка означала бы, что
     вторая такая же запись уже не мигнёт. */
  useEffect(() => {
    if (!fresh.size) return
    const t = setTimeout(() => setFresh(NO_FRESH), FRESH_MS)
    return () => clearTimeout(t)
  }, [fresh])

  /* та же пометка-на-таймере у сменившегося статуса */
  useEffect(() => {
    if (!moved.size) return
    const t = setTimeout(() => setMoved(NO_FRESH), MOVED_MS)
    return () => clearTimeout(t)
  }, [moved])

  /* и у галочки «Vin» */
  useEffect(() => {
    if (!vin.size) return
    const t = setTimeout(() => setVin(NO_FRESH), VIN_MS)
    return () => clearTimeout(t)
  }, [vin])

  const dropPlate = useCallback((key: string) => setPlates((p) => p.filter((x) => x.key !== key)), [])

  /* ⛔ Надгробие. Запись могли отменить или перенести со второго рабочего
     места, пока диалог открыт. Молча размонтировать нельзя — человек решит,
     что промахнулся мимо кнопки; врать «она есть» тоже нельзя. Диалог
     остаётся на ПОСЛЕДНЕМ известном блоке, говорит словом и запирает все
     кнопки: из надгробия ничего отправить нельзя, им можно только сказать
     «этого больше нет». */
  /* Уход (07.11, вторая волна): закрытое окно и меню стоят ещё ступень, пока
     гаснут по CSS; `open={false}` / `leaving` — их вид в это время. Без
     движения `shown` равно состоянию, и всё как было. */
  const cardL = useLingering(card)
  const menuL = useLingering(menu)
  const noteL = useLingering(note)
  const slotL = useLingering(slot)
  const moveL = useLingering(move)
  const reschedL = useLingering(resched)
  const nextL = useLingering(nextAsk)
  /* ⛔ Смотрит на ЖИВОЕ состояние (`card`, а не `cardL.shown`): закрытое окно
     гаснет со снимком открытия. Иначе запись, отменённая самим этим окном,
     приехала бы каналом за ступень затухания — и уходящее окно успело бы
     сказать «Programarea nu mai există». */
  const found = card === null ? null : findAppt(state.data, card.id)
  /* уходит — с тем, что было в последнем открытом кадре (после «Finalizat» это уже
     «finalizată» с блоком), а не со снимком щелчка */
  const openCard = useLastShown(cardL.shown?.id ?? null, found, cardL.leaving) ?? cardL.shown?.at ?? null
  const gone = card !== null && found === null
  const menuLive = menuL.shown === null ? null : findAppt(state.data, menuL.shown.id)
  const menuAt = useOpening(menuL.shown, menuLive)
  const menuCard = menuL.leaving ? menuAt : menuLive
  const foundNote = note === null ? null : findNote(state.data, note.id)
  const openNote = foundNote ?? noteL.shown?.at ?? null
  const noteGone = note !== null && foundNote === null

  /* Одно действие на обе команды. ⛔ Ответ состояния НЕ несёт: после команды
     экран спрашивает канал (`refresh()`), и путь к состоянию остаётся один.
     ⚠️ `refresh()` зовётся на ЛЮБОМ исходе, включая 409: «интервал занят»
     значит, что каноническое состояние уже изменилось под тобой, а отказ
     приходит без данных — человек прочтёт отказ и будет смотреть на
     несуществующую запись. */
  const act = useCallback(async (run: () => Promise<ApiResult<void>>,
    fail?: (text: string, code?: string, data?: unknown) => void) => {
    flying.current = true
    setBusy(true)
    try {
      const r = await run()
      if (r.text) setToast({ tone: r.tone, text: r.text })
      return true
    } catch (e) {
      const err = asApiError(e)
      /* `fail` — окно, которое остаётся открытым: плашка экрана под
         модальным окном не видна (top layer), слово отказа печатает оно само */
      const text = err.text || T.offline
      if (fail) fail(text, 'code' in err.failure ? err.failure.code : '',
          'data' in err.failure ? err.failure.data : undefined)
      else setToast({ tone: 'err', text })
      return false
    } finally {
      flying.current = false
      setBusy(false)
      refresh()
    }
  }, [refresh])

  /* Открыть карточку: снимок записи берётся ЗДЕСЬ, в обработчике клика. */
  const openById = (m: DashModel, id: number) => {
    const at = findAppt(m, id)
    if (at) setCard({ id, at })
  }

  /* Плашка ответа: окно визита. Визит сегодня (на показанном дне) — сразу; другого дня —
     переход на его день, окно откроется, когда канал его принесёт (`want`). */
  const openAnswer = (a: DeskAnswer) => {
    const d = state.data
    if (!d) return
    const day = answerDay(a, [d.desk.confirm_today, d.desk.confirm])
    if (day === null || day === d.date) { openById(d, a.id); return }
    setWant({ id: a.id, date: day })
    navigate(`/admin?date=${day}`)
  }

  const openPlace = (x: PlacePlate) => {
    const d = state.data
    if (!d) return
    if (x.p.kind === 'want' || x.p.appt === undefined) { setPlacesAsk((n) => n + 1); return }
    if (x.p.date === d.date) { openById(d, x.p.appt); return }
    setWant({ id: x.p.appt, date: x.p.date })
    navigate(`/admin?date=${x.p.date}`)
  }

  const openNoteById = (m: DashModel, id: number) => {
    const at = findNote(m, id)
    if (at) setNote({ id, at })
  }

  /* ⛔ Бросок на СВОЁ ЖЕ место — не перенос. Сервер такой запрос ПРИНИМАЕТ
     (`ok_move`) и пишет строку в летопись пациента, а летопись не
     переписывают. Получас при этом переносом считается: 09:00 → 09:30 —
     настоящее изменение. */
  const onDrop = useCallback((t: Target) => {
    setHover('')
    const d = drag
    startDrag(null)
    if (!d || sameSlot(d, t)) return
    setMove({ drag: d, target: t })
  }, [drag, startDrag])

  /*
   * Шапка дня — по ЭХУ канала: день, на который ответил сервер, и его подпись.
   * ⚠️ Рисуется и при остановке канала, и при отказе первой загрузки: листать
   * дни надо и тогда, когда данных нет, — иначе с упавшего канала было бы не
   * уйти никуда. Без данных ссылки
   * строятся от дня АДРЕСА (пусто или криво — сегодня по часам клиники), а
   * подписи нет вовсе: дни недели по-румынски знает только сервер.
   * ⛔ При ЗАГРУЗКЕ шапки нет: пришла бы раньше данных — и подпись вставала
   * бы в неё вторым кадром.
   * ⛔ Ссылки настоящие (`<a href>`), а не обработчики. Вкладка недели —
   * переход без перезагрузки (B4.1, `AppLink`: тот же `<a href>`, простой
   * щелчок перехватывает роутер); переход по дате на `/admin` пока — полная
   * загрузка документа, его очередь — третья ступень B4.
   */
  /* Клавиши листают от дня АДРЕСА, не от эха канала: второе нажатие до
     ответа сервера иначе считало бы от прежнего дня и топталось на месте. */
  useDayKeys(linkDay(at))

  const navNode = () => {
    const m = state.data
    const on = m ? m.date : linkDay(at)
    /* Инструменты дня по макету (08.10, промпт 1): две стрелки на день,
       «Azi», сегмент «Zi | Săptămâna». Подпись дня ушла в подзаголовок
       (`subNode`), кнопки ±7 дней и соседние даты сняты — их нет в макете.
       ⚠️ Стрелки — кнопки-иконки 44px с aria-label, дата соседнего дня —
       подсказкой: слепой переход «куда-то назад» хуже подписанного. */
    return (
      <div className="nav dp-daynav">
        <AppLink className="dp-ibtn" href={`/admin?date=${shift(on, -1)}`}
          title={`${T.prevDay} · ${dm(shift(on, -1))}`} aria-label={T.prevDay}>
          <Icon name="chev-l" />
        </AppLink>
        <AppLink className="dp-ibtn" href={`/admin?date=${shift(on, 1)}`}
          title={`${T.nextDay} · ${dm(shift(on, 1))}`} aria-label={T.nextDay}>
          <Icon name="chev-r" />
        </AppLink>
        <AppLink href="/admin">{T.today}</AppLink>
        <span className="dp-seg" role="group" aria-label={T.period}>
          <AppLink className="on" href={`/admin?date=${on}`} aria-current="page">{T.day}</AppLink>
          <AppLink href={`/admin/week?date=${on}`}>{T.week}</AppLink>
        </span>
      </div>
    )
  }

  /* Подзаголовок панели — из конверта (08.10, макет): дата словами, число
     записей и загрузка. Стоит в области подзаголовка шапки (сетка `.content`
     кладёт `.dp-react-root>.sub` туда же, куда `.content>.sub` оболочки), а
     оболочке сервер отдаёт пустую строку — двух подписей не бывает.
     ⛔ Число — из повестки, загрузка — из `occupancy`: те же цифры, что
     считали плитки, второго счёта здесь нет. Склонение: 1 → «programare». */
  const subNode = (m: DashModel) => (
    <div className="sub dp-daysub">
      <b>{m.day_long}</b> · {m.agenda.count} {m.agenda.count === 1 ? T.one : T.many}
      {' · '}{m.occupancy.value}% {T.occ}
    </div>
  )

  if (down) {
    /* ⚠️ Свой отказ, а не общий `LoadFailed`: тому нужен `ApiError`, а у
       живого канала исходов четыре и исключений среди них нет. Повтор идёт
       сам (эффект выше), кнопка — полная перезагрузка документа: она лечит и
       то, что повтор не вылечит (устаревшая страница, сломанный кадр). */
    return (
      <section className="dp-react-root">
        {navNode()}
        <div className="banner err" role="alert">
          {state.status === 'failed' ? T.down : T.stopped}
        </div>
        <p className="dp-actions">
          <button type="button" className="savebtn" onClick={() => reload()}>
            <Icon name="refresh" /> {T.reload}
          </button>
        </p>
      </section>
    )
  }
  if (!state.data) {
    /* `loading` и `leaving`: на уходе форму не показываем даже кадр.
       `aria-busy` — на ожидании: это же и первый кадр F5 (`hydrateFallback`). */
    return <section className="dp-react-root" aria-busy={state.status === 'loading' || undefined} />
  }

  const d = state.data
  return (
    <section className="dp-react-root">
      {navNode()}
      {subNode(d)}
      {/* учётка врача без привязки (22.10): пустая панель и слова сервера */}
      <Notice n={d.notice} />
      <DashLab m={d.lab} />
      <DashStock m={d.stock} />
      <div className="dash">
        <div className="dashmain">
          <DashCanvas model={d.canvas} rail={rail} waitTick={waitTick}
            lineTick={lineTick} onCard={(id) => openById(d, id)}
            onCardMenu={(id, x, y) => setMenu({ id, x, y })}
            onSlot={(dk, name, hour, minute, room) =>
              setSlot({ dk, name, hour, minute, ...(room ? { room } : {}) })}
            onNote={(id) => openNoteById(d, id)}
            drag={drag} hover={hover} onDrag={startDrag} onHover={setHover}
            onDrop={onDrop} fresh={fresh} moved={moved} vin={vin} />
          {/* ⛔ Без подсказки под сеткой (макет 08.10 — без строки-подсказки). */}
        </div>
        <div className="rail" ref={rail}>
          <DashRail minical={d.minical} agenda={d.agenda} canvas={d.canvas}
            desk={d.desk} date={d.date} waitTick={waitTick}
            busy={busy} onCard={(id) => openById(d, id)}
            onCardMenu={(id, x, y) => setMenu({ id, x, y })} fresh={fresh} moved={moved}
            onCall={(id, result) => { void act(() => dash.call(d.date, id, result)) }}
            onFlow={(id, to) => { void act(() => dash.status(d.date, id, to)) }}
            actions={d.actions}
            onSlot={(dk, name, hour) => setSlot({ dk, name, hour })}
            onStatus={(id, to) => { void act(() => dash.status(d.date, id, to)) }}
            onPlaces={refresh} placesHash={hash} placesAsk={placesAsk} />
        </div>
      </div>

      {menuL.shown !== null && menuCard && (
        <CardMenu at={menuL.shown} card={menuCard} actions={d.actions[menuCard.status] ?? []}
          busy={busy} onClose={closeMenu} leaving={menuL.leaving}
          onStatus={async (to) => {
            const ok = await act(() => dash.status(d.date, menuL.shown!.id, to))
            if (ok) setMenu(null)
            return ok
          }}
          onCall={(result) => act(() => dash.call(d.date, menuL.shown!.id, result))} />
      )}
      {cardL.shown !== null && openCard && (
        <CardDialog key={cardL.shown.id} open={!cardL.leaving} id={cardL.shown.id} card={openCard}
          /* ⛔ Кнопки приходят С СЕРВЕРА по состоянию записи. У надгробия их
             нет вовсе: действовать не над чем. */
          actions={gone ? [] : d.actions[openCard.status] ?? []}
          note={gone ? T.gone : ''}
          back={`/admin?date=${d.date}`} busy={busy}
          onClose={() => setCard(null)}
          onComment={(text) => act(() => dash.comment(d.date, cardL.shown!.id, text))}
          /* закрывает ли исход окно, решает оно само: после «Finalizat» остаётся */
          onStatus={(to) => act(() => dash.status(d.date, cardL.shown!.id, to))}
          wa={!gone}
          {...(gone ? {} : {
            onNext: (ask: NextAsk) => { setCard(null); setNextAsk(ask) },
            /* будущая запись пациента: на этом дне — её окно сразу, на другом — переход,
               окно откроется, когда канал принесёт тот день (`want`) */
            onJournal: (b: { id: number; date: string }) => {
              const at = findAppt(d, b.id)
              if (b.date === d.date && at) { setCard({ id: b.id, at }); return }
              setCard(null)
              setWant({ id: b.id, date: b.date })
              navigate(`/admin?date=${b.date}`)
            },
          })}
          onCall={(result) => act(() => dash.call(d.date, cardL.shown!.id, result))}
          onEarlier={(on) => act(() => dash.earlier(d.date, cardL.shown!.id, on))}
          /* ⛔ Смена процедуры — команда без состояния, как статус: новая
             подпись и длительность приезжают КАНАЛОМ (`refresh()` в `act`),
             а не из ответа. */
          onService={(sid, fail) => act(() => dash.service(d.date, cardL.shown!.id, sid), fail)}
          /* длительность (10.11) — так же: команда, новая длительность едет каналом */
          onDuration={(min, fail) => act(() => dash.duration(d.date, cardL.shown!.id, min), fail)}
          rooms={canvasRoomsOf(d.canvas, cardL.shown.id)}
          {...((qc) => (qc && !gone ? { onControl: () => { setCard(null); setSlot(qc) } } : {}))(
            controlSlot(d.canvas, cardL.shown.id, openCard.time))}
          onRoom={(room, fail) => act(() => dash.room(d.date, cardL.shown!.id, room), fail)}
          {...((what) => (what && !gone ? { onMove: () => { setCard(null); setResched(what) } } : {}))(
            canvasDrag(d.canvas, cardL.shown.id))} />
      )}
      {noteL.shown !== null && openNote && (
        /* ⛔ Кнопка приходит С СЕРВЕРА по состоянию заметки — той же матрицей,
           что печатает список дня. У надгробия её нет вовсе: действовать не над
           чем. ⚠️ Матрица знает два состояния из шести, и заметка, уведённая в
           чужой статус, честно остаётся без кнопок. */
        <NoteDialog key={noteL.shown.id} open={!noteL.leaving} note={openNote}
          actions={noteGone ? [] : d.note_actions[openNote.status] ?? []}
          gone={noteGone ? T.noteGone : ''}
          busy={busy} onClose={() => setNote(null)}
          onStatus={async (to) => {
            const ok = await act(() => dash.status(d.date, noteL.shown!.id, to))
            if (ok) setNote(null)
            return ok
          }} />
      )}
      {slotL.shown && (
        /* ⚠️ Ключ «врач|час» — тот же приём, что у карточки: другая ячейка =
           другой диалог, и набранное имя не переезжает на соседний час.
           ⛔ Данные — ИЗ КОНВЕРТА (`slotform`, `note_ends`), а не отдельным
           запросом: они постоянны, отпечаток не двигают, и второй двери к
           состоянию не появляется. */
        <SlotDialog key={`${slotL.shown.dk}|${slotL.shown.hour}|${slotL.shown.minute ?? ''}|${slotL.shown.room ?? ''}`} open={!slotL.leaving} slot={slotL.shown}
          date={d.date} form={d.slotform} noteEnds={d.note_ends} busy={busy}
          /* занятость стартов — подсказка по канве; отказ сервера приходит
             словом в само окно (`fail`) */
          taken={blocksOf(d, slotL.shown.dk)}
          rooms={canvasRooms(d.canvas, slotL.shown.dk)}
          others={canvasOthers(d.canvas, slotL.shown.dk)}
          onClose={() => setSlot(null)}
          onAdd={(b, fail) => act(() => dash.add(d.date, b), fail)}
          onNote={(b, fail) => act(() => dash.note(d.date, b), fail)} />
      )}
      {moveL.shown && (
        /* ⛔ Подсказку о помехе считает ЭКРАН по своей канве, а не диалог по
           модели: у дня и у панели разные модели и разный ключ колонки, а
           диалог переноса ОДИН на оба.
           ⚠️ И это именно подсказка: правду говорит сервер под `_BOOK_LOCK` —
           пока тянули, час мог занять второй администратор. */
        <MoveDialog open={!moveL.leaving} drag={moveL.shown.drag} target={moveL.shown.target} busy={busy}
          fromName={colName(d, moveL.shown.drag.dk)} toName={colName(d, moveL.shown.target.dk)}
          taken={blocksOf(d, moveL.shown.target.dk)} step={d.slotform.step}
          hours={canvasOpenHours(d.canvas, moveL.shown.target.dk)}
          rooms={canvasRooms(d.canvas, moveL.shown.target.dk)}
          others={canvasOthers(d.canvas, moveL.shown.target.dk)}
          onClose={() => setMove(null)}
          onMove={(min, room) => {
            /* ⚠️ Диалог закрывается ДО ответа, в отличие от записи: терять
               здесь нечего — набранного в нём нет, — а ответом служит сам
               блок, который либо переехал, либо остался на месте. */
            const { drag: what, target: to } = moveL.shown!
            setMove(null)
            void act(() => dash.move(d.date, what.id,
              { date: d.date, time: hhmm(min), doctor: to.dk, ...(room ? { room } : {}) }))
          }} />
      )}
      {reschedL.shown && (
        /* в отличие от броска окно ждёт ответа: отказ («ocupat», «în afara programului»)
           печатается в нём словами сервера, выбранные день и час остаются */
        <Reschedule key={reschedL.shown.id} open={!reschedL.leaving} drag={reschedL.shown}
          canvas={d.canvas} step={d.slotform.step} today={d.slotform.birth_max} busy={busy}
          onClose={() => setResched(null)}
          onMove={async (body, fail) => {
            const ok = await act(() => dash.move(d.date, reschedL.shown!.id, body), fail)
            /* запись ушла с этого дня: плашка ведёт туда, где она теперь */
            if (ok && body.date !== d.date) {
              setToast((t) => t && { ...t, link: { href: `/admin?date=${body.date}`, label: T.see } })
            }
            return ok
          }} />
      )}
      {nextL.shown && (
        /* ключ — визит и место: окно записи читает подставленное при монтировании */
        <NextVisit key={`${nextL.shown.id}|${nextL.shown.place.date}|${nextL.shown.place.time}`}
          open={!nextL.leaving} ask={nextL.shown} of="" busy={busy}
          onClose={() => setNextAsk(null)}
          onFail={(text) => setToast({ tone: 'err', text })}
          onAdd={async (b, fail) => {
            const ok = await act(() => dash.add(d.date, b), fail)
            /* запись легла на другой день: плашка ведёт туда */
            if (ok && b.date !== d.date) {
              setToast((t) => t && { ...t, link: { href: `/admin?date=${b.date}`, label: T.see } })
            }
            return ok
          }} />
      )}
      {toast && <Toast {...toast} onClose={() => setToast(null)} />}
      {/* после плашки действия: стопка ответов встаёт над ней (`.toastbox ~ .dp-ans`) */}
      <AnswerToasts plates={plates} onOpen={openAnswer} onPlace={openPlace} onGone={dropPlate} />
    </section>
  )
}

/** День АДРЕСА как есть: пусто = «сегодня сервера», и так и уходит в канал —
 *  день здесь не вычисляется. Повтор параметра читается по правилу сервера
 *  (`queryParam`: побеждает последний).
 *  ⚠️ Своим хуком, а не двумя строками в теле экрана: выведенное прямо там
 *  из `useSearchParams`, значение ломало компилятору React ручную мемоизацию
 *  `onDrop` (lint `preserve-manual-memoization`); из хука приходит строка. */
function useAddressDay(): string {
  const [q] = useSearchParams()
  return queryParam(q, 'date')
}

/** День, от которого строить ссылки шапки, когда данных нет: день адреса или,
 *  без него, сегодня по часам клиники. ⚠️ Кривую дату сервер молча меняет на
 *  сегодня; здесь она ссылкой не становится — `shift` на ней бросил бы
 *  исключение и уронил бы экран отказа. */
function linkDay(at: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(at) && !Number.isNaN(new Date(`${at}T12:00:00`).getTime())
    ? at : clinicNow(clinicTz(), new Date()).day
}

/** Пустая пометка — ОДНА ссылка на всех: новый `new Set()` в состоянии давал
 *  бы новый объект на каждый тик и перезапускал бы эффект таймера. */
const NO_FRESH: ReadonlySet<number> = new Set()

/** Номера всего, что ВИДНО на панели: блоки канвы (визиты и заметки стойки) и
 *  строки повестки. ⚠️ Состав тот же, что собирала старая панель своим
 *  `[data-appt]` (снята 13.10): память дня в хранилище у вкладки одна. */
function idsOf(m: DashModel): string[] {
  const out: string[] = []
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) out.push(String(b.id))
  }
  for (const it of m.agenda.items) out.push(String(it.id))
  return out
}

/** Отметка звонка каждого визита канвы с каналом («ok|sms», «cant|sms», «ok|») — для галочки «Vin». */
function callOf(m: DashModel): Map<string, string> {
  const out = new Map<string, string>()
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) if (b.kind === 'appt') out.set(String(b.id), `${b.call}|${b.call_via ?? ''}`)
  }
  return out
}

/** Статус каждой записи на панели: блоки канвы и строки повестки (номер один
 *  и тот же, статус — тоже; повестка покрывает запись без колонки). */
function statusOf(m: DashModel): Map<string, string> {
  const out = new Map<string, string>()
  for (const col of m.canvas.columns) {
    for (const b of col.blocks) out.set(String(b.id), b.status)
  }
  for (const it of m.agenda.items) out.set(String(it.id), it.status)
  return out
}

/* Вопросы к канве — общие с «Programări» (`dash.ts`, 06.10): та же канва на
   двух экранах, и по копии на экран они не заводятся. */
const colName = (m: DashModel, dk: string) => canvasColName(m.canvas, dk)
const blocksOf = (m: DashModel, dk: string) => canvasBlocks(m.canvas, dk)
const findAppt = (m: DashModel | null, id: number): DashAppt | null => canvasAppt(m?.canvas, id)
const findNote = (m: DashModel | null, id: number): DashNote | null => canvasNote(m?.canvas, id)

/** Клавиши главной без Ctrl — T сегодня, ← / → день,
 *  N «Programare nouă» (та же кнопка шапки), / поиск (Ctrl K остаётся).
 *  Не перехватывать, когда человек печатает (поле ввода) или открыто окно. */
function useDayKeys(on: string): void {
  const to = useNavigate()
  useEffect(() => {
    function onKey(e: KeyboardEvent): void {
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return
      const t = e.target as HTMLElement | null
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return
      if (document.querySelector('dialog[open], .qf-overlay, [role="dialog"]')) return
      if (e.code === 'KeyT') to('/admin')
      else if (e.code === 'ArrowLeft') to(`/admin?date=${shift(on, -1)}`)
      else if (e.code === 'ArrowRight') to(`/admin?date=${shift(on, 1)}`)
      else if (e.code === 'KeyN') document.querySelector<HTMLElement>('.newbtn')?.click()
      else if (e.code === 'Slash' || e.key === '/') document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))
      else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [on, to])
}
