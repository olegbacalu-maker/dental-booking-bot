import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
  Outlet, ScrollRestoration, useLoaderData, useLocation, useNavigationType, useParams, useRouteError,
  useRouteLoaderData,
  type DataRouter, type GetScrollRestorationKeyFunction, type HydrationState,
  type LoaderFunctionArgs, type RouteObject, type ShouldRevalidateFunction,
} from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { AppShell } from '../layouts/AppShell'
import { DoctorCardScreen, loadDoctorCard } from '../features/doctors/DoctorCardScreen'
import { DoctorsListScreen, loadDoctorsList } from '../features/doctors/DoctorsListScreen'
import { loadPatientCard, PatientCardScreen } from '../features/patients/card/PatientCardScreen'
import { loadPatientsSearch, PatientsSearchScreen } from '../features/patients/PatientsSearchScreen'
import { BackupSettingsScreen, loadBackupSettings } from '../features/settings/BackupSettingsScreen'
import { ClinicSettingsScreen, loadClinicSettings } from '../features/settings/ClinicSettingsScreen'
import { CryptSettingsScreen, loadCryptSettings } from '../features/settings/CryptSettingsScreen'
import { FaqScreen, loadFaq } from '../features/settings/FaqScreen'
import { HoursSettingsScreen, loadHoursSettings } from '../features/settings/HoursSettingsScreen'
import { LanSettingsScreen, loadLanSettings } from '../features/settings/LanSettingsScreen'
import { ChairScreen, loadChair } from '../features/schedule/ChairScreen'
import { loadSecuritySettings, SecuritySettingsScreen } from '../features/settings/SecuritySettingsScreen'
import { loadServicesSettings, ServicesSettingsScreen } from '../features/settings/ServicesSettingsScreen'
import { loadTemplatesSettings, TemplatesSettingsScreen } from '../features/settings/TemplatesSettingsScreen'
import { loadSystemSettings, SystemSettingsScreen } from '../features/settings/SystemSettingsScreen'
import { loadSettingsHub, SettingsHubScreen } from '../features/settings/SettingsHubScreen'
import { loadSmsSettings, SmsSettingsScreen } from '../features/settings/SmsSettingsScreen'
import { loadThemeSettings, ThemeSettingsScreen } from '../features/settings/ThemeSettingsScreen'
import { loadStats, StatsScreen } from '../features/stats/StatsScreen'
import { loadRecall, RecallScreen } from '../features/recall/RecallScreen'
import { loadPlaces, PlacesScreen } from '../features/schedule/PlacesScreen'
import { GcalScreen, loadGcal } from '../features/gcal/GcalScreen'
import { ImportScreen, loadPimport } from '../features/patients/ImportScreen'
import { LabListScreen, loadLabList } from '../features/lab/LabListScreen'
import { LabSettingsScreen, loadLabSettings } from '../features/lab/LabSettingsScreen'
import { loadStock, StockScreen } from '../features/stock/StockScreen'
import { loadStockSettings, StockSettingsScreen } from '../features/stock/StockSettingsScreen'
import { loadTarife, TarifeScreen } from '../features/tarife/TarifeScreen'
import { loadRegistre, RegistreScreen } from '../features/registre/RegistreScreen'
import { loadRegistreSettings, RegistreSettingsScreen } from '../features/registre/RegistreSettingsScreen'
import { loadVisit, VisitScreen } from '../features/visits/VisitScreen'
import { loadOdontogram, OdontogramScreen } from '../features/clinical/OdontogramScreen'
import { loadPerio, PerioScreen } from '../features/clinical/PerioScreen'
import { DashScreen, loadDash } from '../features/schedule/DashScreen'
import { DayScreen, loadDay } from '../features/schedule/DayScreen'
import { loadWeek, WeekScreen } from '../features/schedule/WeekScreen'
import { PinScreen } from '../features/entry/PinScreen'
import { QuickFind } from '../features/quickfind/QuickFind'
import { ConfirmHost } from '../components/ConfirmHost'
import { defaultNavigate } from '../hooks/useLoad'
import { screenRoute, type ScreenData } from '../hooks/useRouteLoad'
import type { ShellModel } from '../layouts/shell'
import { auth } from '../services/auth'
import { fetchDoc } from '../services/doc'
import { AboutHost } from './AboutDialog'
import { shellArrived, shellLocked, shellModel, shellOn } from './bridge'
import { applyHead, type MountNode } from './doc'
import { LockContext } from './lock'
import { ROUTES, type ScreenName } from './routes'

export type { MountNode } from './doc'

/**
 * Корень клиента (B2 перехода к SPA): экран выбирает РОУТЕР по адресу, а не
 * развилка по `data-screen`. Таблица адресов — `routes.ts`, производная от
 * серверной (`scripts/screen_map.py`); своей здесь нет и быть не должно.
 * Решение и ступени — docs/dentpilot-2/spa-transition.md.
 */

type Draw = (p: Record<string, string>) => ReactNode

/**
 * Экран по имени. ⭐ `Record<ScreenName, …>`: имя, появившееся в карте и не
 * получившее здесь строки, — ошибка tsc, а не «экран не существует» у клиники.
 * Параметры пути приходят от роутера и перекрывают узел.
 */
export const SCREENS: Record<ScreenName, Draw> = {
  settings_clinic: () => <ClinicSettingsScreen />,
  doctors_list: () => <DoctorsListScreen />,
  doctor_card: (p) => <DoctorCardScreen dk={p.dk ?? ''} />,
  settings_hub: () => <SettingsHubScreen />,
  settings_lan: () => <LanSettingsScreen />,
  settings_faq: () => <FaqScreen />,
  settings_hours: () => <HoursSettingsScreen />,
  settings_services: () => <ServicesSettingsScreen />,
  settings_templates: () => <TemplatesSettingsScreen />,
  settings_theme: () => <ThemeSettingsScreen />,
  settings_security: () => <SecuritySettingsScreen />,
  settings_backup: () => <BackupSettingsScreen />,
  settings_crypt: () => <CryptSettingsScreen />,
  settings_system: () => <SystemSettingsScreen />,
  settings_sms: () => <SmsSettingsScreen />,
  stats: () => <StatsScreen />,
  recall: () => <RecallScreen />,
  schedule_places: () => <PlacesScreen />,
  gcal: () => <GcalScreen />,
  // месяц истории — адрес (`?m=`), вкладки «Azi/Istoric» — состояние экрана
  registre: () => <RegistreScreen />,
  settings_registre: () => <RegistreSettingsScreen />,
  // фильтр, лаборатория и поиск — адрес; данные — загрузчик маршрута, команды — его повтор
  lab: () => <LabListScreen />,
  settings_lab: () => <LabSettingsScreen />,
  stock: () => <StockScreen />,
  settings_stock: () => <StockSettingsScreen />,
  tarife: () => <TarifeScreen />,
  patients_search: () => <PatientsSearchScreen />,
  patients_import: () => <ImportScreen />,
  patient_card: (p) => <PatientCardScreen pid={Number(p.pid)} />,
  // ⚠️ Параметр пути — `appt_id`, как у сервера. Ключ узла `aid` здесь больше
  // не читается: адрес визита разбирает роутер, а имена у них РАЗНЫЕ. `back`
  // загрузчик берёт из АДРЕСА (B2.3), экран показывает только эхо сервера.
  visit: (p) => <VisitScreen aid={Number(p.appt_id)} />,
  // `?t=` (зуб в фокус) экран читает из АДРЕСА сам (B4.3); узел его ещё шлёт.
  odontogram: (p) => <OdontogramScreen pid={Number(p.pid)} />,
  // ⛔ Панель параметров узла не читает: день берёт из АДРЕСА сама, шапку — из
  // эха живого канала. День из узла застывал на моменте загрузки документа.
  schedule_dash: () => <DashScreen />,
  schedule_week: () => <WeekScreen />,
  schedule_all: () => <DayScreen />,
  // ⛔ Не путать с doctor_card: тот же `dk`, но это день врача в журнале.
  schedule_doctor: (p) => <DayScreen doctor={p.dk ?? ''} />,
  perio: (p) => <PerioScreen pid={Number(p.pid)} />,
  // Экран «у кресла»: врача берёт из АДРЕСА загрузчик (`?doctor=`), не узел.
  chair: () => <ChairScreen />,
}

/**
 * Данные КАЖДОГО экрана грузит РОУТЕР. `Record<ScreenName, …>`, как у `SCREENS`:
 * экран без загрузчика — ошибка tsc. Свой `useLoad` при переходе роутером встаёт
 * пустым кадром, и содержимое приезжает следующим (стенд `spa_shift`). Маршрут
 * собирает `screenRoute`: загрузчик без первого кадра на время ожидания там
 * собрать нельзя.
 */
const LOADS: Record<ScreenName, ScreenData> = {
  settings_hub: loadSettingsHub,
  settings_faq: loadFaq,
  settings_backup: loadBackupSettings,
  settings_lan: loadLanSettings,
  settings_crypt: loadCryptSettings,
  settings_hours: loadHoursSettings,
  settings_services: loadServicesSettings,
  settings_templates: loadTemplatesSettings,
  settings_security: loadSecuritySettings,
  settings_system: loadSystemSettings,
  settings_sms: loadSmsSettings,
  settings_theme: loadThemeSettings,
  doctors_list: loadDoctorsList,
  doctor_card: loadDoctorCard,
  odontogram: loadOdontogram,
  schedule_week: loadWeek,
  schedule_all: loadDay,
  schedule_doctor: loadDay,
  stats: loadStats,
  recall: loadRecall,
  schedule_places: loadPlaces,
  gcal: loadGcal,
  perio: loadPerio,
  patient_card: loadPatientCard,
  visit: loadVisit,
  patients_search: loadPatientsSearch,
  patients_import: loadPimport,
  settings_clinic: loadClinicSettings,
  // ⭐ Панель: загрузчик добывает ПЕРВЫЙ ответ живого канала (B4); опрос — `useLive`.
  schedule_dash: loadDash,
  chair: loadChair,
  // Раздел с меню слева (`SideMenu`) — только здесь: свой `useLoad` встаёт пустым меню, и таблица со
  // счётчиками приезжает следующим кадром (стенд `spa_shift`, правило `test_structure`).
  lab: loadLabList,
  settings_lab: loadLabSettings,
  stock: loadStock,
  settings_stock: loadStockSettings,
  tarife: loadTarife,
  registre: loadRegistre,
  settings_registre: loadRegistreSettings,
}

/**
 * Имя корневого маршрута. Его данные — узел документа ТЕКУЩЕГО адреса (B4):
 * при загрузке окна — узел этой страницы, после перехода без перезагрузки —
 * узел документа нового адреса (`services/doc.ts`).
 */
export const DOC = 'doc'

/** Узел документа текущего адреса — где бы в дереве ни спросили. */
function useDoc(): MountNode {
  return useRouteLoaderData(DOC) as MountNode
}

/**
 * Первый кадр запроса не делает: узел приехал инлайном и отдаётся роутеру
 * готовым. ⛔ Без этого загрузчик корня на первом кадре пошёл бы за
 * документом, который уже на экране, и оболочка ждала бы сеть — ровно то
 * мигание, от которого уходил B1.
 */
export function appHydration(node: MountNode): HydrationState {
  return { loaderData: { [DOC]: node } }
}

/**
 * Заказ перечитать документ на ближайшем переходе, КАКИМ БЫ ни был адрес
 * (B4.4): сменился человек — оболочка другая (имя, меню по правам), а адрес
 * панели мог остаться тем же, вплоть до `?date=`. Один на окно; снимает его
 * загрузчик, когда пошёл за документом, — не правило: роутер вправе спросить
 * правило не один раз за переход, и снятый первым ответом заказ второй ответ
 * уже не увидел бы.
 */
let docOrdered = false

export function orderDoc(): void {
  docOrdered = true
}

/**
 * Когда перечитывать документ: сменился ПУТЬ — это другая страница со своей
 * оболочкой; сменилась плашка `?msg=` — она часть оболочки; заказан
 * (`orderDoc`) — сменился человек. ⛔ Листание, отбор, период на том же пути
 * — тот же документ: запрос ради прежней модели был бы лишним на каждом
 * щелчке, а повтор экрана оболочку не трогает.
 */
export const docChanged: ShouldRevalidateFunction = ({ currentUrl, nextUrl }) =>
  docOrdered
  || currentUrl.pathname !== nextUrl.pathname
  || currentUrl.searchParams.getAll('msg').join('|') !== nextUrl.searchParams.getAll('msg').join('|')

/**
 * Загрузчик корня: узел документа нового адреса. Всё, что не «React-страница
 * того же бандла», уходит ДОКУМЕНТОМ, и переход не завершается — окно
 * покажет то, что сервер отдал бы по этому адресу при полной загрузке.
 */
async function docLoader({ request }: LoaderFunctionArgs): Promise<MountNode> {
  docOrdered = false
  const a = await fetchDoc(request.url, request.signal)
  if (a.kind === 'page') return a.node
  defaultNavigate(a.url)
  return new Promise<MountNode>(() => { /* документ уходит: кадр прежний до конца */ })
}

/**
 * Ключ позиции прокрутки — ПУТЬ: листание и отбор на том же пути пишут адрес
 * `replace` и остаются там, где были, а новый путь начинается сверху. С
 * ключом по записи истории каждый такой экран прыгал бы наверх на каждом
 * щелчке. ⚠️ Адрес с якорем — свой ключ: сохранённая позиция пути иначе
 * перебила бы якорь (`#addform`).
 */
const scrollKey: GetScrollRestorationKeyFunction = (loc) => (loc.hash ? loc.key : loc.pathname)

/**
 * Новый путь — СВЕРХУ, даже если на нём уже бывали. Ключ позиции — путь, и
 * роутер вернул бы на PUSH прежнюю позицию этого пути (25.09: панель после
 * недели открывалась на 6 px — там, где её оставили; пока панель ждала данные
 * пустой, это пряталось за нулевой высотой). Слой-эффект стоит ПОСЛЕ
 * `ScrollRestoration`, поэтому его слово последнее в том же кадре. «Назад»
 * (POP) и `replace` на том же пути (листание, отбор) — как решил роутер;
 * якорь — к якорю.
 */
function ScrollTop() {
  const { pathname, hash } = useLocation()
  const type = useNavigationType()
  const prev = useRef(pathname)
  useLayoutEffect(() => {
    if (type === 'PUSH' && pathname !== prev.current && !hash) window.scrollTo(0, 0)
    prev.current = pathname
  }, [pathname, hash, type])
  return null
}

/**
 * Экран маршрута. ⭐ Сервер остаётся СВИДЕТЕЛЕМ: `data-screen` говорит, что он
 * отдал по этому адресу, и расхождение с роутером — это бандл и сервер из
 * разных версий. Показать тогда «чужой» экран с чужими параметрами было бы
 * хуже, чем честно сказать, что экрана нет.
 * ⭐ Узел — документа ТЕКУЩЕГО адреса (B4), а не первой загрузки: после
 * перехода без перезагрузки свидетель и параметры узла — нового адреса.
 */
function Screen({ name }: { name: ScreenName }) {
  const node = useDoc()
  const path = useParams()
  const mismatch = name !== node.screen
  useEffect(() => {
    if (mismatch) {
      console.error(`DentPilot: адрес ${window.location.pathname} — экран «${name}», `
        + `а сервер отдал «${node.screen}»`)
    }
  }, [mismatch, name, node.screen])
  if (mismatch) return <UnknownScreen screen={node.screen} />
  const p: Record<string, string> = { ...node.params }
  for (const [k, v] of Object.entries(path)) if (v !== undefined) p[k] = v
  return SCREENS[name](p)
}

/**
 * Каркас: модель есть — оболочка наша (B1), нет — экран монтируется один.
 * ⭐ Оболочка НЕ пересоздаётся при переходе: тот же `AppShell` получает модель
 * нового документа, и React правит пункт меню и подпись на месте — сайдбар и
 * шапка не исчезают ни на кадр (B4).
 */
function Frame() {
  const node = useLoaderData() as MountNode
  const { pathname } = useLocation()
  /* Голова нового адреса — в момент показа его кадра, а не раньше: переход
     могут перебить, и тема чужого адреса не должна лечь на прежний экран. */
  useLayoutEffect(() => { if (node.head) applyHead(node.head) }, [node.head])
  /* Окно оболочки Tauri (Т7): меню строится по модели ЭТОГО документа, и
     сменился человек или тема — оболочке «перечитай dpCtx». После головы:
     цвет полосы — уже новой темы. Без оболочки — ничего. */
  useLayoutEffect(() => { shellModel(node.shell) }, [node.shell])
  /* ⚠️ Пассивный эффект, и это несущее: экран, на который ушёл пункт меню
     («Pacient nou» с другого экрана), исполняет его в СВОЁМ эффекте, а
     эффекты детей идут раньше родителя — к этой строке заказ уже исполнен
     или исполнить его некому. */
  useEffect(() => { shellArrived() }, [pathname])
  const body = <><ScrollRestoration getKey={scrollKey} /><ScrollTop /><Outlet /></>
  return node.shell ? <AppShell m={node.shell}>{body}</AppShell> : body
}

/**
 * Дерево маршрутов. Оболочка — layout-маршрут, экраны — его дети, и ловушка
 * ошибок стоит МЕЖДУ ними: упавший экран оставляет сайдбар и шапку на месте.
 * Данные корня — узел документа (`DOC`); на первом кадре их отдаёт
 * `appHydration`, дальше — `docLoader` на каждой смене пути.
 */
export function appRoutes(): RouteObject[] {
  return [{
    id: DOC,
    loader: docLoader,
    shouldRevalidate: docChanged,
    element: <Frame />,
    children: [{
      errorElement: <ScreenFailed />,
      children: [
        ...ROUTES.map((r) => screenRoute(r.path, <Screen name={r.screen} />, LOADS[r.screen])),
        { path: '*', element: <UnknownHere /> },
      ],
    }],
  }]
}

/** Куда ведёт смена человека: панель, как после формы входа сервера. */
export const HOME_URL = '/admin'

export function App({ router }: { router: DataRouter }) {
  /* ⭐ Быстрый поиск живёт РЯДОМ с роутером, а не внутри экрана: Ctrl+K обязан
     работать откуда угодно, а накладка `position: fixed` накрывает окно
     независимо от того, где в разметке стоит узел React. Открывает фишу он
     ПЕРЕХОДОМ (B4.2) — роутером напрямую, раз вне его дерева. */
  const go = useCallback((url: string) => { void router.navigate(url) }, [router])
  /* Замок (B4.4): модель оболочки на момент выхода — экран PIN рисует по ней
     имя и логотип клиники. `null` — журнал открыт. */
  const [locked, setLocked] = useState<ShellModel | null>(null)
  const lock = useCallback((m: ShellModel) => setLocked(m), [])
  /* Вход нового человека: кука уже выдана сервером — теперь ДОКУМЕНТ панели
     заново (оболочка другая: имя, меню по правам) и сама панель её
     загрузчиком; замок снимается, когда переход завершён, — так журнал
     встаёт одним кадром, без пустого каркаса. Отказ (`ApiError`) бросается
     экрану PIN, он покажет слово сервера. Пока замок стоит, дерева роутера
     нет, но сам роутер жив: переход идёт в нём и ждёт провайдера. */
  const enter = useCallback(async (pin: string, uid: string) => {
    await auth.login(pin, uid)
    orderDoc()
    await router.navigate(HOME_URL, { replace: true })
    setLocked(null)
  }, [router])
  /* Замок — и для меню окна оболочки: за экраном PIN вошедшего нет. */
  useEffect(() => { shellLocked(locked !== null) }, [locked])
  /* «Despre DentPilot» — только в окне оболочки Tauri и при замке тоже
     (меню «Ajutor» есть и до входа). */
  const about = shellOn() ? <AboutHost /> : null
  if (locked) return <><PinScreen m={locked} enter={enter} />{about}</>
  /* ⭐ Окно подтверждения — тоже РЯДОМ с роутером, одно на все экраны:
     вопрос «Ștergeți…?» задаёт `ask()` из любого места (`components/confirm`). */
  return (
    <LockContext.Provider value={lock}>
      <RouterProvider router={router} />
      <QuickFind navigate={go} />
      <ConfirmHost />
      {about}
    </LockContext.Provider>
  )
}

/** Перезагрузка документа — единственный выход из экрана, который не
 * нарисовался (кнопкой, как «Reîncarcă» главной, а не ссылкой: ссылка на тот
 * же адрес с якорем перезагрузки не делает). */
function ReloadButton() {
  return (
    <button type="button" className="savebtn" onClick={() => window.location.reload()}>
      Reîncarcă
    </button>
  )
}

/** Адрес, которого роутер не знает: экран называется так, как его назвал сервер. */
function UnknownHere() {
  return <UnknownScreen screen={useDoc().screen} />
}

/**
 * Сервер отдал узел для экрана, которого в этом бандле нет (бандл старее
 * сервера, имя опечатано или адрес не знаком роутеру). Молчать нельзя — это
 * выглядело бы как пустая страница; называем экран и предлагаем перезагрузку
 * (свежий документ приносит и свежий бандл). Старой страницы, куда вела
 * ссылка до 13.10, больше нет.
 */
function UnknownScreen({ screen }: { screen: string }) {
  return (
    <section className="dp-react-root">
      <div className="banner err" role="alert">
        Ecranul «{screen}» nu există în această versiune a programului.{' '}
        <ReloadButton />
      </div>
    </section>
  )
}

/**
 * Экран упал при отрисовке. Без этой ловушки роутер показал бы свою страницу
 * ошибки — по-английски и со стеком, а до роутера React снимал всё дерево
 * вместе с оболочкой, и окно оставалось пустым.
 */
function ScreenFailed() {
  const err = useRouteError()
  useEffect(() => { console.error('DentPilot: экран упал при отрисовке', err) }, [err])
  return (
    <section className="dp-react-root">
      <div className="banner err" role="alert">
        Ecranul nu a putut fi afișat.{' '}
        <ReloadButton />
      </div>
    </section>
  )
}
