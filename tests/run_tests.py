"""Прогон всех проверок DentPilot.

    D:\\DentProject\\app\\.venv-desktop\\Scripts\\python.exe tests\\run_tests.py

Ничего ставить не нужно: только стандартная библиотека. Каждый набор поднимает
СВОЙ сервер на свободном порту со своей временной базой, поэтому прогон не
трогает ни установленную программу, ни чужие песочницы, и наборы не мешают
друг другу.

Код выхода 1 при любой неудаче — чтобы прогон годился как ворота перед сборкой.
"""
import pathlib
import sys

# консоль Windows в cp1251, а отчёт о неудаче печатает свой знак: без замены прогон падал бы
# UnicodeEncodeError, унося имя упавшего — плохой символ дешевле потерять, чем весь отчёт
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import test_activity  # noqa: E402
import test_admin  # noqa: E402
import test_admin_canvas  # noqa: E402
import test_anamneza  # noqa: E402
import test_ocluzie  # noqa: E402
import test_recall  # noqa: E402
import test_registre  # noqa: E402
import test_lab  # noqa: E402
import test_lab_pages  # noqa: E402
import test_stock  # noqa: E402
import test_stock_tc  # noqa: E402
import test_api  # noqa: E402
import test_app_key  # noqa: E402
import test_app_keys  # noqa: E402
import test_backup  # noqa: E402
import test_booking  # noqa: E402
import test_chair  # noqa: E402
import test_rooms  # noqa: E402
import test_db_names  # noqa: E402
import test_layout_names  # noqa: E402
import test_foreign  # noqa: E402
import test_dbcrypt  # noqa: E402
import test_db_conn  # noqa: E402
import test_tel_key  # noqa: E402
import test_orders  # noqa: E402
import test_demo  # noqa: E402
import test_desk  # noqa: E402
import test_dev  # noqa: E402
import test_doctor_rights  # noqa: E402
import test_waitlist  # noqa: E402
import test_doctors  # noqa: E402
import test_doctor_windows  # noqa: E402
import test_day_actions  # noqa: E402
import test_day_forms  # noqa: E402
import test_gapi  # noqa: E402
import test_gwrite  # noqa: E402
import test_gdoc  # noqa: E402
import test_gcal_doctor  # noqa: E402
import test_gcal_sync  # noqa: E402
import test_gcal  # noqa: E402
import test_gcal_link  # noqa: E402
import test_gcal_auto  # noqa: E402
import test_book  # noqa: E402
import test_gimport_core  # noqa: E402
import test_guards  # noqa: E402
import test_hardening  # noqa: E402
import test_harness_client  # noqa: E402
import test_harness_clock  # noqa: E402
import test_harness_tmp  # noqa: E402
import test_harness_ports  # noqa: E402
import test_launcher  # noqa: E402
import test_ics  # noqa: E402
import test_installer  # noqa: E402
import test_legacy  # noqa: E402
import test_license_format  # noqa: E402
import test_license_verify  # noqa: E402
import test_license_state  # noqa: E402
import test_license_gate  # noqa: E402
import test_license_page  # noqa: E402
import test_license_existing  # noqa: E402
import test_license_renew  # noqa: E402
import test_react_default  # noqa: E402
import test_relocate  # noqa: E402
import test_scan  # noqa: E402
import test_sign  # noqa: E402
import test_mkt  # noqa: E402
import test_split  # noqa: E402
import test_srcpin  # noqa: E402
import test_migrate  # noqa: E402
import test_netcheck  # noqa: E402
import test_odontogram_api  # noqa: E402
import test_perio  # noqa: E402
import test_pimport  # noqa: E402
import test_perio_api  # noqa: E402
import test_pin  # noqa: E402
import test_doctor_groups  # noqa: E402
import test_plan_tpl  # noqa: E402
import test_tarife  # noqa: E402
import test_plan_insert  # noqa: E402
import test_plan_acord  # noqa: E402
import test_privacy  # noqa: E402
import test_privileged  # noqa: E402
import test_review2  # noqa: E402
import test_review3  # noqa: E402
import test_review3_auth  # noqa: E402
import test_restart  # noqa: E402
import test_panel_model  # noqa: E402
import test_patient_card  # noqa: E402
import test_patients_api  # noqa: E402
import test_appt_pick  # noqa: E402
import test_tray  # noqa: E402
import test_hold  # noqa: E402
import test_app_people  # noqa: E402
import test_app_phones  # noqa: E402
import test_inbox  # noqa: E402
import test_porunci  # noqa: E402
import test_copie  # noqa: E402
import test_copie_cereri  # noqa: E402
import test_copie_fisa  # noqa: E402
import test_copie_trimite  # noqa: E402
import test_kasa_tel  # noqa: E402
import test_cereri  # noqa: E402
import test_cereri_ecran  # noqa: E402
import test_next_visit  # noqa: E402
import test_talon  # noqa: E402
import test_late  # noqa: E402
import test_page_cache  # noqa: E402
import test_paylink  # noqa: E402
import test_license_email  # noqa: E402
import test_license_terms  # noqa: E402
import test_cont_link  # noqa: E402
import test_schedule_api  # noqa: E402
import test_settings_api  # noqa: E402
import test_settings_stale  # noqa: E402
import test_security_screen  # noqa: E402
import test_notices  # noqa: E402
import test_notices_api  # noqa: E402
import test_noutati  # noqa: E402
import test_plink  # noqa: E402
import test_sms  # noqa: E402
import test_sms_rule  # noqa: E402
import test_stats_api  # noqa: E402
import test_structure  # noqa: E402
import test_teeth  # noqa: E402
import test_theme  # noqa: E402
import test_update_server  # noqa: E402
import test_update_setup  # noqa: E402
import test_visit  # noqa: E402
import test_visit_api  # noqa: E402
import test_visit_tpl  # noqa: E402
from harness import run  # noqa: E402

SUITES = [
    # Первым: сервера не поднимает, идёт доли секунды, и ломается ровно там,
    # где переезд файла убил бы собранную программу. Ждать этого 60 секунд,
    # пока прогоняются наборы с сервером, незачем.
    ("Раскладка кода: правила карты", test_structure.suite),
    # Доли секунды, сервера нет: пакет db обязан отдавать те же
    # имена, что прежний db.py, — пропавшее имя падает только на своей ветке.
    ("Раскладка кода: имена db те же, что до пакета", test_db_names.suite),
    # layout разнесён по соседям: те же имена, тот же объект, а круг
    # импортов проявляется только при неудачном порядке — чистыми процессами.
    ("Раскладка кода: имена layout те же, что до разноса", test_layout_names.suite),
    # Сразу за ним: те же правила, но на СЛЕПЫЕ ЗОНЫ — область, форма вызова,
    # список имён без якоря. Мутация о таком промахе сказать не может.
    ("Сторожа: область правила о знаках", test_guards.suite_glyph_scope),
    ("Сторожа: отпечаток auth.json и форма вызова", test_guards.suite_auth_fp),
    ("Сторожа: знаки математики в текстах", test_guards.suite_glyph_math),
    ("Сторожа: якорь списка ролей", test_guards.suite_roles_anchor),
    ("Сторожа: карта экранов видит все маршруты",
     test_guards.suite_screen_map),
    ("Сторожа: карта маршрутов B2 не отстаёт от кода",
     test_guards.suite_route_map),
    # Три сервера, секунды: сломанная уборка харнесса не краснеет нигде
    # больше — её выдаёт только заполняющийся диск.
    ("Сторожа: уборка временного прогона", test_harness_tmp.suite_run_tmp),
    # Три сервера, секунды: часы, которые не встали, тоже не краснеют сами —
    # набор под ними проверял бы не тот день, и зелёным.
    ("Сторожа: поддельные часы харнесса", test_harness_clock.suite_clock),
    # Сервер — поток в этом же процессе: клиент, пишущий заголовки и тело двумя записями, не краснеет
    # сам — он роняет набор 10053 раз в несколько прогонов, на случайном маршруте.
    ("Сторожа: клиент прогона пишет запрос одной записью",
     test_harness_client.suite_one_write),
    # Сцена — поток в этом же процессе: опрос старта, бросающий ответ на середине, тоже не краснеет
    # сам — он кладёт трейсбек asyncio в лог сервера раз на много прогонов, под нагрузкой.
    ("Сторожа: опрос старта сервера дочитывает ответ",
     test_harness_client.suite_health_probe),
    # Секунды, один сервер: части `.\dev test` идут разом, и номер порта,
    # доставшийся двоим, не краснеет сам — набор молча говорит с чужим сервером.
    ("Сторожа: порт сервера — один на машину", test_harness_ports.suite_ports),
    ("Выпуск: версия с «v» в check_release", test_guards.suite_release_arg),
    ("Выпуск: версия одна у движка, клиента и exe", test_guards.suite_version_source),
    ("Выпуск: подпись — оба exe до дымового теста, мастер и деинсталлятор", test_guards.suite_signing),
    ("Выпуск: release.py не льёт мастер, который отвергнет клиника", test_guards.suite_release_setup),
    ("Выпуск: publish ждёт все части движка, пропуск не закрывает красное",
     test_guards.suite_release_ci),
    ("Выпуск: содержание выпуска — оболочка и мастер да, тесты клиента и стенды нет (dev check)",
     test_dev.suite_release_content),
    ("Рутина: временное запусков dev — на диске проекта", test_dev.suite_child_temp),
    ("Рутина: песочница dev up — на диске проекта, не в AppData", test_dev.suite_sandbox_dir),
    ("Рутина: dev up находит прошлый сервер на порту", test_dev.suite_up_listener),
    ("Рутина: замок тяжёлых прогонов — второй ждёт, мёртвый держатель снимается сам",
     test_dev.suite_heavy_lock),
    ("Рутина: очередь к замку — по местам, мёртвый и зависший её не держат", test_dev.suite_lock_queue),
    ("Рутина: короткие прогоны — три места на машину, одно на копию, при посадке ждут", test_dev.suite_quick),
    ("Рутина: два лёгких стенда рядом — тяжёлый ждёт обоих, старый dev.py никто не обходит",
     test_dev.suite_light_pair),
    ("Рутина: лёгкий стенд — поимённо, красное в паре повторяется в одиночку вслух", test_dev.suite_light_retry),
    ("Рутина: замок тяжёлых прогонов — кто его берёт, предупреждение о мутации",
     test_dev.suite_heavy_who),
    ("Рутина: dev comments — знак в комментарии находится, дата в данных теста — нет",
     test_dev.suite_comments),
    ("Рутина: dev same — изменилась только проза: по каждому языку, BOM, директивы", test_dev.suite_same),
    ("Рутина: якоря mutate.py, check_*_red.py и мутации облака — в живом дереве и не на прозе",
     test_dev.suite_anchors),
    ("Рутина: справки dev, release.py и license_fixtures.py — из docstring'ов, отвечают", test_dev.suite_help),
    ("Рутина: dev port — занятый не выдаётся, протухшая запись снимается", test_dev.suite_ports),
    ("Рутина: dev wt — junction'ы, отказ на незакоммиченном, цель junction'а цела",
     test_dev.suite_worktrees),
    ("Рутина: dev land — main = origin/main, ветки --no-ff, строка на шаг, красный шаг — стоп",
     test_dev.suite_land),
    ("Рутина: dev land уступает замок между шагами, сама не голодает", test_dev.suite_land_queue),
    ("Рутина: снимок «до» волны — не совпали коммит, стенд или условия, значит отказ", test_dev.suite_shot_base),
    ("Рутина: dev land --no-stands — причина обязательна, правка экрана — отказ, стенды — «пропущено»",
     test_dev.suite_land_no_stands),
    ("Рутина: dev land выбирает стенды и мутацию по тронутому, движение разом, весь набор — отметкой перед сборкой",
     test_dev.suite_land_pick),
    ("Рутина: стенд экрана сверяет бандл и свои условия до очереди, тест клиента бандл не старит",
     test_dev.suite_stand_ready),
    ("Рутина: dev land --again --affected повторяет только задетое, --keep-going гонит дальше красного",
     test_dev.suite_land_affected),
    ("Рутина: dev.ps1 склеивает список через запятую, разбитый PowerShell", test_dev.suite_dev_ps1_lists),
    ("Рутина: повтор упавших наборов честен, dev ci без перезапуска, dev heavy под замком",
     test_dev.suite_retry_ci_heavy),
    # Сервера нет, секунды: CI делит движок на части и гонит мутацию по правилу —
    # потерянный набор и пропущенная нужная мутация не краснеют нигде.
    ("Рутина: части прогона CI — все наборы ровно по разу", test_dev.suite_ci_parts),
    ("Рутина: наборы «только по одному» — в списке наборов", test_dev.suite_serial),
    ("Рутина: dev test частями — молчание части или набора красит итог",
     test_dev.suite_parts_summary),
    ("Рутина: части мутации — каждая правка ровно по разу, молчание части красит итог",
     test_dev.suite_mutate_parts),
    ("Рутина: облако частями — пропавшая часть, набор или пара красят итог", test_dev.suite_cloud_parts),
    ("Рутина: мутация в CI — когда тронуты сторожа, при неясности гнать",
     test_dev.suite_ci_mutation),
    ("Рутина: dev test зовёт мутацию — сторожа в коммитах с origin/main или в дереве",
     test_dev.suite_test_mutation),
    # Сервера нет, доли секунды: сегменты, которые видит клиника, и сегменты, которые списывает
    # сервер SMS, считаются по одному вектору, общему с прогоном сервера.
    ("SMS: сегменты по общему вектору", test_sms_rule.suite_parts),
    ("SMS: номер получателя по общему вектору", test_sms_rule.suite_phones),
    ("SMS: модуль правила чистый", test_sms_rule.suite_pure),
    ("Импорт .ics: файл — строки, время, отказы, архив", test_ics.suite_file),
    ("Импорт .ics: правила повтора по буквальным датам", test_ics.suite_rrule),
    ("Импорт .ics: серии образца — удалённое, изменённое, отменённое", test_ics.suite_series),
    ("Импорт .ics: модуль чтения чистый", test_ics.suite_pure),
    ("Импорт gimport: образцы от «сейчас» — заготовки, повторный импорт", test_gimport_core.suite_samples),
    ("Импорт gimport: округление, пропуски, отпечаток", test_gimport_core.suite_rules),
    ("Импорт gimport: телефон, врач, имя, пересечения", test_gimport_core.suite_hints),
    ("Импорт gimport: конвертер чистый", test_gimport_core.suite_pure),
    ("Google: провод чистый — вход без проекта, чтение знает только ics", test_gapi.suite_pure),
    ("Google: вход — PKCE, возврат из браузера, обмен, обновление, отзыв", test_gapi.suite_auth),
    ("Google: календари и события — все страницы или отказ, коды ответов", test_gapi.suite_api),
    ("Google: событие → Occurrence — ключ серии, весь день, отменённое, пояса", test_gapi.suite_convert),
    ("Google: один календарь файлом и через API — те же ключи и отпечатки", test_gapi.suite_parity),
    ("Google: клиент программы — константа сборки в exe, файл по переменной вне exe", test_gapi.suite_client),
    ("Google врача: провод записи чистый, право одно, согласие каждый раз", test_gwrite.suite_pure),
    ("Google врача: тело события — белый список, уровни, отпечаток, id", test_gwrite.suite_body),
    ("Google врача: календарь и события — 409, 410, «надгробие», весь набор или отказ", test_gwrite.suite_write),
    ("Google врача: дверь — право, токены, метка, пересборка, уход без отзыва, замок", test_gdoc.suite),
    ("Google врача: блока нет — без клиента, без лицензии, демо", test_gcal_doctor.suite_hidden),
    ("Google врача: Plus без Premium — строка Premium, подключения нет", test_gcal_doctor.suite_premium),
    ("Google врача: вход, календарь, повтор, отказы, уход без отзыва, подхват на новом ПК",
     test_gcal_doctor.suite_link),
    ("Google врача: подробность события — «am înțeles» перед именем", test_gcal_doctor.suite_level),
    ("Google врача: подключают директор и регистратура, право нажавшего на возврате", test_gcal_doctor.suite_rights),
    ("Google врача: из сети, право между входом и возвратом, крючки сверки, без права, режим чтения",
     test_gcal_doctor.suite_worker),
    ("Google врача: сверка — окно, разница по всей таблице, темп, отказы Google, пересборка, уход без права, "
     "архив", test_gcal_sync.suite),
    ("Google Calendar: загрузка файла, список, подсказки, меню", test_gcal.suite_load),
    ("Google Calendar: второй файл не убирает события первого врача", test_gcal.suite_two_files),
    ("Google Calendar: события без UID и с одинаковым UID", test_gcal.suite_no_uid),
    ("Google Calendar: перенос в журнал, «Leagă», «Nu muta», изменившееся", test_gcal.suite_move),
    ("Google Calendar: начало и длина окна — из конвертера", test_gcal.suite_round),
    ("Google Calendar: старт с шагом 5 минут", test_gcal.suite_after_grid),
    ("Google Calendar: месяц вкладки и отбор по дню", test_gcal.suite_calendar),
    ("Google Calendar: срок текста под поддельными часами", test_gcal.suite_expiry),
    ("Google Calendar: стирание пациента и «Șterge tot»", test_gcal.suite_erase),
    ("Google Calendar: права и режим чтения", test_gcal.suite_rights),
    ("Google Calendar: связи с аккаунтом нет — демо, без клиента, без лицензии", test_gcal_link.suite_hidden),
    ("Google Calendar: Basic — строка Plus, загрузка файла живёт", test_gcal_link.suite_basic),
    ("Google Calendar: аккаунт — вход, выбор, опрос, пауза, отзыв, Plus → Basic → Plus, режим чтения",
     test_gcal_link.suite_link),
    ("Google Calendar: перенос сам — какое событие и почему нет", test_gcal_auto.suite_rule),
    ("Google Calendar: перенос пачкой — то, что видели, SMS, летопись, история", test_gcal_auto.suite_batch),
    ("Google Calendar: автоперенос — опрос, «sistem», Basic, режим чтения, смена календаря",
     test_gcal_auto.suite_auto),
    ("Google Calendar: отмена мутации — только нетронутое", test_gcal_auto.suite_undo),
    ("Google Calendar: отмена мутации — привязанная запись остаётся", test_gcal_auto.suite_undo_linked),
    ("Google Calendar: двое новых с одним номером — второй ждёт человека", test_gcal_auto.suite_family),
    ("Google Calendar: отмена, когда снимать нечего, — честный ответ", test_gcal_auto.suite_undo_none),
    ("Google Calendar: «Mută și programarea» — час и длина вместе", test_gcal_auto.suite_follow_whole),
    ("Google Calendar: повторное подключение не выключает автоперенос", test_gcal_auto.suite_reconnect),
    ("Google Calendar: изменилось в Google — «Mută și programarea», «Anulează», «Lasă cum e»",
     test_gcal_auto.suite_changed),
    ("Google Calendar: пачка — демо, Basic с файлом", test_gcal_auto.suite_rights),
    ("Google Calendar: колонки переноса после шагов — новая, 2.23.1, повтор, шифр", test_gcal_auto.suite_columns),
    ("Визит фише по номеру: отказы, прошлое, проба, время клиники", test_book.suite),
    ("SMS: тексты, подстановки, окно отправки, настройки", test_sms.suite_plan),
    ("SMS: провод к серверу", test_sms.suite_wire),
    ("SMS: живой цикл — накануне, в день визита, кому нет, без дубля", test_sms.suite_live),
    ("SMS: перенос на другой день — новое напоминание, прежнее не уходит", test_sms.suite_move_day),
    ("SMS: окно накануне, пропущенное вечером, — следующим утром", test_sms.suite_tail),
    ("SMS: места SMS-ом — настройки, права, «Am citit și accept»", test_sms.suite_offer_settings),
    ("Ответ ссылкой из SMS: провод к серверу", test_plink.suite_wire),
    ("Ответ ссылкой из SMS: код накануне, ответы в журнал, перенос, стирание", test_plink.suite_live),
    ("Ответ ссылкой из SMS: «Nu pot veni» — напоминание больше не уходит", test_plink.suite_cant),
    ("Ответ ссылкой из SMS: без права Premium — текст без ссылки", test_plink.suite_rights),
    ("Ответ ссылкой из SMS: сервер молчит до 20:00 — Detaliat без ссылки; телефон, забор частями",
     test_plink.suite_late),
    ("Опрос: опоздания и сверка визитов не читают всю клинику", test_plink.suite_polls_plan),
    ("Vizitele mele: SMS накануне — код, вопрос, ответ, опоздание", test_plink.suite_v_eve),
    ("Vizitele mele: перенос — код прежний", test_plink.suite_v_move),
    ("Vizitele mele: отмена, восстановление, архив, стирание", test_plink.suite_v_cancel),
    ("Vizitele mele: чей телефон видит визиты", test_plink.suite_v_phone),
    ("Vizitele mele: SMS в очереди, конец Premium, ссылка на Plus", test_plink.suite_v_queue),
    ("Vizitele mele: sms.md промолчал до вечера", test_plink.suite_v_silence),
    ("Vizitele mele: прежний сервер", test_plink.suite_v_old),
    ("Vizitele mele: обрывы связи", test_plink.suite_v_lost),
    ("Vizitele mele: сервер молчит, потолок", test_plink.suite_v_silent),
    ("Vizitele mele: страница выключена", test_plink.suite_v_page_off),
    ("Vizitele mele: границы сроков", test_plink.suite_v_far),
    ("Vizitele mele: лог, летопись, выгрузка", test_plink.suite_v_quiet),
    ("SMS: пакет не предлагается, файл без renew", test_sms.suite_not_offered),
    ("Приложение: шифрование — векторы RFC, образцы провода", test_app_key.suite_wire),
    ("Приложение: шифрование — посылки в обе стороны", test_app_key.suite_cross),
    ("Приложение: шифрование — отказы", test_app_key.suite_refuse),
    ("Приложение: ключ клиники — файл, рождение, DPAPI", test_app_key.suite_key),
    ("Приложение: поручения и ответы на них", test_app_key.suite_orders),
    ("Приложение: карточки копии — образцы, отказы, пределы", test_app_key.suite_cards),
    *test_app_keys.SUITES,
    ("Приложение: проверка шифрования в сборке", test_app_key.suite_build),
    ("SMS: экран Setări › SMS, фиша, acord, баннер остатка", test_sms.suite_screen),
    ("SMS: свежие прогноз и час сверки в ответе, год имени", test_sms.suite_screen_fresh),
    ("SMS: галочка «SMS reminder» окна записи — пакет, право, sms_off", test_sms.suite_box),
    ("Tauri: пороги уведомлений и дверь /shell/notices", test_notices.suite_rules),
    ("Tauri: /shell/notices — 404 без токена, обновление", test_notices.suite_route),
    ("Tauri: слово оболочке «notices» — один раз на новый id", test_notices.suite_word),
    ("Tauri: строка «Notificări Windows» — состояние от оболочки, кнопка проверки", test_notices.suite_windows),
    ("Tauri: уведомление «лицензия кончается» — 7 и 1 день", test_notices.suite_license),
    ("Tauri: «мало SMS» по штукам — меню, экран и часы одним правилом", test_notices.suite_sms),
    ("Tauri: запуск вместе с Windows — галочка из реестра", test_notices.suite_autostart),
    ("Колокольчик: реестр поводов и две двери", test_notices_api.suite_registry),
    ("Колокольчик: конец абонемента — день в заголовке", test_notices_api.suite_license_bell),
    ("Колокольчик: три роли, «прочитано» у каждого, 7 дней, 204", test_notices_api.suite_roles),
    ("Пациент опаздывает: колокольчик и часы", test_notices_api.suite_late),
    ("Ce e nou: файл описаний и описание выпуска туда и обратно", test_noutati.suite_file),
    ("Ce e nou: описание выпуска — только простой текст", test_noutati.suite_parse),
    ("Ce e nou: окно — что не видел, по правам, не больше шести", test_noutati.suite_view),
    ("Ce e nou: «Nou: …» до обновления, без описания — прежние слова", test_noutati.suite_lines),
    ("Ce e nou: двери, чистая установка и обновление, «увидел» у каждого (PIN)", test_noutati.suite_api),
    ("Ce e nou: ключ картотеки не читается — меток нет, следующий старт как всегда", test_noutati.suite_recover),
    ("Ce e nou: release.py пишет и сверяет описание (без сети)", test_noutati.suite_release),
    ("Ce e nou: dev check — запись к версии, запись не повод выпускать", test_noutati.suite_dev_check),
    # Сервера нет, доли секунды: фикстуры лицензии держатся схемы.
    ("Лицензия: формат файла и фикстуры", test_license_format.suite),
    ("Лицензия: подпись RSA через pow", test_license_verify.suite_math),
    ("Лицензия: конверт и четыре отказа", test_license_verify.suite_envelope),
    ("Лицензия: claim по таблице схемы", test_license_verify.suite_claim),
    ("Лицензия: модуль проверки чистый", test_license_verify.suite_pure),
    ("Лицензия: пол часов и три состояния", test_license_state.suite_states),
    ("Лицензия: память между запусками", test_license_state.suite_memory),
    ("Лицензия: потолок пола — время облака", test_license_state.suite_server_time),
    ("Лицензия: таблица ключей и окружение", test_license_state.suite_keys),
    ("Лицензия: файл и память на живом сервере", test_license_state.suite_server),
    ("Лицензия: ворота — сопоставление и белый список", test_license_gate.suite_matcher),
    ("Лицензия: ворота в readonly по всем маршрутам", test_license_gate.suite_readonly),
    ("Лицензия: ворота молчат при действующем файле", test_license_gate.suite_active),
    ("Лицензия: стена активации и импорт файла", test_license_page.suite_wall),
    ("Лицензия: баннер и /api/license", test_license_page.suite_banner),
    ("Лицензия: пробный — свои слова в баннере, на странице и в отказе записи", test_license_page.suite_trial_words),
    ("Лицензия: без ключа выдачи не применяется", test_license_page.suite_no_keys),
    ("Лицензия: обновившаяся клиника без файла", test_license_existing.suite_existing),
    ("Лицензия: автообновление — провод к серверу", test_license_renew.suite_client),
    ("Лицензия: автообновление на живом сервере — замена только по seq выше",
     test_license_renew.suite_live),
    ("Лицензия: автообновление — кнопка «Verifică acum»", test_license_renew.suite_button),
    ("Лицензия: часы на год вперёд и обратно — время облака", test_license_renew.suite_clock),
    ("Лицензия: активация без файла — заявка, ожидание, файл сам", test_license_renew.suite_request),
    ("Лицензия: новый компьютер той же клиники — код на e-mail", test_license_renew.suite_code),
    ("Лицензия: «Plătește acum» — провод к /v1/pay-link", test_paylink.suite_wire),
    ("Лицензия: «Plătește acum» — ключ, страница оплаты, новый срок сам", test_paylink.suite_pay),
    ("Лицензия: «Plătește acum» — платить некому: ссылки нет", test_paylink.suite_off),
    ("Лицензия: e-mail клиники — провод к /v1/email/* и заголовки /v1/license", test_license_email.suite_wire),
    ("Лицензия: e-mail клиники — напоминание, код, «Retrimite», «Schimbă adresa»", test_license_email.suite_page),
    ("Лицензия: акт акцепта условий — провод к /v1/terms/accept и заголовок", test_license_terms.suite_wire),
    ("Лицензия: акт акцепта условий — квитанция в contract, досылка", test_license_terms.suite_receipts),
    ("Лицензия: акт акцепта условий — баннер новой версии, «Accept», слово сервера", test_license_terms.suite_banner),
    ("Лицензия: «Deschide contul clinicii» — ключ, вход на сервере, только директору, отказы словами",
     test_cont_link.suite_cont),
    ("Лицензия: «Deschide contul clinicii» — кабинета нет: кнопки нет, FAQ", test_cont_link.suite_off),
    ("Обновления: сервер DentPilot — провод не верит ответу на слово", test_update_server.suite_wire),
    ("Обновления: сервер первым, его молчание — путь к GitHub", test_update_server.suite_decision),
    ("Обновления: живой сервер спрашивает при старте, харнесс — нет", test_update_server.suite_live),
    ("P4.1: граница прав HKLM", test_privileged.suite_boundary),
    ("P4.1: операция за UAC", test_privileged.suite_op),
    ("P4.1: что уходит в UAC", test_privileged.suite_request),
    ("P4.1: вход лаунчера", test_privileged.suite_argv),
    ("P4.1: приложение не пишет в реестр", test_privileged.suite_no_direct_write),
    ("P4.1: кнопка доходит до исполнителя", test_privileged.suite_route),
    ("P4.1: чинить нечего — окна нет", test_privileged.suite_route_quiet),
    ("P4: обновление подписанным установщиком за UAC (install-setup)", test_privileged.suite_install_setup),
    ("P4: обновление установщиком — сторона программы до окна UAC и после", test_update_setup.suite_flow),
    ("P4: движок Tauri за UAC — корень программы над engine\\", test_privileged.suite_engine_layout),
    ("P4: обновление у оболочки Tauri — только установщиком, уход словом quit",
     test_update_setup.suite_shell),
    ("P4: мастер переживает задание оболочки (стенд без UAC)", test_privileged.suite_setup_outlives_shell),
    ("P4: рядом с exe ничего не пишется, подмены exe нет", test_privileged.suite_update_paths),
    ("P4.3: контракт исполнителя", test_privileged.suite_contract),
    ("P4: auth-reset — разрешение на новый PIN за UAC", test_privileged.suite_auth_reset),
    ("Чистая логика расписания", test_admin.suite_pure),
    ("Вход и охрана доступа", test_admin.suite_auth),
    ("PIN: хранение и переезд", test_pin.suite_store),
    ("PIN: клиника с прошлой версии", test_pin.suite_migrate),
    ("PIN: защита от подбора", test_pin.suite_throttle),
    ("PIN: смена", test_pin.suite_change),
    ("PIN: JSON-дверь смены человека", test_pin.suite_api_login),
    ("Роли и права доступа", test_pin.suite_roles),
    # права врача: журнал — только свои визиты; ветка PIN-файла
    ("Права врача: правило schedule_scope", test_doctor_rights.suite_rule),
    ("Права врача: журнал только своих визитов", test_doctor_rights.suite_journal),
    ("Права врача: день окна записи — по своим часам", test_doctor_rights.suite_open_day),
    ("Права врача: учётка без привязки к врачу", test_doctor_rights.suite_unlinked),
    ("Vrea mai devreme: галочка, место, «Mută», «Mutări»", test_waitlist.suite_flow),
    ("Vrea mai devreme: гонки, не влезает, другая запись, Control", test_waitlist.suite_races),
    ("Vrea mai devreme: порядок лечения и лаборатория", test_waitlist.suite_order_lab),
    ("Vrea mai devreme: время места, вечер, хранение 90 дней", test_waitlist.suite_time),
    ("Vrea mai devreme: выгрузка и стирание пациента", test_waitlist.suite_privacy),
    ("Vrea mai devreme: таблицы и колонки переживают повтор старта", test_waitlist.suite_migrate),
    ("Vrea mai devreme: права трёх ролей под PIN", test_waitlist.suite_rights),
    ("Vrea mai devreme: повод колокольчика «освободилось место»", test_waitlist.suite_bell),
    ("Vrea mai devreme: место в колокольчике по правам журнала", test_waitlist.suite_bell_place),
    ("Vrea mai devreme: SMS о месте — волны, ответы, автоперенос, стоп-кран", test_waitlist.suite_sms),
    ("Vrea mai devreme: после «Vreau» — одна SMS, отменённой не обещают", test_waitlist.suite_sms_moved),
    ("Vrea mai devreme: перенос и «занял место» — одним шагом", test_waitlist.suite_move_atomic),
    ("Vrea mai devreme: SMS о месте ночью — «quiet» без «Trimite acum», волна с открытием", test_waitlist.suite_sms_night),
    ("Права врача: SMS закрыт, фиша вся, запись к себе", test_doctor_rights.suite_sms_and_card),
    ("PIN: битый auth.json", test_pin.suite_broken),
    ("PIN: не короче 6 при включённой сети", test_pin.suite_lan_pin),
    ("PIN: из сети опасное только с этого ПК, вход с выбором", test_pin.suite_lan_guard),
    ("PIN: кто обновляет программу — выбор директора", test_pin.suite_update_rights),
    ("PIN: настройки клиники регистратуре — выбор директора", test_pin.suite_clinic_rights),
    ("PIN: срок и отзыв сессии", test_pin.suite_session),
    ("PIN: новый первый PIN поверх исчезнувшего auth.json — за UAC",
     test_pin.suite_reset_gate),
    ("PIN: пропавший auth.json и перезапуск — замок держит", test_pin.suite_reset_restart),
    ("PIN: пропавший auth.json — база прежней версии не запирает", test_pin.suite_reset_upgrade),
    ("Hardening: установка PIN только локально", test_hardening.suite_setup_local),
    ("Hardening: битый clinic.json не подменяется демо",
     test_hardening.suite_config_fallback),
    ("Hardening: гонка за один слот", test_hardening.suite_booking_race),
    ("Hardening: гонка сохранения моста", test_hardening.suite_punte_race),
    ("Hardening: стирание пациента атомарно",
     test_hardening.suite_delete_rollback),
    ("Hardening: CSRF на маршрутах без куки", test_hardening.suite_csrf_origin),
    ("Hardening: чужое имя сервера (DNS rebinding) и карта адресов",
     test_hardening.suite_own_host),
    ("Hardening: auth_fail.json атомарен", test_hardening.suite_authfail_atomic),
    ("Hardening: счётчик неудач на устройство", test_hardening.suite_fail_per_device),
    ("Hardening: документы — только своим", test_hardening.suite_doc_ownership),
    ("PIN: атомарная запись auth.json", test_pin.suite_atomic),
    ("Сигнализация auth.json", test_pin.suite_tamper),
    ("Секреты: шифрование токена", test_pin.suite_secret),
    ("Окна расписания: обед впритык к краю", test_doctor_windows.suite_fits),
    ("Окна расписания: график врача на сервере",
     test_doctor_windows.suite_routes),
    ("Окна расписания: бросок на занятый час", test_doctor_windows.suite_drop),
    ("Запись из журнала", test_booking.suite),
    ("Запись из фиши пациента", test_booking.suite_card),
    ("Статусы и заметки", test_booking.suite_status),
    ("Перенос визита (drag & drop)", test_booking.suite_move),
    ("Страницы журнала", test_admin.suite_pages),
    ("Панель дня", test_admin.suite_dashboard),
    ("Пациент без телефона и поиск по дате", test_admin.suite_nophone),
    ("Края канвы дня", test_admin.suite_grid_edges),
    ("Аналитика", test_admin.suite_analytics),
    ("Аналитика (JSON)", test_stats_api.suite_stats),
    ("Аналитика: раскладка экрана (B8)", test_stats_api.suite_board),
    ("Аналитика: явка по закрытым визитам", test_stats_api.suite_presence),
    ("Аналитика: готовые периоды по дню клиники", test_stats_api.suite_presets),
    ("Аналитика: цена словами клиники", test_stats_api.suite_price_text),
    ("Аналитика: загрузка дня — одно число", test_stats_api.suite_occupancy),
    ("Аналитика: полный месяц — с прошлым месяцем", test_stats_api.suite_whole_month),
    ("Аналитика: React-экран и право", test_stats_api.suite_switch),
    ("Бот удалён: ни следа на экранах, данные целы", test_admin.suite_bot_ui),
    ("Карточка пациента", test_admin.suite_patient_card),
    ("Анамнез: опросник", test_anamneza.suite),
    ("Анамнез: закон 195", test_anamneza.suite_195),
    ("Печать на языке пациента", test_anamneza.suite_lang),
    ("Находки ревью 08-08", test_anamneza.suite_review),
    ("Анамнез: бумажный бланк", test_anamneza.suite_form),
    ("Анамнез: «niciuna dintre afecțiuni» — ключ, лист, 043/e, выгрузка", test_anamneza.suite_none),
    ("Прикус: запись, «не сообщали ≠ стереть», белые списки", test_ocluzie.suite),
    ("Прикус: графа «Ocluzia» 043/e на двух языках", test_ocluzie.suite_print),
    ("Прикус: закон 195 — выгрузка, стирание, обезличивание", test_ocluzie.suite_195),
    ("Прикус: DDL шага 7 = схема", test_ocluzie.suite_schema),
    ("Rechemări: правило списка чистой функцией", test_recall.suite_rule),
    ("Rechemări: срок у услуги, бумажная история, отметки, фиша, главная", test_recall.suite_server),
    ("Rechemări: «Vizita a avut loc» в окне записи", test_recall.suite_past_done),
    ("Rechemări: права — врач не видит, стойка и директор видят", test_recall.suite_rights),
    ("Rechemări: закон 195 — выгрузка, стирание, обезличивание", test_recall.suite_195),
    ("Rechemări: статистика одной строкой — contactați · programați", test_recall.suite_stats),
    ("Rechemări: SMS из списка — гейт, кнопка, отправка, повтор, доставка, галочка", test_recall.suite_sms),
    ("Rechemări: SMS автоматически — галочка, лимит в день, тихие часы, не дублирует кнопку", test_recall.suite_auto),
    ("Rechemări: DDL шага 8 = схема", test_recall.suite_schema),
    ("Registre: шаг 9 — таблицы san_* без пациентов", test_registre.suite_schema),
    ("Registre: автоклав, уборка, лампа — подпись сервера, закрытие, исправление, удаление", test_registre.suite_flow),
    ("Registre: биотест прошлого месяца ждёт результата", test_registre.suite_bio_wait),
    ("Registre: исправление на «Pus la incubare» принимает результат", test_registre.suite_bio_refix),
    ("Registre: удаление среднего исправления не оживляет исходную", test_registre.suite_fix_chain),
    ("Registre: права — меню у всех, каталог и удаление у директора", test_registre.suite_rights),
    ("Registre: лист 257/e, 502/e, 501/e и Excel за месяц", test_registre.suite_print),
    ("Registre: свежая клиника — стартовый каталог, своё слово в окне (2.14.1)", test_registre.suite_fresh),
    ("Registre: кто сделал — человек, не учётка; Personal, Alt nume, проверка по имени, Ieri, старые строки", test_registre.suite_people),
    ("Laborator: срок в рабочих днях и шапка из истории — чистые правила", test_lab.suite_rules),
    ("Laborator: шаг 13 — таблицы, индексы, без имени пациента", test_lab.suite_schema),
    ("Laborator: шаг 13 переживает повтор и обрыв", test_lab.suite_retry),
    ("Laborator: заказ от отправки до конца — шаги, этап, переделка, отмена, правка", test_lab.suite_flow),
    ("Laborator: список, опоздание, gata de ridicat, визит без работы, плашка", test_lab.suite_lists),
    ("Laborator: связь с визитом — откат к ближайшему, метка, строка дня, перенос раньше срока",
     test_lab.suite_link),
    ("Laborator: права — каталог, цена, врач видит все заказы", test_lab.suite_rights),
    ("Laborator: каталог — двойник, рабочие дни, удаление только без заказов", test_lab.suite_catalog),
    ("Laborator: лист наряда — что о пациенте, событие печати", test_lab.suite_print),
    ("Laborator: закон 195 — копия, обезличивание, состав удаления", test_lab.suite_195),
    ("Laborator: страницы списка и каталога, пункт меню, плитка, can.labs", test_lab_pages.suite_pages),
    ("Stoc: остаток, средняя, партии, «купить», разбор импорта — чистые правила", test_stock.suite_rules),
    ("Stoc: шаг 14 — таблицы, индексы, без имени пациента", test_stock.suite_schema),
    ("Stoc: шаг 14 переживает повтор и обрыв", test_stock.suite_retry),
    ("Stoc: накладная, списание в минус, Deschis, инвентаризация, суммы позже, сторно", test_stock.suite_flow),
    ("Stoc: списание до инвентаризации не отменяется", test_stock.suite_undo_counted),
    ("Stoc: материал из черновика не удаляется", test_stock.suite_drafted),
    ("Stoc: часы клиники, инвентаризация без категории", test_stock.suite_screen_values),
    ("Stoc: De cumpărat, Comandat, сроки, плашка, лист и Excel", test_stock.suite_lists),
    ("Stoc: права — врачу нет, суммы только директору", test_stock.suite_rights),
    ("Stoc: импорт каталога из файла — проверка, повтор, отмена", test_stock.suite_import),
    ("Stoc: закон 195 — копия, обезличивание, состав удаления", test_stock.suite_195),
    ("Stoc: техкарта в шаге 14, отметка — внук пациента", test_stock_tc.suite_schema),
    ("Stoc: техкарта услуги — список, двойник, архив, замена во всех услугах", test_stock_tc.suite_tehcard),
    ("Stoc: finalizat с подтверждением — окно, правки, без двойного, Redeschide, Fără materiale",
     test_stock_tc.suite_confirm),
    ("Stoc: материалы позиции до инвентаризации не возвращаются", test_stock_tc.suite_reopen_counted),
    ("Stoc: finalizat «automat» и «fara», крючок «Consultație»", test_stock_tc.suite_auto),
    ("Stoc: отчёт расхода, права ступени 2", test_stock_tc.suite_report),
    ("Одонтограмма: поверхности", test_teeth.suite_surfaces),
    ("Одонтограмма: молочный прикус", test_teeth.suite_milk),
    ("Одонтограмма: форма зуба", test_teeth.suite_shape),
    ("Одонтограмма: вид сверху", test_teeth.suite_occlusal),
    ("Одонтограмма: детальная страница", test_teeth.suite_odo_page),
    ("Одонтограмма: состояние поверхности", test_teeth.suite_surface_states),
    ("Одонтограмма: память поверхностей", test_teeth.suite_surface_memory),
    ("Одонтограмма: ввод поверхностей", test_teeth.suite_surface_input),
    ("Одонтограмма: отметки поверх находки", test_teeth.suite_marks),
    ("Одонтограмма: мост (punte)", test_teeth.suite_punte),
    ("Одонтограмма: размеры для 3D", test_teeth.suite_geom),
    ("Одонтограмма: имплантат без коронки", test_teeth.suite_implant_stage),
    ("Пародонтограмма: шесть точек на зуб", test_perio.suite_perio),
    ("Дневник визита", test_visit.suite),
    ("Дневник визита: план и статусы", test_visit.suite_plan),
    ("Дневник визита: закон 195", test_visit.suite_195),
    ("Форма 043/e: печать", test_visit.suite_043),
    ("Отказ пациента: статус и охрана", test_plan_acord.suite_refuz),
    ("Отказ пациента: не считается активным",
     test_plan_acord.suite_refuz_not_active),
    ("Acord informat: печатный лист", test_plan_acord.suite_acord),
    ("Acord informat: кто подписывает", test_plan_acord.suite_acord_medic),
    ("Deviz: смета плана для пациента", test_plan_acord.suite_deviz),
    ("Отказ пациента: 043/e и выгрузка", test_plan_acord.suite_refuz_docs),
    ("Ревью-2: предпросмотр и план", test_review2.suite_peek_plan),
    ("Ревью-2: очистка даты рождения", test_review2.suite_birth_clear),
    ("Ревью-2: Pacient nou без двойника", test_review2.suite_new_dup),
    ("Ревью-2: настройки (confirm и услуги)", test_review2.suite_settings_ui),
    ("API: охрана и конверт", test_api.suite_guard),
    ("API: настройки клиники — данные", test_api.suite_clinic),
    ("React-экран «Clinica»: узел, оболочка из модели, право", test_api.suite_switch),
    ("Продукт: чистая установка открывается на React",
     test_react_default.suite_fresh),
    ("Продукт: чистая установка — и в выходной клиники",
     test_react_default.suite_fresh_day_off),
    ("Врачи: добавление, цвета, перепривязка", test_doctors.suite_actions),
    ("Врачи: JSON API", test_doctors.suite_api),
    ("Врачи: переименованный — один в списке пациентов", test_doctors.suite_rename),
    ("Врачи: услуги — только тронутые", test_doctors.suite_services_touched),
    ("Врачи: палитра без выбранного цвета", test_doctors.suite_auto_palette),
    ("Врачи: React-экраны без старых страниц", test_doctors.suite_switch),
    ("Кресло: кто в кресле — правило", test_chair.suite_rule),
    ("Кресло: API", test_chair.suite_api),
    ("Кресло: адрес экрана", test_chair.suite_page),
    ("Кабинеты: занятость по кабинетам врача", test_rooms.suite_rule),
    ("Кабинеты: смена кабинета, перенос, возврат, длительность", test_rooms.suite_commands),
    ("Кабинеты: контракт экрана — колонка, блок, повестка, кресло, свободные старты", test_rooms.suite_models),
    ("Кабинеты: профиль — старая строка и список из фиши врача", test_rooms.suite_profile),
    ("Кабинеты: канва — дорожки кабинетов в колонке врача", test_rooms.suite_lanes),
    ("Кабинеты: перенос в занятый кабинет — отказ по пересечению интервалов", test_rooms.suite_move_overlap),
    ("Кабинеты: убранный кабинет не кладёт записи внахлёст", test_rooms.suite_room_removed),
    ("Кабинеты: смена кабинетов врача и запись, ждавшая замка", test_rooms.suite_room_race),
    ("Кабинеты: дорожка Control — только явным выбором", test_rooms.suite_control_lane),
    ("Кабинеты: дорожка Control — отказ «врач занят» называет, кто и до какого часа", test_rooms.suite_control_refusal),
    ("Кабинеты: дорожка Control — вкладка Google в полосу не кладёт", test_rooms.suite_control_gcal),
    ("Настройки: хаб (JSON)", test_settings_api.suite_hub),
    ("Настройки: сеть (JSON)", test_settings_api.suite_lan),
    ("Сеть: вердикт брандмауэра по правилам exe", test_netcheck.suite_verdict),
    ("Сеть: профили нашего правила", test_netcheck.suite_profiles),
    ("Сеть: правило только из своей подсети", test_netcheck.suite_wide),
    ("Сеть: кто пришёл из сети", test_netcheck.suite_peers),
    ("Сеть: правило ищется по пути exe, не по имени", test_netcheck.suite_probe),
    ("Сеть: приход из сети записывает приложение", test_netcheck.suite_peers_live),
    ("Настройки: справка (JSON)", test_settings_api.suite_faq),
    ("Настройки: часы (JSON)", test_settings_api.suite_hours),
    ("Настройки: услуги (JSON)", test_settings_api.suite_services),
    ("Настройки с двух ПК: клиника", test_settings_stale.suite_clinic),
    ("Настройки с двух ПК: часы", test_settings_stale.suite_hours),
    ("Настройки с двух ПК: услуги", test_settings_stale.suite_services),
    ("Настройки с двух ПК: стёртое имя услуги", test_settings_stale.suite_service_name),
    ("Настройки: русское имя услуги едет за румынским", test_settings_stale.suite_service_ru_copy),
    ("Настройки с двух ПК: учётки и роли", test_settings_stale.suite_users),
    ("Настройки: вход истёк на кнопке-форме", test_settings_stale.suite_signed_out_action),
    ("Securitate: след о правах людей", test_security_screen.suite_access_log),
    ("Securitate: свой PIN в своей строке", test_security_screen.suite_own_pin_row),
    ("Securitate: слова отказов смены PIN", test_security_screen.suite_pin_words),
    ("Страницы входа и лицензии: строка версии", test_security_screen.suite_version_line),
    ("Вход: срок блокировки убывает и уходит", test_security_screen.suite_lock_page),
    ("Настройки: вид клиники (JSON)", test_settings_api.suite_theme),
    ("Настройки: учётки и PIN (JSON)", test_settings_api.suite_security),
    ("Настройки: копия (JSON)", test_settings_api.suite_backup),
    ("Настройки: шифрование картотеки (JSON)", test_settings_api.suite_crypt),
    ("Настройки: состояние системы (JSON)", test_settings_api.suite_system),
    ("Настройки: React-экраны пачки A", test_settings_api.suite_switch),
    ("Пациенты: выдача списка по каждому отбору", test_patients_api.suite_list),
    ("Пациенты: что считается визитом — список, карточка, Excel, фиша, окно записи", test_patients_api.suite_visits),
    ("Пациенты: JSON API списка", test_patients_api.suite_api),
    ("Пациенты: поиск — номер в любом виде, слова, IDNP", test_patients_api.suite_search_forms),
    ("Запись: выбранная фиша — визит по номеру, отказы, права врача", test_appt_pick.suite_book),
    ("Запись: «Recenți» и совпадения номера и имени", test_appt_pick.suite_hints),
    ("Час без пациента: перенос и возврат заметки стойки", test_hold.suite_note),
    ("Бронь часа: правила базы, гонки, врач целиком", test_hold.suite_rules),
    ("Бронь часа: экраны и слова", test_hold.suite_screens),
    ("Бронь часа: команды журнала", test_hold.suite_commands),
    ("Бронь часа: колокольчик", test_hold.suite_bell),
    ("Бронь часа: колокольчик не читает все визиты", test_hold.suite_bell_plan),
    ("Бронь часа: шаг схемы 16", test_hold.suite_step),
    ("Cereri: провод и кривые посылки", test_cereri.suite_wire),
    ("Cereri: сервер прежнего выпуска", test_cereri.suite_old),
    ("Cereri: ключ рождается, когда заявки включили", test_cereri.suite_first),
    ("Cereri: сперва база, потом ответ; обрывы и повторы", test_cereri.suite_order),
    ("Cereri: кривая посылка соседних не держит", test_cereri.suite_bad),
    ("Cereri: ключ на другом компьютере и потеря ключа", test_cereri.suite_key),
    ("Cereri: компьютер, который заявок ещё не принимал", test_cereri.suite_new_pc),
    ("Cereri: режим чтения и оплата", test_cereri.suite_readonly),
    ("Cereri: отметки стойки, гонки, «fals»", test_cereri.suite_marks),
    ("Cereri: «Redeschide» снимает запрет телефона", test_cereri.suite_unblock),
    ("Cereri: запись визитом", test_cereri.suite_booking),
    ("Cereri: список, пометки, колокольчик по ролям, 30 дней", test_cereri.suite_list),
    ("Cereri: стирание и выгрузка пациента, общий номер", test_cereri.suite_erase),
    ("Cereri: номер телефона для «Vizitele mele»", test_cereri.suite_phone),
    ("Cereri: живая программа и тишина при прежнем сервере", test_cereri.suite_live),
    ("Cereri: шаг схемы 17", test_cereri.suite_step),
    ("Cereri: клиника без раздела", test_cereri_ecran.suite_quiet),
    ("Cereri: права каждого адреса, пункт меню", test_cereri_ecran.suite_rights),
    ("Cereri: отметки с экрана, отпечаток опроса", test_cereri_ecran.suite_marks),
    ("Cereri: запись из заявки дверью журнала", test_cereri_ecran.suite_booking),
    ("Cereri: что предлагает окно записи", test_cereri_ecran.suite_preset),
    ("Cereri: полосы и память о разделе", test_cereri_ecran.suite_strips),
    ("Cereri: экран в режиме чтения", test_cereri_ecran.suite_locked),
    ("Cereri: перевод приёма — с компьютера клиники, не из сети", test_cereri_ecran.suite_lan),
    ("Telefoane: формулы подключения — по общему образцу", test_app_phones.suite_wire),
    ("Telefoane: подключение целиком", test_app_phones.suite_link),
    ("Telefoane: сервер-обманщик", test_app_phones.suite_liar),
    ("Telefoane: обрывы, срок, перезапуск", test_app_phones.suite_breaks),
    ("Telefoane: кому можно", test_app_phones.suite_rights),
    ("Telefoane: места — по людям, а не по телефонам", test_app_phones.suite_locuri),
    ("Telefoane: тариф и другой компьютер", test_app_phones.suite_plan),
    ("Telefoane: сервер без броней", test_app_phones.suite_old),
    ("Telefoane: адреса — кто и откуда", test_app_phones.suite_routes),
    ("Telefoane: что увидит человек — из прав его ключей", test_app_phones.suite_sees),
    ("Telefoane: копия, ключи по вопросу и отключение с экрана", test_app_phones.suite_copie),
    ("Telefoane: что экран знает о копии", test_app_phones.suite_ecran),
    ("Telefoane: режим чтения — закрыть можно, включить нельзя", test_app_phones.suite_citire),
    ("Telefoane: живая программа", test_app_phones.suite_live),
    ("Telefoane: шаг схемы 18", test_app_phones.suite_step),
    ("Люди с телефоном: каждому — ровно его ключи, серверу — ничего о человеке", test_app_people.suite_share),
    ("Люди с телефоном: пациенты его дней считаются из журнала", test_app_people.suite_count),
    ("Люди с телефоном: предел фиш считается редко и частями", test_app_people.suite_limit),
    ("Люди с телефоном: роль сменили — связка без лишнего ключа", test_app_people.suite_role),
    ("Люди с телефоном: «Oprește» и база из старой копии", test_app_people.suite_off),
    ("Люди с телефоном: «Oprește» оборвалось на каждом шаге", test_app_people.suite_cut),
    ("Люди с телефоном: stale_g — ждать", test_app_people.suite_wait),
    ("Люди с телефоном: отключил сервер: причина и смена ключей", test_app_people.suite_server),
    ("Люди с телефоном: «Oprește toate» с обрывом", test_app_people.suite_all),
    ("Люди с телефоном: список не гасит подключаемый телефон", test_app_people.suite_window),
    ("Люди с телефоном: файл ключей пропал или испорчен", test_app_people.suite_lost),
    ("Люди с телефоном: модель экрана, выбор, предел дня, адрес QR", test_app_people.suite_screen),
    ("Люди с телефоном: человек потерял право", test_app_people.suite_stop),
    ("Люди с телефоном: шаг схемы людей", test_app_people.suite_step),
    ("Люди с телефоном: живая программа без телефонов", test_app_people.suite_quiet),
    ("Copia: не включена — ни триггеров, ни запросов", test_copie.suite_off),
    ("Copia: карточки дня и клиники, содержимое и оглавление", test_copie.suite_flow),
    ("Copia: день опустел, перенос, отмена", test_copie.suite_day),
    ("Copia: пометка живёт до квитанции", test_copie.suite_receipt),
    ("Copia: несобранная карточка соседних не держит", test_copie.suite_broken),
    ("Copia: включить, выключить, отказы сервера", test_copie.suite_switch),
    ("Copia: пометки — каждая таблица и действие", test_copie.suite_marks),
    ("Copia: правку замечают сами", test_copie.suite_watch),
    ("Copia: смена ключей и профиля", test_copie.suite_keys),
    ("Copia: файл ключей испорчен", test_copie.suite_damaged),
    ("Copia: режим чтения — стереть и отключить можно", test_copie.suite_late),
    ("Copia: раздел на сервере закрыт", test_copie.suite_shut),
    ("Copia: живая программа — за 5 секунд", test_copie.suite_live),
    ("Copia: живая программа на зашифрованной картотеке", test_copie.suite_live_crypt),
    ("Copia: фиша, деньги, касса дня", test_copie_fisa.suite_fisa),
    ("Copia: фиша больше предела", test_copie_fisa.suite_mare),
    ("Copia: указатель и дописки", test_copie_fisa.suite_idx),
    ("Copia: одна фиша не собирается", test_copie_fisa.suite_stricat),
    ("Copia: заявки — список программы строка в строку", test_copie_cereri.suite_card),
    ("Copia: заявки — что пересобирает карточку", test_copie_cereri.suite_marcaj),
    ("Copia: заявки — ключ только с правом", test_copie_cereri.suite_drept),
    ("Copia: заявок больше предела", test_copie_cereri.suite_mult),
    ("Copia: заявки — не включена, триггеров нет", test_copie_cereri.suite_oprit),
    ("Copia: убита посреди отправки 25 раз", test_copie_trimite.suite_rupt),
    ("Copia: картотеку вернули из старой копии", test_copie_trimite.suite_copie_veche),
    ("Copia: сервер потерял файл или откатился", test_copie_trimite.suite_server),
    ("Copia: старые дни, поколения и корни", test_copie_trimite.suite_vechi),
    ("Copia: сверка со списком сервера", test_copie_trimite.suite_verif),
    ("Copia: последняя отправка при остановке", test_copie_trimite.suite_oprire),
    ("Copia: оглавление не будит зря, пропажу видно без списка", test_copie_trimite.suite_puls),
    ("Copia: сервер отвечает без конца", test_copie_trimite.suite_strain),
    ("Copia: стойка правит без остановки", test_copie_trimite.suite_ocupat),
    ("Copia: касса телефона — те же суммы, что в статистике", test_kasa_tel.suite_kasa),
    ("Copia: закрытие программы не ждёт сеть", test_restart.suite_oprire),
    ("Copia: шаг схемы 20", test_copie.suite_step),
    ("Copia: шаг схемы 20 на зашифрованной картотеке", test_copie.suite_step_crypt),
    ("Пришло с телефона: утро после выключения", test_inbox.suite_polosa),
    ("Пришло с телефона: ответ за компьютером", test_inbox.suite_raspuns),
    ("Пришло с телефона: ответили и стойка, и телефон", test_inbox.suite_inloc),
    ("Пришло с телефона: глаза врача", test_inbox.suite_medic),
    ("Пришло с телефона: нечитаемое, отключённый, заявка, стирание", test_inbox.suite_restul),
    ("Пришло с телефона: телефонов нет", test_inbox.suite_liniste),
    ("Porunci: дела, коды и пределы — как в образце", test_porunci.suite_shape),
    ("Porunci: каждое дело", test_porunci.suite_deeds),
    ("Porunci: отказы и споры", test_porunci.suite_refuse),
    ("Porunci: цепочка и отзыв", test_porunci.suite_chain),
    ("Porunci: время нажатия", test_porunci.suite_time),
    ("Porunci: заявка пациента", test_porunci.suite_cereri),
    ("Porunci: обрыв на каждом шаге", test_porunci.suite_once),
    ("Porunci: обрыв на каждом шаге, зашифрованная картотека", test_porunci.suite_once_crypt),
    ("Porunci: транзакция и стойка рядом", test_porunci.suite_tx),
    ("Porunci: транзакция и стойка рядом, зашифрованная картотека", test_porunci.suite_tx_crypt),
    ("Porunci: база вернулась из копии", test_porunci.suite_copy),
    ("Porunci: стирание пациента и тридцать дней", test_porunci.suite_erase),
    ("Porunci: поручение посреди удаления пациента", test_porunci.suite_race),
    ("Porunci: визит состоялся посреди стирания", test_porunci.suite_fel),
    ("Porunci: платёж посреди стирания", test_porunci.suite_plata),
    ("Porunci: платёж посреди стирания, зашифрованная картотека", test_porunci.suite_plata_crypt),
    ("Porunci: визит в карточке дня", test_porunci.suite_card),
    ("Porunci: SMS — только после записи в журнал", test_porunci.suite_sms),
    ("Porunci: без телефонов стойка прежняя", test_porunci.suite_quiet),
    ("Porunci: второй компьютер", test_porunci.suite_new_pc),
    ("Бронь: две колонки без шага схемы", test_hold.suite_cols),
    ("Лоток «De mutat»: состояние визитов полки, права врача", test_tray.suite_state),
    ("Лоток «De mutat»: визит держит час, перенос на другой день, копия", test_tray.suite_hold),
    ("Лоток «De mutat»: режим чтения лицензии — видно, но не положить", test_tray.suite_readonly),
    ("Окно визита: следующий визит — блок, место по нажатию, права врача", test_next_visit.suite_block),
    ("Окно визита: текст для WhatsApp — языки, адрес, кому кнопка", test_next_visit.suite_wa),
    ("Талон визита: код только по нажатию, лист, права, режим чтения", test_talon.suite_live),
    ("Талон визита: сборка листа — ровно свои поля", test_talon.suite_sheet),
    ("Опоздание врача: сборка текста WhatsApp", test_late.suite_text),
    ("Опоздание врача: маршрут, кому текст, права", test_late.suite_route),
    ("Пациенты: узел React экрана", test_patients_api.suite_switch),
    ("Фиша: правило бланков — одно на «Documente» и день врача", test_patient_card.suite_forms_rule),
    ("Фиша: JSON API — цифры и слова фиши", test_patient_card.suite_api),
    ("Фиша: действия через JSON", test_patient_card.suite_actions),
    ("Фиша: история визитов — целиком", test_patient_card.suite_long_history),
    ("Фиша: два ПК — пишется только тронутое", test_patient_card.suite_two_pc),
    ("Фиша: ответ JSON API не кэшируется браузером (no-store)", test_patient_card.suite_api_no_store),
    ("Кэш браузера: страницы окна — no-store, второй ПК и файлы — без запрета", test_page_cache.suite_pages),
    ("Фиша: ключ услуги и врач у позиции плана", test_patient_card.suite_plan_keys),
    ("Фиша: правка позиции плана и цена из прайса", test_patient_card.suite_plan_edit),
    ("Фиша: документ переживает закрытие оболочки (стенд задания)",
     test_patient_card.suite_doc_outlives_shell),
    ("Фиша: узел React экрана", test_patient_card.suite_switch),
    ("Фиша: сканер — листы в один PDF", test_scan.suite_scan),
    ("Фиша: сканер — разрешение и размер листа", test_scan.suite_scan_dpi),
    ("Фиша: подпись на экране — четыре бланка в PDF", test_sign.suite_sign),
    ("Фиша: подпись на экране — отказы", test_sign.suite_sign_refuse),
    ("Фиша: подпись на экране — машина без Edge", test_sign.suite_sign_no_edge),
    ("Фиша: подпись на экране — старт снимает хвосты печати", test_sign.suite_sign_start_sweep),
    ("Фиша: подпись на экране — Edge вышел раньше листа", test_sign.suite_sign_late_pdf),
    ("Фиша: подпись на экране — листы и тело", test_sign.suite_sign_sheets),
    ("Фиша: согласие на маркетинг — бумага, обезличивание, выгрузка", test_mkt.suite_mkt_manual),
    ("Фиша: согласие на маркетинг — подпись листа 195", test_mkt.suite_mkt_sign),
    ("Дневник визита: JSON API", test_visit_api.suite_api),
    ("Дневник визита: узел React экрана", test_visit_api.suite_switch),
    ("Шаблоны дневника: правило склейки чистой функцией", test_visit_tpl.suite_rule),
    ("Шаблоны дневника: экран настроек — тронутое, тождественность, плитка", test_visit_tpl.suite_settings),
    ("Шаблоны дневника: «Din șablon» на визите — услуги, зубы, дата", test_visit_tpl.suite_visit),
    ("Шаблоны дневника: права — экран у директора и регистратуры, кнопка у всех", test_visit_tpl.suite_rights),
    ("Шаблоны плана: правило чистыми функциями, терпеливое чтение файла", test_plan_tpl.suite_rule),
    ("Шаблоны плана: экран настроек — тронутое, отказы, id, прайс", test_plan_tpl.suite_settings),
    ("Шаблоны плана: ни один писатель clinic.json их не стирает", test_plan_tpl.suite_writers),
    ("Шаблоны плана: права — директор и регистратура, хаб по своим плиткам", test_plan_tpl.suite_rights),
    ("Группы врачей: дверь настроек, отказы, номер, права", test_doctor_groups.suite_door),
    ("Группы врачей: в модели дня — работающие врачи, архивный переживает правку", test_doctor_groups.suite_day),
    ("Группы врачей: профиль, правленный руками", test_doctor_groups.suite_hand_edited),
    ("Прайс: профиль 2.20.0 читается и пересохраняется тождественно", test_tarife.suite_identity),
    ("Прайс: два экрана одного списка, агенда не берёт строк только прайса", test_tarife.suite_views),
    ("Прайс: импорт таблицы с предпросмотром, выгрузка обратно", test_tarife.suite_import),
    ("Прайс: права — директор и регистратура, врач только смотрит", test_tarife.suite_rights),
    ("Шаблон в плане пациента: вставка — набор, цены, зубы, отказы", test_plan_insert.suite_insert),
    ("Шаблон в плане пациента: набор в базе — всё или ничего", test_plan_insert.suite_tx),
    ("Шаблон в плане пациента: «сохранить как шаблон» — ничего о пациенте", test_plan_insert.suite_save),
    ("Шаблон в плане пациента: права — вставляют все, сохраняют директор и регистратура", test_plan_insert.suite_rights),
    ("Одонтограмма: JSON API", test_odontogram_api.suite_api),
    ("Одонтограмма: узел React экрана", test_odontogram_api.suite_switch),
    ("Одонтограмма: план зуба в модели (вкладка Tratament)", test_odontogram_api.suite_plan),
    ("Одонтограмма: предпросмотр черновика и запись пачкой", test_odontogram_api.suite_batch),
    ("Одонтограмма: сравнить с визитом (история зубов)", test_odontogram_api.suite_compare),
    ("Одонтограмма: имплантат без коронки — запись, 043/e, сравнение", test_odontogram_api.suite_implant_stage),
    ("Живой журнал: конверт состояния без сервера", test_api.suite_live_envelope),
    ("Живой журнал: состояние канала детерминировано между запросами",
     test_admin.suite_live_stable),
    ("Неделя: пин поведения (C24)", test_admin.suite_week),
    ("Неделя: JSON API", test_schedule_api.suite_api),
    ("Статус визита: переход только по ребру матрицы кнопок",
     test_schedule_api.suite_status_edges),
    ("Перенос и статус визита: внутри чужой транзакции", test_waitlist.suite_move_nested),
    ("Перенос и статус визита: старый экран чужую правку не перебивает", test_schedule_api.suite_was),
    ("Статус визита: исход дня визиту будущего дня не ставится", test_schedule_api.suite_future),
    ("Отметка звонка: перенос на другой час её снимает", test_schedule_api.suite_call_moved),
    ("Пациент опаздывает: журнал, стойка, крестик", test_schedule_api.suite_late_said),
    ("Процедура визита: смена у стоящей записи", test_schedule_api.suite_service),
    ("Длительность визита: руками в окне визита и записи", test_schedule_api.suite_duration),
    ("Неделя: узел React, раздел «Programări»", test_schedule_api.suite_switch),
    ("День: модель «Programări» — канва, подпись, врач", test_schedule_api.suite_day_parity),
    ("День врача: легаси-строка — колонкой-сиротой", test_schedule_api.suite_day_orphan),
    ("День врача: факты карточки и календарь шапки (A + H)", test_schedule_api.suite_doctor_day),
    ("Дневные экраны: узел React с параметрами адреса", test_schedule_api.suite_day_switch),
    ("День: окно записи — что оно предлагает (C25.5b)", test_day_forms.suite_form),
    ("День: с какого дня записывают вне журнала", test_day_forms.suite_open_day),
    ("День: заметки стойки", test_day_forms.suite_slot),
    ("День: карточка визита и её кнопки", test_day_forms.suite_card),
    ("День: перенос «туда же» и перенос заметки", test_day_forms.suite_move),
    ("День: список дня, его кнопки и фильтр (C25.5c)", test_day_forms.suite_list),
    ("Панель: колонка-сирота и relink (C26.2)", test_admin_canvas.suite_orphan),
    ("Панель: карандаш бланков в блоке канвы", test_admin_canvas.suite_docs),
    ("Панель: геометрия блоков и кластеры", test_admin_canvas.suite_geometry),
    ("День: отбор «Lista zilei» по адресу", test_admin_canvas.suite_tiles),
    ("Панель: шапка врача на канве", test_admin_canvas.suite_head),
    ("Панель: мини-календарь месяца", test_admin_canvas.suite_minical),
    ("Панель: повестка дня", test_admin_canvas.suite_agenda),
    ("Живой канал данными: конверт (C27.1)",
     test_schedule_api.suite_live_envelope),
    ("Панель: узел React, канал без поверхности", test_schedule_api.suite_dash_flag),
    ("Панель: команды без состояния (C26.5.3-e)",
     test_schedule_api.suite_panel_cmds),
    ("Экраны журнала: общая оболочка B1",
     test_schedule_api.suite_live_shell),
    ("Закрытый день: «Zi liberă» с одним владельцем",
     test_schedule_api.suite_free_day_owner),
    ("Правая колонка: «La recepție» — списки стойки", test_desk.suite_desk),
    ("Правая колонка: Nefinalizate и Anulate fără reprogramare", test_desk.suite_past_lists),
    ("Демо с сайта: флаг прячет машину и учётки, не журнал", test_demo.suite_demo),
    ("Демо с сайта: засев ложится на схему программы", test_demo.suite_seed),
    ("Демо с сайта: шлюз даёт слот только навигации браузера", test_demo.suite_gate_admit),
    ("Демо с сайта: срок копии словами", test_demo.suite_gate_words),
    ("Правая колонка: повестка — правила", test_panel_model.suite_agenda_pure),
    ("Правая колонка: повестка на живом сервере",
     test_panel_model.suite_agenda_live),
    ("Правая колонка: мини-календарь — правила",
     test_panel_model.suite_minical_pure),
    ("Панель: модель канвы на дорогом засеве (C26.4)", test_admin_canvas.suite_model),
    ("Панель: текущий час в модели", test_admin_canvas.suite_model_now),
    ("Панель: пустой день в модели", test_admin_canvas.suite_model_empty),
    ("Панель: цвет врача — одна формула на все экраны", test_admin_canvas.suite_hue),
    ("День: модель для диалогов (C25.5b)", test_day_actions.suite_model),
    ("День: действия через JSON", test_day_actions.suite_actions),
    ("День: отказы называют себя кодом", test_day_actions.suite_parity),
    ("День: перенос на другой день (окно «Mută»)", test_day_actions.suite_move_day),
    ("День: кто отменил визит", test_day_actions.suite_cancel_by),
    ("Окно визита: шкала шагов, строка исхода, время «Finalizat»", test_day_actions.suite_steps),
    ("Пародонтограмма: JSON API осмотров", test_perio_api.suite_api),
    ("Пародонтограмма: узел React экрана", test_perio_api.suite_switch),
    ("Пародонтограмма: дата осмотра в зоне клиники", test_perio_api.suite_day),
    ("Пародонтограмма: два рабочих места в одном осмотре",
     test_perio_api.suite_two_seats),
    ("Ревью-3: фирменный цвет и знаки в CSS", test_review3.suite_css),
    ("Ревью-3: услуги врача и чужой отпуск", test_review3.suite_doc_services),
    ("Ревью-3: границы периода в аналитике", test_review3.suite_stats_period),
    ("Ревью-3: часы формы по графику врача", test_review3.suite_form_hours),
    ("Ширина: окно странице, потолок строке", test_review3.suite_width),
    ("Ширина: сетки без мёртвых колонок", test_review3.suite_grids),
    ("Ширина: колонка цены в услугах", test_review3.suite_svc_table),
    ("Ширина: колонка цены в прайсе", test_review3.suite_tarif_price),
    ("Ревью-3: смена PIN на чужой", test_review3_auth.suite_pin_dup),
    ("Ревью-3: ID при входе и регистр", test_review3_auth.suite_login_uid_case),
    ("Ревью-3: битый auth.json при ADMIN_KEY",
     test_review3_auth.suite_broken_with_key),
    ("Ревью-3: обновление (таймеры, планировщик, версия)",
     test_review3_auth.suite_update),
    ("Перезапуск: один заказ планировщику", test_restart.suite_once),
    ("Перезапуск: отказ планировщика на экране", test_restart.suite_failed),
    ("Перезапуск: издания без перезапуска", test_restart.suite_dev_banner),
    ("Перезапуск: сторож --watch — план и аргументы", test_restart.suite_watch),
    ("Перезапуск: у оболочки Tauri сторож — сама оболочка, уход словом quit",
     test_restart.suite_watch_shell),
    ("Список пациентов", test_admin.suite_patients_list),
    ("Долги в списке и касса дня", test_admin.suite_money),
    ("Настройки и горячая перезагрузка", test_admin.suite_settings),
    ("Вид клиники: палитра и отказы", test_theme.suite_palette),
    ("Вид клиники: контраст кнопки и серого текста", test_theme.suite_contrast),
    ("Вид клиники: цвет на страницах", test_theme.suite_pages),
    ("Вид клиники: логотип", test_theme.suite_logo),
    ("Вид клиники: кнопка одонтограммы на программах", test_theme.suite_odo_button),
    ("Вид клиники: врачей в ряд на сетках", test_theme.suite_row_cols),
    ("Вид клиники: заливка плитки по услуге или по статусу", test_theme.suite_tile_fill),
    ("Вид клиники: стадия плитки «După stare» и легенда", test_theme.suite_tile_stage),
    ("Доступ из сети (LAN)", test_admin.suite_lan),
    ("Значок приложения (манифест)", test_admin.suite_pwa),
    ("Чужие части программы: опись и тексты лицензий", test_foreign.suite_api),
    ("Закон 195: выгрузка данных пациента", test_privacy.suite_export),
    ("Закон 195: полнота выгрузки", test_privacy.suite_export_full),
    ("Закон 195: имена файлов в архиве", test_privacy.suite_export_names),
    ("Закон 195: копия без внутренних кодов", test_privacy.suite_export_words),
    ("Закон 195: потерянный документ в копии",
     test_privacy.suite_export_lost_doc),
    ("Закон 195: право на стирание", test_privacy.suite_erase),
    ("Закон 195: кто отменил визит — в выгрузке, стирание убирает", test_privacy.suite_cancel_marks),
    ("Закон 195: обезличенной фише не дописывают", test_privacy.suite_erased_closed),
    ("Закон 195: двери без человека обезличенную фишу не пишут", test_privacy.suite_erased_robots),
    ("Закон 195: начатое до стирания в фишу не ложится", test_privacy.suite_erased_race),
    ("Закон 195: стирание по маркеру", test_privacy.suite_erase_marker),
    ("Закон 195: маркер и полное удаление",
     test_privacy.suite_erase_marker_delete),
    ("Закон 195: стирание и отметки звонков", test_privacy.suite_erase_call_marks),
    ("Закон 195: состав стирания по схеме", test_privacy.suite_erase_schema),
    ("Закон 195: журнал доступа", test_privacy.suite_access_log),
    ("Закон 195: формуляр информирования", test_privacy.suite_acord),
    ("Закон 195: слова о сервере — по состоянию копии", test_privacy.suite_copy_words),
    ("Летопись: событие словом, а не кодом", test_activity.suite_words),
    ("Миграции базы: шаг 4 у клиники с версии 3", test_migrate.suite_v4),
    ("Миграции базы: шаг 4 против двойной брони",
     test_migrate.suite_v4_conflict),
    ("Миграции базы: клиника с версии 2 и переименованный врач",
     test_migrate.suite_v2_conflict),
    ("Миграции базы: доверсионная база и лестница отката",
     test_migrate.suite_v0_conflict),
    ("Миграции базы: клиника пришла от 1.20.0", test_migrate.suite_from_1200),
    ("Миграции базы: индексы пропали без метки", test_migrate.suite_selfheal),
    ("Миграции базы: индексы были узкими без метки",
     test_migrate.suite_selfheal_narrow),
    ("Миграции базы: список шага 4 исполняется", test_migrate.suite_step4_list),
    ("Миграции базы: отказ не в данных", test_migrate.suite_slot_guard_no_data),
    ("Миграции базы: отказ раскладки индексов", test_migrate.suite_uq_apply_fails),
    ("Миграции базы: не осталось ни одной проверки",
     test_migrate.suite_uq_all_gone),
    ("Миграции базы: состояние индексов не прочитано",
     test_migrate.suite_uq_state_unreadable),
    ("Миграции базы: без проверок запись всё равно отбивается",
     test_migrate.suite_uq_gone_still_blocks),
    ("Летопись: метка снята там, где разводить было нечего",
     test_migrate.suite_uq_cleared_no_conflict),
    ("Летопись: строки про страховку влезают в колонку",
     test_migrate.suite_uq_event_len),
    ("Миграции базы: кому виден баннер страховки",
     test_migrate.suite_slot_banner_roles),
    ("Миграции базы: «в лечении» стало отметкой", test_migrate.suite_v5_marks),
    ("Миграции базы: базовый снимок истории зубов", test_migrate.suite_v6_history),
    ("Миграции базы: таблица прикуса шагом 7", test_migrate.suite_v7_ocluzie),
    ("Миграции базы: журнал отметок Rechemări шагом 8", test_migrate.suite_v8_recall),
    ("Миграции базы: шаг 10 повторяется по базе, где колонки уже есть (2.14.2)", test_migrate.suite_v10_retry),
    ("Миграции базы: повтор шага 10 на зашифрованной картотеке", test_migrate.suite_v10_retry_crypt),
    ("Миграции базы: шаг 11 — кабинет в ключе индексов врача", test_migrate.suite_v11_rooms),
    ("Миграции базы: шаг 11 на зашифрованной картотеке", test_migrate.suite_v11_rooms_crypt),
    ("Миграции базы: шаг таблиц Google Calendar повторяется", test_migrate.suite_gcal_retry),
    ("Миграции базы: шаг отправленного в календари врачей повторяется", test_migrate.suite_gdoc_retry),
    ("Миграции базы: колонки «кто отменил» без шага, повтор и оборванный старт", test_migrate.suite_cancel_cols),
    ("Миграции базы: колонка «когда закрыли» без шага, повторный старт", test_migrate.suite_done_col),
    ("Миграции базы: шаг отправленного в календари врачей на зашифрованной картотеке",
     test_migrate.suite_gdoc_retry_crypt),
    ("Миграции базы: шаг 19 — номер фиши, обрыв перед каждым оператором", test_migrate.suite_tel_step),
    ("Миграции базы: обрыв шага 19 на зашифрованной картотеке", test_migrate.suite_tel_step_crypt),
    ("Летопись: backfill в часах клиники", test_migrate.suite_backfill_tz),
    ("Шифрование базы: код восстановления", test_dbcrypt.suite_key),
    ("Шифрование базы: переезд", test_dbcrypt.suite_convert),
    ("Шифрование базы: программа на шифре", test_dbcrypt.suite_live),
    ("Шифрование базы: отложенный переезд", test_dbcrypt.suite_pending),
    ("Шифрование базы: выключение и копии", test_dbcrypt.suite_off_backups),
    ("Шифрование базы: заказ по галочке", test_dbcrypt.suite_confirm),
    ("Шифрование базы: восстановление по листу", test_dbcrypt.suite_recover),
    ("Шифрование базы: номер фиши через переезд, копию, архив и обратно", test_dbcrypt.suite_tel_key),
    ("Второе соединение: действия стойки не отказывают", test_db_conn.suite_beside),
    ("Второе соединение: одно задание, откат своего, чужая транзакция", test_db_conn.suite_jobs),
    ("Номер фиши: все двери, поиск равен прежнему", test_tel_key.suite_rule),
    ("Номер фиши: старт чинит ключи и триггеры, верное не трогает", test_tel_key.suite_start),
    ("Бэкап: отказ экспорта и инструкции db.key", test_dbcrypt.suite_export_err),
    ("Заказы лаунчеру: шифрование и расшифровка — чужой нет, свой да", test_orders.suite_crypt),
    ("Заказы лаунчеру: восстановление — чужой, подменённый, повторный нет, свой да",
     test_orders.suite_restore),
    ("Заказы лаунчеру: летопись и баннер директору", test_orders.suite_report),
    ("Заказы лаунчеру: папка учётки — у Windows, не из окружения", test_orders.suite_user_dir),
    ("Лаунчер: dental.env из Блокнота", test_launcher.suite_envfile),
    ("Лаунчер: DENTART_PORT", test_launcher.suite_port),
    ("Лаунчер: автокопия базы", test_launcher.suite_autobackup),
    ("Лаунчер: только движок — профиль, вход, один экземпляр, без окна", test_launcher.suite_profile),
    ("Лаунчер: ротация лога без потерь на занятом файле", test_launcher.suite_logrotate),
    ("Движок Tauri: протокол DP1 и слово оболочки", test_launcher.suite_sidecar),
    ("Движок Tauri: режим в тексте лаунчера и сборка папкой", test_launcher.suite_engine_text),
    ("Движок Tauri: живой запуск под оболочкой-харнессом", test_launcher.suite_engine),
    ("P3-min: происхождение старой установки", test_legacy.suite_origin),
    ("P3-min: где ищем ярлыки (свои и общие)", test_legacy.suite_shortcut_places),
    ("P3-min: программа без картотеки — не старая раскладка",
     test_legacy.suite_program_only),
    ("P3-min: папка назначения кандидатом не бывает",
     test_legacy.suite_destination),
    ("P3-min: источник «откуда запущен процесс»", test_legacy.suite_self_origin),
    ("P3-min: путь, названный человеком", test_legacy.suite_human),
    ("P2 шаг 2: отпечаток без открытия", test_relocate.suite_fingerprint),
    ("P2 шаг 3: решение", test_relocate.suite_decide),
    ("P2 шаг 3: приказы шифрования останавливают", test_relocate.suite_blockers),
    ("P2: из какого корня работать запуску", test_relocate.suite_root_for),
    ("P2 шаги 1-3: ни одного записанного байта", test_relocate.suite_read_only),
    ("P2 шаги 1-3: драйверы не зовутся", test_relocate.suite_no_drivers),
    ("P2 split: подтверждение источника его PIN", test_srcpin.suite_verify),
    ("P2 split: источник побайтно не тронут", test_srcpin.suite_untouched),
    ("P2 split: нечем подтвердить — остановка", test_srcpin.suite_no_auth),
    ("P2 split: счётчик попыток в назначении", test_srcpin.suite_counter),
    ("P2 split: счётчик внутри источника отвергнут", test_srcpin.suite_guard),
    ("P2 шаг 4: migration.json — граница транзакции", test_split.suite_state),
    ("P2 шаг 4: экран раздвоения", test_split.suite_screen),
    ("P2 шаг 4: охрана формы выбора", test_split.suite_guard),
    ("P3-min: резерв остаётся резервом", test_legacy.suite_reserved),
    ("P3-min: намерение установщика", test_legacy.suite_install_info),
    ("P3-min: засев канала", test_legacy.suite_channel_seed),
    ("P3-min: разбор настоящих ярлыков", test_legacy.suite_real_shortcuts),
    ("P3-min: контракт установщика", test_installer.suite_contract),
    ("P3-min: права на папку данных", test_installer.suite_acl),
    ("P3-min: первый запуск и блокировка", test_installer.suite_first_run),
    ("P3-min: комментарии Pascal", test_installer.suite_pascal_comments),
    ("Tauri: мастер ставит оболочку и движок папкой, ярлыки с паспортом", test_installer.suite_tauri_layout),
    ("Сеть: мастер сужает правила брандмауэра стоящих установок",
     test_installer.suite_firewall_narrow),
    ("Мастер: тексты не говорят о боте и токене", test_installer.suite_texts),
    ("P3-min: установщик компилируется", test_installer.suite_compiles),
    ("Зашифрованный бэкап клиники",test_privacy.suite_backup),
    ("Копии: архив → пустая папка → те же пациенты", test_backup.suite_roundtrip),
    ("Копии: восстановление кнопкой и старая база в стороне", test_backup.suite_restore_button),
    ("Копии: под шифрованием и чужие архивы", test_backup.suite_restore_edges),
    ("Копии: расписание под поддельными часами", test_backup.suite_schedule),
    ("Копии: выключатель директора — выключенное молчит", test_backup.suite_switch),
    ("Копии: неудача — лента и баннер директора", test_backup.suite_failure),
    ("Копии: внешний архив пишет кто-то один — цикл или кнопка", test_backup.suite_one_writer),
    ("Копии: две просьбы разом — архив цел, приёмка не смешана", test_backup.suite_two_at_once),
    ("Копии: снимок без пароля — только в папке данных, остатки сняты", test_backup.suite_bare_snapshot),
    ("Копии: сменили папку — последняя копия названа там, где лежит", test_backup.suite_moved),
    ("Копии: две программы с одной папкой — у каждой свои архивы", test_backup.suite_two_computers),
    ("Копии: нет папки вне компьютера — строка директору", test_backup.suite_offsite),
    ("Копии: локальные хранятся по дням под поддельными часами", test_backup.suite_rotation_days),
    ("Копии: нет pyzipper или битый .pyd — плитки нет, хаб жив", test_backup.suite_available),
    ("Копии: DPAPI отказал — пароль копии не ложится в dental.env открытым", test_backup.suite_dpapi_refused),
    ("Импорт пациентов: чтение файла, колонки, значения, дубли", test_pimport.suite_read),
    ("Импорт пациентов: номер в одном виде, дата рождения, «fișă creată»", test_pimport.suite_fixes),
    ("Импорт пациентов: проверка, порции, повтор, отчёт, отмена", test_pimport.suite_import),
    ("Импорт пациентов: врачи клиники из колонки файла", test_pimport.suite_doctors),
    ("Импорт пациентов: право, демо, списки сторожей", test_pimport.suite_rights),
    ("Импорт пациентов: зашифрованная картотека", test_pimport.suite_encrypted),
    ("Импорт пациентов с записями: визиты журнала, предпросмотр, отмена", test_pimport.suite_visits),
    ("Импорт пациентов с записями: визиты из файла без SMS-напоминания", test_pimport.suite_visit_sms),
]

def part(suites: list, k: int, n: int) -> list:
    """Часть `k` из `n` (с единицы), по кругу: объединение частей — все наборы, новый попадает в часть сам."""
    if not 1 <= k <= n:
        raise ValueError(f"часть {k}/{n}: нужно 1 <= k <= n")
    return [s for i, s in enumerate(suites) if i % n == k - 1]


# Наборы «только по одному»: трогают общее состояние МАШИНЫ, а не своей папки, —
# и рядом с себе подобным в соседней части краснели бы друг от друга.
# `.\dev test`, гоняющий части разом, ставит их отдельной последней частью,
# одна за другой (`--serial`); CI их не выделяет: у каждой его части своя машина.
# Список ВКЛЮЧАЮЩИЙ: забытый здесь набор молча пошёл бы параллельно. Функции,
# а не имена: переименование роняет импорт, а не правило; что каждая есть в
# SUITES — проверяет `serial_unknown()` на старте и «Рутина: наборы только по
# одному».
SERIAL = (
    # метка разрешения администратора — ОДНО значение `HKCU\Software\DentPilot`
    # (`privileged.RESET_KEY`): эти наборы стирают и ставят его
    test_pin.suite_reset_gate,
    test_pin.suite_reset_restart,
    test_pin.suite_tamper,
    test_privileged.suite_auth_reset,
)


def serial_unknown() -> list:
    """Функции из SERIAL, которых нет в SUITES (пусто — список цел)."""
    have = {id(f) for _, f in SUITES}
    return [f.__qualname__ for f in SERIAL if id(f) not in have]


def select(args: list) -> tuple[list, dict]:
    """Разобрать аргументы и выбрать наборы: (наборы, опции).

    `[--part k/N] [--serial | --no-serial] [--report путь] [--list] [фильтр]`.
    Порядок: фильтр → «только по одному» → часть. Фильтр — до деления: иначе
    `.\\dev test дети -j8` резал бы по кругу ВСЕ наборы и фильтровал части,
    половина из которых осталась бы пустой."""
    opts = {"part": None, "serial": None, "report": None, "list": False}
    rest, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--part" and i + 1 < len(args):
            k, _, n = args[i + 1].partition("/")
            try:
                opts["part"] = (int(k), int(n))
            except ValueError:
                raise ValueError(f"--part {args[i + 1]!r}: нужно k/N. Пример: --part 2/3")
            i += 2
            continue
        if a == "--report" and i + 1 < len(args):
            opts["report"], i = args[i + 1], i + 2
            continue
        if a in ("--serial", "--no-serial"):
            opts["serial"] = a == "--serial"
        elif a == "--list":
            opts["list"] = True
        else:
            rest.append(a)
        i += 1
    only = rest[0].lower() if rest else ""
    chosen = [(nm, f) for nm, f in SUITES if not only or only in nm.lower()]
    if opts["serial"] is not None:
        alone = {id(f) for f in SERIAL}
        chosen = [s for s in chosen if (id(s[1]) in alone) == opts["serial"]]
    if opts["part"]:
        chosen = part(chosen, *opts["part"])
    opts["only"] = only
    return chosen, opts


if __name__ == "__main__":
    if serial_unknown():
        print("SERIAL называет наборы, которых нет в SUITES: " + ", ".join(serial_unknown()))
        sys.exit(2)
    try:
        suites, opts = select(sys.argv[1:])
    except ValueError as e:
        print(e)
        sys.exit(2)
    if opts["list"]:
        # для `.\dev test`: какие наборы он обязан увидеть в отчётах частей
        import json
        print(json.dumps([nm for nm, _ in suites], ensure_ascii=False))
        sys.exit(0)
    if opts["part"]:
        k, n = opts["part"]
        print(f"Часть {k}/{n}: {len(suites)} наборов из {len(SUITES)}")
    if not suites:
        print(f"Нет наборов по фильтру {opts['only']!r}. Доступные:")
        for n, _ in SUITES:
            print(f"  {n}")
        sys.exit(2)
    sys.exit(run(suites, report=opts["report"]))
