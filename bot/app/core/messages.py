"""Ответ на действие: словарь MSG_BANNER и его читатели.

Коды, которыми маршруты отвечают друг другу и пользователю. Словарь общий
намеренно: как только каждый модуль заведёт свои тексты, «Programare adăugată»
начнёт звучать в трёх вариантах. ⛔ Имя MSG_BANNER вне этого файла, `banners`
и `license_pages` — нарушение (держит `test_structure`); остальным — `msg_*`.
"""
from __future__ import annotations

import html

from fastapi.responses import JSONResponse

from .. import engine as eng
from . import sms_loop
from . import tarife as _tarife
from .auth import PIN_MIN_LAN
from .icons import _ic


MSG_BANNER = {
    # Ворота лицензии (core/license.py, L4): один код на страницы и на JSON
    "license_readonly": ("err", "Programul este în regim de citire: abonamentul a "
                                "expirat. Datele se pot consulta, tipări și exporta; "
                                "pentru a continua lucrul, activați abonamentul."),
    "license_readonly_trial": ("err", "Programul este în regim de citire: perioada de probă a expirat. "
                                      "Datele se pot consulta, tipări și exporta; pentru a continua lucrul, "
                                      "activați abonamentul."),
    "license_missing": ("err", "Programul nu are o licență activată — trimiteți cererea "
                               "pe pagina de activare."),
    "license_ok": ("ok", "Licența a fost activată"),
    "license_malformed": ("err", "Fișierul nu este un fișier de licență DentPilot "
                                 "sau este deteriorat"),
    "license_key_unknown": ("err", "Fișierul a fost emis cu o cheie pe care această "
                                   "versiune a programului nu o cunoaște — actualizați "
                                   "programul sau cereți un fișier nou"),
    "license_bad_signature": ("err", "Semnătura fișierului nu corespunde conținutului — "
                                     "fișierul a fost modificat sau este corupt"),
    "license_older": ("err", "Fișierul este mai vechi decât licența deja activată"),
    "license_terms": ("err", "Bifați acceptarea Termenilor și condițiilor și trimiteți din nou"),
    # Активация без файла (26.09): заявка на пробный со страницы активации;
    # коды — license.REQUEST_*. Отказ сервера страница дописывает его словами.
    "license_requested": ("ok", "Cererea a fost trimisă la DentPilot — programul se activează "
                                "singur imediat ce o aprobăm"),
    "license_request_refused": ("err", "DentPilot nu a primit cererea"),
    "license_request_offline": ("err", "Serverul DentPilot nu a răspuns — verificați conexiunea "
                                       "la internet și încercați din nou"),
    "license_request_declined": ("err", "Cererea de perioadă de probă nu mai este activă — "
                                        "scrieți-ne sau trimiteți o cerere nouă"),
    # Новый компьютер той же клиники: повтор заявки → код на e-mail клиники
    "license_request_code": ("ok", "Clinica este deja înregistrată la DentPilot — am trimis un cod "
                                   "de activare pe e-mailul clinicii"),
    "license_code_bad": ("err", "Codul nu este corect sau a expirat — verificați e-mailul sau "
                                "trimiteți din nou cererea pentru un cod nou"),
    # Автообновление (L13): ответ кнопки «Verifică acum» на странице лицензии;
    # коды — license.RENEW_CODES, по одному на исход запроса к серверу
    # Файл клинике не показывается (02.10): слова — про лицензию и срок
    "license_renewed": ("ok", "Licența a fost reînnoită de pe serverul DentPilot"),
    "license_renew_same": ("ok", "Nu există o licență mai nouă pe serverul DentPilot"),
    "license_renew_offline": ("err", "Serverul DentPilot nu a răspuns — verificați conexiunea "
                                     "la internet; programul încearcă din nou zilnic"),
    "license_renew_refused": ("err", "Serverul DentPilot nu a recunoscut licența acestei "
                                     "clinici — contactați DentPilot"),
    "license_renew_bad": ("err", "Răspunsul serverului DentPilot nu a putut fi verificat — "
                                 "contactați DentPilot"),
    "license_renew_none": ("err", "Licența activată nu are adresă de reînnoire — "
                                  "contactați DentPilot"),
    # E-mail клиники (27.10): ответы блока «Adresa de e-mail» на странице лицензии;
    # коды — license.EMAIL_*. Отказ сервера страница дописывает его словами.
    "license_email_sent": ("ok", "Am trimis un e-mail nou cu linkul și codul de confirmare — "
                                 "verificați și dosarul Spam"),
    "license_email_confirmed": ("ok", "Adresa de e-mail a clinicii este confirmată"),
    "license_email_changed": ("ok", "Adresa de e-mail a fost schimbată — am trimis pe ea linkul și "
                                    "codul de confirmare"),
    "license_email_refused": ("err", "DentPilot nu a acceptat cererea"),
    "license_email_offline": ("err", "Serverul DentPilot nu a răspuns — verificați conexiunea "
                                     "la internet și încercați din nou"),
    # Акт акцепта условий (29.10): ответ «Accept» баннера и страницы лицензии — license.TERMS_OK
    "license_terms_ok": ("ok", "Ați acceptat versiunea actualizată a Termenilor și condițiilor DentPilot — "
                               "actul este păstrat în folderul de date al clinicii și la DentPilot"),
    "ok": ("ok", "Programare adăugată"),
    "conflict": ("err", "Intervalul este deja ocupat la acest medic"),
    "dup": ("err", "Pacientul are deja o programare la această oră"),
    "past": ("err", "Ora aleasă a trecut deja — reîmprospătați lista orelor libere"),
    "ok_past": ("warn", "Programare adăugată — atenție: este pe o zi trecută. "
                        "Verificați data dacă nu ați vrut asta"),
    "bad": ("err", "Date invalide — verificați câmpurile"),
    "bad_name": ("err", "Lipsește numele pacientului"),
    "bad_phone": ("err", "Numărul de telefon pare incomplet — sunt necesare "
                         "minim 6 cifre (numerele străine sunt acceptate)"),
    "bad_bd": ("err", "Data nașterii nu este validă — verificați ziua, luna și "
                      "anul (nu poate fi în viitor)"),
    "bad_idnp": ("err", "IDNP trebuie să aibă exact 13 cifre — verificați "
                        "câmpul evidențiat"),
    "bad_off": ("err", "Medicul nu este activ (concediu sau arhivat) — "
                       "alegeți alt medic sau readuceți-l din concediu în Medici"),
    "bad_time": ("err", f"Ora de început se alege din {eng.START_STEP} în "
                        f"{eng.START_STEP} minute (ex. 10:00, 10:05, 10:10)"),
    "ok_note": ("ok", "Notiță adăugată — ora este blocată"),
    "ok_move": ("ok", "Programare mutată"),
    "ok_move_past": ("warn", "Programare mutată — atenție: este pe o zi trecută. "
                             "Verificați data dacă nu ați vrut asta"),
    # ⚠️ Оба отказа переноса говорят, ЧТО делать дальше. Перетаскивают с
    # открытого журнала, а он живёт с автообновлением: пока тянули, соседняя
    # вкладка могла и отменить визит, и завершить его.
    "mv_gone": ("err", "Programarea nu mai există — reîmprospătați pagina"),
    "mv_closed": ("err", "Se mută doar programările active — cea finalizată, "
                         "anulată sau neprezentată rămâne pe loc (redeschideți-o "
                         "dacă chiar trebuie mutată)"),
    # переход статуса, которого из текущего состояния нет (17.10): вкладка
    # смотрела на устаревшую карточку — соседняя уже отметила исход
    "bad_step": ("err", "Starea programării s-a schimbat între timp — "
                        "reîmprospătați pagina și alegeți din nou"),
    # ⚠️ Текст обязан сказать, ЧТО делать, а не только что случилось: иначе
    # регистратура прочтёт «добавлено» и пойдёт дальше, а визит останется в
    # чужой карточке.
    "ok_other": ("warn", "Programare adăugată — dar la fișa unui pacient care "
                         "există deja cu acest telefon și are alt nume. Dacă "
                         "este altă persoană (numărul familiei), deschideți "
                         "fișa și mutați programarea, sau adăugați pacientul "
                         "separat din Pacienți"),
    "ok_comment": ("ok", "Comentariu salvat"),
    # смена процедуры у стоящей записи (22.10, окно визита): отказы говорят,
    # что делать дальше, — как у переноса
    "ok_svc": ("ok", "Procedura a fost schimbată"),
    "svc_closed": ("err", "Procedura se schimbă doar la programările active — cea "
                          "finalizată, anulată sau neprezentată rămâne cum a fost "
                          "(redeschideți-o dacă chiar trebuie schimbată)"),
    "svc_doc": ("err", "Medicul acestei programări nu face procedura aleasă — "
                       "alegeți altă procedură sau mutați programarea la alt medic"),
    # прайс «Servicii și tarife» (20.11): строка только прайса — не тип записи агенды
    "svc_not_agenda": ("err", "Acest serviciu este doar în lista de prețuri pentru plan — "
                              "alegeți un tip de programare din agendă"),
    "svc_agenda_empty": ("err", "În agendă trebuie să rămână cel puțin un serviciu"),
    # длительность визита руками (10.11.2026, окно визита и окно записи)
    "ok_dur": ("ok", "Durata programării a fost schimbată"),
    "dur_closed": ("err", "Durata se schimbă doar la programările active — cea "
                          "finalizată, anulată sau neprezentată rămâne cum a fost "
                          "(redeschideți-o dacă chiar trebuie schimbată)"),
    "bad_dur": ("err", f"Durata se alege din {eng.DUR_STEP} în {eng.DUR_STEP} "
                       f"minute, cel mult {eng.DUR_MAX} de minute"),
    "ok_room": ("ok", "Cabinetul programării a fost schimbat"),
    "room_busy": ("warn", "Salvat — atenție: în acest cabinet are programare "
                          "și alt medic la aceeași oră"),
    "bad_room": ("err", "Medicul nu lucrează în cabinetul ales — alegeți unul "
                        "dintre cabinetele lui"),
    "room_closed": ("err", "Cabinetul se schimbă doar la programările active — cea "
                           "finalizată, anulată sau neprezentată rămâne cum a fost "
                           "(redeschideți-o dacă chiar trebuie schimbată)"),
    "bad_rooms": ("err", "Lista cabinetelor nu este validă — un medic poate avea "
                         "cel mult 3 cabinete, fiecare cu nume"),
    "ok_set": ("ok", "Setări salvate"),
    # «Rechemări» (29.10): отметка обзвона (`/api/recall/mark`) и визит с бумаги
    "ok_recall": ("ok", "Marcaj salvat"),
    "bad_recall": ("err", "Marcajul nu a putut fi salvat — verificați data și încercați din nou"),
    "recall_gone": ("err", "Pacientul nu mai este în lista de rechemări — "
                           "reîmprospătați pagina"),
    # кнопка «SMS» в строке «Rechemări» (30.10, В1 = А): отказы ДО сервера —
    # свои слова; код сервера едет его словами через `sms_denied` + text
    "ok_recall_sms": ("ok", "SMS trimis"),
    "recall_sms_dup": ("err", "SMS-ul pentru acest termen a fost deja trimis — "
                              "reîmprospătați pagina"),
    "recall_sms_off": ("err", "Butonul SMS din Rechemări este oprit — porniți-l în Setări › SMS"),
    "recall_sms_refused": ("err", "Pacientul a refuzat memento-urile SMS (bifa din fișă) — "
                                  "sunați sau scrieți"),
    "recall_sms_phone": ("err", "Numărul pacientului nu este un mobil din Moldova — sunați sau scrieți"),
    "recall_no_phone": ("err", "Completați telefonul clinicii în Setări › Clinica — "
                               "el intră în textul SMS-ului"),
    "recall_sms_quiet": ("err", f"SMS-urile se trimit între {sms_loop.plan.QUIET_END:02d}:00 și "
                                f"{sms_loop.plan.QUIET_START:02d}:00 — reveniți dimineața"),
    # галочка «Vizita a avut loc» в окне записи на прошедший день (В3 = А):
    # запись ложится сразу «finalizată» — история с бумаги, одним шагом
    "ok_past_done": ("ok", "Vizita a fost adăugată ca finalizată pe o zi trecută — "
                           "intră în istoric și în Rechemări"),
    # SMS-пакет (S6): Setări › SMS — ответы JSON API; отказ сервера едет его же
    # словами (`msg_json(text=…)`: словарь CODES облака — один на обе стороны)
    "ok_sms": ("ok", "Setări SMS salvate"),
    "bad_sms": ("err", "Setările SMS nu au putut fi citite"),
    "offer_ack": ("err", "Citiți condițiile mutării automate și apăsați „Am citit și accept”"),
    "sms_order_ok": ("ok", "Nota de plată este gata — detaliile sunt mai jos și pe e-mailul clinicii"),
    "sms_sender_ok": ("ok", "Cererea pentru numele expeditorului a fost trimisă — urmează cererea "
                            "semnată pentru operatori"),
    "sms_test_ok": ("ok", "SMS de test trimis"),
    "sms_offline": ("err", "Serverul DentPilot nu a răspuns — încercați mai târziu"),
    "sms_token": ("err", "Serverul nu a recunoscut licența programului — verificați licența"),
    "sms_denied": ("err", "Serverul a refuzat cererea"),
    "sms_unavailable": ("err", "Memento-urile SMS sunt disponibile doar în programul activat cu licență"),
    "ok_theme": ("ok", "Aspectul clinicii a fost salvat"),
    "bad_crypt": ("err", "Nu am putut pregăti criptarea — cheia nu a fost salvată. "
                         "Detalii în data\\dentpilot.log"),
    "crypt_on": ("warn", "Criptarea este deja activă. Pentru a o reface, opriți-o "
                         "mai întâi — altfel foaia tipărită nu ar mai deschide baza"),
    "ok_logo": ("ok", "Logo actualizat — apare la intrare și pe documentele tipărite"),
    "no_logo": ("ok", "Logo șters"),
    # ⚠️ Текст называет ПРИЧИНУ отказа: «logo invalid» отправило бы директора
    # искать ошибку в картинке, которая на вид открывается — а отказали ей за
    # формат (SVG) или за размер.
    "bad_logo": ("err", "Logo neacceptat — doar PNG sau JPEG, cel mult 2 MB. "
                        "SVG nu se acceptă din motive de securitate."),
    "upd_err": ("err", "Actualizarea a eșuat — vezi detalii în pagina de setări / log"),
    # Windows не дал прав на установку: окно отклонили или учётка без прав администратора.
    # Программа ничего не обходит и остаётся на стоящей версии — её номер, а не вчерашний.
    "upd_win": ("err", f"Windows nu a permis instalarea: este nevoie de drepturi de "
                       f"administrator Windows. Programul rămâne la versiunea {eng.APP_VERSION}."),
    # второй клик по «Actualizează acum», пока первый ещё качает (17.10)
    "upd_busy": ("warn", "Actualizarea este deja în curs — așteptați: programul se "
                         "închide și repornește singur"),
    # Вход (форма и JSON-дверь смены человека, B4.4): одни слова на обе двери.
    # Блокировка подбора на входе — тем же `lock_pin`, что у смены PIN: одно
    # состояние, одно слово.
    "login_bad": ("err", "PIN greșit"),
    "auth_broken": ("err", "Fișierul de acces e deteriorat — restaurați "
                           "data\\auth.json din copia de rezervă."),
    "ok_pin": ("ok", "PIN schimbat"),
    # ⚠️ границы НЕ называются: «4–6» пережило подъём потолка до 8 (08-13), а
    # с 17.10 минимум зависит от сети (`auth.pin_min`) — словарь импортом
    # заморозил бы старое. Диапазон показывает само поле формы.
    "bad_pin": ("err", "PIN-ul vechi e greșit sau cel nou nu are numărul de "
                       "cifre cerut (vezi câmpul) ori cele două nu coincid"),
    "lock_pin": ("warn", "Prea multe încercări greșite — așteptați câteva minute"),
    # Включение сети задержано учётками (17.10): список — на самой странице
    "lan_pins": ("err", f"Accesul din rețea nu se poate porni: unele PIN-uri au "
                        f"sub {PIN_MIN_LAN} cifre — setați-le unul nou (lista e pe "
                        f"această pagină)"),
    # ⚠️ dental.env не удалось ПРОЧИТАТЬ (придержан антивирусом/OneDrive или
    # сохранён в нечитаемой кодировке) — запись отменена, файл не тронут.
    "bad_env": ("err", "Nu am putut salva: fișierul dental.env nu a putut fi "
                       "citit (poate fi blocat de alt program). Închideți "
                       "programele care îl folosesc și încercați din nou; "
                       "detalii în data\\dentpilot.log"),
    "part_note": ("ok", "Pauza a fost salvată parțial — unele ore erau deja ocupate"),
    "bad_set": ("err", "Setări invalide — verificați câmpurile (nume/telefon, ore, minim un medic și un serviciu)"),
    "bad_ptpl": ("err", "Șablonul nu a fost salvat — are nevoie de un nume și de cel puțin o procedură; prețul se scrie cu cifre"),
    "dup_ptpl": ("err", "Există deja un șablon cu acest nume — alegeți alt nume"),
    "outside": ("err", "Vizita nu încape în programul clinicii (închidere sau pauză)"),
    # клиника открыта, но у ЭТОГО врача график уже кончился (work_from/work_to)
    "outside_doc": ("err", "Medicul nu lucrează la ora aleasă — verificați "
                           "programul lui în pagina Medici sau alegeți alt medic"),
    # ⚠️ <input type=date> отдаёт и «0012-08-15» — промах по сегменту года
    # выглядит законной ISO-датой, а период из неё выходит в 735 000 дней.
    # Текст обязан назвать ПОЛЕ, иначе директор ищет ошибку не там.
    "bad_period": ("err", "Perioada aleasă nu este validă — verificați anul în "
                          "câmpurile de date; intervalul poate fi de cel mult "
                          "un an și nu mai vechi de anul 2000"),
    "ok_card": ("ok", "Fișa pacientului a fost actualizată"),
    "ok_punte": ("ok", "Puntea a fost salvată"),
    "ok_punte_del": ("ok", "Puntea a fost ștearsă"),
    "bad_punte": ("err", "Puntea nu este validă — dinți învecinați de pe "
                         "aceeași arcadă, cu cel puțin un stâlp"),
    "dup_punte": ("err", "Un dinte face deja parte din altă punte — "
                         "ștergeți-o întâi pe aceea"),
    # запись пачкой одонтограммы (волна 2, 25.10): зуб изменился с тех пор,
    # как экран начал его править; `{n}` — номер, подставляет маршрут
    "odo_conflict": ("err", "Dintele {n} a fost modificat între timp pe alt calculator. "
                            "Nimic nu a fost salvat — verificați dintele și salvați din nou."),
    "ok_perio": ("ok", "Parodontograma a fost salvată"),
    # ⚠️ Записано ВСЁ и ничего не потеряно — правило `covers` не даёт стереть
    # чужое. Это предупреждение, а не отказ: осмотр под записывающим успело
    # поправить второе рабочее место, и он обязан об этом узнать.
    "ok_perio_merged": ("warn", "Parodontograma a fost salvată. Atenție: "
                                "între timp examenul a fost modificat și de "
                                "pe alt calculator — măsurătorile s-au "
                                "îmbinat, verificați-le"),
    "ok_perio_new": ("ok", "Examen parodontal nou — introduceți măsurătorile"),
    "ok_perio_del": ("ok", "Examenul gol a fost șters"),
    # ⛔ Осмотр с измерениями не удаляется никем: это медицинская запись, её
    # правят, а не заставляют исчезнуть (то же правило, что у дневника визита).
    "bad_perio_del": ("err", "Examenul are măsurători și nu se șterge — "
                             "corectați valorile în el"),
    "bad_perio": ("err", "Examenul parodontal nu a fost găsit"),
    # ⚠️ Архивация УБИРАЕТ пациента из списка, и общее «фиша обновлена» об этом
    # молчит: человек возвращается в список, никого там не находит и решает,
    # что запись пропала. Сообщение обязано назвать, где искать.
    "ok_arh": ("ok", "Pacient trecut în arhivă — nu mai apare în listă. "
                     "Îl găsiți prin filtrul de status «Arhivat» sau "
                     "căutându-l după nume"),
    "ok_unarh": ("ok", "Pacient scos din arhivă — apare din nou în listă"),
    "ok_pay": ("ok", "Plata a fost înregistrată"),
    "bad_pay": ("err", "Sumă sau metodă invalidă — verificați plata"),
    "pay_del": ("ok", "Plata a fost ștearsă — urma rămâne în istoricul fișei"),
    "bad_export": ("err", "Nu am putut pregăti arhiva cu datele pacientului — "
                          "verificați spațiul pe disc; detalii în data\\dentpilot.log"),
    "ok_del": ("ok", "Fișa pacientului a fost ștearsă definitiv"),
    "ok_anon": ("ok", "Datele de identitate au fost șterse — înregistrările "
                      "medicale rămân sub numărul fișei"),
    "bad_erase": ("err", "Pentru ștergere scrieți STERG în câmpul de confirmare"),
    "bad_bkp_pass": ("err", "Parola arhivei trebuie să aibă cel puțin 10 caractere"),
    # Внешняя копия по расписанию и восстановление (17.10, core/backup_loop,
    # core/restore): один код на страницу и на JSON, как у всех
    "ok_bkp_auto": ("ok", "Folderul copiei a fost salvat — prima copie în afara "
                          "calculatorului se face în câteva minute"),
    "ok_bkp_off": ("ok", "Copia în afara calculatorului a fost oprită — rămâne "
                         "copia zilnică de pe acest calculator"),
    # выключатель «Copie zilnică automată» (17.10 вечером, слово Олега)
    "ok_bkp_on": ("ok", "Copia zilnică automată este pornită"),
    "ok_bkp_stop": ("warn", "Copia zilnică automată este oprită — rămâne doar copia "
                            "făcută la pornirea programului"),
    "bad_bkp_folder": ("err", "Folderul nu există sau nu se poate scrie în el — alegeți un "
                              "folder de pe alt disc, de pe un stick USB sau din folderul "
                              "cloud al clinicii"),
    "bad_bkp_inside": ("err", "Folderul este în interiorul folderului cu date al programului "
                              "— o copie păstrată lângă original dispare împreună cu el"),
    "bad_bkp_unset": ("err", "Alegeți întâi folderul și parola copiei în afara "
                             "calculatorului"),
    "ok_bkp_run": ("ok", "Copia de rezervă externă a fost făcută"),
    # Нет папки вне компьютера (02.11, разбор коллеги): копии лежат на том же
    # диске, что и картотека, и умирают вместе с ним — молчать об этом нельзя.
    # Строка экранов копий (`backup_loop.line` → Stare sistem, Copie de
    # rezervă), НЕ баннер каркаса (Олег 02.11). Ссылку на настройку дописывает
    # Stare sistem, поэтому точки в конце нет.
    "bkp_no_offsite": ("warn", "Copiile de rezervă sunt doar pe acest calculator — dacă "
                               "discul se defectează, se pierd odată cu evidența. Alegeți "
                               "un folder pe alt disc, un stick USB sau folderul cloud al "
                               "clinicii"),
    "bad_bkp_auto": ("err", "Copia de rezervă externă nu s-a făcut"),
    "ok_rst_staged": ("ok", "Copia a fost verificată — confirmați restaurarea"),
    "bad_rst_pass": ("err", "Parola arhivei nu este corectă"),
    "bad_rst_file": ("err", "Fișierul nu este o copie de rezervă DentPilot sau este "
                            "deteriorat"),
    "bad_rst_src": ("err", "Fișierul nu a fost găsit — verificați calea"),
    "bad_rst_newer": ("err", "Copia provine dintr-o versiune mai nouă a programului — "
                             "actualizați programul, apoi restaurați"),
    "bad_rst_none": ("err", "Nu există o copie verificată — alegeți întâi copia"),
    "ok_rst_ordered": ("ok", "Restaurarea se face la următoarea pornire a programului"),
    "ok_rst_cancel": ("ok", "Restaurarea a fost anulată"),
    "bad_bkp": ("err", "Nu am putut crea arhiva de rezervă — verificați spațiul "
                       "pe disc; detalii în data\\dentpilot.log"),
    "bad_card": ("err", "Date invalide — verificați câmpurile fișei"),
    # ⚠️ Отказ подтверждается ТЕКСТОМ, поэтому и сообщение говорит, что делать
    # дальше с бумагой: без подписи запись по ст.13(5) неполна, а регистратура
    # об этом не знает — «refuz înregistrat» она прочла бы как «готово»
    "ok_refuz": ("ok", "Refuzul a fost consemnat în fișă — tipăriți acordul "
                       "informat și dați-l la semnat pacientului și medicului"),
    "bad_refuz": ("err", "Scrieți motivul refuzului și consecințele explicate "
                         "pacientului — legea cere ca acestea să fie "
                         "consemnate, nu doar bifat refuzul"),
    # ⛔ Удаление позиции, которую уже начали, закончили или от которой пациент
    # отказался, — стирание меддокументации. Текст обязан назвать выход
    "bad_pdel": ("err", "Se poate șterge doar o poziție neîncepută. Procedura "
                        "începută, finalizată sau refuzată rămâne în fișă — "
                        "închideți-o prin statut"),
    # Правка закрыта тем же порогом, что удаление: начатая позиция — медзапись.
    # Текст называет выход, иначе человек решит, что цену уже не исправить
    "bad_pedit": ("err", "Se poate modifica doar o procedură neîncepută. După "
                         "«Începe» procedura rămâne în fișă așa cum este — "
                         "adăugați una nouă"),
    "ok_pedit": ("ok", "Procedura din plan a fost modificată"),
    # набор из шаблона: сколько процедур и из какого шаблона — в летописи фиши
    "ok_ptpl_ins": ("ok", "Procedurile din șablon au fost adăugate în plan"),
    "ok_ptpl_new": ("ok", "Șablonul a fost salvat — îl găsiți în Setări › Șabloane"),
    # окно вставки стояло открытым, а шаблон правили или удалили с другого места
    "tpl_gone": ("err", "Șablonul nu mai există — a fost șters între timp. Alegeți alt șablon"),
    "tpl_changed": ("err", "Șablonul a fost modificat între timp — nimic nu s-a adăugat. "
                           "Deschideți din nou fereastra «Adaugă din șablon»"),
    # ⚠️ Удаляют то, чего в фише уже нет: чаще всего его сняли со второго
    # рабочего места, пока эта вкладка стояла открытой. Текст говорит, что
    # делать, как у mv_gone; фиша в ответ не едет (patients/api.py, `_GONE`).
    "alert_gone": ("err", "Atenționarea nu mai există — reîmprospătați pagina"),
    "plan_gone": ("err", "Poziția din plan nu mai există — reîmprospătați pagina"),
    "doc_gone": ("err", "Documentul nu mai există — reîmprospătați pagina"),
    "pay_gone": ("err", "Plata nu mai există — reîmprospătați pagina"),
    "new_pat": ("ok", "Pacient adăugat — completați fișa (dinți, plan, documente)"),
    # ⚠️ Сохранение НЕ отменяется — названо вслух (та же логика, что ok_other:
    # регистратуре нужна скорость, а молчаливый запрет читался бы как «программа
    # не работает»). Совет «номер второго — в notițe» опирается на то, что поиск
    # находит цифры и в заметках (_pl_match_q, 08-20).
    "ok_tel_dup": ("warn", "Fișa a fost salvată, dar acest număr de telefon "
                           "există deja la alt pacient. Dacă sunt persoane "
                           "diferite cu un telefon comun, treceți numărul în "
                           "notițele fișei, nu în câmpul Telefon"),
    "dup_pat": ("warn", "Există deja un pacient cu acest telefon — am deschis fișa lui. "
                        "Dacă este altă persoană (numărul familiei), adăugați-o cu alt "
                        "număr sau fără număr"),
    "bad_pat": ("err", "Lipsește numele pacientului"),
    "pi_old_xls": ("err", "Fișier Excel vechi (.xls) sau protejat cu parolă. Deschideți-l în "
                          "Excel și salvați-l ca „Registru de lucru Excel (.xlsx)”, fără parolă"),
    "pi_not_table": ("err", "Fișierul nu este un tabel .xlsx sau .csv — verificați ce "
                            "fișier ați ales"),
    "pi_too_big": ("err", "Fișierul este prea mare (peste 10 MB) — împărțiți-l în două"),
    "pi_rows": ("err", "Fișierul are peste 20 000 de rânduri — împărțiți-l în două"),
    "pi_empty": ("err", "Fișierul nu conține rânduri cu date"),
    "pi_opts": ("err", "Alegerea coloanelor nu a putut fi citită — reluați pasul"),
    "pi_no_name": ("err", "Alegeți coloana cu numele pacientului"),
    "pi_stale": ("warn", "Fișierul sau alegerea coloanelor s-au schimbat după verificare — "
                         "verificați din nou"),
    "pi_gone": ("err", "Importul nu mai există sau a fost anulat"),
    "pi_done": ("ok", "Import finalizat"),
    "pi_undone": ("ok", "Import anulat — fișele fără programări și fără date au fost șterse"),
    # демо с сайта (core/demo.py): экран спрятан шлюзом, а не правом
    "demo_off": ("err", "În versiunea demonstrativă această secțiune nu este disponibilă"),
    "no_access": ("err", "Secțiunea este rezervată directorului clinicii. "
                         "Dacă aveți nevoie de acces, cereți-i să vă schimbe rolul "
                         "în Setări › Utilizatori"),
    # Права врача (22.10): в журнале — только свои визиты. Отказ командам к
    # чужому визиту и записи к чужому врачу (403) и подсказка-состояние
    # учётки без врача (едет в модели экранов через `msg_view`).
    "other_doctor": ("err", "Programarea este la alt medic — în registru vedeți și "
                            "modificați doar programările dvs."),
    "no_doctor_link": ("warn", "Contul nu e legat de un medic, de aceea registrul este "
                               "gol. Directorul alege medicul în Setări › Utilizatori."),
    "ok_user": ("ok", "Utilizator salvat"),
    # ⚠️ без диапазона числами: минимум зависит от сети (`auth.pin_min`), а
    # словарь — импорт; числа показывает поле формы
    "bad_user": ("err", "Date invalide — verificați numele, rolul și parola "
                        "(numărul de cifre cerut e scris în câmp)"),
    "dup_user": ("err", "Parola este deja folosită de alt utilizator — alegeți alta. "
                        "Intrarea se face doar cu parola, deci ea trebuie să fie unică"),
    "last_dir": ("err", "Trebuie să rămână cel puțin un director — altfel nimeni nu mai "
                        "poate deschide Setările și nu are cine să dea drepturi înapoi"),
    "self_user": ("err", "Nu vă puteți șterge propriul cont — cereți altui director"),
    "uid_taken": ("err", "Există deja un utilizator cu acest id — contul lui a rămas neschimbat"),
    "ok_doc": ("ok", "Document încărcat — rămâne local, pe acest calculator"),
    "bad_doc": ("err", "Fișier gol sau prea mare (max 25 MB)"),
    # сканер (01.10): лист со сканера сразу в фишу, PDF-ом
    "ok_scan": ("ok", "Document scanat și salvat în fișă"),
    "scan_none": ("err", "Niciun scaner nu a fost găsit — verificați că este pornit și conectat la acest calculator"),
    "scan_err": ("err", "Scanarea nu a reușit — verificați foaia și scanerul, apoi încercați din nou"),
    "scan_empty": ("warn", "Nicio pagină scanată — apăsați mai întâi „Scanează”"),
    # подпись бланка на экране (09.11, modules/patients/sign.py): результат —
    # PDF в документах фиши; без Edge (демо, не Windows) — честный отказ
    "ok_sign": ("ok", "Document semnat și salvat în fișă (PDF)"),
    "bad_sign": ("err", "Semnătura lipsește sau nu poate fi citită — semnați din nou în câmp"),
    "bad_sign_name": ("err", "Scrieți numele reprezentantului legal"),
    "bad_sign_plan": ("err", "Planul de tratament nu are poziții active — nu este ce semna"),
    "bad_sign_anam": ("err", "Chestionarul nu este completat în fișă — completați-l, apoi semnați"),
    "pdf_none": ("err", "Pe acest calculator nu se poate crea PDF (lipsește Microsoft Edge) — "
                        "tipăriți foaia și încărcați-o semnată"),
    "pdf_err": ("err", "PDF-ul nu a putut fi creat — încercați din nou sau tipăriți foaia "
                       "și încărcați-o semnată"),
    "ok_med": ("ok", "Datele medicului au fost salvate"),
    "rooms_busy": ("err", "Cabinetul scos are programări viitoare, care s-ar suprapune în cabinetul "
                          "rămas — mutați-le întâi în alt cabinet sau la alt medic"),
    # Дорожка Control врача (галочка «Programări paralele»)
    "ok_par_on": ("ok", "Coloana Control a fost adăugată în dreapta coloanei medicului"),
    "ok_par_off": ("ok", "Coloana Control a fost scoasă"),
    "par_busy": ("err", "În coloana Control sunt programări viitoare — mutați-le întâi "
                        "în coloana principală sau la alt medic"),
    "ok_med_moved": ("warn", "Datele medicului au fost salvate — programările viitoare din cabinetul "
                             "scos au trecut în cabinetul rămas"),
    "bad_med": ("err", "Date invalide — verificați câmpurile medicului"),
    "new_med": ("ok", "Medic adăugat — completați fișa lui"),
    "dup_med": ("err", "Există deja un medic cu acest nume — numele trebuie să fie unic"),
    "ok_photo": ("ok", "Fotografia a fost salvată — rămâne local, pe acest calculator"),
    "bad_photo": ("err", "Doar JPEG / PNG / WebP, până la 5 MB"),
    "ok_svc_med": ("ok", "Serviciile medicului au fost actualizate"),
    "svc_empty": ("err", "Fiecare serviciu trebuie să rămână cu cel puțin un medic "
                         "ACTIV — altfel nu mai poate fi ales la programare. Bifați alt medic "
                         "(sau readuceți unul din concediu) înainte de a-l scoate pe acesta"),
    # ⚠️ Папка НЕ «программы»: пишем мы в папку данных, и она с переезда в
    # `Program Files` другая. Совет проверить права не на той папке — это
    # директор, который час чинит исправное место, пока clinic.json не
    # сохраняется. Путь показывает «Stare sistem», туда и отсылаем.
    "save_err": ("err", "Nu am putut scrie fișierul clinicii (clinic.json) — datele NU "
                        "au fost salvate. Verificați spațiul pe disc și drepturile la "
                        "folderul cu date (Setări › Stare sistem); detalii în "
                        "data\\dentpilot.log"),
    "arch_busy": ("err", "Medicul are programări viitoare — mutați-le la alt medic sau "
                         "alegeți «în concediu» în loc de arhivare"),
    "last_med": ("err", "Trebuie să rămână cel puțin un medic activ"),
    "ok_anam": ("ok", "Anamneza a fost salvată"),
    "bad_anam": ("err", "Anamneza nu a fost salvată — bifați ce se potrivește "
                        "sau completați cel puțin un câmp"),
    "bad_anam_none": ("err", "Anamneza nu a fost salvată — «Niciuna dintre afecțiunile "
                             "de mai sus» nu se bifează împreună cu o afecțiune din listă"),
    # прикус — графа «Ocluzia» 043/e (26.10)
    "ok_occl": ("ok", "Ocluzia a fost salvată"),
    "bad_occl": ("err", "Ocluzia nu a fost salvată — completați cel puțin un câmp"),
    "bad_occl_val": ("err", "Ocluzia nu a fost salvată — verificați câmpul marcat "
                            "(clasa Angle din listă, milimetrii ca număr: 3, 2,5, -1)"),
    "ok_visit": ("ok", "Consultația a fost salvată"),
    "bad_visit": ("err", "Consultația nu a fost salvată — completați cel puțin "
                         "un câmp"),
    "bad_vst": ("err", "Vizita anulată sau neprezentată nu poate avea "
                       "consultație — schimbați mai întâi statusul vizitei"),
    # Экран раздвоения (P2). ⛔ Три остановки звучат ПО-РАЗНОМУ намеренно:
    # «PIN не ставили» и «файл повреждён» ведут человека в разные стороны,
    # и показать второе как первое — тот же тупик, что чинили в
    # восстановлении. ⚠️ Успех говорит, что данные ЕЩЁ НЕ перенесены:
    # «готово» без содержания оставило бы человека думать, что переезд
    # состоялся, — а Copy-only это следующий шаг, которого пока нет.
    "mig_ok": ("ok", "Fișa veche este confirmată. Datele NU au fost încă "
                     "mutate — transferul este pasul următor; până atunci "
                     "programul lucrează mai departe în fișa curentă"),
    "mig_kept": ("ok", "Alegerea este înregistrată: rămâneți cu fișa "
                       "curentă. Cealaltă fișă nu a fost ștearsă și nu a "
                       "fost modificată"),
    "mig_bad": ("err", "PIN greșit pentru fișa aleasă"),
    "mig_lock": ("err", "Prea multe încercări — așteptați înainte de a "
                        "reîncerca"),
    "mig_noauth": ("err", "Fișa aleasă nu are PIN — nu avem cu ce confirma "
                          "că vă aparține, deci transferul nu începe"),
    "mig_broken": ("err", "Fișierul de acces al fișei alese este deteriorat "
                          "și nu poate fi citit — transferul nu începe"),
    "mig_nousers": ("err", "În fișa aleasă nu există niciun cont — nu avem "
                           "cu ce confirma, deci transferul nu începe"),
    # lan-guard (02.11): сеть клиники
    # Вход из сети — только с выбором человека: без него PIN сверялся бы со
    # ВСЕМИ учётками (`auth.verify_pin`, `entry.try_login`)
    "login_pick": ("warn", "Alegeți-vă numele din listă și introduceți PIN-ul"),
    # Опасное действие директора из сети (`auth.LOCAL_ONLY`): отказ маршрута и
    # подсказка-состояние экрана вместо его кнопок (`msg_view`)
    "only_local": ("warn", "Această acțiune se face doar pe calculatorul principal "
                          "al clinicii — cel pe care este instalat programul"),
    # ---- заказы лаунчеру (02.11, `core/orders.py`) ----
    # Баннер директору и летопись после старта: что лаунчер исполнил или
    # отверг. Строку дополняет `orders.event_text` (что, почему, когда);
    # потолок летописи 200 знаков. Говорят, ЧТО случилось, а не про взлом:
    # штатное восстановление — не тревога.
    "ord_decrypted": ("warn", "Criptarea evidenței a fost oprită la pornirea programului"),
    "ord_restored": ("warn", "Baza de date a fost restaurată din copie la pornirea programului"),
    "ord_rejected": ("err", "O comandă nesemnată de acest cont Windows a fost respinsă "
                            "la pornire"),
    "ord_repeat": ("err", "Nimic nu a fost șters. Dacă ați cerut-o dvs., repetați "
                          "comanda din Setări"),
    # «Registre» (10.11): санитарные регистры 257/e, 502/e, 501/e
    "ok_san_start": ("ok", "Ciclul a pornit — ora începutului este scrisă în registru"),
    "ok_san_finish": ("ok", "Ciclul este încheiat și scris în registru"),
    "ok_san_bio": ("ok", "Rezultatul testului biologic este scris în registru"),
    "ok_san_clean": ("ok", "Curățenia generală este scrisă în registru"),
    "ok_san_sup": ("ok", "Verificarea este semnată"),
    "ok_san_uv_on": ("ok", "Lampa este pornită — ora conectării este scrisă"),
    "ok_san_uv_off": ("ok", "Lampa este oprită — durata și orele rămase sunt scrise"),
    "ok_san_fix": ("ok", "Corectarea este scrisă ca înregistrare nouă; cea veche rămâne tăiată"),
    "ok_san_del": ("ok", "Înregistrarea este ștearsă din registru"),
    "ok_san_item": ("ok", "Lista este salvată"),
    "ok_san_lamp_new": ("ok", "Lampa nouă: data schimbării este scrisă, orele se numără de la zero"),
    "bad_san": ("err", "Completați câmpul marcat"),
    "san_why": ("err", "Scrieți motivul corectării"),
    # Вкладка «Google Calendar» (modules/schedule/gcal.py)
    "gc_loaded": ("ok", "Fișierul a fost citit — evenimentele sunt în listă"),
    "gc_no_file": ("err", "Alegeți fișierul exportat din Google Calendar"),
    "gc_not_calendar": ("err", "Acesta nu este un fișier de calendar — exportați calendarul din "
                               "Google Calendar și încărcați fișierul .ics sau arhiva .zip"),
    "gc_not_utf8": ("err", "Fișierul nu poate fi citit: textul nu este în UTF-8 — exportați "
                           "calendarul din nou din Google Calendar"),
    "gc_too_big": ("err", "Fișierul este prea mare — limita este 20 MB"),
    "gc_too_many": ("err", "Fișierul are prea multe evenimente pentru a fi citit"),
    "gc_bad_zip": ("err", "Arhiva .zip este deteriorată — descărcați-o din nou din Google Calendar"),
    "gc_zip_empty": ("err", "În arhivă nu este niciun calendar"),
    "gc_gone": ("err", "Evenimentul nu mai este în listă — reîncărcați pagina"),
    "gc_moved": ("err", "Evenimentul este deja mutat în jurnal"),
    "gc_patient": ("err", "Fișa aleasă nu mai există — alegeți alt pacient"),
    # окно записи журнала с выбранной фишей (`schedule/routes._book_pick`)
    "pick_gone": ("err", "Fișa aleasă nu mai există — alegeți alt pacient"),
    "gc_appt": ("err", "Programarea aleasă nu mai există în jurnal"),
    "gc_no_text": ("err", "Textul evenimentului a fost șters la termen — nu mai poate fi readus în listă"),
    "gc_skipped": ("ok", "Evenimentul nu va fi mutat — îl găsiți la „Omise”"),
    "gc_back": ("ok", "Evenimentul este din nou în listă"),
    "gc_linked": ("ok", "Evenimentul este legat de programarea din jurnal"),
    "gc_set": ("ok", "Salvat"),
    "gc_cleared": ("ok", "Evenimentele din Google Calendar au fost șterse din program"),
    "gc_bad": ("err", "Date invalide"),
    # Связь вкладки с аккаунтом Google (modules/schedule/gcal_link.py): состояние блока
    "gc_g_plus": ("warn", "Conectarea la contul Google face parte din DentPilot Plus"),
    "gc_g_plus_off": ("warn", "Legătura cu contul Google este oprită: face parte din DentPilot Plus"),
    "gc_g_readonly": ("warn", "Legătura cu contul Google este oprită cât programul este în regim de citire"),
    "gc_g_paused": ("warn", "Verificarea calendarului Google este oprită după „Șterge tot din Google”"),
    "gc_g_dead": ("err", "Google nu mai acceptă conectarea: accesul a fost retras sau a expirat"),
    "gc_g_elsewhere": ("err", "Conectarea a fost făcută pe alt calculator sau în alt cont Windows"),
    "gc_g_no_scope": ("err", "Google nu a dat dreptul de a citi evenimentele"),
    "gc_g_not_found": ("err", "Calendarul ales nu mai este în contul Google"),
    # исход проверки календаря
    "gc_g_checked": ("ok", "Calendarul Google a fost verificat"),
    "gc_g_offline": ("warn", "Google nu a răspuns — programul încearcă din nou la următoarea verificare"),
    "gc_g_rate": ("warn", "Google a cerut o pauză — programul încearcă din nou mai târziu"),
    "gc_g_too_many": ("err", "Calendarul are prea multe evenimente pentru a fi citit"),
    "gc_g_admin": ("err", "Administratorul Google Workspace al clinicii a închis accesul aplicațiilor "
                          "la Google Calendar — cereți-i să permită DentPilot"),
    "gc_g_client": ("err", "Google nu recunoaște această versiune a programului — scrieți-ne"),
    "gc_g_failed": ("err", "Google a refuzat cererea — încercați din nou; dacă se repetă, scrieți-ne"),
    # команды блока
    "gc_g_url": ("ok", "Pagina Google se deschide în browser — după conectare întoarceți-vă aici"),
    "gc_g_cancel": ("ok", "Conectarea a fost oprită — contul Google nu este conectat"),
    "gc_g_calendar": ("ok", "Calendarul este ales — evenimentele lui sunt în listă"),
    "gc_g_off": ("ok", "Contul Google este deconectat — accesul programului este retras"),
    "gc_g_off_local": ("warn", "Contul Google este deconectat în program; Google nu a confirmat "
                               "retragerea accesului — o puteți face și din setările contului Google"),
    "gc_g_none": ("err", "Conectarea la contul Google nu este disponibilă în acest program"),
    "gc_g_gone": ("err", "Contul Google nu este conectat"),
    "gc_g_choose": ("err", "Alegeți mai întâi calendarul"),
    "gc_g_bad": ("err", "Alegeți un calendar din listă"),
    "gc_cleared_paused": ("ok", "Evenimentele din Google Calendar au fost șterse din program; verificarea "
                                "calendarului Google este oprită. „Verifică acum” o reia, iar evenimentele "
                                "care sunt încă în Google revin în listă"),
    # перенос в журнал пачкой и автоматом (modules/schedule/gcal_auto.py)
    "gc_a_moved": ("ok", "Evenimentele au fost mutate în jurnal"),
    "gc_a_none": ("warn", "Niciun eveniment nu s-a mutat — ora sau fișa nu se mai potrivesc"),
    "gc_a_stale": ("err", "Lista s-a schimbat între timp — verificați din nou ce se mută"),
    "gc_a_auto_on": ("ok", "Mutarea automată este pornită — evenimentele noi cu medic ajung singure în jurnal"),
    "gc_a_auto_off": ("ok", "Mutarea automată este oprită"),
    "gc_a_auto_no": ("err", "Mutarea automată pornește doar cu contul Google conectat și verificarea în lucru"),
    "gc_a_undone": ("ok", "Mutarea a fost anulată"),
    "gc_a_undo_gone": ("err", "Această mutare nu mai poate fi anulată"),
    "gc_a_sms_on": ("ok", "Programările mutate din Google vor primi SMS de reamintire"),
    "gc_a_sms_off": ("ok", "Pentru programările mutate din Google nu se trimit SMS"),
    "gc_a_kept": ("ok", "Programarea rămâne cum este în jurnal"),
    "gc_a_followed": ("ok", "Programarea a fost mutată ca în Google"),
    "gc_a_cancelled": ("ok", "Programarea a fost anulată"),
    "gc_a_touched": ("err", "Programarea a fost schimbată în DentPilot — o puteți doar lăsa cum este"),
    "gc_a_nochange": ("err", "Evenimentul nu s-a schimbat în Google — reîncărcați pagina"),
    # страница возврата из Google (браузер Windows, не окно программы)
    "gc_g_back_ok": ("ok", "Contul Google este conectat. Întoarceți-vă în fereastra DentPilot."),
    "gc_g_back_again": ("ok", "Contul Google este deja conectat. Puteți închide această pagină."),
    "gc_g_back_state": ("err", "Linkul de conectare nu mai este valabil — apăsați din nou „Conectează "
                               "contul Google” în DentPilot"),
    "gc_g_back_denied": ("warn", "Conectarea a fost anulată în Google — contul nu este conectat"),
    "gc_g_back_failed": ("err", "Google nu a finalizat conectarea — încercați din nou din DentPilot"),
    "gc_g_back_right": ("err", "Contul de utilizator DentPilot nu are dreptul de a conecta calendarul"),
    "gc_g_back_local": ("err", "Conectarea se termină doar pe calculatorul pe care rulează DentPilot"),
    # Календарь врача в его Google (modules/doctors/gcal_doctor.py): состояние блока
    "gd_premium": ("warn", "Calendarul medicului în Google face parte din DentPilot Premium"),
    "gd_paused": ("warn", "Actualizarea calendarului este oprită — face parte din DentPilot Premium"),
    "gd_readonly": ("warn", "Actualizarea calendarului este oprită cât programul este în regim de citire"),
    "gd_dead": ("err", "Legătura cu Google trebuie refăcută"),
    "gd_elsewhere": ("err", "Medicul a fost conectat pe alt calculator"),
    "gd_no_scope": ("err", "Legătura cu Google trebuie refăcută"),
    "gd_cal_gone": ("err", "Legătura cu Google trebuie refăcută"),
    "gd_foreign": ("err", "Calendarul medicului este actualizat de alt calculator DentPilot"),
    "gd_archived_wait": ("warn", "Medicul este arhivat — calendarul lui se șterge din Google la următoarea "
                                 "sincronizare"),
    # исход прохода сверки и «Sincronizează acum»
    "gd_checked": ("ok", "Calendarul medicului este actualizat"),
    "gd_sync_failed": ("warn", "Ultima actualizare nu a reușit"),
    "gd_check_late": ("warn", "Sincronizarea continuă în fundal — rezultatul apare aici în câteva minute"),
    "gd_offline": ("warn", "Google nu a răspuns — programul încearcă din nou la următoarea sincronizare"),
    "gd_failed": ("err", "Google a refuzat actualizarea calendarului medicului"),
    "gd_admin": ("err", "Administratorul Google Workspace a închis accesul aplicațiilor la Google Calendar — "
                        "cereți-i să permită DentPilot"),
    # команды блока
    "gd_url": ("ok", "Pagina Google se deschide în browser — medicul intră cu contul său, apoi întoarceți-vă "
                     "aici"),
    "gd_cancel": ("ok", "Conectarea a fost oprită — calendarul medicului nu este conectat"),
    "gd_off": ("ok", "Calendarul medicului a fost șters din Google — legătura este închisă"),
    "gd_off_local": ("warn", "Legătura este închisă în program; calendarul din Google nu s-a putut șterge — "
                             "medicul îl poate șterge din Google Calendar"),
    "gd_off_later": ("err", "Google nu a răspuns: calendarul nu s-a șters, iar legătura rămâne. Încercați din "
                            "nou — a doua apăsare închide legătura doar în program"),
    "gd_off_fail": ("err", "Legătura nu s-a putut închide — încercați din nou"),
    "gd_none": ("err", "Calendarele medicilor în Google nu sunt disponibile în acest program"),
    "gd_gone": ("err", "Calendarul medicului nu este conectat"),
    "gd_on": ("err", "Medicul este deja conectat — pentru alt cont Google apăsați întâi „Deconectează”"),
    "gd_archived": ("err", "Medicul este arhivat — calendarul lui nu se conectează"),
    "gd_level_ok": ("ok", "Nivelul s-a schimbat: calendarele medicilor se rescriu singure, în cel mult 5 minute"),
    "gd_level_same": ("ok", "Salvat"),
    "gd_level_bad": ("err", "Alegeți una dintre variante"),
    "gd_level_ack": ("err", "Bifați „Am înțeles”: evenimentele vor arăta date ale pacientului"),
    # страница возврата врача из Google (браузер Windows, не окно программы)
    "gd_back_ok": ("ok", "Calendarul medicului este conectat. Întoarceți-vă în fereastra DentPilot."),
    "gd_back_again": ("ok", "Calendarul medicului este deja conectat. Puteți închide această pagină."),
    "gd_back_state": ("err", "Linkul de conectare nu mai este valabil — apăsați din nou „Conectează” în fișa "
                             "medicului"),
    "gd_back_denied": ("warn", "Conectarea a fost anulată în Google — calendarul medicului nu este conectat"),
    "gd_back_offline": ("err", "Google nu a răspuns — încercați din nou din DentPilot peste câteva minute"),
    "gd_back_no_scope": ("err", "Google nu a dat dreptul de a face calendarul medicului — conectați din nou și "
                                "lăsați bifată permisiunea"),
    "gd_back_right": ("err", "Contul de utilizator DentPilot nu are dreptul de a conecta calendarul medicului"),
    "gd_back_gone": ("err", "Medicul nu mai este în listă sau este arhivat — calendarul nu s-a conectat"),
    "san_busy": ("err", "Sterilizatorul are deja un ciclu în curs — încheiați-l mai întâi"),
    "san_uv_on": ("err", "Lampa este deja pornită"),
    "san_uv_people": ("err", "Lampa nu este ecranată — nu se pornește în prezența persoanelor"),
    "san_closed": ("err", "Înregistrarea este deja încheiată — reîncărcați pagina"),
    "san_open": ("err", "Înregistrarea este încă în curs — încheiați-o, apoi corectați"),
    "san_fixed": ("err", "Înregistrarea a fost deja corectată — corectați înregistrarea nouă"),
    "san_self_check": ("err", "Cine a făcut curățenia nu o poate verifica — alegeți altă persoană"),
    "san_who": ("err", "Alegeți persoana — numele, prenumele"),
    "san_gone": ("err", "Înregistrarea nu mai există — reîncărcați pagina"),
    # Заказы в зуботехническую лабораторию (core/lab.py)
    "ok_lab_new": ("ok", "Comanda este trimisă la laborator"),
    "ok_lab_save": ("ok", "Comanda este salvată"),
    "ok_lab_step": ("ok", "Pasul este scris în istoricul comenzii"),
    "ok_lab_etapa": ("ok", "Lucrarea pleacă la laborator pentru etapa următoare"),
    "ok_lab_refacere": ("ok", "Lucrarea pleacă la refacere — motivul este scris în istoric"),
    "ok_lab_undo": ("ok", "Ultimul pas este anulat; rămâne vizibil în istoric"),
    "ok_lab_cancel": ("ok", "Comanda este anulată; numărul ei rămâne în evidență"),
    "ok_lab_item": ("ok", "Laboratorul este salvat"),
    "ok_lab_del": ("ok", "Laboratorul este șters din listă"),
    "ok_lab_prefs": ("ok", "Setările laboratorului sunt salvate"),
    "lab_bad": ("err", "Completați corect câmpul marcat"),
    "lab_need_lab": ("err", "Alegeți laboratorul sau scrieți numele lui"),
    "lab_dup": ("err", "Un laborator cu acest nume există deja"),
    "lab_gone": ("err", "Comanda nu mai există — reîncărcați pagina"),
    "lab_lab_gone": ("err", "Laboratorul nu mai există — reîncărcați pagina"),
    "lab_patient_gone": ("err", "Fișa pacientului nu mai există"),
    "lab_step": ("err", "Pasul nu se potrivește cu starea comenzii — reîncărcați pagina"),
    "lab_closed": ("err", "Comanda este închisă (finalizată sau anulată) și nu se mai modifică"),
    "lab_no_undo": ("err", "Nu este niciun pas de anulat"),
    "lab_has_orders": ("err", "Laboratorul are comenzi și nu se poate șterge — dezactivați-l"),
    # Склад материалов (core/stock.py, core/stock_import.py)
    "ok_stock_item": ("ok", "Materialul este salvat"),
    "ok_stock_item_del": ("ok", "Materialul este șters din catalog"),
    "ok_stock_supplier": ("ok", "Furnizorul este salvat"),
    "ok_stock_supplier_del": ("ok", "Furnizorul este șters din listă"),
    "ok_stock_out": ("ok", "Scos din stoc"),
    "ok_stock_open": ("ok", "Pachet deschis — scos din stoc"),
    "ok_stock_undo": ("ok", "Mișcarea este anulată; rămâne vizibilă în jurnal"),
    "ok_stock_doc": ("ok", "Ciorna este salvată — stocul nu s-a schimbat încă"),
    "ok_stock_doc_del": ("ok", "Ciorna este ștearsă"),
    "ok_stock_invoice": ("ok", "Factura este înregistrată — materialele au intrat în stoc"),
    "ok_stock_inventory": ("ok", "Inventarierea este aplicată — diferențele sunt scrise în jurnal"),
    "ok_stock_sums": ("ok", "Sumele facturii sunt completate"),
    "ok_stock_storno": ("ok", "Factura este anulată — mișcările inverse sunt scrise în jurnal"),
    "ok_stock_order": ("ok", "Marcat „Comandat”"),
    "ok_stock_unorder": ("ok", "Marcajul „Comandat” este scos"),
    "ok_stock_prefs": ("ok", "Setările stocului sunt salvate"),
    "ok_stock_import": ("ok", "Importul este gata"),
    "ok_stock_import_undo": ("ok", "Importul este anulat"),
    "stock_bad": ("err", "Completați corect câmpul marcat"),
    "stock_dup": ("err", "Există deja cu acest nume"),
    "stock_item_gone": ("err", "Materialul nu mai există — reîncărcați pagina"),
    "stock_supplier_gone": ("err", "Furnizorul nu mai există — reîncărcați pagina"),
    "stock_doc_gone": ("err", "Documentul nu mai există — reîncărcați pagina"),
    "stock_move_gone": ("err", "Mișcarea nu mai există — reîncărcați pagina"),
    "stock_patient_gone": ("err", "Fișa pacientului nu mai există"),
    "stock_item_off": ("err", "Materialul este scos din uz — reactivați-l mai întâi"),
    "stock_unit_locked": ("err", "Unitatea nu se schimbă: materialul are deja mișcări în această unitate"),
    "stock_has_moves": ("err", "Materialul are mișcări și nu se poate șterge — marcați-l „Scos din uz”"),
    "stock_supplier_used": ("err", "Furnizorul are materiale sau facturi și nu se poate șterge — dezactivați-l"),
    "stock_no_undo": ("err", "Această mișcare nu se poate anula — corectați prin inventariere"),
    "stock_doc_closed": ("err", "Documentul este deja înregistrat și nu se mai modifică"),
    "stock_inv_after": ("err", "După factură a fost o inventariere — corectați prin inventariere, nu prin anulare"),
    "stock_empty": ("err", "Nu este niciun rând cu cantitate"),
    "stock_import_dup": ("err", "Acest fișier este deja importat — anulați importul vechi, dacă trebuie refăcut"),
    "stock_import_stale": ("err", "Fișierul sau coloanele s-au schimbat — verificați din nou"),
    "stock_import_cols": ("err", "Alegeți coloanele cu denumirea și unitatea"),
    "stock_import_empty": ("err", "În fișier nu este niciun rând de importat"),
    "stock_import_used": ("err", "Materialele importului au deja alte mișcări — corectați prin inventariere"),
    "stock_import_opts": ("err", "Setările importului nu se citesc — reîncărcați pagina"),
    "stock_old_xls": ("err", "Fișierul .xls vechi nu se citește — salvați-l din Excel ca .xlsx"),
    "stock_not_table": ("err", "Fișierul nu este un tabel .xlsx sau .csv"),
    "stock_too_big": ("err", "Fișierul este prea mare"),
    "stock_rows": ("err", "Prea multe rânduri — maximum 2000 de materiale într-un import"),
    "stock_file_empty": ("err", "Fișierul este gol"),
    # «Servicii și tarife» (20.11, core/tarife.py)
    "ok_tarife": ("ok", "Lista de prețuri este salvată"),
    "ok_tarife_import": ("ok", "Lista de prețuri este actualizată din fișier"),
    "bad_tarif": ("err", "Verificați câmpul marcat — denumirea este obligatorie, "
                         f"iar textele au cel mult {_tarife.NAME_MAX} de caractere"),
    "dup_tarif": ("err", "Există deja un serviciu sau o categorie cu această denumire"),
    "tarif_gone": ("err", "Lista de prețuri s-a schimbat între timp — reîncărcați pagina"),
    "tarife_full": ("err", "Lista de prețuri are prea multe rânduri sau categorii"),
    "tarife_import_cols": ("err", "În fișier nu se găsește coloana „Denumire”"),
    "tarife_import_stale": ("err", "Lista de prețuri s-a schimbat după verificare — verificați din nou"),
    "tarife_import_empty": ("err", "Fișierul nu aduce nimic nou în lista de prețuri"),
    "tarife_rows": ("err", f"Prea multe rânduri — maximum {_tarife.SERVICES_MAX} de servicii "
                           "într-un fișier"),
    # Склад, ступень 2: техкарта и списание по позиции плана (core/stock_tc.py)
    "ok_stock_tc": ("ok", "Fișa tehnologică a serviciului este salvată"),
    "ok_stock_tc_replace": ("ok", "Materialul este înlocuit în toate serviciile"),
    "ok_stock_tc_consume": ("ok", "Materialele poziției sunt scoase din stoc"),
    "ok_stock_tc_skip": ("ok", "Poziția este închisă fără materiale"),
    "ok_stock_tc_undo": ("ok", "Materialele poziției s-au întors în stoc"),
    "ok_stock_tc_auto": ("ok", "Poziția este finalizată — materialele din fișa tehnologică sunt scoase din stoc"),
    "ok_stock_tc_back": ("ok", "Poziția este redeschisă — materialele ei s-au întors în stoc"),
    "ok_stock_tc_pending": ("ok", "Poziția este finalizată — confirmați materialele folosite"),
    "stock_service_gone": ("err", "Serviciul nu mai este în lista de prețuri — reîncărcați pagina"),
    "stock_plan_gone": ("err", "Poziția din plan nu mai există — reîncărcați pagina"),
    "stock_tc_unit": ("err", "Materialele au unități diferite — înlocuirea ar schimba cantitățile"),
    "stock_tc_done": ("err", "Materialele acestei poziții sunt deja scoase din stoc"),
    "stock_tc_open": ("err", "Poziția nu este finalizată — materialele se confirmă după „Finalizează”"),
    # Окно визита: следующий визит после завершённого и текст для WhatsApp
    # (schedule/next_visit.py, core/wa_text.py)
    "next_off": ("warn", "Medicul acestei vizite nu mai primește programări — pentru vizita următoare "
                         "folosiți „Programare nouă” și alegeți alt medic."),
    "next_closed": ("err", "Vizita următoare se propune doar după o vizită finalizată, cu pacient"),
    "wa_no_address": ("warn", "Mesajul pleacă fără adresa clinicii — nu este completată. "
                              "Directorul o adaugă în Setări › Clinica."),
    "wa_closed": ("err", "Mesajul se copiază doar pentru o programare viitoare, cu pacient"),
    # «Vrea mai devreme» и места, которые освободились (core/waitlist.py,
    # modules/schedule/waitlist.py). Отказы «Mută» встают в строку человека на место
    # «acum: …» — поэтому короткие, до 32 знаков
    "wl_not": ("err", "Bifa se pune doar la o programare viitoare, cu pacient"),
    "wl_closed": ("err", "Locul nu mai este liber"),
    "wl_past": ("err", "Ora locului a trecut"),
    "wl_taken": ("err", "Locul a fost ocupat"),
    "wl_fit": ("err", "Vizita nu încape în loc"),
    "wl_dup": ("err", "Are altă programare atunci"),
    "wl_gone": ("err", "Programarea s-a schimbat"),
    "wl_before": ("err", "Are altă vizită înainte"),
    "wl_ok": ("ok", "Locul este liber"),
    "ok_wl_move": ("ok", "Programarea a fost mutată pe locul eliberat"),
    "ok_wl_drop": ("ok", "Locul nu mai apare la recepție"),
    "wl_sent": ("err", "SMS-urile pentru acest loc au plecat deja"),
    "wl_no_sms": ("err", "SMS-urile pentru locuri nu sunt pornite"),
    "ok_wl_send": ("ok", "SMS-urile pentru loc pleacă fără pauză"),
    # слово окна визита, когда галочка больше не действует
    "earlier_done": ("warn", "Vrea mai devreme: nu mai este valabil — vizita s-a încheiat."),
    "earlier_noshow": ("warn", "Vrea mai devreme: nu mai este valabil — pacientul nu a venit."),
    "earlier_cancelled": ("warn", "Vrea mai devreme: în pauză cât vizita este anulată — revine dacă o redeschideți."),
}


def msg_banner(msg: str) -> str:
    """Ответ на действие (?msg=… из 303) — плавающей плашкой поверх окна.

    Жалоба клиники (08-14): форма записи стоит ВНИЗУ страницы, редирект
    открывает её заново с нулевой прокруткой, и баннер в потоке оставался за
    кадром — регистратура прочла «ничего не произошло» там, где журнал ответил
    «интервал занят». Плашка позиционируется фиксированно (panel.css,
    .toastbox), поэтому видна с любой прокрутки. Разметку кладёт в модель
    оболочки `shell_model` (`frame.msg`); крестик, автозакрытие успеха и
    уборку msg из адреса делает React-оболочка.

    ⭐ Единственное место, где код из MSG_BANNER становится разметкой (держит
    test_structure): модуль, собравший баннер сам, вернул бы сообщение в поток
    — и на коротких страницах разработчика это невидимо. Баннеры-СОСТОЯНИЯ
    («Zi liberă», шаблонные данные, сигнализация auth.json) остаются в потоке
    намеренно: они описывают страницу, а не отвечают на действие, и висеть
    поверх расписания весь день им нельзя.
    """
    if msg not in MSG_BANNER:
        return ""
    cls, text = MSG_BANNER[msg]
    # err — role=alert: экранный диктор объявляет отказ сразу, остальное — status
    role = "alert" if cls == "err" else "status"
    return (f"<div class='toastbox' id='dp_toast' data-kind='{cls}' role='{role}'>"
            f"<div class='banner {cls}'>{text}"
            f"<button class='t-x' type='button' aria-label='Închide'>"
            f"{_ic('close')}</button></div></div>")


def msg_state(msg: str) -> str:
    """Ответ на действие СТРОКОЙ СОСТОЯНИЯ — для страницы со своей вёрсткой
    (`standalone()`: раздвоение картотеки, шаг 6 снятия старого интерфейса),
    где нет стилей плавающей плашки (panel.css).
    Вид `.state.ok/.warn/.err` страница описывает в своём `<style>`.

    ⭐ Тот же словарь и то же место, что у `msg_banner` и `msg_json`: ответ на
    действие строит только этот файл (держит test_structure). Неизвестный код
    молчит, а не печатает себя."""
    if msg not in MSG_BANNER:
        return ""
    tone, text = MSG_BANNER[msg]
    role = "alert" if tone == "err" else "status"
    return f"<div class='state {tone}' role='{role}'>{html.escape(text)}</div>"


def msg_text(code: str) -> str:
    """Слова кода — для страницы СО СВОЕЙ вёрсткой, которая печатает их в свой
    узел (экран входа: `<div class='err'>`). Тот же словарь, что у трёх
    конвертов выше: страница, повторившая «PIN greșit» литералом, стала бы
    вторым владельцем слова — ровно то, чего держится `test_structure`.
    Неизвестный код — пустая строка, как у `msg_json`."""
    return MSG_BANNER.get(code, ("", ""))[1]


def msg_view(code: str) -> dict:
    """Код словами и тоном — подсказка-СОСТОЯНИЕ внутри модели экрана
    (`notice` дня, панели, недели и кресла: «contul nu e legat de un medic»,
    22.10). Тот же словарь, что у `msg_json` и `msg_text`: клиент печатает
    `text` и красит по `tone`, переводить код сам не имеет права."""
    tone, text = MSG_BANNER.get(code, ("", ""))
    return {"code": code, "tone": tone, "text": text}


def msg_json(ok: bool, code: str = "", *, data=None, field: str = "",
             status: int = 200, text: str = "") -> JSONResponse:
    """Конверт ответа JSON API (`/api/*`, DentPilot 2.0).

    Тот же код из MSG_BANNER, что уезжает страницам в `?msg=`, — и ЗДЕСЬ же он
    становится текстом для человека: клиент показывает `text` и красит по
    `tone`, а переводить код сам не имеет права (второй словарь = один статус
    тремя словами, это уже случалось дважды). `code` остаётся для проверок и
    лога, `field` называет поле формы при 422.

    ⚠️ Код, которого в словаре нет, уезжает с ПУСТЫМ текстом, а не с самим
    кодом: иначе на экране появилось бы «bad_set». Клиент на пустой текст
    показывает свою общую фразу про недоступный движок.
    """
    # `text` — слова ДРУГОГО словаря, не второй перевод кода: отказ сервера
    # лицензий (cloud sms.CODES) приходит по-румынски, и переписывать его
    # здесь значило бы завести второй словарь тех же состояний (S6)
    tone, word = MSG_BANNER.get(code, ("ok" if ok else "err", ""))
    body: dict = {"ok": ok, "code": code, "tone": tone, "text": text or word}
    if field:
        body["field"] = field
    if data is not None:
        body["data"] = data
    return JSONResponse(body, status_code=status)


def _progr(n: int) -> str:
    return "o programare viitoare" if n == 1 else f"{n} programări viitoare"


def rooms_busy_text(rooms: list, clash: list) -> str:
    """Отказ убрать кабинет: какой, сколько будущих записей и с кем легли бы внахлёст."""
    head = "; ".join(f"Cabinetul „{r['name']}” are {_progr(r['n'])}" for r in rooms)
    who = ", ".join(f"{c['name']} {c['when']}" for c in clash[:3])
    more = f" și încă {len(clash) - 3}" if len(clash) > 3 else ""
    return f"{head}, care s-ar suprapune în cabinetul rămas ({who}{more}) — mutați-le întâi"


def par_busy_text(n: int) -> str:
    """Отказ снять галочку Control — с числом записей в полосе."""
    return (f"În coloana Control este {_progr(n)} — mutați-o întâi în coloana principală sau la alt medic"
            if n == 1 else
            f"În coloana Control sunt {_progr(n)} — mutați-le întâi în coloana principală sau la alt medic")


def busy_doctor_text(who: str, start: str, end: str) -> str:
    """Отказ «врач занят» с тем, кто занимает (врач с колонкой Control)."""
    return f"Medicul are deja o programare {start}–{end}" + (f" ({who})" if who else "")


def earlier_moved_text(was: str, by: str, at: str) -> str:
    """Галочка «Vrea mai devreme» снялась сама: визит перенесли раньше. `was` — прежнее
    начало («luni 14.12, 09:30»), `by` и `at` — кто перенёс и когда («29.11, 11:42»): дата,
    а не «azi», — слово едет в живом канале и обязано не меняться в полночь."""
    return (f"Mutată mai devreme, de pe {was}. Bifa „Vrea mai devreme” s-a scos singură"
            f" — {by}, {at}.")
