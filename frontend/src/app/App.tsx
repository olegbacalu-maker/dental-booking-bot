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
import { loadPhonesSettings, PhonesSettingsScreen } from '../features/settings/PhonesSettingsScreen'
import { loadSmsSettings, SmsSettingsScreen } from '../features/settings/SmsSettingsScreen'
import { loadThemeSettings, ThemeSettingsScreen } from '../features/settings/ThemeSettingsScreen'
import { loadStats, StatsScreen } from '../features/stats/StatsScreen'
import { CereriScreen, loadCereri } from '../features/cereri/CereriScreen'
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
import { WhatsNewHost } from '../features/noutati/WhatsNew'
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

/** Корень клиента: экран выбирает роутер по адресу; таблица адресов — routes.ts от scripts/screen_map.py, своей нет. */

type Draw = (p: Record<string, string>) => ReactNode

/** Экран по имени: имя карты без строки здесь — ошибка tsc, не «экрана нет» у клиники; параметры пути перекрывают узел. */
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
  settings_phones: () => <PhonesSettingsScreen />,
  stats: () => <StatsScreen />,
  cereri: () => <CereriScreen />,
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
  // Параметр пути — `appt_id`, как у сервера, а не ключ узла `aid`: адрес визита разбирает роутер;
  // `back` загрузчик берёт из адреса, экран показывает только эхо сервера.
  visit: (p) => <VisitScreen aid={Number(p.appt_id)} />,
  // `?t=` (зуб в фокус) экран читает из адреса сам; узел его ещё шлёт.
  odontogram: (p) => <OdontogramScreen pid={Number(p.pid)} />,
  // Панель параметров узла не читает: день — из адреса, шапку — из эха живого канала; день из узла
  // застыл бы на моменте загрузки документа.
  schedule_dash: () => <DashScreen />,
  schedule_week: () => <WeekScreen />,
  schedule_all: () => <DayScreen />,
  // Не путать с doctor_card: тот же `dk`, но это день врача в журнале.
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
  settings_phones: loadPhonesSettings,
  settings_theme: loadThemeSettings,
  doctors_list: loadDoctorsList,
  doctor_card: loadDoctorCard,
  odontogram: loadOdontogram,
  schedule_week: loadWeek,
  schedule_all: loadDay,
  schedule_doctor: loadDay,
  stats: loadStats,
  cereri: loadCereri,
  recall: loadRecall,
  schedule_places: loadPlaces,
  gcal: loadGcal,
  perio: loadPerio,
  patient_card: loadPatientCard,
  visit: loadVisit,
  patients_search: loadPatientsSearch,
  patients_import: loadPimport,
  settings_clinic: loadClinicSettings,
  // Панель: загрузчик добывает первый ответ живого канала; опрос — `useLive`.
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

/** Имя корневого маршрута; его данные — узел документа текущего адреса, после перехода — нового (services/doc.ts). */
export const DOC = 'doc'

/** Узел документа текущего адреса — где бы в дереве ни спросили. */
function useDoc(): MountNode {
  return useRouteLoaderData(DOC) as MountNode
}

/** Первый кадр без запроса: узел приехал инлайном, иначе оболочка ждала бы сеть за документом, который уже на экране. */
export function appHydration(node: MountNode): HydrationState {
  return { loaderData: { [DOC]: node } }
}

/** Заказ перечитать документ при любом адресе (сменился человек); снимает загрузчик, не правило: его спрашивают не раз. */
let docOrdered = false

export function orderDoc(): void {
  docOrdered = true
}

/** Перечитывать документ при смене пути, плашки `?msg=` или по заказу; листание и отбор на том же пути — тот же документ. */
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

/** Ключ прокрутки — путь: листание на нём не прыгает наверх; адрес с якорем — свой ключ, иначе позиция перебила бы якорь. */
const scrollKey: GetScrollRestorationKeyFunction = (loc) => (loc.hash ? loc.key : loc.pathname)

/** Новый путь — сверху: роутер вернул бы на PUSH прежнюю позицию пути; эффект стоит после ScrollRestoration — его слово последнее. */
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

/** Экран маршрута; `data-screen` сервера — свидетель: расхождение с роутером (разные версии) честнее показать «экрана нет». */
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

/** Каркас: модель есть — оболочка, нет — экран один; `AppShell` при переходе не пересоздаётся, сайдбар и шапка не мигают. */
function Frame() {
  const node = useLoaderData() as MountNode
  const { pathname } = useLocation()
  /* Голова нового адреса — в момент показа его кадра, а не раньше: переход
     могут перебить, и тема чужого адреса не должна лечь на прежний экран. */
  useLayoutEffect(() => { if (node.head) applyHead(node.head) }, [node.head])
  /* Меню окна Tauri строится по модели этого документа: сменились человек или тема — оболочке «перечитай dpCtx»;
     после головы — цвет полосы уже новой темы. */
  useLayoutEffect(() => { shellModel(node.shell) }, [node.shell])
  /* Пассивный эффект — несущее: экран, куда ушёл пункт меню, исполняет его в своём эффекте, а эффекты детей
     идут раньше родителя — к этой строке заказ исполнен или исполнить его некому. */
  useEffect(() => { shellArrived() }, [pathname])
  const body = <><ScrollRestoration getKey={scrollKey} /><ScrollTop /><Outlet /></>
  /* «Ce e nou» — в дереве роутера: ссылки «где» идут роутером, а за экраном PIN окна нет */
  return node.shell ? <><AppShell m={node.shell}>{body}</AppShell><WhatsNewHost m={node.shell} /></> : body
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
  /* Быстрый поиск — рядом с роутером, не в экране: Ctrl+K работает откуда угодно; фишу открывает переходом
     роутера напрямую, раз стоит вне его дерева. */
  const go = useCallback((url: string) => { void router.navigate(url) }, [router])
  /* Замок: модель оболочки на момент выхода — по ней экран PIN рисует имя и логотип; `null` — журнал открыт. */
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
  /* Окно подтверждения — тоже рядом с роутером, одно на все экраны: `ask()` зовут из любого места. */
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

/** Экрана нет в бандле: называем его и предлагаем перезагрузку — молчание выглядело бы пустой страницей. */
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
