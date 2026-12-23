# Карта экранов DentPilot 2.0

Сгенерировано разбором исходников (`ast` + сопоставление адресов с текстом
наборов). ⚠️ Файл **производный**: правится не он, а генератор.
Пересобрать — `python scripts/screen_map.py`.


Маршрутов **346** · наборов **111** · мест вызова `res.ok`/`res.check` в исходниках — **9520**.


⚠️ Это статические МЕСТА ВЫЗОВА, а живой прогон даёт больше: часть
вызовов стоит в циклах. Делить одно на другое нельзя — сколько проверок
на самом деле, говорит сам прогон (`.\dev test`).


⛔ Адресов, которые сборщик не смог разобрать: **0** — маршрут, объявленный через константу, раньше выпадал из карты
ЦЕЛИКОМ и молча: число маршрутов не менялось, жалобы не было.


## Маршруты без единой проверки


| Маршрут | Тип | стр | Замечание |
|---|---|---|---|

⭐ Находка **не про миграцию**: `POST /admin/update/run` запускает подмену exe у клиники, а наборы называют его только отказом в демо (`test_demo`) — сам запуск не покрыт ничем. Счёт выше лексический: упоминание адреса ещё не проверка.


## Настройки — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `POST /admin/backup/export` | FILE | 37 | backup, dbcrypt, demo, license_existing, pin, privacy, settings_api | 1131 | — |
| `GET /admin/settings` | HTML | 7 | admin, api, demo, page_cache, pimport, pin, plan_tpl, settings_api | 1401 | settings_hub |
| `GET /admin/settings/backup` | HTML | 7 | backup, demo, pin, plan_tpl, settings_api, structure | 1085 | settings_backup |
| `GET /admin/settings/clinic` | HTML | 6 | admin, api, demo, page_cache, pin, plan_tpl, settings_api | 1144 | settings_clinic |
| `GET /admin/settings/crypt` | HTML | 6 | demo, pin, plan_tpl, restart, settings_api, structure | 906 | settings_crypt |
| `POST /admin/settings/crypt/confirm` | 303 | 12 | dbcrypt, demo, settings_api | 423 | — |
| `GET /admin/settings/crypt/sheet` | HTML | 58 | dbcrypt, page_cache, pin, settings_api | 703 | — |
| `GET /admin/settings/faq` | HTML | 7 | admin, demo, paylink, pin, plan_tpl, settings_api | 1104 | settings_faq |
| `GET /admin/settings/hours` | HTML | 5 | admin, demo, pin, plan_tpl, settings_api | 1066 | settings_hours |
| `GET /admin/settings/lan` | HTML | 7 | admin, demo, page_cache, pin, settings_api, structure | 1158 | settings_lan |
| `GET /admin/settings/security` | HTML | 7 | demo, page_cache, pin, plan_tpl, settings_api, structure | 880 | settings_security |
| `GET /admin/settings/services` | HTML | 5 | admin, demo, pin, plan_tpl, settings_api | 1066 | settings_services |
| `GET /admin/settings/sms` | HTML | 10 | doctor_rights, notices, sms | 500 | settings_sms |
| `GET /admin/settings/system` | HTML | 7 | admin, backup, demo, notices, notices_api, pin, plan_tpl, settings_api, structure, update_server | 1623 | settings_system |
| `GET /admin/settings/templates` | HTML | 5 | plan_tpl, settings_api, visit_tpl | 386 | settings_templates |
| `GET /admin/settings/theme` | HTML | 6 | demo, pin, plan_tpl, settings_api, theme | 899 | settings_theme |
| `POST /admin/update/run` | HTML | 49 | demo, pin | 386 | — |
| `GET /api/noutati` | JSON | 6 | noutati | 105 | — |
| `POST /api/noutati/seen` | JSON | 11 | noutati | 105 | — |
| `POST /api/settings/autostart` | JSON | 17 | notices, pin, structure | 607 | — |
| `GET /api/settings/backup` | JSON | 9 | backup, demo, pin, plan_tpl, settings_api, structure | 1085 | — |
| `POST /api/settings/backup/auto` | JSON | 41 | backup, plan_tpl, settings_api | 560 | — |
| `POST /api/settings/backup/auto/run` | JSON | 15 | backup | 215 | — |
| `POST /api/settings/backup/restore/cancel` | JSON | 7 | backup | 215 | — |
| `POST /api/settings/backup/restore/confirm` | JSON | 19 | backup | 215 | — |
| `POST /api/settings/backup/restore/stage` | JSON | 16 | backup, pin | 543 | — |
| `GET /api/settings/clinic` | JSON | 4 | admin, api, next_visit, pin, plan_tpl, privacy | 1011 | — |
| `POST /api/settings/clinic` | JSON | 26 | admin, api, next_visit, pin, plan_tpl, privacy | 1011 | — |
| `GET /api/settings/crypt` | JSON | 4 | demo, pin, plan_tpl, settings_api, structure | 870 | — |
| `POST /api/settings/crypt/off` | JSON | 15 | settings_api | 288 | — |
| `POST /api/settings/crypt/prepare` | JSON | 12 | dbcrypt, settings_api | 365 | — |
| `GET /api/settings/doctor-groups` | JSON | 4 | doctor_groups, plan_tpl | 82 | — |
| `POST /api/settings/doctor-groups` | JSON | 18 | doctor_groups, plan_tpl | 82 | — |
| `GET /api/settings/faq` | JSON | 4 | admin, backup, cont_link, dbcrypt, paylink, pin, plan_tpl, settings_api | 1357 | — |
| `GET /api/settings/hours` | JSON | 4 | admin, day_forms, pin, plan_tpl, settings_api | 1078 | — |
| `POST /api/settings/hours` | JSON | 17 | admin, day_forms, pin, plan_tpl, settings_api | 1078 | — |
| `GET /api/settings/hub` | JSON | 8 | admin, api, backup, demo, gcal, lab_pages, paylink, pimport, pin, plan_tpl, settings_api, sms, theme, update_server, visit_tpl | 2321 | — |
| `GET /api/settings/lan` | JSON | 8 | admin, pin, settings_api, structure | 1090 | — |
| `POST /api/settings/lan` | JSON | 20 | admin, pin, settings_api, structure | 1090 | — |
| `POST /api/settings/lan/firewall` | JSON | 9 | settings_api | 288 | — |
| `POST /api/settings/notices/test` | JSON | 12 | notices, pin, settings_api | 756 | — |
| `POST /api/settings/pin` | JSON | 15 | demo, pin, review3_auth, settings_api | 704 | — |
| `GET /api/settings/plan-templates` | JSON | 4 | plan_insert, plan_tpl, tarife | 200 | — |
| `POST /api/settings/plan-templates` | JSON | 21 | plan_insert, plan_tpl, tarife | 200 | — |
| `GET /api/settings/security` | JSON | 7 | demo, pin, plan_tpl, settings_api, structure | 870 | — |
| `POST /api/settings/security/clinic-by` | JSON | 21 | doctor_groups, pin | 353 | — |
| `GET /api/settings/services` | JSON | 4 | admin, pin, plan_tpl, recall, review2, settings_api, tarife, tray, visit_tpl | 1380 | — |
| `POST /api/settings/services` | JSON | 33 | admin, pin, plan_tpl, recall, review2, settings_api, tarife, tray, visit_tpl | 1380 | — |
| `GET /api/settings/sms` | JSON | 6 | doctor_rights, notices, plan_tpl, plink, recall, sms | 790 | — |
| `POST /api/settings/sms` | JSON | 30 | doctor_rights, notices, plan_tpl, plink, recall, sms | 790 | — |
| `POST /api/settings/sms/order` | JSON | 21 | pin, sms, structure | 747 | — |
| `POST /api/settings/sms/refresh` | JSON | 11 | doctor_rights, notices, recall, sms | 666 | — |
| `POST /api/settings/sms/sender` | JSON | 12 | pin, sms, structure | 747 | — |
| `POST /api/settings/sms/test` | JSON | 13 | pin, sms, structure | 747 | — |
| `GET /api/settings/system` | JSON | 6 | admin, backup, demo, notices, noutati, pin, plan_tpl, privileged, settings_api, structure | 1777 | — |
| `POST /api/settings/system/check` | JSON | 6 | notices, notices_api, noutati, settings_api | 576 | — |
| `POST /api/settings/system/uninstall-sync` | JSON | 15 | privileged | 112 | — |
| `POST /api/settings/system/updaters` | JSON | 21 | pin | 328 | — |
| `GET /api/settings/templates` | JSON | 4 | plan_tpl, tarife, visit_tpl | 185 | — |
| `POST /api/settings/templates` | JSON | 24 | plan_tpl, tarife, visit_tpl | 185 | — |
| `GET /api/settings/theme` | JSON | 4 | admin, pin, plan_tpl, settings_api, theme | 1176 | — |
| `POST /api/settings/theme` | JSON | 24 | admin, pin, plan_tpl, settings_api, theme | 1176 | — |
| `POST /api/settings/theme/logo` | JSON | 9 | backup, plan_tpl, privacy, settings_api, theme | 870 | — |
| `POST /api/settings/theme/logo/delete` | JSON | 7 | pin, plan_tpl, settings_api, theme | 841 | — |
| `GET /api/settings/theme/palette` | JSON | 10 | pin, settings_api, theme | 784 | — |
| `POST /api/settings/users` | JSON | 18 | api, backup, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, lab, lab_pages, license_email, license_renew, migrate, notices_api, noutati, patient_card, patients_api, paylink, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, settings_api, sms, stats_api, stock, stock_tc, structure, tarife, visit_api, visit_tpl, waitlist | 4170 | — |
| `POST /api/settings/users/{uid}/delete` | JSON | 9 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, teeth, theme | 2832 | — |
| `GET /shell/notices` | JSON | 8 | launcher, notices, notices_api, plink, waitlist | 551 | — |
| `POST /shell/notices/state` | JSON | 16 | launcher, license_gate, notices | 282 | — |

## Врачи — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/doctor-card/{dk}` | HTML | 10 | doctors, pin | 447 | doctor_card |
| `GET /admin/doctor-photo/{dk}` | FILE | 9 | doctors | 119 | — |
| `GET /admin/medici` | HTML | 6 | admin, demo, doctors, pin, settings_api | 1128 | doctors_list |
| `POST /admin/relink` | 303 | 12 | admin_canvas, doctors, license_page | 270 | — |
| `GET /api/doctors` | JSON | 9 | admin, admin_canvas, doctor_groups, doctors, migrate, plan_tpl, rooms | 1040 | — |
| `POST /api/doctors` | JSON | 10 | admin, admin_canvas, doctor_groups, doctors, migrate, plan_tpl, rooms | 1040 | — |
| `POST /api/doctors/colors` | JSON | 4 | doctors, plan_tpl | 176 | — |
| `GET /api/doctors/{dk}` | JSON | 6 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, tarife, waitlist | 1902 | — |
| `POST /api/doctors/{dk}` | JSON | 29 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, tarife, waitlist | 1902 | — |
| `POST /api/doctors/{dk}/parallel` | JSON | 15 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, tarife, waitlist | 1902 | — |
| `POST /api/doctors/{dk}/photo` | JSON | 8 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, tarife, waitlist | 1902 | — |
| `POST /api/doctors/{dk}/photo/delete` | JSON | 7 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, tarife, waitlist | 1902 | — |
| `POST /api/doctors/{dk}/services` | JSON | 11 | admin, admin_canvas, day_actions, day_forms, demo, doctor_groups, doctor_rights, doctors, gcal_doctor, next_visit, page_cache, perio_api, pin, plan_tpl, recall, review2, review3, rooms, settings_api, tarife, tray, visit_tpl, waitlist | 2533 | — |
| `GET /api/gdoc` | JSON | 5 | gcal_doctor | 79 | — |
| `POST /api/gdoc/level` | JSON | 16 | gcal_doctor, pin | 407 | — |
| `GET /api/gdoc/{dk}` | JSON | 7 | gcal_doctor, pin | 407 | — |
| `POST /api/gdoc/{dk}/cancel` | JSON | 7 | backup, gcal_doctor, gcal_link, lab, pin, scan, schedule_api, stock, waitlist | 1456 | — |
| `POST /api/gdoc/{dk}/check` | JSON | 10 | gcal_auto, gcal_doctor, gcal_link, notices, notices_api, noutati, pimport, pin, settings_api, stock, tarife | 1642 | — |
| `POST /api/gdoc/{dk}/connect` | JSON | 12 | gcal_doctor, gcal_link, pin | 494 | — |
| `POST /api/gdoc/{dk}/disconnect` | JSON | 13 | gcal_auto, gcal_doctor, gcal_link, pin | 600 | — |
| `GET /google/back/medic` | HTML | 6 | gcal_doctor, gwrite, page_cache | 159 | — |

## Статистика — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/casa` | HTML | 13 | admin, desk, pin, stats_api, theme | 952 | — |
| `GET /admin/stats` | HTML | 18 | admin, anamneza, demo, patients_api, pin, review3, stats_api | 1025 | stats |
| `GET /api/stats` | JSON | 22 | admin, backup, demo, hardening, orders, pimport, pin, rooms, schedule_api, stats_api | 1801 | — |

## QR — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /qr` | other | 5 | admin, settings_api | 623 | — |

## Пациенты — группа 2


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/doc/{doc_id}` | FILE | 25 | backup, hardening, patient_card, privacy, scan, sign | 709 | — |
| `GET /admin/patient/{pid}` | HTML | 13 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | patient_card |
| `GET /admin/patient/{pid}/acord` | HTML | 16 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/anamneza/print` | HTML | 14 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/deviz` | HTML | 12 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/export` | FILE | 20 | activity, admin, anamneza, backup, dbcrypt, demo, guards, lab, license_existing, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, pin, plan_acord, privacy, recall, review2, rooms, settings_api, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 4285 | — |
| `GET /admin/patient/{pid}/fisa043` | HTML | 29 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/odontograma` | HTML | 16 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | odontogram |
| `GET /admin/patient/{pid}/parodontograma` | HTML | 16 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | perio |
| `GET /admin/patient/{pid}/parodontograma/print` | HTML | 19 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/plan-acord` | HTML | 17 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patient/{pid}/sign/{key}` | HTML | 10 | activity, anamneza, demo, guards, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3019 | — |
| `GET /admin/patients.xlsx` | FILE | 45 | admin, patients_api, pimport, pin | 999 | — |
| `GET /admin/patients/import` | HTML | 6 | pimport | 257 | patients_import |
| `GET /admin/search` | HTML | 21 | admin, anamneza, demo, patient_card, patients_api, pimport, pin | 1353 | patients_search |
| `GET /admin/visit/{appt_id}` | HTML | 17 | patient_card, visit, visit_api | 288 | visit |
| `POST /api/documents/{doc_id}/open` | JSON | 6 | hardening, license_gate, patient_card, stock | 405 | — |
| `GET /api/patients` | JSON | 32 | admin, anamneza, appt_pick, backup, booking, dbcrypt, demo, gcal, license_email, license_existing, license_gate, license_page, license_renew, license_terms, notices, odontogram_api, page_cache, patient_card, patients_api, paylink, perio, perio_api, pimport, pin, plan_acord, privacy, react_default, review2, scan, sign, stats_api, teeth, waitlist | 3494 | — |
| `POST /api/patients` | JSON | 20 | admin, anamneza, appt_pick, backup, booking, dbcrypt, demo, gcal, license_email, license_existing, license_gate, license_page, license_renew, license_terms, notices, odontogram_api, page_cache, patient_card, patients_api, paylink, perio, perio_api, pimport, pin, plan_acord, privacy, react_default, review2, scan, sign, stats_api, teeth, waitlist | 3494 | — |
| `GET /api/patients/summary` | JSON | 33 | admin, gcal, patients_api, pimport | 829 | — |
| `GET /api/patients/{pid}` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/activity` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/alerts` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/alerts/{aid}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `POST /api/patients/{pid}/anamneza` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/appoint` | JSON | 17 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/archive` | JSON | 11 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/bridges` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/bridges/{bid}/delete` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `POST /api/patients/{pid}/doctor` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/documents` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/documents/{doc_id}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `POST /api/patients/{pid}/erase` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/forms/{key}/sign` | JSON | 37 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/mkt` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/ocluzie` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/odontogram` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/odontogram/compare` | JSON | 26 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/odontogram/preview` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/payments` | JSON | 11 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/payments/{pay_id}/delete` | JSON | 8 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `GET /api/patients/{pid}/peek` | JSON | 8 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/perio` | JSON | 8 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/perio/exams` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/perio/{eid}` | JSON | 22 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/perio/{eid}/delete` | JSON | 14 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `POST /api/patients/{pid}/plan` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/plan/from-template` | JSON | 19 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/plan/save-template` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/plan/templates` | JSON | 15 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/plan/{item_id}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, settings_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6038 | — |
| `POST /api/patients/{pid}/plan/{item_id}/edit` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/plan/{item_id}/status` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, chair, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, lab, late, license_existing, license_gate, migrate, mkt, next_visit, ocluzie, odontogram_api, panel_model, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, theme, tray, visit, visit_api, visit_tpl, waitlist | 5832 | — |
| `POST /api/patients/{pid}/profile` | JSON | 11 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/scan/cancel` | JSON | 5 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/scan/finish` | JSON | 25 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/scan/page` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/patients/{pid}/slots` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5426 | — |
| `POST /api/patients/{pid}/sms-off` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/teeth` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `POST /api/patients/{pid}/teeth/{tooth}` | JSON | 14 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, gcal, hardening, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5287 | — |
| `GET /api/pimport` | JSON | 11 | pimport | 257 | — |
| `POST /api/pimport/check` | JSON | 42 | pimport | 257 | — |
| `GET /api/pimport/model.xlsx` | FILE | 10 | pimport | 257 | — |
| `POST /api/pimport/report` | FILE | 23 | pimport | 257 | — |
| `POST /api/pimport/run` | JSON | 77 | pimport | 257 | — |
| `POST /api/pimport/undo` | JSON | 50 | pimport | 257 | — |
| `GET /api/scan/status` | JSON | 6 | scan | 25 | — |
| `GET /api/visits/{aid}` | JSON | 9 | chair, day_forms, patient_card, plan_acord, schedule_api, stock_tc, visit, visit_api, visit_tpl | 805 | — |
| `POST /api/visits/{aid}` | JSON | 23 | chair, day_forms, patient_card, plan_acord, schedule_api, stock_tc, visit, visit_api, visit_tpl | 805 | — |
| `GET /api/visits/{aid}/template` | JSON | 13 | chair, day_forms, patient_card, plan_acord, schedule_api, stock_tc, visit, visit_api, visit_tpl | 805 | — |

## Журнал — группа 5


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin` | HTML | 7 | admin, admin_canvas, api, backup, cont_link, dbcrypt, demo, desk, dev, doctor_groups, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, license_email, license_existing, license_gate, license_page, license_renew, license_terms, migrate, notices, notices_api, noutati, orders, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, plink, react_default, recall, registre, review3_auth, schedule_api, settings_api, sms, split, stats_api, stock, stock_tc, structure, tarife, theme, update_server, visit_api, visit_tpl, waitlist | 6200 | schedule_dash |
| `GET /admin/all` | HTML | 12 | admin, admin_canvas, demo, doctor_rights, doctors, gcal, notices_api, pin, schedule_api, stats_api, visit_api | 1567 | schedule_all |
| `GET /admin/cabinet` | HTML | 10 | chair, doctor_rights | 131 | chair |
| `GET /admin/doctor/{dk}` | HTML | 15 | admin, doctor_rights, pin, schedule_api | 970 | schedule_doctor |
| `GET /admin/export.xlsx` | FILE | 45 | admin, doctor_rights, pin, rooms | 905 | — |
| `GET /admin/google` | HTML | 4 | gcal, plan_tpl, settings_api | 503 | gcal |
| `GET /admin/locuri` | HTML | 7 | waitlist | 181 | schedule_places |
| `GET /admin/week` | HTML | 9 | admin, demo, schedule_api | 620 | schedule_week |
| `GET /api/chair` | JSON | 28 | admin, chair, doctor_rights, rooms | 628 | — |
| `GET /api/gcal` | JSON | 6 | gcal, gcal_auto, gcal_doctor, migrate | 589 | — |
| `POST /api/gcal/auto` | JSON | 12 | gcal_auto | 106 | — |
| `POST /api/gcal/batch/check` | JSON | 14 | gcal_auto | 106 | — |
| `POST /api/gcal/batch/run` | JSON | 24 | gcal_auto | 106 | — |
| `POST /api/gcal/clear` | JSON | 5 | gcal, gcal_link, pin | 573 | — |
| `POST /api/gcal/events/{eid}/cancel-appt` | other | 5 | gcal, gcal_auto, rooms | 426 | — |
| `POST /api/gcal/events/{eid}/follow` | other | 5 | gcal, gcal_auto, rooms | 426 | — |
| `POST /api/gcal/events/{eid}/keep` | other | 5 | gcal, gcal_auto, rooms | 426 | — |
| `POST /api/gcal/events/{eid}/link` | JSON | 9 | gcal, gcal_auto, rooms | 426 | — |
| `POST /api/gcal/events/{eid}/move` | JSON | 14 | booking, day_actions, day_forms, doctor_rights, doctor_windows, gcal, gcal_auto, lab, pimport, plink, rooms, sms, tray, waitlist | 1813 | — |
| `POST /api/gcal/events/{eid}/skip` | JSON | 9 | gcal, gcal_auto, rooms, stock_tc | 471 | — |
| `POST /api/gcal/file` | JSON | 20 | gcal | 158 | — |
| `POST /api/gcal/google/calendar` | JSON | 15 | gcal_auto, gcal_link | 193 | — |
| `POST /api/gcal/google/cancel` | JSON | 5 | gcal_link | 87 | — |
| `POST /api/gcal/google/check` | JSON | 8 | gcal_auto, gcal_link | 193 | — |
| `POST /api/gcal/google/connect` | JSON | 10 | gcal_link | 87 | — |
| `POST /api/gcal/google/disconnect` | JSON | 10 | gcal_auto, gcal_link | 193 | — |
| `POST /api/gcal/moves/undo` | JSON | 13 | gcal_auto | 106 | — |
| `POST /api/gcal/sms` | JSON | 10 | gcal_auto | 106 | — |
| `POST /api/gcal/source` | JSON | 11 | gcal, gcal_link | 245 | — |
| `POST /api/schedule/appointments` | JSON | 32 | activity, admin, admin_canvas, appt_pick, chair, day_actions, day_forms, desk, doctor_windows, doctors, gcal_auto, hardening, late, next_visit, page_cache, patient_card, patients_api, plan_acord, privacy, react_default, schedule_api, stats_api, tray, visit, visit_api, visit_tpl | 2147 | — |
| `POST /api/schedule/appointments/{appt_id}/comment` | JSON | 15 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/duration` | JSON | 14 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/earlier` | JSON | 15 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/move` | JSON | 23 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4265 | — |
| `GET /api/schedule/appointments/{appt_id}/next` | JSON | 22 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `GET /api/schedule/appointments/{appt_id}/next/place` | JSON | 20 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/room` | JSON | 14 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `GET /api/schedule/appointments/{appt_id}/service` | JSON | 16 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/service` | JSON | 14 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `POST /api/schedule/appointments/{appt_id}/status` | JSON | 14 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plan_acord, plan_insert, plink, privacy, recall, review2, rooms, scan, schedule_api, sms, stats_api, stock_tc, tarife, theme, tray, visit, visit_api, visit_tpl, waitlist | 4374 | — |
| `GET /api/schedule/appointments/{appt_id}/wa` | JSON | 24 | activity, admin, admin_canvas, booking, chair, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, lab, late, migrate, next_visit, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, tarife, theme, tray, visit, visit_api, waitlist | 4107 | — |
| `GET /api/schedule/canvas` | JSON | 5 | admin_canvas, doctor_rights, harness_clock, schedule_api | 417 | — |
| `GET /api/schedule/day` | JSON | 19 | admin, day_actions, day_forms, desk, doctor_rights, lab, late, migrate, next_visit, pin, recall, rooms, schedule_api, tarife, tray | 2174 | — |
| `POST /api/schedule/desk/call/{aid}` | JSON | 23 | admin_canvas, desk, doctor_rights, gcal_auto, plink, privacy, theme, tray | 756 | — |
| `GET /api/schedule/live` | JSON | 12 | admin, demo, desk, doctor_rights, lab, next_visit, plink, recall, rooms, schedule_api, waitlist | 1585 | — |
| `POST /api/schedule/notes` | JSON | 16 | admin, admin_canvas, booking, chair, day_actions, day_forms, doctor_rights, next_visit, rooms, schedule_api, tray | 1334 | — |
| `GET /api/schedule/patient/{pid}/marks` | JSON | 6 | lab, schedule_api | 419 | — |
| `POST /api/schedule/pick/match` | JSON | 15 | appt_pick, patients_api | 100 | — |
| `POST /api/schedule/pick/recent` | JSON | 16 | appt_pick, patients_api | 100 | — |
| `GET /api/schedule/places` | JSON | 14 | waitlist | 181 | — |
| `POST /api/schedule/places/{offer_id}/drop` | JSON | 8 | waitlist | 181 | — |
| `POST /api/schedule/places/{offer_id}/move` | JSON | 10 | booking, day_actions, day_forms, doctor_rights, doctor_windows, gcal, gcal_auto, lab, pimport, plink, rooms, sms, tray, waitlist | 1813 | — |
| `POST /api/schedule/places/{offer_id}/probe` | JSON | 10 | waitlist | 181 | — |
| `POST /api/schedule/places/{offer_id}/send` | JSON | 9 | sms, waitlist | 461 | — |
| `POST /api/schedule/sms-of` | JSON | 9 | pimport, sms | 537 | — |
| `GET /api/schedule/tray` | JSON | 7 | tray | 61 | — |
| `GET /api/schedule/week` | JSON | 10 | admin, doctor_rights, schedule_api | 642 | — |
| `GET /google/back` | HTML | 6 | gapi, gcal_link, page_cache | 185 | — |

## Точка входа — не мигрирует


⛔ Аварийные и служебные маршруты: остаются серверными (§27).


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/license` | HTML | 7 | cont_link, demo, gcal_doctor, gcal_link, license_email, license_existing, license_page, license_renew, license_terms, notices, page_cache, paylink, structure | 850 | — |
| `POST /admin/license` | 303 | 22 | cont_link, demo, gcal_doctor, gcal_link, license_email, license_existing, license_page, license_renew, license_terms, notices, page_cache, paylink, structure | 850 | — |
| `POST /admin/license/email/change` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/code` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/confirm` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/later` | 303 | 6 | license_email | 39 | — |
| `POST /admin/license/renew` | 303 | 8 | license_email, license_renew, license_terms, paylink | 240 | — |
| `POST /admin/license/request` | 303 | 15 | license_page, license_renew, license_terms | 218 | — |
| `POST /admin/license/terms` | 303 | 10 | license_terms | 46 | — |
| `POST /admin/license/verify` | 303 | 9 | license_renew | 117 | — |
| `GET /admin/login` | HTML | 41 | admin, api, backup, chair, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, license_email, license_gate, license_page, license_renew, migrate, netcheck, notices_api, noutati, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, recall, registre, review3_auth, settings_api, sms, stats_api, stock, stock_tc, tarife, theme, visit_api, visit_tpl, waitlist | 4781 | — |
| `POST /admin/login` | 303 | 27 | admin, api, backup, chair, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, license_email, license_gate, license_page, license_renew, migrate, netcheck, notices_api, noutati, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, recall, registre, review3_auth, settings_api, sms, stats_api, stock, stock_tc, tarife, theme, visit_api, visit_tpl, waitlist | 4781 | — |
| `GET /admin/logout` | 303 | 6 | demo, page_cache, pin | 396 | — |
| `GET /admin/recover` | HTML | 12 | dbcrypt, hardening, noutati, page_cache | 264 | — |
| `POST /admin/recover` | HTML | 17 | dbcrypt, hardening, noutati, page_cache | 264 | — |
| `POST /admin/security/ack` | 303 | 8 | orders, pin | 390 | — |
| `GET /admin/setup` | HTML | 14 | api, backup, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, migrate, notices_api, noutati, page_cache, patient_card, patients_api, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, settings_api, sms, stats_api, stock, stock_tc, tarife, visit_api, visit_tpl, waitlist | 3842 | — |
| `POST /admin/setup` | HTML | 29 | api, backup, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, migrate, notices_api, noutati, page_cache, patient_card, patients_api, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, settings_api, sms, stats_api, stock, stock_tc, tarife, visit_api, visit_tpl, waitlist | 3842 | — |
| `POST /admin/setup/ask` | 303 | 13 | pin | 328 | — |
| `POST /api/auth/login` | JSON | 25 | hardening, license_gate, pin, structure | 561 | — |
| `POST /api/auth/logout` | JSON | 8 | license_gate, pin | 350 | — |
| `GET /api/license` | JSON | 6 | demo, license_existing, license_page, license_renew, license_state, structure | 479 | — |
| `POST /api/license/terms` | JSON | 10 | license_terms, pin | 374 | — |
| `GET /api/licenses` | JSON | 5 | foreign | 6 | — |
| `GET /api/licenses/{group}/{n}` | JSON | 10 | foreign | 6 | — |
| `GET /clinic-logo` | other | 14 | settings_api, theme | 456 | — |
| `GET /cont/{ticket}` | HTML | 9 | cont_link | 19 | — |
| `GET /favicon.ico` | other | 5 | admin, demo | 393 | — |
| `GET /health` | other | 4 | admin, demo, guards, hardening, harness_client, harness_ports, netcheck, pin | 950 | — |
| `GET /icon-{px}.png` | other | 11 | admin, demo | 393 | — |
| `GET /manifest.webmanifest` | other | 19 | admin, demo | 393 | — |
| `GET /plata/{ticket}` | HTML | 9 | cont_link, paylink, sms | 337 | — |
| `GET /static/{kind}/{name}` | other | 19 | admin, api, demo, dev, doctors, odontogram_api, page_cache, patient_card, patients_api, perio_api, schedule_api, settings_api, split, structure, theme, visit_api | 2564 | — |

## Прочее — не мигрирует


⛔ Аварийные и служебные маршруты: остаются серверными (§27).


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/lab` | HTML | 5 | demo, lab, lab_pages | 260 | lab |
| `GET /admin/lab/{oid}/tipar` | HTML | 9 | lab, stock | 314 | — |
| `GET /admin/migration` | HTML | 43 | guards, page_cache, split | 133 | — |
| `POST /admin/migration/confirm` | 303 | 31 | split | 45 | — |
| `GET /admin/rechemari` | HTML | 5 | recall | 166 | recall |
| `GET /admin/registre` | HTML | 5 | demo, registre | 177 | registre |
| `GET /admin/registre/excel/{form}` | FILE | 11 | registre | 119 | — |
| `GET /admin/registre/tipar/{form}` | HTML | 20 | registre | 119 | — |
| `GET /admin/settings/lab` | HTML | 4 | lab_pages | 10 | settings_lab |
| `GET /admin/settings/registre` | HTML | 4 | pin, registre, settings_api | 735 | settings_registre |
| `GET /admin/settings/stoc` | HTML | 4 | settings_api | 288 | settings_stock |
| `GET /admin/stoc` | HTML | 4 | demo | 58 | stock |
| `GET /admin/stoc/cumparat/tipar` | HTML | 5 | stock | 122 | — |
| `GET /admin/stoc/miscari.xlsx` | FILE | 11 | stock | 122 | — |
| `GET /admin/tarife` | HTML | 5 | tarife | 87 | tarife |
| `GET /admin/tarife.xlsx` | FILE | 8 | tarife | 87 | — |
| `GET /api/lab` | other | 4 | demo, lab | 250 | — |
| `GET /api/lab/due` | JSON | 12 | lab | 192 | — |
| `GET /api/lab/form` | other | 4 | lab | 192 | — |
| `POST /api/lab/order` | JSON | 8 | lab, schedule_api, waitlist | 600 | — |
| `GET /api/lab/order/{oid}` | other | 4 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/lab/order/{oid}` | other | 4 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/lab/order/{oid}/cancel` | other | 4 | backup, gcal_doctor, gcal_link, lab, scan, schedule_api, stock, waitlist | 1128 | — |
| `POST /api/lab/order/{oid}/etapa` | other | 4 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/lab/order/{oid}/refacere` | other | 4 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/lab/order/{oid}/step` | other | 4 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/lab/order/{oid}/undo` | other | 4 | gcal_auto, lab, pimport, schedule_api, stock, stock_tc, waitlist | 1130 | — |
| `GET /api/lab/patient/{pid}` | other | 4 | lab | 192 | — |
| `GET /api/notices` | JSON | 7 | notices_api, noutati, pin | 476 | — |
| `POST /api/notices/read` | JSON | 20 | notices_api | 43 | — |
| `GET /api/recall` | JSON | 21 | demo, migrate, pimport, recall | 727 | — |
| `POST /api/recall/mark` | JSON | 26 | recall | 166 | — |
| `POST /api/recall/sms` | JSON | 27 | recall | 166 | — |
| `GET /api/registre` | JSON | 5 | demo, migrate, registre | 423 | — |
| `POST /api/registre/257` | other | 4 | registre | 119 | — |
| `POST /api/registre/257/{row_id}/bio` | other | 4 | registre | 119 | — |
| `POST /api/registre/257/{row_id}/finish` | other | 5 | registre, scan | 144 | — |
| `POST /api/registre/501` | other | 4 | registre | 119 | — |
| `POST /api/registre/501/{row_id}/off` | other | 4 | registre, settings_api | 407 | — |
| `POST /api/registre/502` | other | 4 | migrate, registre | 365 | — |
| `POST /api/registre/502/{row_id}/sup` | other | 4 | registre | 119 | — |
| `POST /api/registre/{form}/{row_id}/delete` | JSON | 11 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, teeth, theme | 2832 | — |
| `POST /api/registre/{form}/{row_id}/fix` | other | 4 | migrate, pin, registre | 693 | — |
| `GET /api/settings/lab` | other | 4 | lab | 192 | — |
| `POST /api/settings/lab/item` | JSON | 8 | lab, schedule_api, waitlist | 600 | — |
| `POST /api/settings/lab/item/{lab_id}/delete` | JSON | 8 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, teeth, theme | 2832 | — |
| `POST /api/settings/lab/prefs` | other | 4 | lab, pin | 520 | — |
| `GET /api/settings/registre` | JSON | 4 | pin, registre | 447 | — |
| `POST /api/settings/registre/item` | JSON | 21 | migrate, pin, registre | 693 | — |
| `POST /api/settings/registre/lamp/{lamp_id}/new` | other | 4 | pin, plink, registre, waitlist | 695 | — |
| `GET /api/stock` | other | 4 | demo, stock, stock_tc | 225 | — |
| `GET /api/stock/buy` | other | 4 | stock | 122 | — |
| `POST /api/stock/doc` | JSON | 8 | stock, stock_tc | 167 | — |
| `GET /api/stock/doc/{doc_id}` | other | 4 | stock, stock_tc | 167 | — |
| `POST /api/stock/doc/{doc_id}` | other | 4 | stock, stock_tc | 167 | — |
| `POST /api/stock/doc/{doc_id}/close` | JSON | 8 | plink, stock, stock_tc | 234 | — |
| `POST /api/stock/doc/{doc_id}/delete` | other | 4 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, stock_tc, teeth, theme | 2877 | — |
| `POST /api/stock/doc/{doc_id}/storno` | other | 6 | stock, stock_tc | 167 | — |
| `POST /api/stock/doc/{doc_id}/sums` | other | 6 | stock, stock_tc | 167 | — |
| `GET /api/stock/docs` | other | 4 | stock | 122 | — |
| `GET /api/stock/import` | JSON | 8 | stock | 122 | — |
| `POST /api/stock/import/check` | JSON | 26 | stock | 122 | — |
| `POST /api/stock/import/run` | JSON | 18 | stock | 122 | — |
| `POST /api/stock/import/{doc_id}/undo` | other | 6 | gcal_auto, lab, pimport, stock, stock_tc | 722 | — |
| `POST /api/stock/item` | JSON | 8 | plan_insert, stock, stock_tc | 223 | — |
| `GET /api/stock/item/{item_id}` | other | 4 | stock | 122 | — |
| `POST /api/stock/item/{item_id}/delete` | other | 4 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, teeth, theme | 2832 | — |
| `POST /api/stock/move/{mid}/undo` | other | 4 | gcal_auto, lab, pimport, stock, stock_tc | 722 | — |
| `GET /api/stock/moves` | other | 4 | stock | 122 | — |
| `POST /api/stock/open` | other | 4 | stock | 122 | — |
| `POST /api/stock/order` | other | 4 | stock | 122 | — |
| `POST /api/stock/order/{item_id}/cancel` | other | 4 | backup, gcal_doctor, gcal_link, lab, scan, schedule_api, stock, waitlist | 1128 | — |
| `POST /api/stock/out` | other | 4 | stock, stock_tc | 167 | — |
| `GET /api/stock/patient/{pid}` | other | 5 | stock | 122 | — |
| `GET /api/stock/plan-pending` | other | 4 | stock_tc | 45 | — |
| `GET /api/stock/plan/{plan_item_id}` | other | 4 | plan_insert, stock_tc | 101 | — |
| `POST /api/stock/plan/{plan_item_id}/consume` | other | 4 | plan_insert, stock_tc | 101 | — |
| `POST /api/stock/plan/{plan_item_id}/skip` | other | 4 | gcal, gcal_auto, plan_insert, stock_tc | 365 | — |
| `POST /api/stock/plan/{plan_item_id}/undo` | JSON | 8 | gcal_auto, lab, pimport, plan_insert, stock, stock_tc | 778 | — |
| `POST /api/stock/prefs` | other | 4 | pin, stock, stock_tc | 495 | — |
| `GET /api/stock/report` | other | 4 | stock_tc | 45 | — |
| `POST /api/stock/supplier` | JSON | 8 | stock | 122 | — |
| `POST /api/stock/supplier/{sid}/delete` | other | 4 | activity, admin, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, registre, settings_api, stock, teeth, theme | 2832 | — |
| `GET /api/stock/tehcard` | other | 4 | stock_tc | 45 | — |
| `POST /api/stock/tehcard/replace` | other | 4 | stock_tc | 45 | — |
| `POST /api/stock/tehcard/{service_id}` | other | 4 | plan_insert, stock_tc | 101 | — |
| `GET /api/tarife` | JSON | 4 | pin, plan_tpl, tarife | 472 | — |
| `POST /api/tarife` | JSON | 18 | pin, plan_tpl, tarife | 472 | — |
| `POST /api/tarife/import/check` | JSON | 12 | tarife | 87 | — |
| `POST /api/tarife/import/run` | JSON | 23 | tarife | 87 | — |

## Колонки-состояния


`Экран React` — имя РЕАЛИЗОВАННОЙ поверхности; старой страницы у неё нет (сняты по разделам 12–13.10, `legacy-removal.md`; ключ `ui.react` и `?ui=legacy` сняты там же). `—` значит «страница серверная по замыслу» — печать и аварийные экраны.


## Самые тяжёлые обработчики


| стр | Маршрут | Наборов |
|---|---|---|
| 77 | `POST /api/pimport/run` | 1 |
| 58 | `GET /admin/settings/crypt/sheet` | 4 |
| 50 | `POST /api/pimport/undo` | 1 |
| 49 | `POST /admin/update/run` | 2 |
| 45 | `GET /admin/patients.xlsx` | 4 |
| 45 | `GET /admin/export.xlsx` | 4 |
| 43 | `GET /admin/migration` | 3 |
| 42 | `POST /api/pimport/check` | 1 |
| 41 | `GET /admin/login` | 42 |
| 41 | `POST /api/settings/backup/auto` | 3 |
