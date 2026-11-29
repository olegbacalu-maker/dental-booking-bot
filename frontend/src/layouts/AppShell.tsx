import { useCallback, useEffect, useState } from 'react'
import { Form, useLocation, useNavigate } from 'react-router'
import { useCommand } from '../app/bridge'
import { isJournalDay, newApptHref } from '../app/commands'
import { useLock } from '../app/lock'
import { AppLink, isPlainClick, useProseLinks } from '../components/AppLink'
import { Icon, iconName } from '../components/Icon'
import { ServerToast } from '../components/ServerToast'
import { Bell } from '../features/notices/Bell'
import { NewApptHost } from '../features/schedule/NewApptHost'
import { defaultNavigate } from '../hooks/useLoad'
import { asApiError } from '../services/api'
import { auth } from '../services/auth'
import { t } from '../utils/i18n'
import type { NavItem, ShellModel } from './shell'

/* Оболочка журнала в React (B1). Разметка и классы — ТЕ ЖЕ, что печатал
   серверный `_shell`: paritet здесь не «похоже», а те же узлы в том же
   порядке, потому что panel.css написан под них.
   ⛔ Никакой перекладки и никакого редизайна: облик меняется с B5, не здесь.
   ⭐ B4.2: ссылки оболочки — переходы без перезагрузки (`AppLink`): сайдбар,
   крошки, шапка, поиск. Адрес не из карты маршрутов (выход, печатные листы)
   остаётся обычной ссылкой — это решает сам `AppLink`, не список здесь. */

const T = t('shell', {
  sync: 'Sincronizări',
  search: 'Caută pacient, telefon…',
  kbd: 'Ctrl K',
  newAppt: 'Programare nouă',
  logout: 'Ieșire din cont',
  feedback: 'Feedback',
  fold: 'Restrânge meniul',
  unfold: 'Extinde meniul',
} as const)

/* Свёрнутое меню (12.10, слово Олега: «убрать боковую панель, как на экране
   с одонтограммой») — выбор ЭТОГО компьютера, на всех экранах: localStorage,
   удобство места, а не данные клиники; недоступно — меню развёрнуто.
   ⚠️ Читается В ПЕРВОМ рендере: оболочку рисует React (сервер печатает только
   узел монтирования, `layout.react_shell`), значит первый кадр уже узкий —
   без сдвига, который ловит стенд `shift_sweep`.
   ⛔ Узким меню делает ТОТ ЖЕ класс `side-rail`, что ставит сервер на
   одонтограмме: второго набора правил нет (их два и так — класс и окно ≤1000,
   сверяет `test_teeth`). На экранах, где узость задал сервер, кнопки нет:
   там ширина нужна дуге зубов. */
const SIDE_KEY = 'dp_side'

function storedFold(): boolean {
  try {
    return localStorage.getItem(SIDE_KEY) === 'rail'
  } catch {
    return false
  }
}

function rememberFold(on: boolean): void {
  try {
    if (on) localStorage.setItem(SIDE_KEY, 'rail')
    else localStorage.removeItem(SIDE_KEY)
  } catch {
    /* приватный режим: только до перезапуска */
  }
}

/** Пункт меню. Пустой `href` — строка без ссылки (см. модель). */
function Item({ it, active }: { it: NavItem; active: string }) {
  const body = (
    <>
      <Icon name={iconName(it.icon)} />
      <span>{it.label}</span>
      {/* предупреждение (остаток SMS) — треугольник с подсказкой вместо точки:
          слово Олега 16.10 — не баннер на каждом экране */}
      {it.alert
        ? <span className="nav-alert" title={it.alert} aria-label={it.alert}><Icon name="sos" /></span>
        : it.dot && <span className={`dot ${it.dot}`} />}
      {it.count ? <span className="nav-count">{it.count}</span> : null}
    </>
  )
  const cls = it.key === active ? 'on' : ''
  return it.href
    ? <AppLink className={cls} href={it.href} title={it.label}>{body}</AppLink>
    : <a className={cls} title={it.label}>{body}</a>
}

/**
 * Часы подвала. ⚠️ Пояс — КЛИНИКИ, из модели, а не устройства: в облаке через
 * туннель браузер живёт в своём поясе. Формат и период (20 с) те же, что были
 * у `panel.js`, который эти часы и вёл до B1.
 */
function Clock({ tz }: { tz: string }) {
  const [txt, setTxt] = useState('')
  useEffect(() => {
    const tick = () => {
      const now = new Date()
      try {
        setTxt(now.toLocaleTimeString('ro-RO',
          { timeZone: tz || undefined, hour: '2-digit', minute: '2-digit' }))
      } catch {
        /* пояс не знаком движку — часы устройства лучше пустоты */
        const p2 = (n: number) => String(n).padStart(2, '0')
        setTxt(`${p2(now.getHours())}:${p2(now.getMinutes())}`)
      }
    }
    tick()
    const id = window.setInterval(tick, 20_000)
    return () => window.clearInterval(id)
  }, [tz])
  return <span id="sf_clock" data-tz={tz}>{txt}</span>
}

function Sidebar({ m }: { m: ShellModel }) {
  const { nav, clinic, runtime, frame } = m
  const [folded, setFolded] = useState(storedFold)
  const flip = () => {
    const on = !folded
    setFolded(on)
    rememberFold(on)
  }
  /* пункт «Vizualizare» окна Tauri — эта же кнопка и её же слова */
  useCommand('act:fold', !frame.rail && flip, folded ? T.unfold : T.fold)
  return (
    <aside className={frame.rail || folded ? 'side side-rail' : 'side'}>
      <div className="brand">
        {/* знак приходит строкой сервера — второй его владелец не нужен;
            плитка под ним — вариант меню (08.10, макет) */}
        <span className="mk" dangerouslySetInnerHTML={{ __html: clinic.mark }} />
        <div className="txt">
          <b title={clinic.name}>{clinic.name}</b>
        </div>
      </div>
      <nav>
        {/* без подписи «Meniu» (08.10, макет): пункты говорят сами */}
        {nav.items.map((it) => <Item key={it.key} it={it} active={nav.active} />)}
        {nav.sync.length > 0 && (
          <>
            <div className="sec">{T.sync}</div>
            {nav.sync.map((it) => <Item key={it.key} it={it} active={nav.active} />)}
          </>
        )}
      </nav>
      {/* Подвал меню (08.10): сайт, версия, часы и почта — то, что до того
          жило уголком `.brandcorner` справа внизу. Разметка та же, что печатает
          `_sidebar` сервера.
          ⛔ Сайт — только target=_blank: окно программы отдаёт такую ссылку
          системному браузеру, а обычная увела бы на сайт само окно, где нет
          кнопки «назад». Адрес чужой, поэтому AppLink и так отдаёт <a>. */}
      {!frame.rail && (
        <button type="button" className="side-fold" onClick={flip} aria-pressed={folded}
          title={folded ? T.unfold : T.fold} aria-label={folded ? T.unfold : T.fold}>
          <Icon name={folded ? 'chevs-r' : 'chevs-l'} /><span>{T.fold}</span>
        </button>
      )}
      <div className="sfoot">
        <span className="sf-v">
          <AppLink className="bc-site" href={frame.site.href} target="_blank" rel="noopener"
            title={frame.site.href.replace(/^https:\/\//, '')}>
            <span dangerouslySetInnerHTML={{ __html: frame.site.mark }} />DentPilot
          </AppLink>{' '}v{runtime.version} · <Clock tz={runtime.tz} />
        </span>
        <AppLink className="sf-mail" href={frame.feedback.href} title={T.feedback}>
          {frame.feedback.email}
        </AppLink>
      </div>
    </aside>
  )
}

/**
 * «Ieșire din cont» (B4.4). Вход по PIN-файлу — выход ЗАПРОСОМ и замок на
 * месте: сервер снимает куку, `App` показывает экран PIN вместо журнала, и
 * окно не гаснет. 401 — кука уже мертва (коллега сменил пароль): запираем
 * так же, снаружи мы и так. Любой другой отказ (движок не ответил, чужой
 * Origin) — выход документом, как было до 16.10: окно обязано выйти.
 * Без PIN-файла (облако, демо) — ссылка на `/admin/logout`: в демо тот адрес
 * отдаёт слот посетителя, JSON-выход мимо шлюза его бы не вернул.
 */
function LeaveButton({ m }: { m: ShellModel }) {
  const lock = useLock()
  const [leaving, setLeaving] = useState(false)
  const leave = async () => {
    if (!lock) return
    setLeaving(true)
    try {
      await auth.logout()
    } catch (e) {
      if (asApiError(e).failure.kind !== 'unauthenticated') {
        defaultNavigate('/admin/logout')
        return
      }
    }
    lock(m)
  }
  /* «Schimbă persoana…» (Ctrl+L) меню окна Tauri — эта же кнопка */
  useCommand('act:switchUser', m.entry.pin && lock !== null && !leaving && (() => { void leave() }))
  if (!m.entry.pin || !lock) {
    return (
      <AppLink className="who-out" href="/admin/logout" title={T.logout}>
        <Icon name="power" />
      </AppLink>
    )
  }
  return (
    <button type="button" className="who-out" title={T.logout} aria-label={T.logout}
      disabled={leaving} onClick={() => void leave()}>
      <Icon name="power" />
    </button>
  )
}

interface TopbarProps {
  m: ShellModel
  /** Открыть окно записи оболочки (вне дня журнала). */
  onNew: () => void
}

function Topbar({ m, onNew }: TopbarProps) {
  const { identity, clinic, frame } = m
  const loc = useLocation()
  const to = useNavigate()
  /* «Programare nouă». ⭐ На дне журнала (общем или врача) — окно записи ЭТОГО
     дня и врача (`#addform`, 06.10): регистратура смотрит четверг и
     записывает на четверг. ⭐ С любой другой страницы — окно оболочки поверх
     неё (`NewApptHost`, 22.10): человек остаётся, где был, и начатая фиша не
     теряется. Ссылка остаётся ссылкой на журнал (`newApptHref`): тот же узел
     и вид, Ctrl+щелчок — как у ссылки; простой щелчок открывает окно.
     Действие одно на кнопку, Ctrl+N и пункт меню окна Tauri (`useCommand`). */
  const onDay = isJournalDay(loc.pathname)
  const addHref = newApptHref(loc.pathname, loc.search, frame.today)
  /* Кому записывать некуда — кнопки нет (22.10, права врача): учётка `medic`
     без привязки к врачу получает от сервера форму без врачей, и кнопка
     открывала бы пустое окно. Решает сервер (`identity.doctor`); это
     удобство, не защита — запись к чужому врачу отбивает сам маршрут. */
  const canAdd = !identity || identity.can.schedule_all || identity.doctor !== ''
  const add = onDay ? () => { void to(addHref) } : onNew
  useCommand('act:newAppt', canAdd && add)
  const click = (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (onDay || !isPlainClick(e, null)) return
    e.preventDefault()
    onNew()
  }
  return (
    <div className="top">
      {/* ⭐ Поиск из шапки — переход роутером (B4.2): `Form` с методом GET
          собирает `?q=` из поля и ведёт на экран поиска без перезагрузки;
          в разметке это тот же <form method=get action>, Enter работает. */}
      <Form className="searchf" method="get" action="/admin/search">
        <input id="topq" name="q" placeholder={T.search} autoComplete="off" />
        <span className="kbd">{T.kbd}</span>
        <button><Icon name="search" /></button>
      </Form>
      {clinic.logo_topbar && (
        <AppLink className="tb-logo" href="/admin"><img src={clinic.logo_topbar} alt="" /></AppLink>
      )}
      <div style={{ flex: 1 }} />
      {canAdd && (
        <AppLink className="newbtn" href={addHref} onClick={click}>
          <span className="plus">+</span><span className="nb-t">{T.newAppt}</span>
        </AppLink>
      )}
      {/* колокольчик — между «Programare nouă» и человеком; новая версия — его строка, не ссылка
          в шапке (та сама сдвигала соседей) */}
      {identity && <Bell initial={m.notices_unread} tz={m.runtime.tz} />}
      {identity && (
        <div className="who" title={`${identity.name} · ${identity.role_label}`}>
          <span className="who-av">{identity.initials}</span>
          <div className="who-n">
            <b>{identity.name}</b>
            <small>{identity.role_label} · {clinic.name}</small>
          </div>
          <LeaveButton m={m} />
        </div>
      )}
    </div>
  )
}

/**
 * Каркас страницы. Экран приезжает детьми и стоит там же, где стоял `body` у
 * серверной оболочки, — внутри `.content`, после заголовка, подписи и
 * баннеров.
 */
export function AppShell({ m, children }: { m: ShellModel; children: React.ReactNode }) {
  const sig = m.signals
  /* Ссылки в серверной прозе (баннеры, плашка) — тем же
     переходом, что и `AppLink`: обработчик на контейнере прозы. */
  const prose = useProseLinks()
  /* Окно «Programare nouă» вне дня журнала — СОСТОЯНИЕ оболочки, не адрес
     (`NewApptHost`): экран под окном не перерисовывается и не перечитывается. */
  const [adding, setAdding] = useState(false)
  const openAdd = useCallback(() => setAdding(true), [])
  const closeAdd = useCallback(() => setAdding(false), [])
  return (
    <>
      <Sidebar m={m} />
      <div className="main">
        <Topbar m={m} onNew={openAdd} />
        <div className="content">
          {/* заголовок — имя раздела из модели (B5): текст меняется, узел тот же */}
          <h1>{m.frame.title}</h1>
          {/* Подзаголовок без версии (08.10: она в подвале меню); пустой не
              рисуется — у панели дня подпись печатает сам экран (`.sub` из
              конверта канала), и сервер отдаёт ему пустую строку. */}
          {m.frame.sub && <div className="sub">{m.frame.sub}</div>}
          {[sig.demo, sig.license, sig.tamper, sig.split, sig.slot, sig.setup, sig.backup].map((s, i) =>
            s.shown ? <div key={i} onClick={prose} dangerouslySetInnerHTML={{ __html: s.html }} /> : null)}
          {/* ⚠️ Порядок тот же, что печатал сервер: системные баннеры, потом
              навигация раздела, потом плашка ответа, потом экран. Крошка идёт
              ДО плашки — так её и ставил `_sec_page`. */}
          {m.frame.crumbs.length > 0 && (
            <div className="nav">
              {m.frame.crumbs.map((c) => (
                <AppLink key={c.href} href={c.href}>
                  <Icon name={iconName(c.icon)} /> {c.label}
                </AppLink>
              ))}
            </div>
          )}
          <ServerToast frame={m.frame} prose={prose} />
          {children}
        </div>
      </div>
      <NewApptHost open={adding} onClose={closeAdd} />
    </>
  )
}
