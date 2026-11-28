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
// ⚠️ «Windows приняла» не значит «человек увидел»: при окне во весь экран и
// в режиме «Не беспокоить» `Show` отвечает успехом, а баннера нет. Что было на
// самом деле, говорят только события уведомления — они пишутся в журнал.

use std::collections::VecDeque;
use std::sync::atomic::Ordering;
use std::sync::mpsc::{self, RecvTimeoutError, Sender};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::Value;
use tauri::AppHandle;
use windows::core::HSTRING;
use windows::Data::Xml::Dom::XmlDocument;
use windows::Foundation::TypedEventHandler;
use windows::UI::Notifications::{
    NotificationSetting, ToastDismissalReason, ToastDismissedEventArgs, ToastFailedEventArgs,
    ToastNotification, ToastNotificationManager,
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
/// Группа всех уведомлений программы в центре уведомлений Windows.
const GROUP: &str = "dentpilot";

/// Живые уведомления: без ссылки на объект Windows не донесёт клик до нас.
static ALIVE: Mutex<Vec<ToastNotification>> = Mutex::new(Vec::new());
/// Будильник потока опроса: слово движка `notices`.
static POKES: Mutex<Option<Sender<()>>> = Mutex::new(None);
static LINE: Mutex<Line> = Mutex::new(Line::new());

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

fn reason_word(r: ToastDismissalReason) -> String {
    match r {
        ToastDismissalReason::UserCanceled => "UserCanceled".into(),
        ToastDismissalReason::ApplicationHidden => "ApplicationHidden".into(),
        ToastDismissalReason::TimedOut => "TimedOut".into(),
        other => format!("reason {}", other.0),
    }
}

/// Событие Windows о показанном уведомлении: строка в журнал и, если это
/// уведомление из очереди, — место следующему. Зовётся из потока Windows.
fn outcome(app: &AppHandle, label: &str, serial: Option<u64>, what: &str) {
    log(&format!("notice {label}: {what}"));
    if let Some(serial) = serial {
        let h = app.clone();
        let _ = app.run_on_main_thread(move || {
            if release(serial) {
                pump(&h);
            }
        });
    }
}

/// Показать уведомление (главный поток: WinRT нужен готовый апартамент).
/// Клик — окно на экран и экран `open` программы. `label` — как назвать его в
/// журнале и откуда взять метку; `serial` — номер показа в очереди.
fn toast(app: &AppHandle, title: &str, body: &str, open: Option<String>, label: &str, serial: Option<u64>) -> Shown {
    let xml = format!(
        "<toast><visual><binding template=\"ToastGeneric\"><text>{}</text><text>{}</text></binding></visual></toast>",
        xml_escape(title),
        xml_escape(body)
    );
    let run = || -> windows::core::Result<Shown> {
        let notifier = ToastNotificationManager::CreateToastNotifierWithId(&HSTRING::from(AUMID))?;
        match notifier.Setting() {
            Ok(NotificationSetting::Enabled) => {}
            Ok(other) => {
                log(&format!("notifications are off for {AUMID}: {other:?}"));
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
        t.SetTag(&HSTRING::from(tag_of(label)))?;
        t.SetGroup(&HSTRING::from(GROUP))?;
        let (a, l) = (app.clone(), label.to_string());
        t.Activated(&TypedEventHandler::new(move |_, _| {
            let open = open.clone();
            let h = a.clone();
            let _ = a.run_on_main_thread(move || {
                win::show_main(&h);
                if let Some(path) = open {
                    menus::run_page(&h, &format!("go:{path}"));
                }
            });
            outcome(&a, &l, serial, "activated");
            Ok(())
        }))?;
        let (a, l) = (app.clone(), label.to_string());
        t.Dismissed(&TypedEventHandler::<ToastNotification, ToastDismissedEventArgs>::new(move |_, args| {
            let why = match args.as_ref().map(|x| x.Reason()) {
                Some(Ok(r)) => reason_word(r),
                _ => "reason unknown".into(),
            };
            outcome(&a, &l, serial, &format!("dismissed {why}"));
            Ok(())
        }))?;
        let (a, l) = (app.clone(), label.to_string());
        t.Failed(&TypedEventHandler::<ToastNotification, ToastFailedEventArgs>::new(move |_, args| {
            let code = match args.as_ref().map(|x| x.ErrorCode()) {
                Some(Ok(c)) => format!("0x{:08X}", c.0 as u32),
                _ => "code unknown".into(),
            };
            outcome(&a, &l, serial, &format!("failed {code}"));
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
    if toast(app, title, body, None, "hint", None) != Shown::Yes {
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

/// Опрос движка: после `ready`, по слову `notices` и раз в 30 минут, пока
/// программа работает.
pub fn start(app: &AppHandle) {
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

#[derive(Debug, Clone, PartialEq)]
pub struct Notice {
    pub id: String,
    pub title: String,
    pub body: String,
    pub open: Option<String>,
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
        out.push(Notice { id, title: title.chars().take(120).collect(), body: s("body").chars().take(400).collect(), open });
    }
    Some(out)
}

fn show_new(app: &AppHandle, items: Vec<Notice>) {
    let st = shell(app);
    if let Ok(mut line) = LINE.lock() {
        line.add(items, |id| st.store.notice_seen(id));
    }
    pump(app);
}

/// Отдать Windows следующее из очереди, если прежнее отпущено (главный поток).
fn pump(app: &AppHandle) {
    loop {
        let next = LINE.lock().ok().and_then(|mut l| l.next());
        let Some((serial, n)) = next else { return };
        let shown = toast(app, &n.title, &n.body, n.open.clone(), &n.id, Some(serial));
        log(&format!("notice {}: {shown:?}", n.id));
        // ⚠️ Выключенные человеком — тоже «показано»: это его выбор, а не повод
        // повторять каждые полчаса; без паспорта показать нечем и позже (то же
        // скажет баннер внутри программы). Сбой Windows — нет: спросим снова.
        if shown != Shown::Failed {
            let st = shell(app);
            st.store.mark_notice(&n.id);
            st.store.save();
        }
        if shown != Shown::Yes {
            release(serial);
            continue;
        }
        // Windows бывает молчит о показанном вовсе — очередь из-за этого не встаёт
        let (h, id) = (app.clone(), n.id);
        std::thread::spawn(move || {
            std::thread::sleep(OUTCOME_WAIT);
            let a = h.clone();
            let _ = h.run_on_main_thread(move || {
                if release(serial) {
                    log(&format!("notice {id}: no outcome in {} s", OUTCOME_WAIT.as_secs()));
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
        Notice { id: id.into(), title: "t".into(), body: String::new(), open: None }
    }

    #[test]
    fn notices_are_checked() {
        let body = r#"{"v":1,"items":[
          {"id":"update:1.47.0","title":"DentPilot 1.47.0 este gata","body":"Actualizați în Setări › Sistem","open":"/admin/settings/system"},
          {"id":"","title":"fără id"},
          {"id":"license:x","title":"Licența","open":"https://evil.example"},
          {"id":"sms:x","title":"SMS","open":"//evil.example/x"}]}"#;
        let n = parse(body).unwrap();
        assert_eq!(n.len(), 3);
        assert_eq!(n[0].open.as_deref(), Some("/admin/settings/system"));
        assert_eq!(n[1].open, None);
        assert_eq!(n[2].open, None);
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
}
