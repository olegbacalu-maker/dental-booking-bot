import { useCallback, useEffect, useState } from 'react'
import { useCommand } from '../../app/bridge'
import { AppLink } from '../../components/AppLink'
import { Icon, iconName } from '../../components/Icon'
import { LoadFailed } from '../../components/LoadFailed'
import { NoticeInline, type ServerNotice } from '../../components/Notice'
import { Toast, type ToastState } from '../../components/Toast'
import { defaultNavigate } from '../../hooks/useLoad'
import { useRouteLoad, type RouteLoad } from '../../hooks/useRouteLoad'
import { asApiError } from '../../services/api'
import { t } from '../../utils/i18n'
import { settings, type SystemData, type SystemModel, type SystemUpdate } from './settings'

/* Подписи строк таблицы. Всё, что несёт ЗНАЧЕНИЕ (версия, состояние
   обновления, путь к папке, строка BitLocker, проза о приватности), приходит
   с сервера: это единственный экран, по которому директор сверяет, куда
   программа пишет, и описание раскладки, живущее здесь второй копией,
   протухло бы молча — так уже уехали клиникам семь фраз про «рядом с exe». */
const T = t('system', {
  title: 'Stare sistem',
  privacy: 'Confidențialitate',
  version: 'Versiune',
  db: 'Bază de date',
  folder: 'Folderul cu date',
  updates: 'Actualizări',
  channel: 'Canal actualizări',
  access: 'Acces jurnal',
  feedback: 'Feedback / suport',
  bitlocker: 'Criptare disc (BitLocker)',
  backup: 'Copii de rezervă',
  backupDaily: 'copia zilnică automată:',
  backupLocal: 'ultima pe acest calculator:',
  backupExt: 'ultima în afara calculatorului:',
  backupSet: 'Setări › Copie de rezervă',
  run: 'Actualizează acum',
  /* выбор директора; варианты и строка под ними — слова сервера */
  updaters: 'Cine actualizează programul',
  /* кнопка после клика: маршрут до ответа качает ~40 МБ и проверяет
     подпись — 20–60 секунд, в которые на экране иначе «ничего не происходит»
     (Олег, канарейка 1.44.0) */
  running: 'Se pregătește actualizarea…',
  runningHint: 'Se descarcă fișierele (~40 MB) și se verifică semnătura — poate dura '
    + 'până la un minut. Nu apăsați din nou și nu închideți programul.',
  check: 'Verifică acum',
  uninstallStale: 'În «Programe și caracteristici» scrie versiunea',
  uninstallFix: 'Corectează (necesită drepturi de administrator)',
  uninstallWait: 'Se așteaptă confirmarea Windows…',
  uninstallWhy: 'Windows cere confirmare: intrarea aparține instalării, '
    + 'nu programului. Datele clinicii nu sunt atinse.',
  /* Запуск вместе с Windows (Tauri, 18.10): строка есть только у программы под
     оболочкой; состояние галочки — из реестра учётки (сервер), не из клика */
  start: 'Pornire',
  autostart: 'Pornește DentPilot odată cu Windows',
  autostartNote: 'Pentru acest cont Windows: după pornirea calculatorului programul '
    + 'așteaptă lângă ceas, fără fereastră.',
  /* Уведомления Windows: состояние и ответ кнопки — слова сервера; здесь
     только подписи строки и кнопок */
  notices: 'Notificări Windows',
  noticeTest: 'Trimite o notificare de test',
  noticeSettings: 'Deschide setările Windows',
  offline: 'Programul nu răspunde. Reîncercați.',
} as const)

interface Props {
  navigate?: (url: string) => void
  /** Период дозора за записью установщика после «Corectează»; в проверках — 0. */
  pollMs?: number
  /** Через сколько после возврата окна перечитать строку уведомлений. */
  returnMs?: number
}

/* Сколько раз перечитать состояние, пока человек подтверждает окно UAC:
   40 × 1,5 с = минута. Дальше кнопка возвращается — нажать можно снова. */
const UNINSTALL_POLLS = 40

/* Сколько раз перечитать состояние, пока Windows не сказала, чем кончилось
   пробное уведомление: баннер висит ~7 секунд, за чужими уведомлениями ждёт
   дольше. 80 × 1,5 с = две минуты; сервер перестаёт ждать раньше. */
const NOTICE_POLLS = 80

/* Тон — класс цвета смысла (теме не отдаётся); «не знаем» и «ждём» — без цвета. */
function toneClass(tone: string): string | undefined {
  return tone === 'ok' ? 'dp-tone-green' : tone === 'warn' ? 'dp-tone-amber' : undefined
}

/** Данные экрана грузит роутер (B2.2), App.tsx › LOADS. */
export const loadSystemSettings: RouteLoad<SystemModel> = (signal) => settings.system(signal)

/* Строка обновления: состояние словами сервера и кнопка запуска. Одна на оба вида
   экрана — директора и регистратуры, которой директор дал обновлять. */
function UpdateCell({ up, remote, starting, onStart }: {
  up: SystemUpdate; remote: ServerNotice | null; starting: boolean; onStart: () => void
}) {
  return (
    <>
      {up.icon && <><Icon name={iconName(up.icon)} /> </>}
      {up.url ? (
        <AppLink href={up.url} target="_blank" rel="noreferrer">{up.text}</AppLink>
      ) : (
        up.text
      )}
      {up.state === 'self' && (remote ? (
        /* маршрут обновления — только с ПК программы: из сети кнопка заведомо упала бы */
        <> <NoticeInline n={remote} /></>
      ) : (
        /* Запуск обновления остаётся ФОРМОЙ на старый маршрут:
           он подменяет сам exe и отвечает целой страницей «se
           actualizează…», которая обязана работать, когда
           программа уже заменена под ногами. Через fetch её
           пришлось бы переписать в React — то есть завести
           второй экран ровно для той минуты, когда бандла может
           не быть. */
        <form method="post" action="/admin/update/run" className="dp-inline-form"
          onSubmit={onStart}>
          {/* после клика кнопка занята и говорит, что идёт: второй
              клик сервер и так отбивает (update.BUSY), но клинике
              нужно видеть, что первый принят */}
          <button className="dp-upd-btn" disabled={starting}>
            <Icon name={starting ? 'refresh' : 'upload'} /> {starting ? T.running : T.run}
          </button>
        </form>
      ))}
      {starting && <p className="hint">{T.runningHint}</p>}
    </>
  )
}

export function SystemSettingsScreen({ navigate = defaultNavigate, pollMs = 1500, returnMs = 1200 }: Props) {
  const { state, retry, replace, leaveIfSignedOut } = useRouteLoad<SystemModel>(navigate)
  const [toast, setToast] = useState<ToastState | null>(null)
  const [busy, setBusy] = useState(false)
  const [starting, setStarting] = useState(false)   // форма обновления отправлена
  /* Дозор за записью установщика: 0 — не идёт, иначе номер запуска. */
  const [watch, setWatch] = useState(0)
  const closeToast = useCallback(() => setToast(null), [])

  /* ⭐ Ответ «Corectează» приходит ДО того, как человек подтвердил окно UAC:
     сервер отпускает запрос, едва окно показано, и запись в нём ещё старая.
     Поэтому экран перечитывает состояние сам, пока строка не уйдёт: кнопка
     исчезает ФАКТОМ (запись поправлена), а не по щелчку. Раньше строка
     держалась до смены страницы (Олег, канарейка 1.30.2). */
  useEffect(() => {
    if (!watch) return
    const ctl = new AbortController()
    let tries = 0
    let timer = 0
    const tick = async () => {
      if (ctl.signal.aborted) return
      try {
        const r = await settings.system(ctl.signal)
        if (ctl.signal.aborted) return
        if (r.data.scope !== 'full' || !r.data.uninstall.stale) {
          replace(r.data)
          setWatch(0)
          return
        }
      } catch {
        /* окно ещё открыто или сеть моргнула — следующий круг */
      }
      if (++tries < UNINSTALL_POLLS) timer = window.setTimeout(tick, pollMs)
      else setWatch(0)
    }
    timer = window.setTimeout(tick, pollMs)
    return () => { ctl.abort(); window.clearTimeout(timer) }
  }, [watch, pollMs, replace])

  /* «Баннер показан» честно только по событию Windows, а оно приходит через
     секунды после нажатия: ответ кнопки несёт «ещё ждём», и экран перечитывает
     состояние, пока сервер не назовёт исход. */
  const noticePending = state.status === 'ready' && state.data.scope === 'full'
    && !!state.data.notices?.test?.pending
  useEffect(() => {
    if (!noticePending) return
    const ctl = new AbortController()
    let tries = 0
    let timer = 0
    const tick = async () => {
      if (ctl.signal.aborted) return
      try {
        const r = await settings.system(ctl.signal)
        if (ctl.signal.aborted) return
        replace(r.data)
        /* исход назван: следующий круг не заводить — отрисовка, которая снимет
           этот дозор, придёт позже таймера */
        if (r.data.scope !== 'full' || !r.data.notices?.test?.pending) return
      } catch {
        /* сеть моргнула — следующий круг */
      }
      if (++tries < NOTICE_POLLS) timer = window.setTimeout(tick, pollMs)
    }
    timer = window.setTimeout(tick, pollMs)
    return () => { ctl.abort(); window.clearTimeout(timer) }
  }, [noticePending, pollMs, replace])

  /* Строка уведомлений — про эту минуту: «окно во весь экран» верно, пока окно
     во весь экран. Вернулись в окно или сменили его размер (вышли из F11) —
     состояние перечитывается; пауза — чтобы Windows успела заметить перемену. */
  const noticeRow = state.status === 'ready' && state.data.scope === 'full' && state.data.notices !== null
  useEffect(() => {
    if (!noticeRow) return
    const ctl = new AbortController()
    let timer = 0
    const reread = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(async () => {
        try {
          const r = await settings.system(ctl.signal)
          if (!ctl.signal.aborted) replace(r.data)
        } catch {
          /* строка останется прежней до следующего возврата */
        }
      }, returnMs)
    }
    const shown = () => { if (document.visibilityState === 'visible') reread() }
    window.addEventListener('focus', reread)
    window.addEventListener('resize', reread)
    document.addEventListener('visibilitychange', shown)
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
      window.removeEventListener('focus', reread)
      window.removeEventListener('resize', reread)
      document.removeEventListener('visibilitychange', shown)
    }
  }, [noticeRow, returnMs, replace])

  async function testNotice() {
    setBusy(true)
    try {
      const r = await settings.noticesTest()
      replace(r.data)
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  /* Ответ — свежая МОДЕЛЬ: отмечен тот вариант, который записан в файле, а не
     тот, по которому щёлкнули; отказ оставляет прежний. */
  async function chooseUpdaters(value: string) {
    setBusy(true)
    try {
      const r = await settings.updaters(value)
      replace(r.data)
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  /* «Verifică acum» у старой страницы была формой с редиректом на себя же:
     проверка синхронная, и человек видел результат на перезагруженной
     странице. Здесь тот же вызов отвечает СВЕЖЕЙ моделью, и строка обновления
     меняется на месте — второй запрос за ней не нужен. */
  async function check() {
    setBusy(true)
    try {
      const r = await settings.systemCheck()
      replace(r.data)
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  /* ⭐ Ответ — свежая МОДЕЛЬ: галочка встаёт так, как записано в реестре
     учётки, а не так, как её нажали; отказ Windows оставляет её на месте. */
  async function toggleAutostart(on: boolean) {
    setBusy(true)
    try {
      const r = await settings.autostart(on)
      replace(r.data)
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  /* ⛔ Окно UAC программа сама не показывает: правка записи установщика —
     косметика, а запрос прав на каждом старте перестают читать и начинают
     подтверждать не глядя. Кнопку нажимает человек, и нажимает там, где эту
     версию и видит. ⚠️ Ответ — свежая МОДЕЛЬ, а не «готово»: итог окна серверу
     не виден, и строка обновится, только если Windows действительно дала
     права. */
  async function fixUninstall() {
    setBusy(true)
    try {
      const r = await settings.uninstallSync()
      replace(r.data)
      if (r.code) setToast({ tone: r.tone, text: r.text })
      if (r.data.uninstall.stale) setWatch((n) => n + 1)
    } catch (e) {
      const err = asApiError(e)
      if (leaveIfSignedOut(err)) return
      setToast({ tone: 'err', text: err.text || T.offline })
    } finally {
      setBusy(false)
    }
  }

  /* «Verifică actualizări» меню окна Tauri — кнопка «Verifică acum» ниже */
  useCommand('act:checkUpdate', state.status === 'ready' && state.data.scope === 'full' && !busy
    && (() => { void check() }))

  if (state.status === 'leaving') return null
  const head = <h2><Icon name="info" /> {T.title}</h2>

  if (state.status === 'failed') {
    return (
      <section className="dp-react-root">
        {head}
        <LoadFailed error={state.error} onRetry={retry} />
      </section>
    )
  }

  const start = () => setStarting(true)
  if (state.status === 'ready' && state.data.scope === 'update') {
    /* Регистратура, которой директор дал обновлять: версия и кнопка — остального
       сервер ей не отдаёт, и экран не рисует пустых строк. */
    const lim = state.data
    return (
      <section className="dp-react-root">
        {head}
        <table className="set">
          <tbody>
            <tr><th className="dp-set-th">{T.version}</th><td>v{lim.version}</td></tr>
            <tr>
              <th>{T.updates}</th>
              <td><UpdateCell up={lim.update} remote={lim.remote} starting={starting} onStart={start} /></td>
            </tr>
          </tbody>
        </table>
        {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
      </section>
    )
  }

  const data: SystemData | null = state.status === 'ready' && state.data.scope === 'full' ? state.data : null
  const up = data?.update
  const who = data?.updaters ?? null
  const nt = data?.notices ?? null
  const ntTest = nt?.test ?? null
  /* «Параметры» Windows открывает окно программы; в браузере второго ПК его нет */
  const shell = typeof window !== 'undefined' ? window.dpShell : undefined
  return (
    <section className="dp-react-root" aria-busy={data === null}>
      {head}
      {data && up && (
        <>
          <table className="set">
            <tbody>
              <tr>
                <th className="dp-set-th">{T.version}</th>
                <td>
                  v{data.version}
                  {data.uninstall.stale && (
                    /* ⭐ Строка появляется ТОЛЬКО когда расхождение есть: у
                       установки копированием записи нет вовсе, и предлагать
                       там «исправить» значило бы звать человека чинить то,
                       чего не существует. */
                    <div className="dp-hs-sub" style={{ marginTop: 6 }}>
                      <Icon name="excl" /> {T.uninstallStale} v{data.uninstall.version}.{' '}
                      <button
                        type="button"
                        className="savebtn"
                        disabled={busy || watch > 0}
                        onClick={fixUninstall}
                      >
                        {T.uninstallFix}
                      </button>
                      {watch > 0 && <span className="dp-wait"> {T.uninstallWait}</span>}
                      <br />
                      <span>{T.uninstallWhy}</span>
                    </div>
                  )}
                </td>
              </tr>
              <tr><th>{T.db}</th><td>{data.db}</td></tr>
              {data.folder.path && (
                <tr>
                  <th>{T.folder}</th>
                  <td>
                    {/* ⭐ Путь, а не «да/нет»: его сверяют глазами с адресной
                        строкой Проводника, и сокращение вроде «%ProgramData%»
                        сверить нельзя. */}
                    <code>{data.folder.path}</code>
                    <br />
                    <span className="dp-hs-sub">{data.folder.hint}</span>
                  </td>
                </tr>
              )}
              <tr>
                <th>{T.updates}</th>
                <td>
                  <UpdateCell up={up} remote={data.remote} starting={starting} onStart={start} />
                  <button type="button" className="dp-check-btn" onClick={check} disabled={busy}>
                    <Icon name="refresh" /> {T.check}
                  </button>
                </td>
              </tr>
              {who && (
                <tr>
                  <th>{T.updaters}</th>
                  <td>
                    {/* Варианты — с сервера: третий («cu aprobarea directorului») появится
                        строкой в его таблице, экран при этом не меняется */}
                    <div className="dp-upd-who" role="radiogroup" aria-label={T.updaters}>
                      {who.options.map((o) => (
                        <label key={o.value}>
                          <input type="radio" name="dp-upd-who" value={o.value} checked={who.value === o.value}
                            disabled={busy || !!who.remote}
                            onChange={() => { if (who.value !== o.value) void chooseUpdaters(o.value) }} />
                          {' '}{o.label}
                        </label>
                      ))}
                    </div>
                    <span className="dp-hs-sub">{who.note}</span>
                    {who.remote && <><br /><NoticeInline n={who.remote} /></>}
                  </td>
                </tr>
              )}
              {data.channel && (
                <tr>
                  <th>{T.channel}</th>
                  <td>
                    <b className="dp-tone-amber">{data.channel.name}</b> — {data.channel.warn}
                    {data.channel.note}
                  </td>
                </tr>
              )}
              {data.autostart && (
                <tr>
                  <th>{T.start}</th>
                  <td>
                    <label>
                      <input type="checkbox" checked={data.autostart.on} disabled={busy}
                        onChange={(e) => void toggleAutostart(e.target.checked)} />
                      {' '}{T.autostart}
                    </label>
                    <br />
                    <span className="dp-hs-sub">{T.autostartNote}</span>
                    {data.autostart.other && (
                      <><br /><span className="dp-hs-sub">{data.autostart.other}</span></>
                    )}
                    {data.autostart.hint && (
                      <><br /><span className="dp-tone-amber"><Icon name="excl" /> {data.autostart.hint}</span></>
                    )}
                  </td>
                </tr>
              )}
              {nt && (
                <tr>
                  <th>{T.notices}</th>
                  <td>
                    {/* «включены» — зелёная только галочка; беда — вся строка янтарём */}
                    <span className={nt.tone === 'warn' ? 'dp-tone-amber' : undefined}>
                      {nt.icon && (
                        <><span className={nt.tone === 'ok' ? 'dp-tone-green' : undefined}>
                          <Icon name={iconName(nt.icon)} /></span>{' '}</>
                      )}
                      {nt.text}
                    </span>
                    <br />
                    <span className="dp-hs-sub">{nt.sub}</span>
                    <div className="dp-notice-acts">
                      <button type="button" className="dp-check-btn" onClick={() => void testNotice()}
                        disabled={busy || !!ntTest?.pending}>
                        <Icon name="bell" /> {T.noticeTest}
                      </button>
                      {nt.settings && shell && (
                        <button type="button" className="dp-check-btn"
                          onClick={() => shell.send('win/notifications')}>
                          <Icon name="set" /> {T.noticeSettings}
                        </button>
                      )}
                    </div>
                    {ntTest && (
                      /* удача — вся строка зелёным; отказ — янтарём только начало,
                         объяснение читается обычным текстом */
                      <div role="status" className={ntTest.tone === 'ok' ? 'dp-notice-test dp-tone-green'
                        : ntTest.tone === 'mute' ? 'dp-notice-test dp-hs-sub' : 'dp-notice-test'}>
                        <span className={ntTest.tone === 'warn' ? toneClass(ntTest.tone) : undefined}>
                          {ntTest.icon && <><Icon name={iconName(ntTest.icon)} /> </>}
                          <b>{ntTest.lead}</b>
                        </span>
                        {ntTest.text && <> {ntTest.text}</>}
                      </div>
                    )}
                  </td>
                </tr>
              )}
              <tr>
                <th>{T.access}</th>
                <td><Icon name={iconName(data.access.icon)} /> {data.access.text}</td>
              </tr>
              {data.bitlocker && (
                <tr>
                  <th>{T.bitlocker}</th>
                  <td className={data.bitlocker.tone === 'alarm' ? 'dp-bl-alarm'
                    : data.bitlocker.tone === 'warn' ? 'dp-tone-amber' : undefined}>
                    {data.bitlocker.icon && <><Icon name={iconName(data.bitlocker.icon)} /> </>}
                    {data.bitlocker.text}
                  </td>
                </tr>
              )}
              <tr>
                <th>{T.backup}</th>
                <td className={data.backup.tone === 'warn' ? 'dp-tone-amber' : undefined}>
                  {/* ФАКТЫ сервера: когда была копия и куда — не описание расписания */}
                  {T.backupDaily} {data.backup.daily}
                  <br />
                  {T.backupLocal} {data.backup.local}
                  <br />
                  {T.backupExt} {data.backup.external}
                  {data.backup.alert && (
                    <>
                      <br />
                      <Icon name="excl" /> {data.backup.alert} —{' '}
                      <AppLink href={data.backup.href}>{T.backupSet}</AppLink>
                    </>
                  )}
                </td>
              </tr>
              <tr>
                <th>{T.feedback}</th>
                <td><AppLink href={`mailto:${data.feedback}`}>{data.feedback}</AppLink></td>
              </tr>
            </tbody>
          </table>

          <h2><Icon name="shield" /> {T.privacy}</h2>
          <div className="pcard dp-measure" dangerouslySetInnerHTML={{ __html: data.privacy }} />
        </>
      )}
      {toast && <Toast tone={toast.tone} text={toast.text} onClose={closeToast} />}
    </section>
  )
}
