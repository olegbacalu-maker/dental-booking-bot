// Уведомления Windows (контракт § 4; Олег 18.10: вышло обновление, лицензия
// кончается, SMS осталось мало — про пациентов ничего).
//
// ЧТО сказать — решает движок (`GET /shell/notices` с токеном оболочки);
// оболочка спрашивает после `ready`, по слову движка `notices` и раз в
// 30 минут, показывает новое по одному и помнит показанное в shell.json
// (сервер не помнит). Клик — окно на экран и экран программы (`go:<open>`).
//
// ⚠️ Windows показывает уведомление только программе, которую знает по
// паспорту (AppUserModelID `md.dentpilot.app`) — по ЯРЛЫКУ в «Пуске» с этим
// паспортом; его ставит установщик (Т9). Проверено опытом 18.10: с ярлыком —
// баннер у часов (подпись — имя ярлыка, значок — его); без ярлыка Windows
// отвечает на вопрос `Setting` ошибкой 0x80070490, а показанное молча уходит
// в историю без баннера — даже с записью паспорта в
// `HKCU\Software\Classes\AppUserModelId` (её поэтому и нет). Значит, в
// разработке и с флешки уведомлений нет: подсказка «я у часов» — окном.
//
// «Windows приняла» не значит «человек увидел»: при окне во весь экран и
// в режиме «Не беспокоить» `Show` отвечает успехом, а баннера нет. Событие
// `Dismissed` приходит и тогда, с той же причиной `TimedOut`, только через
// секунду, а не через семь: был ли баннер, говорит время до события, а почему
// его не было — признаки Windows в момент показа. Оба ответа оболочка
// сообщает движку (`POST /shell/notices/state`), слова для экрана — у него.

use std::collections::VecDeque;
use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError, Sender};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::AppHandle;
use windows::core::HSTRING;
use windows::Data::Xml::Dom::XmlDocument;
use windows::Foundation::TypedEventHandler;
use windows::UI::Notifications::{
    ToastDismissalReason, ToastDismissedEventArgs, ToastFailedEventArgs, ToastNotification,
    ToastNotificationManager,
};

use crate::paths::log;
use crate::{menus, shell, win, AUMID};

const EVERY: Duration = Duration::from_secs(30 * 60);
const STEP: Duration = Duration::from_secs(1);
/// Два слова движка подряд — один опрос: между опросами по слову не меньше.
const POKE_GAP: Duration = Duration::from_secs(2);
/// Сколько ждать события о показанном, прежде чем отдать Windows следующее:
/// баннер висит ~7 с, а за чужими уведомлениями ждёт своей очереди и 20 с.
const OUTCOME_WAIT: Duration = Duration::from_secs(60);
/// Баннер висит ~7 с; уведомление, ушедшее мимо экрана, Windows снимает
/// меньше чем через секунду. Граница между ними.
const BANNER_MIN: Duration = Duration::from_secs(3);
/// Как часто сверять, что Windows сделает с уведомлением.
const STATE_EVERY: Duration = Duration::from_secs(2);
/// Windows узнаёт об окне во весь экран не в то же мгновение.
const STATE_SETTLE: Duration = Duration::from_millis(300);
/// Повод, не показанный баннером, напоминается не чаще.
const AGAIN_AFTER: Duration = Duration::from_secs(60 * 60);
const SHOWN_KEPT: usize = 8;
/// Группа всех уведомлений программы в центре уведомлений Windows.
const GROUP: &str = "dentpilot";

/// Живые уведомления: без ссылки на объект Windows не донесёт клик до нас.
static ALIVE: Mutex<Vec<ToastNotification>> = Mutex::new(Vec::new());
/// Будильник потока опроса: слово движка `notices`.
static POKES: Mutex<Option<Sender<()>>> = Mutex::new(None);
static LINE: Mutex<Line> = Mutex::new(Line::new());
/// Будильник потока состояния: исход показа, окно сменило размер, опрос.
static NUDGES: Mutex<Option<Sender<()>>> = Mutex::new(None);
/// Сообщить движку состояние, даже если оно прежнее (вместе с опросом).
static RESEND: AtomicBool = AtomicBool::new(false);
/// Что Windows сделает с уведомлением — по последней сверке.
static HEALTH: Mutex<Option<Health>> = Mutex::new(None);
/// Чем кончились последние показы — движку.
static SHOWN: Mutex<VecDeque<Outcome>> = Mutex::new(VecDeque::new());
/// Поводы «напомнить», не показанные баннером: `id` и когда можно снова.
static AGAIN: Mutex<Vec<(String, Instant)>> = Mutex::new(Vec::new());

/// Паспорт процесса — тот же, что у ярлыка: панель задач собирает окно под
/// ярлык, Windows узнаёт отправителя уведомлений.
pub fn set_process_aumid() {
    use windows_sys::Win32::UI::Shell::SetCurrentProcessExplicitAppUserModelID;
    let id: Vec<u16> = AUMID.encode_utf16().chain(Some(0)).collect();
    unsafe { SetCurrentProcessExplicitAppUserModelID(id.as_ptr()) };
}

fn xml_escape(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

/// Метка Windows: уведомление с той же меткой ЗАМЕНЯЕТ прежнее в центре
/// уведомлений. Метка — часть `id` до первого двоеточия: завтрашнее
/// напоминание об обновлении встаёт на место вчерашнего, а не копится рядом.
/// Смысла этой части оболочка не знает. 16 знаков — предел старых Windows 10.
fn tag_of(id: &str) -> String {
    let head = id.split(':').next().unwrap_or("");
    let tag: String = head.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(16).collect();
    if tag.is_empty() { "notice".into() } else { tag }
}

// ---- что Windows сделает с уведомлением -------------------------------------

/// Состояние кодами контракта § 4: слова для экрана — у движка.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Health {
    state: &'static str,
    why: &'static str,
    /// попадёт ли запись в центр уведомлений (сняты обе галочки — нет)
    centre: bool,
}

impl Health {
    /// Баннера сейчас не будет — показывать «напомнить» бессмысленно.
    fn silent(&self) -> bool {
        self.state == "off" || self.state == "quiet"
    }
}

/// Признаки, по которым судим. `None` — Windows не ответила.
#[derive(Clone, Copy, Debug, Default)]
struct Signs {
    /// `ToastNotifier.Setting`: 0 — включены; ошибка — Windows не знает программу
    setting: Option<i32>,
    /// `SHQueryUserNotificationState`
    quns: Option<i32>,
    /// «тихие часы» Windows: 0 — выключены. Интерфейс недокументированный,
    /// но другого признака ручного «Не беспокоить» нет.
    quiet: Option<u32>,
    /// галочки DentPilot в «Параметрах»: значения нет — включено
    banner: Option<u32>,
    centre: Option<u32>,
}

/// Порядок причин — от постоянной к минутной: снятая галочка баннеров
/// останется и после выхода из полного экрана, и чинить надо её.
/// Тихие часы прочесть не удалось — «не знаем», а не «включены»: ручной
/// режим «Не беспокоить» не виден больше никому.
fn decide(s: &Signs) -> Health {
    let centre = s.centre != Some(0);
    let h = |state, why| Health { state, why, centre };
    match s.setting {
        None => return h("off", "no_passport"),
        Some(0) => {}
        Some(1) | Some(4) => return h("off", "app"),
        Some(2) => return h("off", "system"),
        Some(3) => return h("off", "policy"),
        Some(_) => return h("unknown", ""),
    }
    if s.banner == Some(0) {
        return h("quiet", "banners");
    }
    // 2 — занято окном во весь экран, 3 — игра, 4 — показ слайдов, 7 — приложение на весь экран
    let full = matches!(s.quns, Some(2) | Some(3) | Some(4) | Some(7));
    let hours = s.quns == Some(6) || s.quiet.is_some_and(|q| q != 0);
    if full {
        return h("quiet", "fullscreen");
    }
    if hours {
        return h("quiet", "dnd");
    }
    if s.quiet.is_none() || s.quns.is_none() {
        return h("unknown", "");
    }
    h("on", "")
}

#[link(name = "ntdll")]
extern "system" {
    fn NtQueryWnfStateData(
        state_name: *const u64,
        type_id: *const c_void,
        explicit_scope: *const c_void,
        change_stamp: *mut u32,
        buffer: *mut c_void,
        buffer_size: *mut u32,
    ) -> i32;
}

/// Имя состояния Windows «активный профиль тихих часов».
const WNF_QUIET_HOURS: u64 = 0x0D83_063E_A3BF_1C75;

fn quiet_hours() -> Option<u32> {
    let mut buf = [0u8; 16];
    let (mut size, mut stamp) = (buf.len() as u32, 0u32);
    let rc = unsafe {
        NtQueryWnfStateData(
            &WNF_QUIET_HOURS,
            std::ptr::null(),
            std::ptr::null(),
            &mut stamp,
            buf.as_mut_ptr() as *mut c_void,
            &mut size,
        )
    };
    (rc == 0 && size >= 4).then(|| u32::from_le_bytes([buf[0], buf[1], buf[2], buf[3]]))
}

fn app_setting(name: &str) -> Option<u32> {
    use windows_sys::Win32::System::Registry::{RegGetValueW, HKEY_CURRENT_USER, RRF_RT_REG_DWORD};
    let wide = |s: &str| s.encode_utf16().chain(Some(0)).collect::<Vec<u16>>();
    let key = wide(&format!(r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings\{AUMID}"));
    let name = wide(name);
    let (mut value, mut size) = (0u32, 4u32);
    let rc = unsafe {
        RegGetValueW(
            HKEY_CURRENT_USER,
            key.as_ptr(),
            name.as_ptr(),
            RRF_RT_REG_DWORD,
            std::ptr::null_mut(),
            &mut value as *mut u32 as *mut c_void,
            &mut size,
        )
    };
    (rc == 0).then_some(value)
}

/// Признаки сейчас (главный поток: WinRT нужен готовый апартамент).
fn signs() -> Signs {
    use windows_sys::Win32::UI::Shell::SHQueryUserNotificationState;
    let setting = ToastNotificationManager::CreateToastNotifierWithId(&HSTRING::from(AUMID))
        .and_then(|n| n.Setting())
        .ok()
        .map(|s| s.0);
    let mut q = 0i32;
    let quns = (unsafe { SHQueryUserNotificationState(&mut q) } == 0).then_some(q);
    Signs { setting, quns, quiet: quiet_hours(), banner: app_setting("ShowBanner"), centre: app_setting("ShowInActionCenter") }
}

fn health_now() -> Health {
    let h = decide(&signs());
    if let Ok(mut last) = HEALTH.lock() {
        *last = Some(h);
    }
    h
}

/// Страница уведомлений в «Параметрах» Windows (команда страницы `win/notifications`).
pub fn open_settings() {
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
    log("open Windows notification settings");
    let wide = |s: &str| s.encode_utf16().chain(Some(0)).collect::<Vec<u16>>();
    let (verb, target) = (wide("open"), wide("ms-settings:notifications"));
    unsafe {
        ShellExecuteW(std::ptr::null_mut(), verb.as_ptr(), target.as_ptr(), std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL);
    }
}

// ---- очередь показа ---------------------------------------------------------

/// Очередь показа. Windows и сама показывает баннеры по одному, но отданные
/// ей пачкой уведомления уже не отличить: какое повисело, а какое ушло в
/// центр уведомлений молча. Поэтому следующее отдаётся, когда о прежнем
/// пришло событие (или вышло время ждать).
struct Line {
    waiting: VecDeque<Notice>,
    /// номер показа и `id` того, что сейчас у Windows
    showing: Option<(u64, String)>,
    serial: u64,
}

impl Line {
    const fn new() -> Line {
        Line { waiting: VecDeque::new(), showing: None, serial: 0 }
    }

    /// Поставить в очередь то, чего нет ни в показанных, ни в самой очереди:
    /// опрос по слову движка приходит, пока прежний ответ ещё показывается.
    fn add(&mut self, items: Vec<Notice>, seen: impl Fn(&str) -> bool) {
        for n in items {
            let here = self.showing.as_ref().is_some_and(|(_, id)| *id == n.id)
                || self.waiting.iter().any(|w| w.id == n.id);
            if !here && !seen(&n.id) {
                self.waiting.push_back(n);
            }
        }
    }

    /// Следующее к показу — только когда прежнее отпущено.
    fn next(&mut self) -> Option<(u64, Notice)> {
        if self.showing.is_some() {
            return None;
        }
        let n = self.waiting.pop_front()?;
        self.serial += 1;
        self.showing = Some((self.serial, n.id.clone()));
        Some((self.serial, n))
    }

    /// Отпустить показ с этим номером. Событие о давнем уведомлении (клик из
    /// центра уведомлений через час) нынешний показ не отпускает.
    fn done(&mut self, serial: u64) -> bool {
        let mine = self.showing.as_ref().is_some_and(|(s, _)| *s == serial);
        if mine {
            self.showing = None;
        }
        mine
    }
}

fn release(serial: u64) -> bool {
    LINE.lock().map(|mut l| l.done(serial)).unwrap_or(false)
}

/// Чем кончился показ уведомления.
#[derive(Debug, PartialEq)]
enum Shown {
    Yes,
    /// уведомления DentPilot выключены человеком (или политикой) — его выбор
    Off,
    /// Windows программу не знает (нет ярлыка с паспортом: разработка,
    /// флешка) — показанное ушло бы в историю без баннера
    NoPassport,
    /// сбой Windows — попробовать снова при следующем опросе
    Failed,
}

/// Исход показа — движку (`shown` контракта § 4).
#[derive(Clone, Debug, PartialEq)]
struct Outcome {
    id: String,
    result: &'static str,
    why: &'static str,
}

/// Событие Windows о показанном уведомлении.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Seen {
    Activated,
    /// причина `ToastDismissalReason`
    Dismissed(i32),
    Failed,
}

/// Был ли баннер. Нажали или закрыли рукой — был. Истёк: баннер висит ~7 с,
/// а уведомление, ушедшее мимо экрана, Windows снимает меньше чем за секунду.
fn verdict(seen: Seen, after: Duration) -> &'static str {
    match seen {
        Seen::Activated => "banner",
        Seen::Failed => "failed",
        Seen::Dismissed(r) if r == ToastDismissalReason::UserCanceled.0 => "banner",
        Seen::Dismissed(_) if after >= BANNER_MIN => "banner",
        Seen::Dismissed(_) => "quiet",
    }
}

fn reason_word(r: i32) -> String {
    match ToastDismissalReason(r) {
        ToastDismissalReason::UserCanceled => "UserCanceled".into(),
        ToastDismissalReason::ApplicationHidden => "ApplicationHidden".into(),
        ToastDismissalReason::TimedOut => "TimedOut".into(),
        other => format!("reason {}", other.0),
    }
}

/// Что известно о показе к моменту события.
#[derive(Clone)]
struct Track {
    id: String,
    /// номер показа в очереди; нет — уведомление самой оболочки (подсказка)
    serial: Option<u64>,
    /// «не показано баннером — напомнить» (поле `again` движка)
    again: bool,
    /// причина тихого состояния в момент показа
    why: &'static str,
    at: Instant,
}

/// Что делать с поводом «напомнить» после исхода показа.
#[derive(Debug, PartialEq)]
enum Next {
    /// считать показанным
    Seen,
    /// напомнить позже
    Later,
}

/// Напоминается только то, о чём Windows сказала ясно: уведомление снято без
/// баннера или не показано из-за сбоя. Молчание Windows («lost») — не повод:
/// на машине, где события не приходят вовсе, повод повторялся бы каждый час.
fn after_outcome(result: &str) -> Next {
    match result {
        "quiet" | "failed" => Next::Later,
        _ => Next::Seen,
    }
}

/// Напоминать ли повод сейчас: не раньше срока и не пока Windows молчит.
fn again_blocked(list: &[(String, Instant)], id: &str, now: Instant, silent: bool) -> bool {
    list.iter().any(|(i, until)| i == id && (silent || now < *until))
}

fn remember(out: Outcome) {
    if let Ok(mut shown) = SHOWN.lock() {
        shown.retain(|o| o.id != out.id);
        shown.push_back(out);
        let extra = shown.len().saturating_sub(SHOWN_KEPT);
        shown.drain(..extra);
    }
    nudge();
}

/// Исход показа известен (главный поток): движку — исход; повод «напомнить»,
/// снятый Windows без баннера, показанным не считается.
fn settle(app: &AppHandle, t: &Track, result: &'static str) {
    remember(Outcome { id: t.id.clone(), result, why: if result == "quiet" { t.why } else { "" } });
    if !t.again {
        return;
    }
    let Ok(mut again) = AGAIN.lock() else { return };
    if after_outcome(result) == Next::Seen {
        again.retain(|(id, _)| *id != t.id);
        let st = shell(app);
        st.store.mark_notice(&t.id);
        st.store.save();
    } else if !again.iter().any(|(id, _)| *id == t.id) {
        again.push((t.id.clone(), Instant::now() + AGAIN_AFTER));
        let extra = again.len().saturating_sub(50);
        again.drain(..extra);
    }
}

/// Событие Windows о показанном уведомлении: строка в журнал, исход и, если
/// это уведомление из очереди, — место следующему. Зовётся из потока Windows.
fn outcome(app: &AppHandle, t: &Track, seen: Seen) {
    let after = t.at.elapsed();
    let result = verdict(seen, after);
    let what = match seen {
        Seen::Activated => "activated".to_string(),
        Seen::Failed => "failed".to_string(),
        Seen::Dismissed(r) => format!("dismissed {} after {} ms: {result}", reason_word(r), after.as_millis()),
    };
    log(&format!("notice {}: {what}", t.id));
    let Some(serial) = t.serial else { return };
    let (h, t) = (app.clone(), t.clone());
    let _ = app.run_on_main_thread(move || {
        settle(&h, &t, result);
        if release(serial) {
            pump(&h);
        }
    });
}

/// Показать уведомление (главный поток: WinRT нужен готовый апартамент).
/// Клик — окно на экран и экран `open` программы.
fn toast(app: &AppHandle, title: &str, body: &str, open: Option<String>, track: &Track) -> Shown {
    let xml = format!(
        "<toast><visual><binding template=\"ToastGeneric\"><text>{}</text><text>{}</text></binding></visual></toast>",
        xml_escape(title),
        xml_escape(body)
    );
    let run = || -> windows::core::Result<Shown> {
        let notifier = ToastNotificationManager::CreateToastNotifierWithId(&HSTRING::from(AUMID))?;
        match notifier.Setting() {
            Ok(s) if s.0 == 0 => {}
            Ok(other) => {
                log(&format!("notifications are off for {AUMID}: {}", decide(&Signs { setting: Some(other.0), ..Default::default() }).why));
                return Ok(Shown::Off);
            }
            Err(e) => {
                log(&format!("Windows does not know {AUMID} (no Start menu shortcut): {e}"));
                return Ok(Shown::NoPassport);
            }
        }
        let doc = XmlDocument::new()?;
        doc.LoadXml(&HSTRING::from(xml.as_str()))?;
        let t = ToastNotification::CreateToastNotification(&doc)?;
        t.SetTag(&HSTRING::from(tag_of(&track.id)))?;
        t.SetGroup(&HSTRING::from(GROUP))?;
        let (a, tr) = (app.clone(), track.clone());
        t.Activated(&TypedEventHandler::new(move |_, _| {
            let open = open.clone();
            let h = a.clone();
            let _ = a.run_on_main_thread(move || {
                win::show_main(&h);
                if let Some(path) = open {
                    menus::run_page(&h, &format!("go:{path}"));
                }
            });
            outcome(&a, &tr, Seen::Activated);
            Ok(())
        }))?;
        let (a, tr) = (app.clone(), track.clone());
        t.Dismissed(&TypedEventHandler::<ToastNotification, ToastDismissedEventArgs>::new(move |_, args| {
            let reason = args.as_ref().and_then(|x| x.Reason().ok()).map(|r| r.0).unwrap_or(-1);
            outcome(&a, &tr, Seen::Dismissed(reason));
            Ok(())
        }))?;
        let (a, tr) = (app.clone(), track.clone());
        t.Failed(&TypedEventHandler::<ToastNotification, ToastFailedEventArgs>::new(move |_, args| {
            if let Some(Ok(code)) = args.as_ref().map(|x| x.ErrorCode()) {
                log(&format!("notice {}: Windows error 0x{:08X}", tr.id, code.0 as u32));
            }
            outcome(&a, &tr, Seen::Failed);
            Ok(())
        }))?;
        notifier.Show(&t)?;
        if let Ok(mut alive) = ALIVE.lock() {
            alive.push(t);
            let extra = alive.len().saturating_sub(20);
            alive.drain(..extra);
        }
        Ok(Shown::Yes)
    };
    run().unwrap_or_else(|e| {
        log(&format!("notification not shown: {e}"));
        Shown::Failed
    })
}

/// Первое прятание к часам: «я работаю дальше». Уведомления выключены — то
/// же самое окном, один раз: без подсказки люди думают, что закрыли.
pub fn tray_hint(app: &AppHandle) {
    let title = "DentPilot lucrează în continuare";
    let body = "Programul e lângă ceas. Clic pe pictograma DentPilot îl deschide; \
                ieșirea completă — clic dreapta pe pictogramă, «Ieșire din DentPilot».";
    let track = Track { id: "hint".into(), serial: None, again: false, why: "", at: Instant::now() };
    if toast(app, title, body, None, &track) != Shown::Yes {
        let text = format!("{title}.\n\n{body}");
        std::thread::spawn(move || win::message(&text, win::INFO));
    }
}

/// Слово движка `notices`: спросить сейчас. До `ready` опроса ещё нет — и
/// будить некого: первый опрос оболочка сделает сама.
pub fn poke() {
    if let Ok(tx) = POKES.lock() {
        if let Some(tx) = tx.as_ref() {
            let _ = tx.send(());
        }
    }
}

/// Сверить состояние Windows сейчас, не дожидаясь круга: окно сменило размер
/// (вошли в полный экран или вышли), пришёл исход показа.
pub fn nudge() {
    if let Ok(tx) = NUDGES.lock() {
        if let Some(tx) = tx.as_ref() {
            let _ = tx.send(());
        }
    }
}

/// Опрос движка: после `ready`, по слову `notices` и раз в 30 минут, пока
/// программа работает. Рядом — поток состояния Windows.
pub fn start(app: &AppHandle) {
    watch_state(app);
    let app = app.clone();
    let (tx, rx) = mpsc::channel::<()>();
    if let Ok(mut pokes) = POKES.lock() {
        *pokes = Some(tx);
    }
    std::thread::spawn(move || loop {
        let st = shell(&app);
        if st.quitting.load(Ordering::SeqCst) {
            return;
        }
        let port = st.boot.lock().unwrap().ready.as_ref().map(|r| r.port);
        let Some(port) = port else { return };
        let token = st.token.clone();
        drop(st);
        let asked = Instant::now();
        if let Some(items) = fetch(port, &token) {
            let h = app.clone();
            let _ = app.run_on_main_thread(move || show_new(&h, items));
        }
        // движок, потерявший состояние, получает его снова вместе с опросом
        RESEND.store(true, Ordering::SeqCst);
        nudge();
        let mut slept = Duration::ZERO;
        let mut poked = false;
        while slept < EVERY && !poked {
            match rx.recv_timeout(STEP) {
                Ok(()) => poked = true,
                Err(RecvTimeoutError::Timeout) => slept += STEP,
                Err(RecvTimeoutError::Disconnected) => return,
            }
            if shell(&app).quitting.load(Ordering::SeqCst) {
                return;
            }
        }
        if poked {
            std::thread::sleep(POKE_GAP.saturating_sub(asked.elapsed()));
            while rx.try_recv().is_ok() {}
        }
    });
}

fn state_body(h: &Health, shown: &[Outcome]) -> String {
    let shown: Vec<Value> = shown.iter().map(|o| json!({"id": o.id, "result": o.result, "why": o.why})).collect();
    json!({"v": 1, "state": h.state, "why": h.why, "centre": h.centre, "shown": shown}).to_string()
}

/// Поток состояния: раз в `STATE_EVERY` и по будильнику сверяет, что Windows
/// сделает с уведомлением, и говорит движку, когда ответ сменился.
fn watch_state(app: &AppHandle) {
    let app = app.clone();
    let (tx, rx) = mpsc::channel::<()>();
    if let Ok(mut n) = NUDGES.lock() {
        *n = Some(tx);
    }
    std::thread::spawn(move || {
        let mut sent: Option<String> = None;
        let mut before: Option<Health> = None;
        loop {
            let st = shell(&app);
            if st.quitting.load(Ordering::SeqCst) {
                return;
            }
            let port = st.boot.lock().unwrap().ready.as_ref().map(|r| r.port);
            let Some(port) = port else { return };
            let token = st.token.clone();
            drop(st);
            let (htx, hrx) = mpsc::channel::<Health>();
            let _ = app.run_on_main_thread(move || {
                let _ = htx.send(health_now());
            });
            if let Ok(h) = hrx.recv_timeout(Duration::from_secs(5)) {
                // Windows снова покажет баннер — пора напомнить отложенное
                let woke = before.is_some_and(|b| b.silent()) && !h.silent();
                if woke && AGAIN.lock().map(|a| !a.is_empty()).unwrap_or(false) {
                    poke();
                }
                before = Some(h);
                let shown: Vec<Outcome> = SHOWN.lock().map(|s| s.iter().cloned().collect()).unwrap_or_default();
                let body = state_body(&h, &shown);
                if RESEND.swap(false, Ordering::SeqCst) || sent.as_deref() != Some(body.as_str()) {
                    match crate::engine::http_post(port, "/shell/notices/state", &[("X-DentPilot-Shell", &token)], &body) {
                        Some(200) => sent = Some(body),
                        Some(404) => {
                            // движок старше маршрута: молчим до перезапуска
                            log("/shell/notices/state: 404 - the engine does not take the state");
                            if let Ok(mut n) = NUDGES.lock() {
                                *n = None;
                            }
                            return;
                        }
                        Some(code) => log(&format!("/shell/notices/state: {code}")),
                        None => {}
                    }
                }
            }
            match rx.recv_timeout(STATE_EVERY) {
                Ok(()) => {
                    std::thread::sleep(STATE_SETTLE);
                    while rx.try_recv().is_ok() {}
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return,
            }
        }
    });
}

#[derive(Debug, Clone, PartialEq)]
pub struct Notice {
    pub id: String,
    pub title: String,
    pub body: String,
    pub open: Option<String>,
    /// не показано баннером — напомнить (контракт § 4)
    pub again: bool,
}

fn fetch(port: u16, token: &str) -> Option<Vec<Notice>> {
    let (code, body) = crate::engine::http_get(port, "/shell/notices", &[("X-DentPilot-Shell", token)])?;
    if code != 200 {
        // 404 — движок без уведомлений (ещё не Т8, другой экземпляр): молча
        if code != 404 {
            log(&format!("/shell/notices: {code}"));
        }
        return None;
    }
    parse(&body)
}

pub fn parse(body: &str) -> Option<Vec<Notice>> {
    let v: Value = serde_json::from_str(body).ok()?;
    if v["v"].as_i64() != Some(1) {
        return None;
    }
    let mut out = Vec::new();
    for it in v["items"].as_array()?.iter().take(10) {
        let s = |k: &str| it[k].as_str().unwrap_or("").trim().to_string();
        let (id, title) = (s("id"), s("title"));
        if id.is_empty() || id.len() > 200 || title.is_empty() {
            continue;
        }
        // только путь экрана программы — не адрес и не «//чужой»
        let open = Some(s("open")).filter(|p| p.starts_with('/') && !p.starts_with("//") && p.len() < 300);
        out.push(Notice {
            id,
            title: title.chars().take(120).collect(),
            body: s("body").chars().take(400).collect(),
            open,
            again: it["again"].as_bool().unwrap_or(false),
        });
    }
    Some(out)
}

fn show_new(app: &AppHandle, items: Vec<Notice>) {
    let st = shell(app);
    let silent = HEALTH.lock().ok().and_then(|h| *h).is_some_and(|h| h.silent());
    let again: Vec<(String, Instant)> = AGAIN.lock().map(|a| a.clone()).unwrap_or_default();
    let now = Instant::now();
    if let Ok(mut line) = LINE.lock() {
        line.add(items, |id| st.store.notice_seen(id) || again_blocked(&again, id, now, silent));
    }
    pump(app);
}

/// Отдать Windows следующее из очереди, если прежнее отпущено (главный поток).
fn pump(app: &AppHandle) {
    loop {
        let next = LINE.lock().ok().and_then(|mut l| l.next());
        let Some((serial, n)) = next else { return };
        let health = health_now();
        let track = Track {
            id: n.id.clone(),
            serial: Some(serial),
            again: n.again,
            why: if health.state == "quiet" { health.why } else { "" },
            at: Instant::now(),
        };
        let shown = toast(app, &n.title, &n.body, n.open.clone(), &track);
        log(&format!("notice {}: {shown:?}", n.id));
        // ⚠️ Выключенные человеком — тоже «показано»: это его выбор, а не повод
        // повторять каждые полчаса; без паспорта показать нечем и позже (то же
        // скажет баннер внутри программы). Сбой Windows — нет: спросим снова.
        // Повод «напомнить», принятый Windows, ждёт события: показан он или
        // ушёл мимо экрана, станет известно через секунды (`settle`).
        if shown == Shown::Off || shown == Shown::NoPassport || (shown == Shown::Yes && !n.again) {
            let st = shell(app);
            st.store.mark_notice(&n.id);
            st.store.save();
        }
        if shown != Shown::Yes {
            let off = shown != Shown::Failed;
            remember(Outcome {
                id: n.id,
                result: if off { "off" } else { "failed" },
                why: if off && health.state == "off" { health.why } else { "" },
            });
            release(serial);
            continue;
        }
        // Windows бывает молчит о показанном вовсе — очередь из-за этого не встаёт
        let h = app.clone();
        std::thread::spawn(move || {
            std::thread::sleep(OUTCOME_WAIT);
            let a = h.clone();
            let _ = h.run_on_main_thread(move || {
                if release(serial) {
                    log(&format!("notice {}: no outcome in {} s", track.id, OUTCOME_WAIT.as_secs()));
                    settle(&a, &track, "lost");
                    pump(&a);
                }
            });
        });
        return;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn notice(id: &str) -> Notice {
        Notice { id: id.into(), title: "t".into(), body: String::new(), open: None, again: false }
    }

    #[test]
    fn notices_are_checked() {
        let body = r#"{"v":1,"items":[
          {"id":"update:1.47.0","title":"DentPilot 1.47.0 este gata","body":"Actualizați în Setări › Sistem","open":"/admin/settings/system","again":true},
          {"id":"","title":"fără id"},
          {"id":"license:x","title":"Licența","open":"https://evil.example","again":"da"},
          {"id":"sms:x","title":"SMS","open":"//evil.example/x"}]}"#;
        let n = parse(body).unwrap();
        assert_eq!(n.len(), 3);
        assert_eq!(n[0].open.as_deref(), Some("/admin/settings/system"));
        assert_eq!(n[1].open, None);
        assert_eq!(n[2].open, None);
        // «напомнить» — только настоящее true; без поля — как раньше
        assert_eq!([n[0].again, n[1].again, n[2].again], [true, false, false]);
        // поле, которого оболочка не знает, разбору не мешает: так же оболочка
        // старше поля `again` читает ответ нового движка
        let known = parse(r#"{"v":1,"items":[{"id":"update:9","title":"t","body":"b","open":"/admin"}]}"#).unwrap();
        let newer = parse(r#"{"v":1,"later":1,"items":[{"id":"update:9","title":"t","body":"b","open":"/admin","tomorrow":{"x":[1]}}]}"#).unwrap();
        assert_eq!(known, newer);
        assert!(parse(r#"{"v":2,"items":[]}"#).is_none());
    }

    #[test]
    fn xml_is_escaped() {
        assert_eq!(xml_escape(r#"<a & "b">"#), "&lt;a &amp; &quot;b&quot;&gt;");
    }

    #[test]
    fn tag_is_the_kind_of_the_notice() {
        // завтрашнее напоминание — та же метка: заменит вчерашнее
        assert_eq!(tag_of("update:2.27.0:20261128"), "update");
        assert_eq!(tag_of("update:2.27.0:20261129"), "update");
        assert_eq!(tag_of("sms:30:20261128T101500Z"), "sms");
        assert_eq!(tag_of("plink:no:17"), "plink");
        assert_eq!(tag_of("hint"), "hint");
        // метка Windows — короткая и без чужих знаков
        assert_eq!(tag_of("a-very-long-kind-of-notice:1"), "a-very-long-kind");
        assert_eq!(tag_of("<x>&\"y\":1"), "xy");
        assert_eq!(tag_of(":1"), "notice");
        assert_eq!(tag_of(""), "notice");
    }

    #[test]
    fn notices_are_shown_one_at_a_time() {
        let mut line = Line::new();
        line.add(vec![notice("update:9"), notice("sms:30:e1")], |_| false);
        let (first, n) = line.next().expect("первое");
        assert_eq!(n.id, "update:9");
        // пока о первом нет события, второе ждёт
        assert!(line.next().is_none());
        // чужой номер (клик по давнему уведомлению) показ не отпускает
        assert!(!line.done(first + 7));
        assert!(line.next().is_none());
        assert!(line.done(first));
        let (second, n) = line.next().expect("второе");
        assert_eq!(n.id, "sms:30:e1");
        assert!(second != first);
        // событие о первом пришло ещё раз — второе на месте
        assert!(!line.done(first));
        assert!(line.done(second));
        assert!(line.next().is_none());
    }

    #[test]
    fn a_repeated_answer_does_not_queue_twice() {
        let mut line = Line::new();
        line.add(vec![notice("update:9"), notice("sms:30:e1")], |_| false);
        let (serial, _) = line.next().unwrap();
        // опрос по слову движка принёс то же самое и одно новое, одно уже показанное
        line.add(
            vec![notice("update:9"), notice("sms:30:e1"), notice("plink:no:2"), notice("license:x:7")],
            |id| id == "license:x:7",
        );
        assert!(line.done(serial));
        let mut rest = Vec::new();
        while let Some((s, n)) = line.next() {
            rest.push(n.id);
            assert!(line.done(s));
        }
        assert_eq!(rest, ["sms:30:e1", "plink:no:2"]);
    }

    #[test]
    fn the_banner_is_judged_by_the_time_of_the_event() {
        let (s, ms) = (Duration::from_secs, Duration::from_millis);
        let timed_out = Seen::Dismissed(ToastDismissalReason::TimedOut.0);
        // баннер повисел свои ~7 с
        assert_eq!(verdict(timed_out, ms(6700)), "banner");
        assert_eq!(verdict(timed_out, s(3)), "banner");
        // окно во весь экран: Windows сняла уведомление через 0,9 с — баннера не было
        assert_eq!(verdict(timed_out, ms(860)), "quiet");
        assert_eq!(verdict(Seen::Dismissed(ToastDismissalReason::ApplicationHidden.0), ms(200)), "quiet");
        // закрыли крестиком или нажали — видели, сколько бы ни прошло
        assert_eq!(verdict(Seen::Dismissed(ToastDismissalReason::UserCanceled.0), ms(400)), "banner");
        assert_eq!(verdict(Seen::Activated, ms(100)), "banner");
        assert_eq!(verdict(Seen::Failed, s(1)), "failed");
    }

    #[test]
    fn the_state_is_decided_from_the_signs() {
        let on = Signs { setting: Some(0), quns: Some(5), quiet: Some(0), banner: None, centre: None };
        let st = |s: Signs| {
            let h = decide(&s);
            (h.state, h.why, h.centre)
        };
        assert_eq!(st(on), ("on", "", true));
        // выключены: для программы, для всех, политикой; Windows программу не знает
        assert_eq!(st(Signs { setting: Some(1), ..on }), ("off", "app", true));
        assert_eq!(st(Signs { setting: Some(2), ..on }), ("off", "system", true));
        assert_eq!(st(Signs { setting: Some(3), ..on }), ("off", "policy", true));
        assert_eq!(st(Signs { setting: None, ..on }), ("off", "no_passport", true));
        // окно во весь экран: Windows сама включает тихие часы (2) — причина всё равно экран
        assert_eq!(st(Signs { quns: Some(2), quiet: Some(2), ..on }), ("quiet", "fullscreen", true));
        // «Не беспокоить» рукой: документированный признак молчит (5), видят только тихие часы
        assert_eq!(st(Signs { quiet: Some(1), ..on }), ("quiet", "dnd", true));
        // галочка баннеров снята — причина постоянная, она впереди полного экрана
        assert_eq!(st(Signs { banner: Some(0), quns: Some(2), ..on }), ("quiet", "banners", true));
        assert_eq!(st(Signs { banner: Some(0), centre: Some(0), ..on }), ("quiet", "banners", false));
        assert_eq!(st(Signs { banner: Some(1), centre: Some(1), ..on }), ("on", "", true));
        // тихие часы не прочитались — «не знаем», а не «включены»
        assert_eq!(st(Signs { quiet: None, ..on }), ("unknown", "", true));
        assert_eq!(st(Signs { quiet: None, quns: Some(2), ..on }), ("quiet", "fullscreen", true));
    }

    #[test]
    fn a_missed_notice_waits_for_the_hour_and_for_windows() {
        let now = Instant::now();
        let list = vec![("update:9:d1".to_string(), now + Duration::from_secs(3600))];
        // час не прошёл — ждёт; прошёл, но Windows молчит — ждёт; иначе пора
        assert!(again_blocked(&list, "update:9:d1", now, false));
        assert!(again_blocked(&list, "update:9:d1", now + Duration::from_secs(3601), true));
        assert!(!again_blocked(&list, "update:9:d1", now + Duration::from_secs(3601), false));
        // чужой id отсрочка не держит
        assert!(!again_blocked(&list, "license:x:7", now, true));
    }

    #[test]
    fn only_a_clear_miss_is_repeated() {
        // баннер повисел, нажали — показано
        assert_eq!(after_outcome("banner"), Next::Seen);
        // Windows сняла без баннера или не смогла показать — напомнить
        assert_eq!(after_outcome("quiet"), Next::Later);
        assert_eq!(after_outcome("failed"), Next::Later);
        // Windows молчит: не знаем — и не повторяем каждый час
        assert_eq!(after_outcome("lost"), Next::Seen);
    }

    #[test]
    fn the_state_goes_to_the_engine_in_codes() {
        let h = Health { state: "quiet", why: "fullscreen", centre: true };
        let shown = [Outcome { id: "test:20261128T150400".into(), result: "quiet", why: "fullscreen" }];
        let v: Value = serde_json::from_str(&state_body(&h, &shown)).unwrap();
        assert_eq!(v["v"], 1);
        assert_eq!(v["state"], "quiet");
        assert_eq!(v["why"], "fullscreen");
        assert_eq!(v["centre"], true);
        assert_eq!(v["shown"][0]["id"], "test:20261128T150400");
        assert_eq!(v["shown"][0]["result"], "quiet");
    }
}
