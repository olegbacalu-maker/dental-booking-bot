import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AppLink } from '../../components/AppLink'
import { Icon, iconName } from '../../components/Icon'
import { roCount } from '../../utils/plural'
import { setCereriMenu } from '../cereri/live'
import { NOTICES_MS, badge, markRead, pollNotices, when, type NoticeItem, type NoticeList } from './notices'

/* Колокольчик в шапке: один список уведомлений внутри программы, «прочитано»
   у каждого человека своё; трей у часов — только канал доставки.

   Без прыжков:
   - число — кружком поверх угла, в ряду места не занимает: «Programare nouă» и человек
     стоят на тех же пикселях при 0, 3 и «9+»; кнопка есть и при нуле;
   - список — в верхнем слое (`popover`): экран под ним не сдвигается, в Sticlă `fixed`
     не считается от окна с `backdrop-filter`;
   - новая строка при открытом списке не толкает строку под курсором: список держит
     снимок открытия, сверху всплывает полоса «N notificare nouă — arată», строки
     встают по щелчку на неё — сдвиг от действия человека;
   - «прочитано» — точка и цвет, а не толщина: жирный заголовок сменил бы перенос, и
     строки под ним поднялись бы на «Marchează toate».
   Свой лёгкий опрос `/api/notices` раз в минуту и при возврате к окну — живой журнал
   (`/api/schedule/live`) им не трогается. */

const T = {
  title: 'Notificări',
  label: 'Notificări',
  all: 'Marchează toate ca citite',
  none: 'Nicio notificare',
  /* кнопка обновления после клика: маршрут до ответа качает и проверяет подпись */
  running: 'Se pregătește actualizarea…',
  more: { one: '{n} notificare nouă — arată', few: '{n} notificări noi — arată', many: '{n} de notificări noi — arată' },
  unread: { one: '{n} necitită', few: '{n} necitite', many: '{n} de necitite' },
} as const

/* верхний слой — где движок его умеет (Chromium 114+, WebView2); без него панель стоит `fixed` */
const TOP_LAYER = typeof HTMLElement !== 'undefined' && 'showPopover' in HTMLElement.prototype

interface Props {
  /** Число до первого опроса — из модели оболочки (`notices_unread`). */
  initial: number | null | undefined
  tz: string
}

export function Bell({ initial, tz }: Props) {
  const [data, setData] = useState<NoticeList | null>(null)
  const [open, setOpen] = useState(false)
  /* снимок, который показывает открытая панель: новые строки ждут щелчка по полосе */
  const [shown, setShown] = useState<NoticeList | null>(null)
  const tag = useRef('')
  const busy = useRef(false)
  const gone = useRef(false)
  const btn = useRef<HTMLButtonElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const isOpen = useRef(false)

  const poll = useCallback(async () => {
    if (busy.current) return
    busy.current = true
    try {
      const r = await pollNotices(tag.current)
      // человек уже вышел: его пункт меню не должен достаться следующему
      if (gone.current) return
      if (r.kind === 'ok' && r.poll.fresh && r.poll.data) {
        const d = r.poll.data
        tag.current = r.poll.tag
        setData(d)
        setCereriMenu(d.cereri ?? null)
        /* панель открыли до первого ответа — снимком становится первый ответ */
        setShown((was) => (isOpen.current && was === null ? d : was))
      }
    } finally {
      busy.current = false
    }
  }, [])

  useEffect(() => {
    void poll()
    const id = window.setInterval(() => { void poll() }, NOTICES_MS)
    const back = () => { if (document.visibilityState === 'visible') void poll() }
    document.addEventListener('visibilitychange', back)
    window.addEventListener('focus', back)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', back)
      window.removeEventListener('focus', back)
    }
  }, [poll])

  /* следующему вошедшему пункт скажет его документ, а не опрос прежнего */
  useEffect(() => {
    gone.current = false
    return () => { gone.current = true; setCereriMenu(undefined) }
  }, [])

  const close = useCallback(() => { isOpen.current = false; setOpen(false) }, [])
  const toggle = () => {
    if (open) { close(); return }
    isOpen.current = true
    setShown(data)
    setOpen(true)
  }

  /* место панели — от колокольчика; верхний слой ставит её поверх всего, экран не двигается */
  useLayoutEffect(() => {
    const el = pop.current
    if (!el) return
    if (!open) {
      if (TOP_LAYER && el.matches(':popover-open')) el.hidePopover()
      return
    }
    const place = () => {
      const r = btn.current?.getBoundingClientRect()
      if (!r) return
      el.style.top = `${Math.round(r.bottom + 8)}px`
      el.style.right = `${Math.max(12, Math.round(window.innerWidth - r.right - 60))}px`
      el.style.maxHeight = `${Math.max(240, Math.round(window.innerHeight - r.bottom - 24))}px`
    }
    if (TOP_LAYER && !el.matches(':popover-open')) el.showPopover()
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  }, [open])

  /* Esc и щелчок мимо закрывают; колокольчик закрывает сам (toggle) */
  useEffect(() => {
    if (!open) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.preventDefault(); close(); btn.current?.focus() } }
    const down = (e: PointerEvent) => {
      const t = e.target as Node
      if (pop.current?.contains(t) || btn.current?.contains(t)) return
      close()
    }
    document.addEventListener('keydown', key)
    document.addEventListener('pointerdown', down, true)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('pointerdown', down, true)
    }
  }, [open, close])

  const read = useCallback(async (what: { ids: string[] } | { all: true }) => {
    try {
      const d = await markRead(what)
      if (d) {
        setData(d)
        setShown(d)
        tag.current = ''
        void poll()
      }
    } catch {
      /* связи нет — отметка не легла; следующий опрос скажет правду */
    }
  }, [poll])

  const n = data ? data.unread : (initial ?? 0)
  /* закрытая панель гаснет с тем, что показывала */
  const list = open ? (shown ?? data) : shown
  const fresh = list && data ? data.items.filter((x) => !list.items.some((y) => y.id === x.id)).length : 0
  const left = list ? list.items.filter((x) => x.unread).length : 0
  const go = (it: NoticeItem) => {
    if (it.unread) void read({ ids: [it.id] })
    close()
  }

  return (
    <>
      <button ref={btn} type="button" className={`dp-bell${open ? ' open' : ''}`} aria-label={T.label} title={T.label}
        aria-haspopup="dialog" aria-expanded={open} onClick={toggle}>
        <Icon name="bell" />
        {n > 0 ? <span className="dp-bell-n">{badge(n)}</span> : null}
      </button>
      {/* Вне экрана, в конце документа. Не `.dp-react-root`: стенды и проверки считают его
          ЕДИНСТВЕННЫМ, пока окон нет, а панель смонтирована всегда; её стили не привязаны к
          контейнеру экрана (`app.css` › колокольчик) — классы `.dp-react-root …` внутрь не класть */}
      {createPortal(<div className="dp-bell-host">
        <div ref={pop} className="dp-bell-pop" role="dialog" aria-label={T.title} hidden={!open && !TOP_LAYER}
          popover={TOP_LAYER ? 'manual' : undefined}>
          {list ? (
            <>
              <div className="dp-bell-h">
                <b>{T.title}{left ? <small>{roCount(left, T.unread)}</small> : null}</b>
                <button type="button" className="dp-bell-all" disabled={!left} onClick={() => { void read({ all: true }) }}>
                  <Icon name="check" /> {T.all}
                </button>
              </div>
              {list.items.length ? (
                <div className="dp-bell-body">
                  {fresh > 0 ? (
                    <button type="button" className="dp-bell-more" onClick={() => setShown(data)}>
                      <Icon name="caret-u" /> {roCount(fresh, T.more)}
                    </button>
                  ) : null}
                  <ul className="dp-bell-list">
                    {list.items.map((it) => <Row key={it.id} it={it} tz={tz} onGo={go} onRead={(x) => { void read({ ids: [x.id] }) }} />)}
                  </ul>
                </div>
              ) : (
                <div className="dp-bell-empty">
                  <span className="dp-bell-ico"><Icon name="bell" /></span>
                  <b>{T.none}</b>
                  <p>{list.empty}</p>
                </div>
              )}
              {list.foot ? <div className="dp-bell-f">{list.foot}</div> : null}
            </>
          ) : null}
        </div>
      </div>, document.body)}
    </>
  )
}

function Row({ it, tz, onGo, onRead }: {
  it: NoticeItem; tz: string; onGo: (it: NoticeItem) => void; onRead: (it: NoticeItem) => void
}) {
  const [starting, setStarting] = useState(false)
  return (
    <li className={`dp-bell-row${it.unread ? ' new' : ''}`} data-id={it.id}
      onClick={(e) => { if (it.unread && !(e.target as HTMLElement).closest('a, form')) onRead(it) }}>
      <span className={`dp-bell-ico${it.tone ? ` ${it.tone}` : ''}`}><Icon name={iconName(it.icon)} /></span>
      <div>
        <div className="dp-bell-t"><b>{it.title}</b><time dateTime={it.at}>{when(it, tz)}</time></div>
        {it.text ? <p className="dp-bell-s">{it.text}</p> : null}
        {it.open && it.act ? (
          <AppLink className="dp-bell-a" href={it.open} onClick={() => onGo(it)}>
            {it.act} <Icon name="chev-r" />
          </AppLink>
        ) : null}
        {it.tell ? <span className="dp-bell-tell"><Icon name="user" /> {it.tell}</span> : null}
        {it.run ? (
          /* Формой, как в Stare sistem: маршрут подменяет программу и отвечает целой
             страницей. После клика кнопка занята — второй клик сервер и так отбивает. */
          <form method="post" action={it.run.action} className="dp-bell-run" onSubmit={() => setStarting(true)}>
            <button className="dp-upd-btn" disabled={starting}>
              <Icon name={starting ? 'refresh' : 'upload'} /> {starting ? T.running : it.run.label}
            </button>
          </form>
        ) : null}
      </div>
    </li>
  )
}
