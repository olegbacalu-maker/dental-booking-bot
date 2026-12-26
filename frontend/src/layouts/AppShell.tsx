import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { Form, useLocation, useNavigate } from 'react-router'
import { useCommand } from '../app/bridge'
import { isJournalDay, newApptHref } from '../app/commands'
import { dropFull, escLeaves, leaveFull, setFullSlot, takeFocus, useFull, useFullWide } from '../app/full'
import { useLock } from '../app/lock'
import { AppLink, isPlainClick, useProseLinks } from '../components/AppLink'
import { Icon, iconName, navIcon } from '../components/Icon'
import { ServerToast } from '../components/ServerToast'
import { Bell } from '../features/notices/Bell'
import { navWith, useCereriMenu } from '../features/cereri/live'
import { NewApptHost } from '../features/schedule/NewApptHost'
import { defaultNavigate } from '../hooks/useLoad'
import { asApiError } from '../services/api'
import { auth } from '../services/auth'
import { t } from '../utils/i18n'
import type { NavItem, ShellModel } from './shell'

/* Оболочка журнала: узлы и классы — под panel.css, перекладка молча снимет стили. Ссылки — `AppLink`:
   адрес не из карты маршрутов (выход, печатные листы) он сам оставляет документом. */

const T = t('shell', {
  sync: 'Sincronizări',
  search: 'Caută pacient, telefon…',
  kbd: 'Ctrl K',
  newAppt: 'Programare nouă',
  logout: 'Ieșire din cont',
  feedback: 'Feedback',
  fold: 'Restrânge meniul',
  unfold: 'Extinde meniul',
  find: 'Caută pacient…',
  findTip: 'Caută pacient (Ctrl K)',
  fullOut: 'Ieși din ecran complet',
  fullOutTip: 'Ieși din ecran complet (Esc)',
} as const)

/* Меню: выбор этого компьютера, а пока его нет — по ширине окна; читается в первом рендере: сдвига первого
   кадра нет. Узким делает тот же `side-rail`, что сервер ставит одонтограмме: второго набора правил нет. */
const SIDE_KEY = 'dp_side'
type Side = 'rail' | 'open'

function storedSide(): Side | null {
  try {
    const v = localStorage.getItem(SIDE_KEY)
    return v === 'rail' || v === 'open' ? v : null
  } catch {
    return null
  }
}

function rememberSide(v: Side): void {
  try {
    localStorage.setItem(SIDE_KEY, v)
  } catch {
    /* приватный режим: только до перезапуска */
  }
}

/* Нижняя граница: до 1000 px меню сужает медиазапрос, и класс поверх него сломал бы нижнее меню телефона. */
const tightWindow = (): boolean => window.innerWidth > 1000 && window.innerWidth < 1440
const onResize = (f: () => void): (() => void) => {
  window.addEventListener('resize', f)
  return () => window.removeEventListener('resize', f)
}

/** Пункт меню. Пустой `href` — строка без ссылки (см. модель). */
function Item({ it, active }: { it: NavItem; active: string }) {
  const body = (
    <>
      <Icon name={navIcon(it.icon, it.key === active)} />
      <span>{it.label}</span>
      {/* предупреждение (остаток SMS) — треугольник с подсказкой, а не баннер на каждом экране */}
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

/** Часы подвала: пояс — клиники, из модели, а не устройства: браузер через туннель живёт в своём. */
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

function Sidebar({ m, full }: { m: ShellModel; full: boolean }) {
  const { nav, clinic, runtime, frame } = m
  const [side, setSide] = useState(storedSide)
  const cereri = useCereriMenu()
  const tight = useSyncExternalStore(onResize, tightWindow)
  const folded = side ? side === 'rail' : tight
  const flip = () => {
    const next: Side = folded ? 'open' : 'rail'
    setSide(next)
    rememberSide(next)
  }
  /* пункт «Vizualizare» окна Tauri — эта же кнопка и её же слова */
  useCommand('act:fold', !frame.rail && flip, folded ? T.unfold : T.fold)
  return (
    <aside className={`side${frame.rail || folded ? ' side-rail' : ''}${full ? ' side-full' : ''}`}>
      <div className="brand">
        {/* знак — строка сервера: второй его владелец не нужен; плитка под ним — вариант меню */}
        <span className="mk" dangerouslySetInnerHTML={{ __html: clinic.mark }} />
        <div className="txt">
          <b title={clinic.name}>{clinic.name}</b>
        </div>
      </div>
      <nav>
        {/* без подписи «Meniu»: пункты говорят сами */}
        {navWith(nav.items, cereri).map((it) => <Item key={it.key} it={it} active={nav.active} />)}
        {nav.sync.length > 0 && (
          <>
            <div className="sec">{T.sync}</div>
            {nav.sync.map((it) => <Item key={it.key} it={it} active={nav.active} />)}
          </>
        )}
      </nav>
      {!frame.rail && (
        <button type="button" className="side-fold" onClick={flip} aria-pressed={folded}
          title={folded ? T.unfold : T.fold} aria-label={folded ? T.unfold : T.fold}>
          <Icon name={folded ? 'nav-fold-r' : 'nav-fold-l'} /><span>{T.fold}</span>
        </button>
      )}
      {/* сайт — только target=_blank: такую ссылку окно отдаёт системному браузеру, обычная увела бы
          само окно, где нет кнопки «назад» */}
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

/** «Ieșire din cont»: с PIN-файлом — запрос и замок на месте; отказ, кроме 401, — документом: окно обязано выйти. */
function LeaveButton({ m }: { m: ShellModel }) {
  const lock = useLock()
  const [leaving, setLeaving] = useState(false)
  const leave = async () => {
    if (!lock) return
    setLeaving(true)
    dropFull()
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
    /* без PIN-файла — ссылка: в демо этот адрес отдаёт слот посетителя, JSON-выход его бы не вернул */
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
  /** «Ecran complet» дня журнала: строка дня экрана встаёт сюда, поиск — кнопкой, справа — выход. */
  full: boolean
}

/* тот же быстрый поиск, что Ctrl+K: поле шапки в режиме спрятано */
const findPatient = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))

function Topbar({ m, onNew, full }: TopbarProps) {
  const { identity, clinic, frame } = m
  const loc = useLocation()
  const to = useNavigate()
  /* «Programare nouă»: на дне журнала — окно записи этого дня и врача; с другой страницы — окно оболочки
     поверх неё, начатая фиша не теряется. Ссылка остаётся ссылкой: Ctrl+щелчок — как у ссылки. */
  const onDay = isJournalDay(loc.pathname)
  const addHref = newApptHref(loc.pathname, loc.search, frame.today)
  /* врачу без привязки записывать некуда — окно было бы пустым; это удобство, не защита:
     запись к чужому врачу отбивает маршрут */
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
      {/* узлы ниже на своих местах и в режиме: колокольчик и команды окна живут, не перемонтируясь */}
      {full && <div className="dp-react-root dp-fs-slot" ref={setFullSlot} />}
      {/* поиск — переход роутером: `Form` с GET собирает `?q=`; в разметке это та же форма, Enter работает */}
      <Form className="searchf" method="get" action="/admin/search">
        <input id="topq" name="q" placeholder={T.search} autoComplete="off" />
        <span className="kbd">{T.kbd}</span>
        <button><Icon name="search" /></button>
      </Form>
      {clinic.logo_topbar && (
        <AppLink className="tb-logo" href="/admin"><img src={clinic.logo_topbar} alt="" /></AppLink>
      )}
      {full
        ? (
          <>
            <span className="dp-fs-sep" />
            <button type="button" className="dp-fs-find" title={T.findTip} aria-label={T.findTip} onClick={findPatient}>
              <Icon name="search" /><span>{T.find}</span><span className="kbd">{T.kbd}</span>
            </button>
          </>
        )
        : <div style={{ flex: 1 }} />}
      {canAdd && (
        <AppLink className="newbtn" href={addHref} onClick={click}
          {...(full ? { title: T.newAppt, 'aria-label': T.newAppt } : {})}>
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
      {full && (
        <button type="button" className="dp-fs-out" ref={takeFocus} title={T.fullOutTip} aria-label={T.fullOut}
          onClick={leaveFull}>
          <Icon name="full-out" /><span>{T.fullOut}</span><kbd>Esc</kbd>
        </button>
      )}
    </div>
  )
}

/** Каркас страницы: экран приезжает детьми внутрь `.content`, после заголовка, подписи и баннеров. */
export function AppShell({ m, children }: { m: ShellModel; children: React.ReactNode }) {
  const sig = m.signals
  const loc = useLocation()
  /* режим — только на дне журнала и только у того, кто его включил (вошёл другой — обычный экран) */
  const who = m.identity ? `${m.identity.role}:${m.identity.name}` : ''
  const on = useFull(who)
  const wide = useFullWide()
  const full = on && wide && isJournalDay(loc.pathname)
  /* фаза захвата: открытое окно, меню или календарь закрывают свои обработчики, режим ждёт следующего Esc */
  useEffect(() => {
    if (!full) return
    const esc = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented || !escLeaves()) return
      e.preventDefault()
      leaveFull()
    }
    window.addEventListener('keydown', esc, true)
    return () => window.removeEventListener('keydown', esc, true)
  }, [full])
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
      <Sidebar m={m} full={full} />
      <div className={full ? 'main dp-full' : 'main'}>
        <Topbar m={m} onNew={openAdd} full={full} />
        <div className="content">
          {/* заголовок — имя раздела из модели: текст меняется, узел тот же */}
          <h1>{m.frame.title}{m.frame.tag ? <> <span className="dp-nou-tag">{m.frame.tag}</span></> : null}</h1>
          {/* пустой не рисуется: у панели дня подпись печатает сам экран, сервер отдаёт пустую строку */}
          {m.frame.sub && <div className="sub">{m.frame.sub}</div>}
          {[sig.demo, sig.license, sig.tamper, sig.split, sig.slot, sig.setup, sig.backup].map((s, i) =>
            s.shown ? <div key={i} onClick={prose} dangerouslySetInnerHTML={{ __html: s.html }} /> : null)}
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
