import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { useMenuDismiss } from '../../components/menu'
import type { Drag } from './move'
import {
  byDay, byDoctor, docLast, dragOfItem, found, FRESH_MS, freshComment, idOfKey, keyOf, readPinned, surname, tipOf, TRAY, TRAY_MAX, whenWord,
  writePinned,
  type Tray, type TrayItem,
} from './tray'

/* Полка «De mutat» под сеткой, её кнопка (она же цель броска «в лоток»), список «Toate» и поле «Când dorește pacientul?».
   Положить визит на новое место — тем же броском и тем же окном, что перенос внутри дня. */
export const T = {
  name: 'De mutat',
  tag: 'copie',
  comment: 'Comentariu',
  drop: 'Trageți aici',
  aim: 'Trageți aici — pentru altă zi',
  aimTip: 'Programarea rămâne la ora ei până o puneți în altă zi',
  all: 'Toate',
  clear: 'Golește',
  clearAsk: 'Scoateți toate programările din lista „De mutat”?',
  clearNote: 'Programările rămân la orele lor.',
  clearYes: 'Golește',
  full: `În lista „De mutat” încap cel mult ${TRAY_MAX} de programări. Puneți-le în jurnal sau scoateți din listă, apoi adăugați altele.`,
  fold: 'Restrânge',
  open: 'Deschide lista „De mutat”',
  off: 'Scoate din listă',
  offTip: 'Scoate din listă — programarea rămâne la ora ei',
  find: 'Caută după nume…',
  findLabel: 'Caută după nume',
  byDay: 'După zi',
  byDoc: 'După medic',
  group: 'Grupare',
  of: 'din',
  none: 'Niciun nume nu se potrivește.',
  more: (n: number) => `încă ${n} — derulați sau căutați după nume`,
  listFoot: 'Trageți un rând în jurnal sau faceți clic — apare primul pe raft.',
  when: 'Când dorește pacientul?',
  optional: 'opțional',
  whenHolder: 'ex.: după 10 ianuarie, doar dimineața',
  whenLine: 'ex.: după 10 ianuarie',
  whenHint: 'Enter — salvează · Shift+Enter — rând nou · Esc — închide. Rămâne în comentariul programării.',
  changed: (now: string) => (now ? `Comentariul a fost schimbat între timp. Acum: „${now}”`
    : 'Comentariul a fost șters între timp.'),
  moveOther: 'Mută în altă zi',
  copyOther: 'Copiază în altă zi',
  moveOtherTip: 'Programarea rămâne la ora ei până o puneți în altă zi',
} as const

/** Предел комментария визита — тот же, что режет сервер (`routes._set_comment`). */
export const WHEN_MAX = 300
const WHEN_ROWS = 3
/** Строк у поля: сколько в тексте, но не больше трёх — дальше он листается внутри. */
export const whenRows = (text: string): number => Math.min(WHEN_ROWS, text.split('\n').length)
/** Сколько поле у только что положенного визита и отметка на кнопке ждут нетронутыми. */
export const PEEK_MS = 8000
const CARD_W = 200
const ZONE_W = 150
const GAP = 8

export interface TrayDock {
  /** Полка на экране: раскрывают её только кнопкой, и она остаётся, пока её не свернут или лоток не опустеет. */
  open: boolean
  /** Визит, который только что положили: `ask` — спросить, когда хочет пациент. */
  peek: { key: string; ask: boolean } | null
  toggle: () => void
  fold: () => void
  show: (key: string, ask: boolean) => void
  hush: () => void
}

/** Сама полка не встаёт ни при хвате плитки, ни после броска: она накрывала бы низ сетки, куда плитку несут. */
export function useTrayDock(count: number): TrayDock {
  const [pinned, setPinned] = useState(readPinned)
  const [peek, setPeek] = useState<TrayDock['peek']>(null)
  const pin = useCallback((on: boolean) => { writePinned(on); setPinned(on) }, [])
  useEffect(() => {
    const reread = () => setPinned(readPinned())
    window.addEventListener(TRAY, reread)
    return () => window.removeEventListener(TRAY, reread)
  }, [])
  /* пустую полку не закрепить: иначе первый же положенный визит раскрыл бы её сам */
  const toggle = useCallback(() => { if (count > 0) { pin(!pinned); setPeek(null) } }, [pin, pinned, count])
  const fold = useCallback(() => { pin(false); setPeek(null) }, [pin])
  const show = useCallback((key: string, asks: boolean) => setPeek({ key, ask: asks }), [])
  const hush = useCallback(() => setPeek(null), [])
  return { open: pinned && count > 0, peek, toggle, fold, show, hush }
}

/** Кнопка полки с числом: стоит и при раскрытой, чтобы полоса ряда не меняла ширину. `aim` — в руке плитка сетки:
 *  кнопка видна и при пустом лотке и принимает бросок. */
export function TrayChip({ n, dock, aim = false, onTake }: { n: number; dock: TrayDock; aim?: boolean; onTake?: () => void }) {
  const [over, setOver] = useState(false)
  /* у раскрытой полки цель броска — она сама */
  const aims = aim && !dock.open && onTake !== undefined
  if (!n && !aims) return null
  const take = aims ? {
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault()
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: React.DragEvent) => { e.preventDefault(); setOver(false); onTake() },
  } : {}
  const cls = `dp-tray-chip${aims ? ' aim' : ''}${aims && over ? ' over' : ''}${dock.peek && !aims ? ' new' : ''}`
  return (
    <button type="button" className={cls} aria-expanded={dock.open}
      title={aims ? T.aimTip : dock.open ? T.fold : T.open} onClick={dock.toggle} {...take}>
      <Icon name="pin" />{aims ? T.aim : T.name}{n ? <b>{n}</b> : null}
      {aims ? null : <Icon name={dock.open ? 'caret-d' : 'caret-u'} />}
    </button>
  )
}

interface FieldProps {
  /** Нынешний комментарий визита: к нему дописывают, сервер заменяет текст целиком. */
  value: string
  busy?: boolean
  /** Свежий комментарий ещё едет с сервера: поле показывает прежний и писать не даёт. */
  wait?: boolean
  /** Строка меню: поле с малой подписью, без подсказки. */
  line?: boolean
  focus?: boolean
  /** `was` — текст, с которого правили: дверь комментария не пишет поверх другого. */
  onSave: (text: string, was: string) => void
  onCancel?: () => void
  onTouch?: () => void
  /** Что набрано сейчас и с какого текста — тому, кто сохраняет мимо Enter. */
  onText?: (text: string, was: string) => void
}

/** Поле «Când dorește pacientul?» — одно на меню правого щелчка и на карточку полки. */
export function WhenField({ value, busy = false, wait = false, line = false, focus = false, onSave, onCancel, onTouch,
  onText }: FieldProps) {
  const [text, setText] = useState(value)
  const [seed, setSeed] = useState(value)
  const [moved, setMoved] = useState(false)
  /* комментарий сменился под открытым полем: нетронутое берёт новый, набранное остаётся и видит новый рядом */
  if (seed !== value) {
    setSeed(value)
    if (text === seed) setText(value)
    else if (text.trim() !== value.trim()) setMoved(true)
  }
  useEffect(() => { onText?.(text, seed) }, [text, seed, onText])
  const area = useRef<HTMLTextAreaElement>(null)
  /* дописывают в конец: курсор и прокрутка встают туда, где кончается прежний текст */
  useEffect(() => {
    const el = area.current
    if (!focus || !el) return
    el.focus()
    el.setSelectionRange(el.value.length, el.value.length)
    el.scrollTop = el.scrollHeight
  }, [focus])
  /* комментарий визита многострочный: однострочное поле склеило бы его строки. Строка меню высоту не меняет */
  const input = (
    <textarea ref={area} value={text} rows={whenRows(line ? value : text)} wrap="off" maxLength={WHEN_MAX} disabled={busy}
      readOnly={wait} aria-label={T.when} placeholder={line ? T.whenLine : T.whenHolder}
      onChange={(e) => { setText(e.target.value); onTouch?.() }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onSave(text.trim(), seed) }
        else if (e.key === 'Escape' && onCancel) { e.preventDefault(); e.stopPropagation(); onCancel() }
      }} />
  )
  /* подпись стоит всегда: поле с прежним комментарием без неё — безымянная строка с чужим текстом */
  if (line) {
    return (
      <>
        <span className="dp-wish-cap" aria-hidden="true">{T.when}</span>
        <label className="dp-wish-line"><Icon name="chat" />{input}</label>
      </>
    )
  }
  return (
    <div className="dp-wish">
      <label><span><Icon name="chat" />{T.when} <i>{T.optional}</i></span>{input}</label>
      {moved ? <p className="hint now" role="status">{T.changed(value)}</p> : <p className="hint">{T.whenHint}</p>}
    </div>
  )
}

interface ShelfProps {
  tray: Tray
  dock: TrayDock
  /** «Сегодня» клиники — слову «azi» на карточке. */
  today: string
  /** В руке плитка сетки, которую можно положить на раскрытую полку. */
  canTake: boolean
  busy: boolean
  onDrag: (d: Drag | null) => void
  /** Плитку бросили на полку. */
  onTake: () => void
  /** Комментарий визита — дверью экрана, `was` — текст, с которого правили; удача — карточка показывает новый. */
  onNote: (id: number, text: string, was: string) => Promise<boolean>
  /** Запись закрыта: карточку с полки не унести — экран говорит слово сервера. */
  onRefuse: (text: string) => void
}

type Refuse = (() => void) | null

function lift(e: React.DragEvent, it: TrayItem, onDrag: (d: Drag | null) => void, refuse: Refuse): void {
  if (refuse) { e.preventDefault(); refuse(); return }
  e.dataTransfer?.setData('text/plain', it.nm)
  onDrag(dragOfItem(it))
}

/** Где висит окошко над полкой: от левого края окна и от его низа. */
interface Spot { left: number; bottom: number }

function spotOver(el: Element | null, width: number): Spot {
  const r = el?.getBoundingClientRect()
  if (!r) return { left: GAP, bottom: 68 }
  return {
    left: Math.max(GAP, Math.min(r.left, window.innerWidth - width - GAP)),
    bottom: Math.max(GAP, window.innerHeight - r.top + GAP),
  }
}

export function TrayShelf({ tray, dock, today, canTake, busy, onDrag, onTake, onNote, onRefuse }: ShelfProps) {
  const refuse: Refuse = tray.locked ? () => onRefuse(tray.locked) : null
  const root = useRef<HTMLDivElement | null>(null)
  const box = useRef<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(0)
  const [list, setList] = useState<Spot | null>(null)
  const [lifting, setLifting] = useState(false)
  const [field, setField] = useState<{ key: string; at: Spot; auto: boolean } | null>(null)
  const [over, setOver] = useState(false)
  const { items } = tray
  const { open, peek, hush } = dock

  useLayoutEffect(() => {
    const el = box.current
    if (!el || !open) return
    const measure = () => setWidth(el.clientWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [open])

  /* только что положили: «когда хочет» спрашивают у карточки, а у свёрнутой полки — у её кнопки */
  useLayoutEffect(() => {
    if (!peek?.ask) return
    const el = open ? root.current?.querySelector(`[data-key="${peek.key}"]:not([data-copy])`) ?? null
      : document.querySelector('.dp-react-root .dp-tray-chip')
    if (el) setField({ key: peek.key, at: spotOver(el, 340), auto: true })
  }, [open, peek])
  const touched = useRef(false)
  useEffect(() => {
    if (!peek) return
    touched.current = false
    const t = window.setTimeout(() => {
      if (touched.current) return
      setField((f) => (f?.auto ? null : f))
      hush()
    }, PEEK_MS)
    return () => window.clearTimeout(t)
  }, [peek, hush])

  /* карточка лежит часами: поле открывается на свежем комментарии визита, а не на том, что помнит экран */
  const { note } = tray
  const [ready, setReady] = useState<object | null>(null)
  const refresh = useCallback(async (id: number, signal?: AbortSignal) => {
    const now = await freshComment(id, signal)
    if (now !== null && !signal?.aborted) note(id, now)
  }, [note])
  const asking = useRef<AbortController | null>(null)
  useEffect(() => {
    if (!field) return
    const ctl = new AbortController()
    asking.current = ctl
    void refresh(idOfKey(field.key), ctl.signal).then(() => { if (!ctl.signal.aborted) setReady(field) })
    const t = window.setTimeout(() => setReady(field), FRESH_MS)
    return () => { ctl.abort(); window.clearTimeout(t) }
  }, [field, refresh])

  const closeField = useCallback(() => { setField(null); hush() }, [hush])
  /* сохранение идёт, пока человек уже щёлкнул по другой карточке: закрыть можно только то поле, что сохраняли */
  const fieldKey = useRef<string | null>(null)
  useEffect(() => { fieldKey.current = field?.key ?? null })
  const closeList = useCallback(() => { setList(null); setLifting(false) }, [])

  const asked = field ? items.find((i) => keyOf(i) === field.key) : undefined
  const pop = field && asked && !asked.copy && (
    <FieldPop key={field.key} at={field.at} value={asked.comment} busy={busy} wait={ready !== field} onClose={closeField}
      onTouch={() => { touched.current = true }}
      onSave={async (text, was) => {
        const key = field.key
        if (text === was.trim()) { closeField(); return }
        /* ответ, спрошенный до записи, пришёл бы после неё и вернул карточке прежний текст */
        asking.current?.abort()
        setReady(field)
        if (await onNote(asked.id, text, was)) {
          tray.note(asked.id, text)
          if (fieldKey.current === key) closeField()
        } else void refresh(asked.id)
      }} />
  )
  if (!open) return pop || null
  const zone = canTake ? ZONE_W + GAP : 0
  const fit = width > 0 ? Math.max(1, Math.floor((width - zone + GAP) / (CARD_W + GAP))) : items.length
  const shown = items.slice(0, fit)
  const take = canTake ? {
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault()
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: React.DragEvent) => { e.preventDefault(); setOver(false); onTake() },
  } : {}
  const clear = async () => {
    if (await ask({ text: T.clearAsk, note: T.clearNote, ok: T.clearYes })) tray.clear()
  }

  return (
    <>
      <div className={`dp-tray${over && canTake ? ' over' : ''}`} ref={root} role="region" aria-label={T.name} {...take}>
        <span className="dp-tray-h"><Icon name="pin" />{T.name}<b>{items.length}</b></span>
        <div className="dp-tray-cards" ref={box}>
          {canTake && <div className="dp-tray-zone"><Icon name="pin" />{T.drop}</div>}
          {shown.map((it) => (
            <TrayCard key={keyOf(it)} it={it} today={today} onDrag={onDrag} refuse={refuse}
              onOff={() => tray.remove(keyOf(it))}
              onOpen={it.copy ? null : (el) => setField({ key: keyOf(it), at: spotOver(el, 340), auto: false })} />
          ))}
        </div>
        {items.length > shown.length && (
          <button type="button" className={`dp-tray-all${list ? ' on' : ''}`} aria-expanded={list !== null} aria-haspopup="dialog"
            onClick={(e) => {
              if (list) { closeList(); return }
              const r = e.currentTarget.getBoundingClientRect()
              const top = root.current?.getBoundingClientRect().top ?? r.top
              setList({ left: Math.max(GAP, r.right - 470), bottom: window.innerHeight - top + GAP })
            }}>{T.all} ({items.length})<Icon name="caret-u" /></button>
        )}
        <button type="button" className="dp-tray-q" disabled={busy} onClick={() => { void clear() }}>{T.clear}</button>
        <button type="button" className="dp-tray-fold" title={T.fold} aria-label={T.fold} onClick={dock.fold}><Icon name="caret-d" /></button>
      </div>
      {list && (
        <TrayList items={items} today={today} at={list} hidden={lifting} onClose={closeList} refuse={refuse}
          onDrag={(d) => { setLifting(d !== null); onDrag(d); if (!d) closeList() }}
          onFirst={(it) => { if (tray.put({ ...it, at: Date.now() }) === 'locked') refuse?.(); closeList() }}
          onOff={(it) => tray.remove(keyOf(it))} />
      )}
      {pop}
    </>
  )
}

function FieldPop({ at, value, busy, wait, onSave, onClose, onTouch }: {
  at: Spot; value: string; busy: boolean; wait: boolean; onSave: (text: string, was: string) => void
  onClose: () => void; onTouch: () => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const typed = useRef({ text: value, was: value })
  const keep = useCallback((text: string, was: string) => { typed.current = { text, was } }, [])
  /* щелчок мимо, прокрутка и размер окна сохраняют набранное, как Enter: бросает его только Esc */
  const leave = useCallback(() => { if (!busy) onSave(typed.current.text.trim(), typed.current.was) }, [busy, onSave])
  useMenuDismiss(ref, leave, onClose)
  return (
    <div ref={ref} className="dp-cmenu dp-tray-when" role="dialog" aria-label={T.when} style={{ left: at.left, bottom: at.bottom }}>
      <WhenField value={value} busy={busy} wait={wait} focus onSave={onSave} onCancel={onClose} onTouch={onTouch}
        onText={keep} />
    </div>
  )
}

function Name({ nm }: { nm: string }) {
  const { last, rest } = surname(nm)
  return <>{last}{rest ? <i> {rest}</i> : null}</>
}

function TrayCard({ it, today, onDrag, onOff, onOpen, refuse }: {
  it: TrayItem; today: string; onDrag: (d: Drag | null) => void; onOff: () => void
  /** Поле «когда хочет»; у копии его нет: её комментарий — комментарий оригинала, чужого и, бывает, закрытого визита. */
  onOpen: ((el: Element) => void) | null
  refuse: Refuse
}) {
  return (
    <div className="dp-tray-card" data-key={keyOf(it)} data-copy={it.copy || undefined} draggable tabIndex={0}
      title={tipOf(it, today, T.comment)}
      style={{ '--cbar': it.bar } as React.CSSProperties}
      onDragStart={(e) => lift(e, it, onDrag, refuse)}
      onDragEnd={() => onDrag(null)}
      onClick={(e) => onOpen?.(e.currentTarget)}
      onKeyDown={(e) => { if (e.key === 'Enter' && e.target === e.currentTarget) onOpen?.(e.currentTarget) }}>
      <b><Name nm={it.nm} />{it.copy ? <span className="cp">{T.tag}</span> : null}</b>
      <small>{it.dur}′ · {it.comment ? <><Icon name="chat" /><span className="nt">{it.comment}</span></> : `${whenWord(it, today)} · ${docLast(it.doctor)}`}</small>
      <button type="button" className="x" title={T.offTip} aria-label={T.off}
        onClick={(e) => { e.stopPropagation(); onOff() }}><Icon name="close" /></button>
    </div>
  )
}

function TrayList({ items, today, at, hidden, onClose, onDrag, onFirst, onOff, refuse }: {
  items: readonly TrayItem[]; today: string; at: Spot
  /** Строку взяли тащить: список спрятан, но не снят — снятый источник оборвал бы бросок. */
  hidden: boolean
  onClose: () => void; onDrag: (d: Drag | null) => void
  onFirst: (it: TrayItem) => void; onOff: (it: TrayItem) => void; refuse: Refuse
}) {
  const ref = useRef<HTMLDivElement>(null)
  const rows = useRef<HTMLDivElement>(null)
  const [q, setQ] = useState('')
  const [mode, setMode] = useState<'day' | 'doc'>('day')
  const [more, setMore] = useState(0)
  /* закрывают щелчок мимо и Esc, но не прокрутка: строки листают внутри списка */
  useEffect(() => {
    const down = (e: Event) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose() }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', down)
    document.addEventListener('keydown', key)
    window.addEventListener('resize', onClose)
    return () => {
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('keydown', key)
      window.removeEventListener('resize', onClose)
    }
  }, [onClose])
  const hits = found(items, q)
  const groups = mode === 'day' ? byDay(hits, today) : byDoctor(hits)
  useLayoutEffect(() => {
    const el = rows.current
    if (!el) return
    const count = () => {
      const low = el.scrollTop + el.clientHeight
      setMore(el.clientHeight > 0
        ? Array.from(el.querySelectorAll<HTMLElement>('.row')).filter((r) => r.offsetTop + r.offsetHeight / 2 > low).length : 0)
    }
    count()
    el.addEventListener('scroll', count)
    return () => el.removeEventListener('scroll', count)
  }, [hits.length, mode])

  return (
    <div ref={ref} className={`dp-cmenu dp-tray-list${hidden ? ' lifting' : ''}`} role="dialog" aria-label={`${T.name}: ${T.all}`}
      style={{ left: at.left, bottom: at.bottom }}>
      <div className="lt">
        <label className="find"><Icon name="search" />
          <input type="search" value={q} autoFocus aria-label={T.findLabel} placeholder={T.find} onChange={(e) => setQ(e.target.value)} />
          {q.trim() ? <span className="cnt">{hits.length} {T.of} {items.length}</span> : null}
        </label>
        <span className="dp-seg" role="group" aria-label={T.group}>
          <button type="button" className={mode === 'day' ? 'on' : undefined} aria-pressed={mode === 'day'} onClick={() => setMode('day')}>{T.byDay}</button>
          <button type="button" className={mode === 'doc' ? 'on' : undefined} aria-pressed={mode === 'doc'} onClick={() => setMode('doc')}>{T.byDoc}</button>
        </span>
      </div>
      <div className="rows" ref={rows}>
        {groups.map((g) => (
          <div key={g.key} role="group" aria-label={g.label}>
            <div className="gh">{g.label}<span>{g.items.length}</span></div>
            {g.items.map((it) => (
              <div key={keyOf(it)} className="row" draggable tabIndex={0} title={tipOf(it, today, T.comment)}
                style={{ '--cbar': it.bar } as React.CSSProperties}
                onDragStart={(e) => lift(e, it, onDrag, refuse)}
                onDragEnd={() => onDrag(null)}
                onClick={() => onFirst(it)}
                onKeyDown={(e) => { if (e.key === 'Enter' && e.target === e.currentTarget) onFirst(it) }}>
                <span className="tm">{mode === 'day' ? whenWord(it, today).split(' ')[1] : whenWord(it, today)}</span>
                <b><Name nm={it.nm} />{it.copy ? <span className="cp">{T.tag}</span> : null}</b>
                <span className="sv">{it.dur}′ · {it.service}</span>
                {it.comment ? <span className="nt"><Icon name="chat" />{it.comment}</span> : null}
                {mode === 'day' ? <span className="dc">{docLast(it.doctor)}</span> : null}
                <button type="button" className="x" title={T.offTip} aria-label={T.off}
                  onClick={(e) => { e.stopPropagation(); onOff(it) }}><Icon name="close" /></button>
              </div>
            ))}
          </div>
        ))}
        {!hits.length && <p className="none">{T.none}</p>}
      </div>
      {more > 0 && <div className="more">{T.more(more)}</div>}
      <div className="ft">{T.listFoot}</div>
    </div>
  )
}
