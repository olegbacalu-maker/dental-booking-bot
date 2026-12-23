import { Fragment, useCallback, useState, type FormEvent } from 'react'
import { AppLink } from '../../components/AppLink'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { useAskOnLeave } from '../../hooks/useAskOnLeave'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { DurField, durOk, durRule } from '../schedule/DurPick'
import { ReplaceDialog, TechCardDialog } from '../stock/TechCard'
import { stockApi, type TechCards } from '../stock/stock'
import { isTouched, touched } from '../../utils/touched'
import { settings, type ServiceEntry, type ServicesData, type ServicesForm } from './settings'

const T = {
  title: 'Servicii',
  cols: { name: 'Denumire', ro: 'Denumire (RO)', ru: 'Denumire (RU)', price: 'Preț', dur: 'Durată', durShort: 'durată',
    color: 'Culoare', docs: 'Medici', recall: 'Rechemare', plan: 'În plan', det: 'Detalii', opts: 'Opțiuni' },
  planTip: 'Serviciul se alege și în planul de tratament',
  hintW: '«În plan»: bifat — tipul de programare se alege și în planul de tratament; nebifat — doar la programare. '
    + 'Prețurile pentru plan, pe categorii, sunt în ',
  tarife: 'Servicii și tarife',
  noRecall: '—',
  months: 'luni',
  hintR: '«Rechemare»: după cât timp pacientul cu serviciul finalizat apare în '
    + '«Rechemări» (de sunat sau de scris). «—» = serviciul nu se urmărește.',
  auto: 'auto',
  allDocs: 'gol = toți',
  allDocsLong: 'toți medicii',
  add: '+ Adaugă serviciu',
  hintA: '«Medici»: bifați medicii care fac serviciul; niciunul bifat = toți medicii. ',
  hintB: ' = flux urgent (fără alegerea medicului, sloturi din ziua curentă).',
  save: 'Salvează serviciile',
  remove: 'Șterge serviciul',
  editRow: 'Editează',
  doneRow: 'Gata',
  doneTip: 'Închide fișa; modificarea rămâne până la «Salvează serviciile»',
  planChip: 'Plan',
  min: 'min',
  urgent: 'Urgent',
  newName: 'Serviciu nou',
  noPrice: '—',
  hintM: '«Materiale» (butonul cu cutie din «Detalii»): ce se scade din stoc la «Finalizată» în planul pacientului.',
  phRo: 'Serviciu',
  phRu: 'Услуга',
  phPrice: '500 MDL',
  offline: 'Programul nu răspunde. Reîncercați.',
  unsaved: 'Serviciile au modificări nesalvate.',
} as const

/* Новый тип записи — только агенда: прайс плана правится на своём экране («Servicii și tarife») */
const EMPTY: ServiceEntry = { id: '', ro: '', ru: '', price: '', duration: 60, color: '', urgent: false, docs: [], recall: 0, where: 'agenda' }

/** Вид агенды: строки «только plan» живут на экране прайса, сюда не попадают. */
const agendaOf = (all: ServiceEntry[]) => all.filter((s) => s.where !== 'plan')

const newOnly = (s: ServiceEntry) => {
  const { id, ...rest } = s
  void id
  return rest
}
const isBlank = (s: ServiceEntry) => !isTouched(touched(EMPTY, s))

/** Тело записи: нетронутые услуги в него не входят, поэтому чужую свежую правку оно не затирает. */
function saveBody(base: ServiceEntry[], rows: ServiceEntry[]): ServicesForm {
  const out: ServicesForm = { services: {}, new: [], removed: [], was: {} }
  const left = new Map(base.map((s) => [s.id, s]))
  for (const s of rows) {
    const old = left.get(s.id)
    if (!s.id || !old) {
      if (!isBlank(s)) out.new.push(newOnly(s))
      continue
    }
    left.delete(s.id)
    const t = touched(old, s)
    if (!isTouched(t)) continue
    out.services[s.id] = t.now
    out.was[s.id] = t.was
  }
  for (const [id, s] of left) {
    out.removed.push(id)
    out.was[id] = s
  }
  return out
}

interface Props {
  navigate?: (url: string) => void
}

type ServicesModel = ServicesData & { techcards?: TechCards | null }

/** Данные экрана грузит роутер, App.tsx › LOADS; техкарты склада — тем же загрузчиком, их отказ даёт лишь «нет колонки». */
export const loadServicesSettings: RouteLoad<ServicesModel> = async (signal) => {
  const [r, techcards] = await Promise.all([
    settings.services(signal),
    Promise.resolve().then(() => stockApi.techcards(signal)).then((x) => ('items' in x.data && 'services' in x.data ? x.data : null)).catch(() => null),
  ])
  return { ...r, data: { ...r.data, techcards } }
}

/** Ключ строки экрана: id услуги; у новой (ещё без id) — место в списке. */
const keyOf = (s: ServiceEntry, i: number) => s.id || `new-${i}`

/** Таблица услуг: проверяет сервер (_val_services), правки при отказе живут в состоянии экрана; строка в покое — сводка. */
export function ServicesSettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<ServicesModel>(navigate)
  /* техкарты приходят только с загрузкой; ответ сохранения прайса их не несёт — держим прежние */
  const loadedTc = state.status === 'ready' ? state.data.techcards : undefined
  const [tc, setTc] = useState<TechCards | null>(null)
  if (loadedTc !== undefined && loadedTc !== tc) setTc(loadedTc)
  const [tcOpen, setTcOpen] = useState<{ svc: string; name: string } | null>(null)
  const [replacing, setReplacing] = useState(false)
  const cardOf = (svc: string) => tc?.services.find((x) => x.id === svc)?.lines ?? []
  /* `base` — строки, с которых начата правка: перечитанный под ней список сравнивать не с чем */
  const [draft, setDraft] = useState<{ base: ServiceEntry[]; rows: ServiceEntry[] } | null>(null)
  /* строки, открытые карандашом (ключ — `keyOf`); новая строка открыта всегда */
  const [open, setOpen] = useState<Set<string>>(new Set())
  const openRow = (k: string, on: boolean) => setOpen((o) => { const n = new Set(o); if (on) n.add(k); else n.delete(k); return n })
  const [noName, setNoName] = useState(false)
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])

  const data: ServicesModel | null = state.status === 'ready' ? state.data : null
  const base = draft?.base ?? agendaOf(data?.services ?? [])
  const list = draft?.rows ?? base
  const body = saveBody(base, list)
  useAskOnLeave(Object.keys(body.services).length > 0 || body.new.length > 0 || body.removed.length > 0 ? T.unsaved : null)
  const setRows = (rows: ServiceEntry[]) => setDraft({ base, rows })
  const patch = (i: number, p: Partial<ServiceEntry>) =>
    setRows(list.map((r, k) => (k === i ? { ...r, ...p } : r)))
  const remove = (i: number) => setRows(list.filter((_, k) => k !== i))
  const add = () => setRows([...list, { ...EMPTY }])
  const toggleDoc = (i: number, dk: string) => {
    const r = list[i] as ServiceEntry
    patch(i, { docs: r.docs.includes(dk) ? r.docs.filter((x) => x !== dk) : [...r.docs, dk] })
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setNoName(false)
    try {
      const r = await settings.servicesSave(body)
      replace(r.data)
      setDraft(null)
      setOpen(new Set())
      setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      const apiErr = asApiError(err)
      if (leaveIfSignedOut(apiErr)) return
      if (apiErr.field === 'ro') {
        /* строку могли свернуть: поле, которого не хватает, показать */
        setNoName(true)
        setOpen((o) => new Set([...o, ...list.filter((s) => !s.ro.trim()).map((s) => s.id)]))
      }
      setToast({ tone: 'err', text: apiErr.text || T.offline })
    } finally {
      setSaving(false)
    }
  }

  const rule = durRule(data ?? {})
  /* сервер откажет всему списку из-за одной длительности не по правилу */
  const badDur = list.some((r) => r.ro.trim() !== '' && !durOk(r.duration, rule))

  if (state.status === 'leaving') return null
  const head = <h2><Icon name="tooth" /> {T.title}</h2>
  if (state.status === 'failed') {
    return <section className="dp-react-root">{head}<LoadFailed error={state.error} onRetry={retry} /></section>
  }

  const docName = shortDocNames(data?.doctors ?? [])
  const ncol = 5

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      {head}
      <form onSubmit={onSubmit}>
        {/* Колонки — фиксированной ширины (`sv-tbl`), название забирает остаток: в 1100 px с раскрытым меню ему
            остаётся ~270 px. Поля правки — фишей под строкой, а не колонками: девять колонок полей окну не влезали. */}
        <table className={`set set-wide sv-tbl${tc ? ' has-mat' : ''}`}>
          <thead>
            <tr>
              <th>{T.cols.name} <small>RO · RU</small></th>
              <th className="sv-w-pd">{T.cols.price} <small>· {T.cols.durShort}</small></th>
              <th className="sv-w-docs">{T.cols.docs}</th>
              <th className="sv-w-det">{T.cols.det}</th>
              <th className="sv-w-act" />
            </tr>
          </thead>
          <tbody>
            {data && list.map((s, i) => {
              const k = keyOf(s, i)
              const on = !s.id || open.has(k)
              const n = i + 1
              const docs = data.doctors.filter((d) => s.docs.includes(d.id))
              const mats = cardOf(s.id)
              return (
                <Fragment key={k}>
                  <tr className={`sv-sum${on ? ' on' : ''}`}>
                    <td className="sv-name">
                      <b className={s.ro ? '' : 'none'}>{s.ro || T.newName}</b>
                      {s.ru && <small>{s.ru}</small>}
                    </td>
                    <td className="sv-pd"><span className={s.price ? '' : 'none'}>{s.price || T.noPrice}</span><small>{s.duration} {T.min}</small></td>
                    <td className={`sv-docs${docs.length ? '' : ' none'}`} title={docs.map((d) => d.name).join(', ') || undefined}>
                      {docs.length ? docs.map((d) => docName[d.id]).join(', ') : T.allDocsLong}
                    </td>
                    <td className="sv-det">
                      {!!s.recall && <span className="tf-chip sv-rc">{s.recall} {T.months}</span>}
                      {s.color && <span className="tf-chip mute">{data.palette[s.color] ?? s.color}</span>}
                      {s.urgent && <span className="sv-sos" role="img" aria-label="urgent" title="urgent"><Icon name="sos" /></span>}
                      {s.where !== 'agenda' && <span className="tf-chip on" title={T.planTip}>{T.planChip}</span>}
                      {tc && (
                        <button type="button" className="dp-svc-mat" disabled={!s.id || saving}
                          aria-label={mats.length ? `${mats.length} materiale: ${s.ro}` : `Adaugă materiale: ${s.ro}`}
                          title={s.id ? 'Materialele care se scad la finalizarea serviciului' : 'Salvați serviciul întâi'}
                          onClick={() => setTcOpen({ svc: s.id, name: s.ro || s.id })}>
                          <Icon name="box" /> {mats.length || <Icon name="plus" />}
                          {mats.some((l) => !l.active) && <i className="st-dot" title="un material e în arhivă" />}
                        </button>
                      )}
                    </td>
                    <td className="sv-act">
                      {/* одно место в конце строки: карандаш открывает фишу, «Gata» встаёт на его место */}
                      {!s.id ? <span className="sv-slot" /> : on
                        ? <button type="button" className="sv-ib on" aria-label={`${T.doneRow}: ${s.ro}`} title={T.doneTip} disabled={saving}
                          onClick={() => openRow(k, false)}><Icon name="check" /></button>
                        : <button type="button" className="sv-ib" aria-label={`${T.editRow}: ${s.ro}`} title={T.editRow} disabled={saving}
                          onClick={() => openRow(k, true)}><Icon name="pen" /></button>}
                    </td>
                  </tr>
                  {on && (
                    <tr className="sv-panel">
                      <td colSpan={ncol}>
                        <div className="sv-form">
                          <label className="sv-f w2"><span className="sv-l">{T.cols.ro}</span>
                            <input type="text" value={s.ro} placeholder={T.phRo} aria-label={`${T.cols.ro} ${n}`} aria-invalid={(noName && !s.ro.trim()) || undefined}
                              maxLength={60} disabled={saving} onChange={(e) => patch(i, { ro: e.target.value })} /></label>
                          <label className="sv-f w2"><span className="sv-l">{T.cols.ru}</span>
                            <input type="text" value={s.ru} placeholder={T.phRu} aria-label={`${T.cols.ru} ${n}`}
                              maxLength={60} disabled={saving} onChange={(e) => patch(i, { ru: e.target.value })} /></label>
                          <label className="sv-f"><span className="sv-l">{T.cols.price}</span>
                            <input type="text" value={s.price} placeholder={T.phPrice} aria-label={`${T.cols.price} ${n}`}
                              maxLength={60} disabled={saving} onChange={(e) => patch(i, { price: e.target.value })} /></label>
                          <div className="sv-f"><span className="sv-l">{T.cols.dur}</span>
                            <DurField rule={rule} value={s.duration} label={`${T.cols.dur} ${n}`}
                              disabled={saving} onPick={(m) => patch(i, { duration: m })} /></div>
                          <label className="sv-f"><span className="sv-l">{T.cols.recall}</span>
                            {/* заданный срок — бирюзой; белый список — сервера */}
                            <select value={s.recall ?? 0} aria-label={`${T.cols.recall} ${n}`} disabled={saving}
                              className={s.recall ? 'dp-rc-set' : ''}
                              onChange={(e) => patch(i, { recall: Number(e.target.value) })}>
                              {data.recalls.map((m) => <option key={m} value={m}>{m ? `${m} ${T.months}` : T.noRecall}</option>)}
                            </select></label>
                          <label className="sv-f"><span className="sv-l">{T.cols.color}</span>
                            <select value={s.color} aria-label={`${T.cols.color} ${n}`} disabled={saving}
                              onChange={(e) => patch(i, { color: e.target.value })}>
                              <option value="">{T.auto}</option>
                              {Object.entries(data.palette).map(([c, name]) => <option key={c} value={c}>{name}</option>)}
                            </select></label>
                          <div className="sv-f w2"><span className="sv-l">{T.cols.opts}</span>
                            <div className="sv-ticks">
                              <label><input type="checkbox" checked={s.urgent} aria-label={`urgent ${n}`} disabled={saving}
                                onChange={(e) => patch(i, { urgent: e.target.checked })} /><Icon name="sos" /> {T.urgent}</label>
                              <label title={T.planTip}><input type="checkbox" checked={s.where !== 'agenda'} aria-label={`${T.cols.plan} ${n}`} disabled={saving}
                                onChange={(e) => patch(i, { where: e.target.checked ? 'both' : 'agenda' })} />{T.cols.plan}</label>
                            </div></div>
                          <div className="sv-f w2"><span className="sv-l">{T.cols.docs}</span>
                            <div className="dp-svc-docs sv-docrow">
                              {data.doctors.map((d) => (
                                <label key={d.id}>
                                  <input type="checkbox" checked={s.docs.includes(d.id)} disabled={saving}
                                    onChange={() => toggleDoc(i, d.id)} />
                                  {d.name}
                                </label>
                              ))}
                              {s.docs.length === 0 && <small>{T.allDocs}</small>}
                            </div></div>
                          {/* удаление — только в фише: в сводке его не задеть случайно */}
                          <div className="sv-fdel">
                            <button type="button" className="sv-del" aria-label={`${T.remove} ${n}`} disabled={saving}
                              onClick={() => { openRow(k, false); remove(i) }}><Icon name="close" /> {T.remove}</button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
        <button type="button" className="addrow" onClick={add} disabled={data === null || saving}>{T.add}</button>
        <p className="hint">{T.hintA}<Icon name="sos" />{T.hintB}</p>
        <p className="hint">{T.hintR}</p>
        <p className="hint">{T.hintW}<AppLink className="dp-link" href="/admin/tarife">{T.tarife}</AppLink>.</p>
        {tc && (
          <p className="hint dp-svc-tc">{T.hintM}
            {tc.services.some((x) => x.lines.length) && (
              <button type="button" className="dp-link" onClick={() => setReplacing(true)}>Înlocuiește materialul în toate serviciile</button>
            )}
          </p>
        )}
        <button className="savebtn" disabled={data === null || saving || badDur}><Icon name="save" /> {T.save}</button>
      </form>
      {tc && tcOpen && <TechCardDialog key={tcOpen.svc} svc={tcOpen.svc} name={tcOpen.name} tc={tc} onClose={() => setTcOpen(null)}
        onSaved={(lines, text) => {
          const has = tc.services.some((x) => x.id === tcOpen.svc)
          const services = has ? tc.services.map((x) => (x.id === tcOpen.svc ? { ...x, lines, warn: lines.filter((l) => !l.active).length } : x))
            : [...tc.services, { id: tcOpen.svc, name: tcOpen.name, lines, warn: lines.filter((l) => !l.active).length }]
          setTc({ ...tc, services })
          setToast({ tone: 'ok', text })
        }} />}
      {tc && replacing && <ReplaceDialog tc={tc} onClose={() => setReplacing(false)} onDone={(text) => { setToast({ tone: 'ok', text }); retry() }} />}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}

/** Врач в сводке строки — «E. Rusu»; совпавшие короткие имена остаются полными. */
function shortDocNames(doctors: { id: string; name: string }[]): Record<string, string> {
  const bare = (n: string) => n.replace(/^Dr\.?\s+/i, '').trim()
  const short = (n: string) => {
    const w = bare(n).split(/\s+/)
    return w.length < 2 ? w.join(' ') : `${w.slice(0, -1).map((x) => `${x[0]}.`).join(' ')} ${w[w.length - 1]}`
  }
  const count = new Map<string, number>()
  for (const d of doctors) count.set(short(d.name), (count.get(short(d.name)) ?? 0) + 1)
  return Object.fromEntries(doctors.map((d) => [d.id, (count.get(short(d.name)) ?? 0) > 1 ? bare(d.name) : short(d.name)]))
}
