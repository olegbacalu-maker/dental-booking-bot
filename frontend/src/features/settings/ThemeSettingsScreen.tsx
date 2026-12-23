import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { shellCtxChanged } from '../../app/bridge'
import { ask } from '../../components/confirm'
import { Icon } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { settings, type ThemeData, type ThemeForm } from './settings'

const T = {
  title: 'Aspectul clinicii',
  style: 'Stil interfață',
  menu: 'Meniul lateral',
  font: 'Font',
  card: 'Cardul programării',
  cardWhere: 'Se aplică pe panoul principal și în Programări.',
  odo: 'Butonul odontogramei pe programări',
  odoHint:
    'Dintele din colțul programării deschide odontograma pacientului, pe panoul principal și în ' +
    'Programări. Pe tabletă și pe ecranele tactile, „La trecerea mouse-ului” înseamnă vizibil mereu. ' +
    'Orice ați alege, odontograma rămâne în meniul programării (clic dreapta).',
  cols: 'Medici în rând',
  colsHint:
    'Câți medici se văd unul lângă altul pe panoul principal și în Programări; la ceilalți se ajunge cu ' +
    'săgețile de lângă antete. „Automat” alege după lățimea ecranului. Coloanele nu se îngustează sub o ' +
    'lățime ușor de citit: dacă numărul ales nu încape pe ecran, se văd câți încap.',
  fill: 'Culoarea programărilor',
  fillHint:
    'Pentru toată clinica, pe panoul principal și în Programări. Cu „După stare”, deasupra grilei din Programări ' +
    'se vede câte programări are fiecare stare, iar pe panoul principal — pătrățele colorate lângă „Săptămâna”: ' +
    'numele și numărul apar când treceți cu mouse-ul. Eticheta roșie „Urgent” rămâne în ambele moduri.',
  color: 'Culoare principală',
  customTitle: 'Culoare personalizată',
  hint:
    'Culoarea se aplică butoanelor, meniului și accentelor. Roșu pentru urgențe, galben ' +
    'pentru avertismente și verde pentru „confirmat” rămân neschimbate — acolo culoarea ' +
    'înseamnă ceva, nu decorează.',
  save: 'Salvează',
  logo: 'Logo',
  noLogo: 'fără logo',
  pick: 'Alege fișier',
  upload: 'Încarcă',
  remove: 'Șterge',
  confirmRemove: 'Ștergeți logoul clinicii? Ecranul de intrare și documentele tipărite rămân fără logo.',
  topbar: 'Afișează logo-ul și în bara de sus a registrului, pe centru',
  logoHint:
    'PNG sau JPEG, cel mult {mb} MB. Apare pe ecranul de intrare și în antetul ' +
    'documentelor tipărite (043/e, acord, raport de casă). Logoul rămâne la actualizarea ' +
    'programului — se păstrează lângă profilul clinicii.',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const

function formOf(d: ThemeData): ThemeForm {
  return {
    style: d.style,
    primary: d.custom ? 'custom' : d.primary,
    custom: d.primary,
    logo_topbar: d.logo_topbar,
    menu: d.menu,
    font: d.font,
    card: d.card,
    odo_btn: d.odo_btn,
    cols: d.cols,
    tile_fill: d.tile_fill,
  }
}

/** Образец карточки визита (`settings/routes.py › _CARD_SAMPLE`) своими классами (`.cv`): правила сетки читают `<html data-card>` и перерисовали бы его под выбранный вид. */
function CardSample({ kind }: { kind: string }) {
  return kind === 'time'
    ? <span className="cv"><em>09:00–10:00</em><b>Ana Popescu</b><small>Control</small></span>
    : <span className="cv"><b>Ana Popescu</b><small>09:00 · 60′ · Control</small></span>
}

/** Образец кнопки зуба — той же карточкой; «при наведении» показывает её бледной, а под мышью целиком. */
function OdoSample({ kind }: { kind: string }) {
  return (
    <span className={`cv odo-${kind}`}>
      <b>Ana Popescu</b><small>09:00 · 60′</small>
      {kind !== 'off' && <Icon name="tooth" />}
    </span>
  )
}

/** Образец заливки — три плитки: по услуге палочкой цвета работы, по стадии — квадратами легенды сетки. */
function FillSample({ kind }: { kind: string }) {
  return kind === 'status'
    ? <span className="fl">{['nec', 'conf', 'cab'].map((k) => <i key={k} className={`dp-fill-sq f-${k}`} />)}</span>
    : <span className="fl">{['g', 'b', 'v'].map((k) => <i key={k} className={`sv ${k}`} />)}</span>
}

/** Живой предпросмотр: переменные :root — ровно те, что сервер посчитал; прежние запоминает `was`. */
function put(vars: Record<string, string>, was: Map<string, string>) {
  const { style } = document.documentElement
  for (const [k, v] of Object.entries(vars)) {
    if (!was.has(k)) was.set(k, style.getPropertyValue(k))
    style.setProperty(k, v)
  }
}

/** Вернуть, как было до примерки: пустое — в `style` переменной не стояло, решает таблица стилей. */
function putBack(was: Map<string, string>) {
  const { style } = document.documentElement
  for (const [k, v] of was) {
    if (v) style.setProperty(k, v)
    else style.removeProperty(k)
  }
  was.clear()
}

interface Props {
  navigate?: (url: string) => void
}

/** Данные экрана грузит роутер, App.tsx › LOADS. */
export const loadThemeSettings: RouteLoad<ThemeData> = (signal) => settings.theme(signal)

/**
 * Стиль, фирменный цвет, логотип. Палитры считает сервер и отдаёт готовыми;
 * свой цвет предпросмотр получает от /api/settings/theme/palette — клиент
 * арифметику контраста не повторяет (иначе при выборе один цвет, после
 * сохранения другой).
 */
export function ThemeSettingsScreen({ navigate = defaultNavigate }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<ThemeData>(navigate)
  const [form, setForm] = useState<ThemeForm | null>(null)
  const [busy, setBusy] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const closeToast = useCallback(() => setToast(null), [])

  /* что стояло до примерки, номер последней (ответ прежней палитры может опоздать) и её конец */
  const trial = useRef({ was: new Map<string, string>(), n: 0, done: Promise.resolve() })
  useEffect(() => {
    const t = trial.current
    return () => {
      t.n += 1
      putBack(t.was)
    }
  }, [])

  const data: ThemeData | null = state.status === 'ready' ? state.data : null
  const f = form ?? (data ? formOf(data) : null)

  function fail(e: unknown) {
    const err = asApiError(e)
    if (leaveIfSignedOut(err)) return
    setToast({ tone: 'err', text: err.text || T.offline })
  }

  /** Применить выбор к странице: стиль, меню и шрифт — переменными сервера,
   *  цвет — из набора или с сервера. */
  async function preview(next: ThemeForm) {
    if (!data) return
    const n = ++trial.current.n
    const { was } = trial.current
    const st = data.styles.find((s) => s.key === next.style)
    if (st) put(st.vars, was)
    const mn = data.menus.find((m) => m.key === next.menu)
    if (mn) put(mn.vars, was)
    const ft = data.fonts.find((x) => x.key === next.font)
    if (ft) put({ '--font': ft.stack }, was)
    const hex = (next.primary === 'custom' ? next.custom : next.primary).toUpperCase()
    const known = data.palettes[next.style]?.[hex]
    if (known) {
      put(known, was)
      return
    }
    try {
      const r = await settings.themePalette(hex, next.style)
      if (n === trial.current.n) put(r.data, was)
    } catch {
      /* предпросмотр — не данные: без палитры экран остаётся как есть */
    }
  }

  function change(patch: Partial<ThemeForm>) {
    if (!f) return
    const next = { ...f, ...patch }
    setForm(next)
    trial.current.done = preview(next)
  }

  async function save(next: ThemeForm) {
    setBusy(true)
    try {
      const r = await settings.themeSave(next)
      replace(r.data)
      setForm(formOf(r.data))
      /* примерка стала видом клиники: возвращать нечего */
      void trial.current.done.then(() => trial.current.was.clear())
      /* вид карточки — атрибут документа, а не переменная: голову окна
         обновил бы только следующий документ, а сетки этой вкладки должны
         открыться уже в новом виде (перемер подписан на атрибут — dashFx) */
      document.documentElement.dataset.card = r.data.card
      document.documentElement.dataset.odo = r.data.odo_btn
      document.documentElement.dataset.cols = r.data.cols
      document.documentElement.dataset.fill = r.data.tile_fill
      /* полоса меню окна Tauri — в новый цвет клиники сразу, не со следующего
         документа (без оболочки — ничего) */
      shellCtxChanged()
      setToast({ tone: r.tone, text: r.text })
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (f) await save(f)
  }

  async function upload(e: FormEvent) {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    try {
      const r = await settings.themeLogo(file)
      setFile(null)
      replace(r.data)
      setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  async function removeLogo() {
    if (!await ask({ text: T.confirmRemove, danger: true })) return
    setBusy(true)
    try {
      const r = await settings.themeLogoDelete()
      replace(r.data)
      setForm(formOf(r.data))
      setToast({ tone: r.tone, text: r.text })
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  if (state.status === 'leaving') return null
  const head = <h2><Icon name="palette" /> {T.title}</h2>
  if (state.status === 'failed') {
    return <section className="dp-react-root">{head}<LoadFailed error={state.error} onRetry={retry} /></section>
  }

  return (
    <section className="dp-react-root" aria-busy={data === null}>
      {head}
      {data && f && (
        <>
          <form onSubmit={onSubmit}>
            <h3 className="th-h">{T.style}</h3>
            <div className="th-styles">
              {data.styles.map((s) => (
                <label key={s.key} className="th-style">
                  <input type="radio" name="style" value={s.key} checked={f.style === s.key}
                    disabled={busy} onChange={() => change({ style: s.key })} />
                  {/* образец — фон ОКНА стиля: у стекла это градиент --page-bg (его
                      var(--teal) — цвет текущей страницы, как и у настоящего окна),
                      у сплошных стилей --page-bg = var(--bg) и указывал бы на фон
                      ТЕКУЩЕГО стиля, не свой — поэтому там берётся сам --bg */}
                  <span className="th-card" style={{
                    borderRadius: s.vars['--r-card'],
                    background: s.vars['--page-bg'] && s.vars['--page-bg'] !== 'var(--bg)'
                      ? s.vars['--page-bg'] : s.vars['--bg'],
                    borderColor: s.vars['--line'], boxShadow: s.vars['--sh'],
                  }}>
                    <i style={{ borderRadius: s.vars['--r-ctl'] }} /><u /><u className="sh" />
                  </span>
                  <b>{s.label}</b>
                  <small>{s.hint}</small>
                </label>
              ))}
            </div>

            <h3 className="th-h">{T.menu}</h3>
            <div className="th-opts">
              {data.menus.map((m) => (
                <label key={m.key} className="th-opt">
                  <input type="radio" name="menu" value={m.key} checked={f.menu === m.key}
                    disabled={busy} onChange={() => change({ menu: m.key })} />
                  <span className="th-box">
                    <span className={`mm ${m.key}`}><i /><i /><i /></span>
                    <span>{m.label}</span>
                  </span>
                  <small>{m.hint}</small>
                </label>
              ))}
            </div>

            <h3 className="th-h">{T.font}</h3>
            <div className="th-opts">
              {data.fonts.map((ft) => (
                <label key={ft.key} className="th-opt">
                  <input type="radio" name="font" value={ft.key} checked={f.font === ft.key}
                    disabled={busy} onChange={() => change({ font: ft.key })} />
                  {/* образец — тем самым набором семейств, что уедет в --font */}
                  <span className="th-box" style={{ fontFamily: ft.stack }}>
                    <span className="fs">Aa</span>
                    <span>{ft.label}</span>
                  </span>
                  <small>{ft.hint}</small>
                </label>
              ))}
            </div>

            <h3 className="th-h">{T.card}</h3>
            <div className="th-opts">
              {data.cards.map((c) => (
                <label key={c.key} className="th-opt">
                  <input type="radio" name="card" value={c.key} checked={f.card === c.key}
                    disabled={busy} onChange={() => change({ card: c.key })} />
                  <span className="th-box">
                    <CardSample kind={c.key} />
                    <span>{c.label}</span>
                  </span>
                  <small>{c.hint}</small>
                </label>
              ))}
            </div>
            <p className="hint">{T.cardWhere}</p>

            <h3 className="th-h">{T.odo}</h3>
            <div className="th-opts">
              {data.odo_modes.map((o) => (
                <label key={o.key} className="th-opt">
                  <input type="radio" name="odo_btn" value={o.key} checked={f.odo_btn === o.key}
                    disabled={busy} onChange={() => change({ odo_btn: o.key })} />
                  <span className="th-box">
                    <OdoSample kind={o.key} />
                    <span>{o.label}</span>
                  </span>
                  <small>{o.hint}</small>
                </label>
              ))}
            </div>
            <p className="hint">{T.odoHint}</p>

            <h3 className="th-h" id="th-cols">{T.cols}</h3>
            <div className="th-seg" role="radiogroup" aria-labelledby="th-cols">
              {data.cols_modes.map((o) => (
                <label key={o.key}>
                  <input type="radio" name="cols" value={o.key} checked={f.cols === o.key}
                    disabled={busy} onChange={() => change({ cols: o.key })} />
                  <span>{o.label}</span>
                </label>
              ))}
            </div>
            <p className="hint">{T.colsHint}</p>

            <h3 className="th-h">{T.fill}</h3>
            <div className="th-opts">
              {data.fill_modes.map((o) => (
                <label key={o.key} className="th-opt">
                  <input type="radio" name="tile_fill" value={o.key} checked={f.tile_fill === o.key}
                    disabled={busy} onChange={() => change({ tile_fill: o.key })} />
                  <span className="th-box">
                    <FillSample kind={o.key} />
                    <span>{o.label}</span>
                  </span>
                  <small>{o.hint}</small>
                </label>
              ))}
            </div>
            <p className="hint">{T.fillHint}</p>

            <h3 className="th-h">{T.color}</h3>
            <div className="th-colors">
              {data.presets.map((p) => (
                <label key={p.hex} className="th-c" title={p.name}>
                  <input type="radio" name="primary" value={p.hex} checked={f.primary === p.hex}
                    disabled={busy} onChange={() => change({ primary: p.hex })} />
                  <span style={{ background: p.hex }} />
                </label>
              ))}
              <label className="th-c th-custom" title={T.customTitle}>
                <input type="radio" name="primary" value="custom" checked={f.primary === 'custom'}
                  disabled={busy} onChange={() => change({ primary: 'custom' })} />
                <span className="pick"><Icon name="palette" /></span>
              </label>
              <input type="color" id="thcustom" aria-label={T.customTitle} value={f.custom} disabled={busy}
                onChange={(e) => change({ primary: 'custom', custom: e.target.value })} />
            </div>
            <p className="hint">{T.hint}</p>
            <button className="savebtn" disabled={busy}><Icon name="save" /> {T.save}</button>
          </form>

          <h3 className="th-h">{T.logo}</h3>
          <div className="th-logowrap">
            {data.logo ? <img className="th-logo" src={data.logo} alt="logo" /> : <div className="th-logo none">{T.noLogo}</div>}
            <form onSubmit={upload} className="th-logof">
              <div className="filepick">
                <input type="file" id="thlogo" accept="image/png,image/jpeg" disabled={busy}
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                <label htmlFor="thlogo"><Icon name="clip" /> {file ? file.name : T.pick}</label>
              </div>
              <div className="dp-logo-actions">
                <button className="pl-btn primary" disabled={busy || !file}>{T.upload}</button>
                {data.logo && (
                  <button type="button" className="pl-btn" disabled={busy} onClick={() => { void removeLogo() }}>
                    <Icon name="trash" /> {T.remove}
                  </button>
                )}
              </div>
            </form>
          </div>
          {data.logo && (
            <label className="th-topbar">
              <input type="checkbox" checked={f.logo_topbar} disabled={busy}
                onChange={(e) => { const next = { ...f, logo_topbar: e.target.checked }; setForm(next); void save(next) }} />
              {T.topbar}
            </label>
          )}
          <p className="hint">{T.logoHint.replace('{mb}', String(data.logo_max_mb))}</p>
        </>
      )}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
