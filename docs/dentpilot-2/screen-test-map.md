# Карта экранов DentPilot 2.0

Сгенерировано разбором исходников (`ast` + сопоставление адресов с текстом
наборов). ⚠️ Файл **производный**: правится не он, а генератор.
Пересобрать — `python scripts/screen_map.py`.


Маршрутов **370** · наборов **130** · мест вызова `res.ok`/`res.check` в исходниках — **10420**.


⚠️ Это статические МЕСТА ВЫЗОВА, а живой прогон даёт больше: часть
вызовов стоит в циклах. Делить одно на другое нельзя — сколько проверок
на самом деле, говорит сам прогон (`.\dev test`).


⛔ Адресов, которые сборщик не смог разобрать: **0** — маршрут, объявленный через константу, раньше выпадал из карты
ЦЕЛИКОМ и молча: число маршрутов не менялось, жалобы не было.


## Маршруты без единой проверки


| Маршрут | Тип | стр | Замечание |
|---|---|---|---|
| `GET /api/schedule/inbox/{id}` | JSON | 10 | — |

⭐ Находка **не про миграцию**: `POST /admin/update/run` запускает подмену exe у клиники, а наборы называют его только отказом в демо (`test_demo`) — сам запуск не покрыт ничем. Счёт выше лексический: упоминание адреса ещё не проверка.


## Настройки — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `POST /admin/backup/export` | FILE | 37 | backup, dbcrypt, demo, license_existing, pin, privacy, settings_api, settings_stale | 1250 | — |
| `GET /admin/settings` | HTML | 7 | admin, api, demo, page_cache, pimport, pin, plan_tpl, react_default, settings_api | 1431 | settings_hub |
| `GET /admin/settings/backup` | HTML | 7 | backup, demo, pin, plan_tpl, settings_api, settings_stale, structure | 1168 | settings_backup |
| `GET /admin/settings/clinic` | HTML | 6 | admin, api, demo, page_cache, pin, plan_tpl, settings_api | 1165 | settings_clinic |
| `GET /admin/settings/crypt` | HTML | 6 | demo, pin, plan_tpl, restart, settings_api, structure | 946 | settings_crypt |
| `POST /admin/settings/crypt/confirm` | 303 | 12 | dbcrypt, demo, settings_api, settings_stale | 483 | — |
| `GET /admin/settings/crypt/sheet` | HTML | 58 | dbcrypt, page_cache, pin, settings_api, settings_stale | 776 | — |
| `GET /admin/settings/faq` | HTML | 7 | admin, demo, paylink, pin, plan_tpl, settings_api | 1125 | settings_faq |
| `GET /admin/settings/hours` | HTML | 5 | admin, demo, pin, plan_tpl, settings_api | 1087 | settings_hours |
| `GET /admin/settings/lan` | HTML | 7 | admin, demo, page_cache, pin, settings_api, structure | 1198 | settings_lan |
| `GET /admin/settings/security` | HTML | 7 | demo, page_cache, pin, plan_tpl, settings_api, structure | 920 | settings_security |
| `GET /admin/settings/services` | HTML | 5 | admin, demo, pin, plan_tpl, settings_api | 1087 | settings_services |
| `GET /admin/settings/sms` | HTML | 10 | doctor_rights, notices, sms | 510 | settings_sms |
| `GET /admin/settings/system` | HTML | 7 | admin, backup, demo, notices, notices_api, pin, plan_tpl, settings_api, settings_stale, structure, update_server | 1715 | settings_system |
| `GET /admin/settings/telefoane` | HTML | 6 | app_phones, page_cache, structure | 178 | settings_phones |
| `GET /admin/settings/templates` | HTML | 5 | plan_tpl, settings_api, visit_tpl | 386 | settings_templates |
| `GET /admin/settings/theme` | HTML | 6 | demo, pin, plan_tpl, settings_api, theme | 920 | settings_theme |
| `POST /admin/update/run` | HTML | 49 | demo, pin, settings_stale | 450 | — |
| `GET /api/noutati` | JSON | 6 | noutati | 105 | — |
| `POST /api/noutati/seen` | JSON | 11 | noutati | 105 | — |
| `POST /api/settings/app-here` | JSON | 9 | app_phones, structure | 168 | — |
| `POST /api/settings/autostart` | JSON | 17 | notices, pin, structure | 643 | — |
| `GET /api/settings/backup` | JSON | 9 | backup, demo, pin, plan_tpl, settings_api, structure | 1125 | — |
| `POST /api/settings/backup/auto` | JSON | 41 | backup, license_gate, plan_tpl, settings_api | 585 | — |
| `POST /api/settings/backup/auto/run` | JSON | 15 | backup, license_gate | 240 | — |
| `POST /api/settings/backup/restore/cancel` | JSON | 7 | backup | 215 | — |
| `POST /api/settings/backup/restore/confirm` | JSON | 19 | backup | 215 | — |
| `POST /api/settings/backup/restore/stage` | JSON | 16 | backup, pin | 560 | — |
| `GET /api/settings/clinic` | JSON | 4 | admin, api, next_visit, pin, plan_tpl, privacy, settings_stale | 1114 | — |
| `POST /api/settings/clinic` | JSON | 34 | admin, api, next_visit, pin, plan_tpl, privacy, settings_stale | 1114 | — |
| `GET /api/settings/crypt` | JSON | 4 | demo, pin, plan_tpl, settings_api, structure | 910 | — |
| `POST /api/settings/crypt/off` | JSON | 15 | settings_api | 288 | — |
| `POST /api/settings/crypt/prepare` | JSON | 12 | dbcrypt, settings_api | 378 | — |
| `GET /api/settings/doctor-groups` | JSON | 4 | doctor_groups, plan_tpl | 82 | — |
| `POST /api/settings/doctor-groups` | JSON | 18 | doctor_groups, plan_tpl | 82 | — |
| `GET /api/settings/faq` | JSON | 4 | admin, app_phones, backup, cont_link, dbcrypt, paylink, pin, plan_tpl, settings_api | 1397 | — |
| `GET /api/settings/hours` | JSON | 4 | admin, day_forms, pin, plan_tpl, settings_api, settings_stale | 1138 | — |
| `POST /api/settings/hours` | JSON | 21 | admin, day_forms, pin, plan_tpl, settings_api, settings_stale | 1138 | — |
| `GET /api/settings/hub` | JSON | 8 | admin, api, app_phones, backup, demo, gcal, lab_pages, paylink, pimport, pin, plan_tpl, settings_api, sms, theme, update_server, visit_tpl | 2371 | — |
| `GET /api/settings/lan` | JSON | 8 | admin, pin, settings_api, structure | 1126 | — |
| `POST /api/settings/lan` | JSON | 20 | admin, pin, settings_api, structure | 1126 | — |
| `POST /api/settings/lan/firewall` | JSON | 9 | settings_api | 288 | — |
| `POST /api/settings/notices/test` | JSON | 12 | notices, pin, settings_api | 773 | — |
| `GET /api/settings/phones` | JSON | 6 | app_phones, structure | 168 | — |
| `POST /api/settings/phones/all-off` | JSON | 11 | app_phones | 10 | — |
| `POST /api/settings/phones/copy` | JSON | 15 | app_phones | 10 | — |
| `POST /api/settings/phones/copy/check` | JSON | 10 | app_phones | 10 | — |
| `POST /api/settings/phones/copy/keys` | JSON | 20 | app_phones | 10 | — |
| `POST /api/settings/phones/keep` | JSON | 11 | app_phones | 10 | — |
| `GET /api/settings/phones/link` | JSON | 9 | app_phones | 10 | — |
| `POST /api/settings/phones/link` | JSON | 20 | app_phones | 10 | — |
| `POST /api/settings/phones/link/end` | JSON | 13 | app_phones | 10 | — |
| `POST /api/settings/phones/person/{om}/off` | JSON | 11 | app_phones, registre, settings_api, structure | 590 | — |
| `POST /api/settings/phones/{pid}/lost` | JSON | 10 | app_phones, structure | 168 | — |
| `POST /api/settings/phones/{pid}/off` | JSON | 10 | app_phones, registre, settings_api, structure | 590 | — |
| `POST /api/settings/pin` | JSON | 15 | demo, pin, review3_auth, security_screen, settings_api | 743 | — |
| `GET /api/settings/plan-templates` | JSON | 4 | plan_insert, plan_tpl, tarife | 203 | — |
| `POST /api/settings/plan-templates` | JSON | 21 | plan_insert, plan_tpl, tarife | 203 | — |
| `GET /api/settings/security` | JSON | 7 | app_phones, demo, pin, plan_tpl, security_screen, settings_api, settings_stale, structure | 981 | — |
| `POST /api/settings/security/clinic-by` | JSON | 20 | doctor_groups, pin | 370 | — |
| `GET /api/settings/services` | JSON | 4 | admin, pin, plan_tpl, recall, review2, settings_api, settings_stale, tarife, tray, visit_tpl | 1443 | — |
| `POST /api/settings/services` | JSON | 17 | admin, pin, plan_tpl, recall, review2, settings_api, settings_stale, tarife, tray, visit_tpl | 1443 | — |
| `GET /api/settings/sms` | JSON | 6 | doctor_rights, notices, plan_tpl, plink, recall, sms | 820 | — |
| `POST /api/settings/sms` | JSON | 31 | doctor_rights, notices, plan_tpl, plink, recall, sms | 820 | — |
| `POST /api/settings/sms/order` | JSON | 21 | pin, sms, structure | 793 | — |
| `POST /api/settings/sms/refresh` | JSON | 12 | doctor_rights, notices, recall, sms | 676 | — |
| `POST /api/settings/sms/sender` | JSON | 12 | pin, sms, structure | 793 | — |
| `POST /api/settings/sms/test` | JSON | 13 | pin, sms, structure | 793 | — |
| `GET /api/settings/system` | JSON | 6 | admin, backup, demo, notices, noutati, pin, plan_tpl, privileged, settings_api, structure | 1817 | — |
| `POST /api/settings/system/check` | JSON | 6 | notices, notices_api, noutati, settings_api | 585 | — |
| `POST /api/settings/system/uninstall-sync` | JSON | 15 | privileged | 112 | — |
| `POST /api/settings/system/updaters` | JSON | 21 | pin | 345 | — |
| `GET /api/settings/templates` | JSON | 4 | plan_tpl, tarife, visit_tpl | 188 | — |
| `POST /api/settings/templates` | JSON | 24 | plan_tpl, tarife, visit_tpl | 188 | — |
| `GET /api/settings/theme` | JSON | 4 | admin, pin, plan_tpl, settings_api, theme | 1193 | — |
| `POST /api/settings/theme` | JSON | 24 | admin, pin, plan_tpl, settings_api, theme | 1193 | — |
| `POST /api/settings/theme/logo` | JSON | 9 | backup, plan_tpl, privacy, settings_api, theme | 912 | — |
| `POST /api/settings/theme/logo/delete` | JSON | 7 | pin, plan_tpl, settings_api, theme | 858 | — |
| `GET /api/settings/theme/palette` | JSON | 10 | pin, settings_api, theme | 801 | — |
| `POST /api/settings/users` | JSON | 37 | api, backup, cereri_ecran, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, lab, lab_pages, license_email, license_renew, migrate, notices_api, noutati, patient_card, patients_api, paylink, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, stats_api, stock, stock_tc, structure, tarife, visit_api, visit_tpl, waitlist | 4760 | — |
| `POST /api/settings/users/{uid}/delete` | JSON | 12 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, teeth, theme | 3191 | — |
| `GET /shell/notices` | JSON | 8 | launcher, notices, notices_api, plink, waitlist | 601 | — |
| `POST /shell/notices/state` | JSON | 16 | launcher, license_gate, notices | 285 | — |

## Врачи — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/doctor-card/{dk}` | HTML | 10 | doctors, pin | 479 | doctor_card |
| `GET /admin/doctor-photo/{dk}` | FILE | 9 | doctors | 134 | — |
| `GET /admin/medici` | HTML | 6 | admin, demo, doctors, pin, settings_api | 1164 | doctors_list |
| `POST /admin/relink` | 303 | 12 | admin_canvas, doctors, license_page | 285 | — |
| `GET /api/doctors` | JSON | 9 | admin, admin_canvas, doctor_groups, doctors, migrate, plan_tpl, rooms | 1058 | — |
| `POST /api/doctors` | JSON | 10 | admin, admin_canvas, doctor_groups, doctors, migrate, plan_tpl, rooms | 1058 | — |
| `POST /api/doctors/colors` | JSON | 4 | doctors, plan_tpl | 191 | — |
| `GET /api/doctors/{dk}` | JSON | 6 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, stats_api, tarife, waitlist | 2168 | — |
| `POST /api/doctors/{dk}` | JSON | 29 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, stats_api, tarife, waitlist | 2168 | — |
| `POST /api/doctors/{dk}/parallel` | JSON | 15 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, stats_api, tarife, waitlist | 2168 | — |
| `POST /api/doctors/{dk}/photo` | JSON | 8 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, stats_api, tarife, waitlist | 2168 | — |
| `POST /api/doctors/{dk}/photo/delete` | JSON | 7 | admin, admin_canvas, day_actions, day_forms, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, review3, rooms, stats_api, tarife, waitlist | 2168 | — |
| `POST /api/doctors/{dk}/services` | JSON | 12 | admin, admin_canvas, day_actions, day_forms, demo, doctor_groups, doctor_rights, doctors, gcal_doctor, hold, next_visit, page_cache, perio_api, pin, plan_tpl, recall, review2, review3, rooms, settings_api, settings_stale, stats_api, tarife, tray, visit_tpl, waitlist | 2846 | — |
| `GET /api/gdoc` | JSON | 5 | gcal_doctor | 79 | — |
| `POST /api/gdoc/level` | JSON | 16 | gcal_doctor, pin | 424 | — |
| `GET /api/gdoc/{dk}` | JSON | 7 | gcal_doctor, pin | 424 | — |
| `POST /api/gdoc/{dk}/cancel` | JSON | 7 | backup, gcal_doctor, gcal_link, lab, pin, privacy, scan, schedule_api, stock, waitlist | 1752 | — |
| `POST /api/gdoc/{dk}/check` | JSON | 10 | app_phones, gcal_auto, gcal_doctor, gcal_link, notices, notices_api, noutati, pimport, pin, settings_api, stock, tarife | 1726 | — |
| `POST /api/gdoc/{dk}/connect` | JSON | 12 | gcal_doctor, gcal_link, pin | 511 | — |
| `POST /api/gdoc/{dk}/disconnect` | JSON | 13 | gcal_auto, gcal_doctor, gcal_link, pin | 638 | — |
| `GET /google/back/medic` | HTML | 6 | gcal_doctor, gwrite, page_cache | 159 | — |

## Статистика — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/casa` | HTML | 13 | admin, desk, pin, stats_api, theme | 977 | — |
| `GET /admin/stats` | HTML | 18 | admin, anamneza, demo, patients_api, pin, review3, stats_api | 1056 | stats |
| `GET /api/stats` | JSON | 22 | admin, backup, demo, hardening, hold, orders, pimport, pin, rooms, schedule_api, stats_api | 1990 | — |

## QR — группа 1


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /qr` | other | 5 | admin, settings_api | 623 | — |

## Пациенты — группа 2


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/doc/{doc_id}` | FILE | 25 | backup, hardening, patient_card, privacy, scan, sign | 775 | — |
| `GET /admin/patient/{pid}` | HTML | 13 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | patient_card |
| `GET /admin/patient/{pid}/acord` | HTML | 16 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/anamneza/print` | HTML | 14 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/deviz` | HTML | 12 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/export` | FILE | 20 | activity, admin, anamneza, backup, dbcrypt, demo, guards, hold, lab, license_existing, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, pin, plan_acord, privacy, recall, review2, rooms, settings_api, settings_stale, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 4605 | — |
| `GET /admin/patient/{pid}/fisa043` | HTML | 29 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/odontograma` | HTML | 16 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | odontogram |
| `GET /admin/patient/{pid}/parodontograma` | HTML | 16 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | perio |
| `GET /admin/patient/{pid}/parodontograma/print` | HTML | 19 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/plan-acord` | HTML | 17 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patient/{pid}/sign/{key}` | HTML | 10 | activity, anamneza, demo, guards, hold, lab, migrate, mkt, ocluzie, odontogram_api, page_cache, patient_card, patients_api, perio, perio_api, plan_acord, privacy, recall, review2, rooms, sign, sms, stock, teeth, theme, visit, visit_api, waitlist | 3266 | — |
| `GET /admin/patients.xlsx` | FILE | 45 | admin, hold, patients_api, pimport, pin | 1131 | — |
| `GET /admin/patients/import` | HTML | 6 | pimport | 257 | patients_import |
| `GET /admin/search` | HTML | 21 | admin, anamneza, demo, patient_card, patients_api, pimport, pin | 1396 | patients_search |
| `GET /admin/visit/{appt_id}` | HTML | 17 | patient_card, talon, visit, visit_api | 345 | visit |
| `POST /api/documents/{doc_id}/open` | JSON | 6 | hardening, license_gate, patient_card, stock | 454 | — |
| `GET /api/patients` | JSON | 32 | admin, anamneza, appt_pick, backup, booking, dbcrypt, demo, doctors, gcal, license_email, license_existing, license_gate, license_page, license_renew, license_terms, migrate, notices, odontogram_api, page_cache, patient_card, patients_api, paylink, perio, perio_api, pimport, pin, plan_acord, privacy, react_default, review2, scan, sign, stats_api, teeth, waitlist | 4022 | — |
| `POST /api/patients` | JSON | 20 | admin, anamneza, appt_pick, backup, booking, dbcrypt, demo, doctors, gcal, license_email, license_existing, license_gate, license_page, license_renew, license_terms, migrate, notices, odontogram_api, page_cache, patient_card, patients_api, paylink, perio, perio_api, pimport, pin, plan_acord, privacy, react_default, review2, scan, sign, stats_api, teeth, waitlist | 4022 | — |
| `GET /api/patients/summary` | JSON | 33 | admin, doctors, gcal, patients_api, pimport | 972 | — |
| `GET /api/patients/{pid}` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/activity` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/alerts` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/alerts/{aid}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `POST /api/patients/{pid}/anamneza` | JSON | 27 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/appoint` | JSON | 17 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/archive` | JSON | 11 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/bridges` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/bridges/{bid}/delete` | JSON | 10 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `POST /api/patients/{pid}/doctor` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/documents` | JSON | 10 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/documents/{doc_id}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `POST /api/patients/{pid}/erase` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/forms/{key}/sign` | JSON | 37 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/mkt` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/ocluzie` | JSON | 21 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/odontogram` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/odontogram/compare` | JSON | 26 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/odontogram/preview` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/payments` | JSON | 11 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/payments/{pay_id}/delete` | JSON | 8 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `GET /api/patients/{pid}/peek` | JSON | 8 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/perio` | JSON | 8 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/perio/exams` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/perio/{eid}` | JSON | 22 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/perio/{eid}/delete` | JSON | 14 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `POST /api/patients/{pid}/plan` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/plan/from-template` | JSON | 19 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/plan/save-template` | JSON | 13 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/plan/templates` | JSON | 15 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/plan/{item_id}/delete` | JSON | 7 | activity, admin, admin_canvas, anamneza, app_phones, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plan_tpl, plink, privacy, react_default, recall, registre, review2, rooms, scan, schedule_api, security_screen, settings_api, settings_stale, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, theme, visit, visit_api, visit_tpl, waitlist | 6656 | — |
| `POST /api/patients/{pid}/plan/{item_id}/edit` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/plan/{item_id}/status` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, chair, copie, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, late, license_existing, license_gate, migrate, mkt, next_visit, ocluzie, odontogram_api, panel_model, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, talon, tarife, teeth, theme, tray, visit, visit_api, visit_tpl, waitlist | 6421 | — |
| `POST /api/patients/{pid}/profile` | JSON | 15 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/scan/cancel` | JSON | 5 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/scan/finish` | JSON | 25 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/scan/page` | JSON | 16 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/patients/{pid}/slots` | JSON | 9 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/sms-off` | JSON | 12 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/teeth` | JSON | 18 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `POST /api/patients/{pid}/teeth/{tooth}` | JSON | 14 | activity, admin, admin_canvas, anamneza, appt_pick, backup, booking, day_actions, day_forms, demo, desk, doctor_rights, doctors, gcal, hardening, hold, lab, license_existing, license_gate, migrate, mkt, ocluzie, odontogram_api, patient_card, patients_api, perio, perio_api, pimport, pin, plan_acord, plan_insert, plink, privacy, react_default, recall, review2, rooms, scan, schedule_api, sign, sms, stats_api, stock, stock_tc, structure, tarife, teeth, visit, visit_api, visit_tpl, waitlist | 5938 | — |
| `GET /api/pimport` | JSON | 11 | pimport | 257 | — |
| `POST /api/pimport/check` | JSON | 42 | pimport | 257 | — |
| `GET /api/pimport/model.xlsx` | FILE | 10 | pimport | 257 | — |
| `POST /api/pimport/report` | FILE | 23 | pimport | 257 | — |
| `POST /api/pimport/run` | JSON | 77 | pimport | 257 | — |
| `POST /api/pimport/undo` | JSON | 48 | pimport | 257 | — |
| `GET /api/scan/status` | JSON | 6 | scan | 25 | — |
| `GET /api/visits/{aid}` | JSON | 10 | chair, day_forms, hold, patient_card, plan_acord, privacy, schedule_api, stock_tc, visit, visit_api, visit_tpl | 1176 | — |
| `POST /api/visits/{aid}` | JSON | 27 | chair, day_forms, hold, patient_card, plan_acord, privacy, schedule_api, stock_tc, visit, visit_api, visit_tpl | 1176 | — |
| `GET /api/visits/{aid}/template` | JSON | 13 | chair, day_forms, hold, patient_card, plan_acord, privacy, schedule_api, stock_tc, visit, visit_api, visit_tpl | 1176 | — |

## Журнал — группа 5


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin` | HTML | 7 | admin, admin_canvas, api, backup, cereri_ecran, cont_link, dbcrypt, demo, desk, dev, doctor_groups, doctor_rights, doctors, gcal, gcal_doctor, hardening, hold, inbox, lab, lab_pages, license_email, license_existing, license_gate, license_page, license_renew, license_terms, migrate, notices, notices_api, noutati, orders, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, plink, react_default, recall, registre, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, split, stats_api, stock, stock_tc, structure, talon, tarife, theme, update_server, visit_api, visit_tpl, waitlist | 6811 | schedule_dash |
| `GET /admin/all` | HTML | 12 | admin, admin_canvas, cereri_ecran, demo, doctor_rights, doctors, gcal, hold, notices_api, pin, schedule_api, stats_api, visit_api | 1857 | schedule_all |
| `GET /admin/cabinet` | HTML | 10 | chair, doctor_rights | 131 | chair |
| `GET /admin/doctor/{dk}` | HTML | 15 | admin, doctor_rights, pin, schedule_api, talon | 1068 | schedule_doctor |
| `GET /admin/export.xlsx` | FILE | 45 | admin, doctor_rights, hold, pin, rooms | 1036 | — |
| `GET /admin/google` | HTML | 4 | gcal, plan_tpl, settings_api | 512 | gcal |
| `GET /admin/locuri` | HTML | 7 | waitlist | 202 | schedule_places |
| `GET /admin/visit/{appt_id}/talon` | HTML | 17 | patient_card, talon, visit, visit_api | 345 | — |
| `GET /admin/week` | HTML | 9 | admin, demo, schedule_api | 670 | schedule_week |
| `GET /api/chair` | JSON | 28 | admin, chair, doctor_rights, hold, rooms | 742 | — |
| `GET /api/gcal` | JSON | 6 | gcal, gcal_auto, gcal_doctor, migrate | 623 | — |
| `POST /api/gcal/auto` | JSON | 12 | gcal_auto | 127 | — |
| `POST /api/gcal/batch/check` | JSON | 14 | gcal_auto | 127 | — |
| `POST /api/gcal/batch/run` | JSON | 24 | gcal_auto | 127 | — |
| `POST /api/gcal/clear` | JSON | 5 | gcal, gcal_link, pin | 599 | — |
| `POST /api/gcal/events/{eid}/cancel-appt` | other | 5 | gcal, gcal_auto, rooms | 455 | — |
| `POST /api/gcal/events/{eid}/follow` | other | 5 | gcal, gcal_auto, rooms | 455 | — |
| `POST /api/gcal/events/{eid}/keep` | other | 5 | app_phones, gcal, gcal_auto, rooms | 465 | — |
| `POST /api/gcal/events/{eid}/link` | JSON | 9 | app_phones, gcal, gcal_auto, rooms, talon | 500 | — |
| `POST /api/gcal/events/{eid}/move` | JSON | 14 | booking, day_actions, day_forms, doctor_rights, doctor_windows, gcal, gcal_auto, lab, notices_api, pimport, plink, rooms, schedule_api, sms, tray, waitlist | 2222 | — |
| `POST /api/gcal/events/{eid}/skip` | JSON | 9 | gcal, gcal_auto, rooms, stock_tc | 504 | — |
| `POST /api/gcal/file` | JSON | 20 | gcal | 167 | — |
| `POST /api/gcal/google/calendar` | JSON | 15 | gcal_auto, gcal_link | 214 | — |
| `POST /api/gcal/google/cancel` | JSON | 5 | gcal_link | 87 | — |
| `POST /api/gcal/google/check` | JSON | 8 | gcal_auto, gcal_link | 214 | — |
| `POST /api/gcal/google/connect` | JSON | 10 | gcal_link | 87 | — |
| `POST /api/gcal/google/disconnect` | JSON | 10 | gcal_auto, gcal_link | 214 | — |
| `POST /api/gcal/moves/undo` | JSON | 13 | gcal_auto | 127 | — |
| `POST /api/gcal/sms` | JSON | 10 | gcal_auto | 127 | — |
| `POST /api/gcal/source` | JSON | 11 | gcal, gcal_link | 254 | — |
| `POST /api/schedule/appointments` | JSON | 42 | activity, admin, admin_canvas, appt_pick, cereri_ecran, chair, day_actions, day_forms, desk, doctor_windows, doctors, gcal_auto, hardening, hold, late, next_visit, page_cache, patient_card, patients_api, plan_acord, privacy, react_default, schedule_api, stats_api, tray, visit, visit_api, visit_tpl | 2486 | — |
| `POST /api/schedule/appointments/{aid}/late/seen` | JSON | 15 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/comment` | JSON | 15 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/duration` | JSON | 14 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/earlier` | JSON | 15 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/link` | JSON | 20 | activity, admin, admin_canvas, app_phones, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4723 | — |
| `POST /api/schedule/appointments/{appt_id}/move` | JSON | 28 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4713 | — |
| `GET /api/schedule/appointments/{appt_id}/next` | JSON | 22 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `GET /api/schedule/appointments/{appt_id}/next/place` | JSON | 20 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/room` | JSON | 14 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `GET /api/schedule/appointments/{appt_id}/service` | JSON | 16 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/service` | JSON | 14 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `POST /api/schedule/appointments/{appt_id}/status` | JSON | 22 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plan_acord, plan_insert, plink, privacy, recall, review2, rooms, scan, schedule_api, sms, stats_api, stock_tc, talon, tarife, theme, tray, visit, visit_api, visit_tpl, waitlist | 4817 | — |
| `GET /api/schedule/appointments/{appt_id}/wa` | JSON | 19 | activity, admin, admin_canvas, booking, chair, copie, day_actions, day_forms, desk, doctor_rights, doctor_windows, doctors, gcal_auto, hold, lab, late, migrate, next_visit, notices_api, odontogram_api, panel_model, patient_card, patients_api, pimport, plink, privacy, recall, rooms, schedule_api, sms, stats_api, talon, tarife, theme, tray, visit, visit_api, waitlist | 4546 | — |
| `GET /api/schedule/canvas` | JSON | 5 | admin_canvas, doctor_rights, harness_clock, schedule_api | 463 | — |
| `GET /api/schedule/cerere/{cid}` | JSON | 10 | cereri_ecran | 67 | — |
| `GET /api/schedule/day` | JSON | 19 | admin, day_actions, day_forms, desk, doctor_rights, hold, lab, late, migrate, next_visit, pin, recall, rooms, schedule_api, tarife, tray | 2363 | — |
| `POST /api/schedule/desk/call/{aid}` | JSON | 23 | admin_canvas, desk, doctor_rights, gcal_auto, plink, privacy, schedule_api, theme, tray | 1112 | — |
| `GET /api/schedule/inbox/{id}` | JSON | 10 | **—** | — | — |
| `POST /api/schedule/inbox/{id}/close` | JSON | 9 | plink, stock, stock_tc | 282 | — |
| `GET /api/schedule/live` | JSON | 12 | admin, demo, desk, doctor_rights, lab, next_visit, plink, recall, rooms, schedule_api, waitlist | 1680 | — |
| `POST /api/schedule/notes` | JSON | 16 | admin, admin_canvas, booking, chair, day_actions, day_forms, doctor_rights, hold, next_visit, rooms, schedule_api, tray | 1495 | — |
| `GET /api/schedule/patient/{pid}/marks` | JSON | 6 | lab, schedule_api | 469 | — |
| `POST /api/schedule/pick/match` | JSON | 15 | appt_pick, patients_api | 100 | — |
| `POST /api/schedule/pick/recent` | JSON | 16 | appt_pick, patients_api | 100 | — |
| `GET /api/schedule/places` | JSON | 14 | waitlist | 202 | — |
| `POST /api/schedule/places/{offer_id}/drop` | JSON | 8 | waitlist | 202 | — |
| `POST /api/schedule/places/{offer_id}/move` | JSON | 10 | booking, day_actions, day_forms, doctor_rights, doctor_windows, gcal, gcal_auto, lab, notices_api, pimport, plink, rooms, schedule_api, sms, tray, waitlist | 2222 | — |
| `POST /api/schedule/places/{offer_id}/probe` | JSON | 10 | waitlist | 202 | — |
| `POST /api/schedule/places/{offer_id}/send` | JSON | 9 | sms, waitlist | 492 | — |
| `POST /api/schedule/sms-of` | JSON | 9 | pimport, sms | 547 | — |
| `GET /api/schedule/tray` | JSON | 7 | tray | 61 | — |
| `GET /api/schedule/week` | JSON | 10 | admin, doctor_rights, hold, schedule_api | 803 | — |
| `GET /google/back` | HTML | 6 | gapi, gcal_link, page_cache | 185 | — |

## Точка входа — не мигрирует


⛔ Аварийные и служебные маршруты: остаются серверными (§27).


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/license` | HTML | 7 | cont_link, demo, gcal_doctor, gcal_link, license_email, license_existing, license_page, license_renew, license_terms, notices, page_cache, paylink, security_screen, settings_stale, structure | 935 | — |
| `POST /admin/license` | 303 | 22 | cont_link, demo, gcal_doctor, gcal_link, license_email, license_existing, license_page, license_renew, license_terms, notices, page_cache, paylink, security_screen, settings_stale, structure | 935 | — |
| `POST /admin/license/email/change` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/code` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/confirm` | other | 3 | license_email | 39 | — |
| `POST /admin/license/email/later` | 303 | 6 | license_email | 39 | — |
| `POST /admin/license/renew` | 303 | 8 | license_email, license_renew, license_terms, paylink, settings_stale | 284 | — |
| `POST /admin/license/request` | 303 | 15 | license_page, license_renew, license_terms, settings_stale | 262 | — |
| `POST /admin/license/terms` | 303 | 10 | license_terms, settings_stale | 89 | — |
| `POST /admin/license/verify` | 303 | 9 | license_renew, settings_stale | 161 | — |
| `GET /admin/login` | HTML | 39 | admin, api, backup, cereri_ecran, chair, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, license_email, license_gate, license_page, license_renew, migrate, netcheck, notices_api, noutati, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, react_default, recall, registre, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, stats_api, stock, stock_tc, talon, tarife, theme, visit_api, visit_tpl, waitlist | 5399 | — |
| `POST /admin/login` | 303 | 25 | admin, api, backup, cereri_ecran, chair, cont_link, demo, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, license_email, license_gate, license_page, license_renew, migrate, netcheck, notices_api, noutati, page_cache, patient_card, patients_api, paylink, pimport, pin, plan_tpl, react_default, recall, registre, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, stats_api, stock, stock_tc, talon, tarife, theme, visit_api, visit_tpl, waitlist | 5399 | — |
| `GET /admin/logout` | 303 | 6 | demo, page_cache, pin | 417 | — |
| `GET /admin/recover` | HTML | 12 | dbcrypt, hardening, noutati, page_cache | 277 | — |
| `POST /admin/recover` | HTML | 17 | dbcrypt, hardening, noutati, page_cache | 277 | — |
| `POST /admin/security/ack` | 303 | 8 | orders, pin, settings_stale | 450 | — |
| `GET /admin/setup` | HTML | 14 | api, backup, cereri_ecran, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, migrate, notices_api, noutati, page_cache, patient_card, patients_api, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, stats_api, stock, stock_tc, tarife, visit_api, visit_tpl, waitlist | 4408 | — |
| `POST /admin/setup` | HTML | 29 | api, backup, cereri_ecran, desk, doctor_rights, doctors, gcal, gcal_doctor, hardening, lab, lab_pages, migrate, notices_api, noutati, page_cache, patient_card, patients_api, pimport, pin, plan_tpl, recall, registre, review2, review3_auth, schedule_api, security_screen, settings_api, settings_stale, sms, stats_api, stock, stock_tc, tarife, visit_api, visit_tpl, waitlist | 4408 | — |
| `POST /admin/setup/ask` | 303 | 13 | pin | 345 | — |
| `POST /api/auth/login` | JSON | 25 | cereri_ecran, hardening, license_gate, pin, structure | 667 | — |
| `POST /api/auth/logout` | JSON | 8 | license_gate, pin | 370 | — |
| `GET /api/license` | JSON | 6 | demo, license_existing, license_page, license_renew, license_state, structure | 503 | — |
| `POST /api/license/terms` | JSON | 10 | license_terms, pin | 391 | — |
| `GET /api/licenses` | JSON | 5 | foreign | 6 | — |
| `GET /api/licenses/{group}/{n}` | JSON | 10 | foreign | 6 | — |
| `GET /clinic-logo` | other | 14 | settings_api, theme | 456 | — |
| `GET /cont/{ticket}` | HTML | 9 | app_phones, cont_link | 29 | — |
| `GET /favicon.ico` | other | 5 | admin, demo | 397 | — |
| `GET /health` | other | 4 | admin, demo, guards, hardening, harness_client, harness_ports, netcheck, pin | 971 | — |
| `GET /icon-{px}.png` | other | 11 | admin, demo | 397 | — |
| `GET /manifest.webmanifest` | other | 19 | admin, demo | 397 | — |
| `GET /plata/{ticket}` | HTML | 9 | cont_link, paylink, sms | 347 | — |
| `GET /static/{kind}/{name}` | other | 19 | admin, api, demo, dev, doctors, odontogram_api, page_cache, patient_card, patients_api, perio_api, schedule_api, settings_api, split, structure, theme, visit_api | 2728 | — |

## Прочее — не мигрирует


⛔ Аварийные и служебные маршруты: остаются серверными (§27).


| Маршрут | Тип | стр | Наборы | Проверок | Экран React |
|---|---|---|---|---|---|
| `GET /admin/cereri` | HTML | 6 | cereri, cereri_ecran, page_cache | 122 | cereri |
| `GET /admin/lab` | HTML | 5 | demo, lab, lab_pages | 268 | lab |
| `GET /admin/lab/{oid}/tipar` | HTML | 9 | lab, stock | 342 | — |
| `GET /admin/migration` | HTML | 43 | guards, page_cache, split | 133 | — |
| `POST /admin/migration/confirm` | 303 | 31 | split | 45 | — |
| `GET /admin/rechemari` | HTML | 5 | recall | 166 | recall |
| `GET /admin/registre` | HTML | 5 | demo, registre | 196 | registre |
| `GET /admin/registre/excel/{form}` | FILE | 11 | registre | 134 | — |
| `GET /admin/registre/tipar/{form}` | HTML | 20 | registre | 134 | — |
| `GET /admin/settings/lab` | HTML | 4 | lab_pages | 10 | settings_lab |
| `GET /admin/settings/registre` | HTML | 4 | pin, registre, settings_api | 767 | settings_registre |
| `GET /admin/settings/stoc` | HTML | 4 | settings_api | 288 | settings_stock |
| `GET /admin/stoc` | HTML | 4 | demo, stock | 208 | stock |
| `GET /admin/stoc/cumparat/tipar` | HTML | 5 | stock | 146 | — |
| `GET /admin/stoc/miscari.xlsx` | FILE | 11 | stock | 146 | — |
| `GET /admin/tarife` | HTML | 5 | tarife | 90 | tarife |
| `GET /admin/tarife.xlsx` | FILE | 8 | tarife | 90 | — |
| `GET /api/cereri` | JSON | 14 | cereri_ecran | 67 | — |
| `POST /api/cereri/{cid}/mark` | JSON | 8 | cereri_ecran, recall | 233 | — |
| `POST /api/cereri/{cid}/reopen` | JSON | 7 | cereri_ecran | 67 | — |
| `GET /api/lab` | other | 4 | demo, lab | 258 | — |
| `GET /api/lab/due` | JSON | 12 | lab | 196 | — |
| `GET /api/lab/form` | other | 4 | lab | 196 | — |
| `POST /api/lab/order` | JSON | 8 | lab, privacy, schedule_api, waitlist | 855 | — |
| `GET /api/lab/order/{oid}` | other | 4 | lab, privacy, schedule_api, waitlist | 855 | — |
| `POST /api/lab/order/{oid}` | other | 4 | lab, privacy, schedule_api, waitlist | 855 | — |
| `POST /api/lab/order/{oid}/cancel` | other | 4 | backup, gcal_doctor, gcal_link, lab, privacy, scan, schedule_api, stock, waitlist | 1407 | — |
| `POST /api/lab/order/{oid}/etapa` | other | 4 | lab, privacy, schedule_api, waitlist | 855 | — |
| `POST /api/lab/order/{oid}/refacere` | other | 4 | lab, privacy, schedule_api, waitlist | 855 | — |
| `POST /api/lab/order/{oid}/step` | other | 4 | app_phones, lab, privacy, schedule_api, waitlist | 865 | — |
| `POST /api/lab/order/{oid}/undo` | other | 4 | gcal_auto, lab, pimport, privacy, schedule_api, stock, stock_tc, waitlist | 1434 | — |
| `GET /api/lab/patient/{pid}` | other | 4 | lab | 196 | — |
| `GET /api/notices` | JSON | 7 | cereri, cereri_ecran, hold, notices_api, noutati, pin | 729 | — |
| `POST /api/notices/read` | JSON | 20 | notices_api | 52 | — |
| `GET /api/recall` | JSON | 21 | demo, migrate, pimport, recall | 735 | — |
| `POST /api/recall/mark` | JSON | 26 | recall | 166 | — |
| `POST /api/recall/sms` | JSON | 27 | recall | 166 | — |
| `GET /api/registre` | JSON | 5 | demo, migrate, registre | 446 | — |
| `POST /api/registre/257` | other | 4 | registre | 134 | — |
| `POST /api/registre/257/{row_id}/bio` | other | 4 | registre | 134 | — |
| `POST /api/registre/257/{row_id}/finish` | other | 5 | registre, scan | 159 | — |
| `POST /api/registre/501` | other | 4 | registre | 134 | — |
| `POST /api/registre/501/{row_id}/off` | other | 4 | app_phones, registre, settings_api, structure | 590 | — |
| `POST /api/registre/502` | other | 4 | migrate, registre | 384 | — |
| `POST /api/registre/502/{row_id}/sup` | other | 4 | registre | 134 | — |
| `POST /api/registre/{form}/{row_id}/delete` | JSON | 11 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, teeth, theme | 3191 | — |
| `POST /api/registre/{form}/{row_id}/fix` | other | 4 | migrate, pin, registre | 729 | — |
| `GET /api/settings/lab` | other | 4 | lab | 196 | — |
| `POST /api/settings/lab/item` | JSON | 8 | lab, privacy, schedule_api, waitlist | 855 | — |
| `POST /api/settings/lab/item/{lab_id}/delete` | JSON | 8 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, teeth, theme | 3191 | — |
| `POST /api/settings/lab/prefs` | other | 4 | lab, pin | 541 | — |
| `GET /api/settings/registre` | JSON | 4 | pin, registre | 479 | — |
| `POST /api/settings/registre/item` | JSON | 21 | migrate, pin, registre | 729 | — |
| `POST /api/settings/registre/lamp/{lamp_id}/new` | other | 4 | app_people, app_phones, pin, plink, registre, waitlist | 789 | — |
| `GET /api/stock` | other | 4 | demo, stock, stock_tc | 257 | — |
| `GET /api/stock/buy` | other | 4 | stock | 146 | — |
| `POST /api/stock/doc` | JSON | 8 | stock, stock_tc | 195 | — |
| `GET /api/stock/doc/{doc_id}` | other | 4 | stock, stock_tc | 195 | — |
| `POST /api/stock/doc/{doc_id}` | other | 4 | stock, stock_tc | 195 | — |
| `POST /api/stock/doc/{doc_id}/close` | JSON | 8 | plink, stock, stock_tc | 282 | — |
| `POST /api/stock/doc/{doc_id}/delete` | other | 4 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, stock_tc, teeth, theme | 3240 | — |
| `POST /api/stock/doc/{doc_id}/storno` | other | 6 | stock, stock_tc | 195 | — |
| `POST /api/stock/doc/{doc_id}/sums` | other | 6 | stock, stock_tc | 195 | — |
| `GET /api/stock/docs` | other | 4 | stock | 146 | — |
| `GET /api/stock/import` | JSON | 8 | stock | 146 | — |
| `POST /api/stock/import/check` | JSON | 26 | stock | 146 | — |
| `POST /api/stock/import/run` | JSON | 18 | stock | 146 | — |
| `POST /api/stock/import/{doc_id}/undo` | other | 6 | gcal_auto, lab, pimport, privacy, stock, stock_tc | 959 | — |
| `POST /api/stock/item` | JSON | 8 | plan_insert, privacy, stock, stock_tc | 435 | — |
| `GET /api/stock/item/{item_id}` | other | 4 | stock | 146 | — |
| `POST /api/stock/item/{item_id}/delete` | other | 4 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, teeth, theme | 3191 | — |
| `POST /api/stock/move/{mid}/undo` | other | 4 | gcal_auto, lab, pimport, privacy, stock, stock_tc | 959 | — |
| `GET /api/stock/moves` | other | 4 | stock | 146 | — |
| `POST /api/stock/open` | other | 4 | stock | 146 | — |
| `POST /api/stock/order` | other | 4 | stock | 146 | — |
| `POST /api/stock/order/{item_id}/cancel` | other | 4 | backup, gcal_doctor, gcal_link, lab, privacy, scan, schedule_api, stock, waitlist | 1407 | — |
| `POST /api/stock/out` | other | 4 | privacy, stock, stock_tc | 379 | — |
| `GET /api/stock/patient/{pid}` | other | 5 | stock | 146 | — |
| `GET /api/stock/plan-pending` | other | 4 | stock_tc | 49 | — |
| `GET /api/stock/plan/{plan_item_id}` | other | 4 | plan_insert, privacy, stock_tc | 289 | — |
| `POST /api/stock/plan/{plan_item_id}/consume` | other | 4 | plan_insert, privacy, stock_tc | 289 | — |
| `POST /api/stock/plan/{plan_item_id}/skip` | other | 4 | gcal, gcal_auto, plan_insert, privacy, stock_tc | 583 | — |
| `POST /api/stock/plan/{plan_item_id}/undo` | JSON | 8 | gcal_auto, lab, pimport, plan_insert, privacy, stock, stock_tc | 1015 | — |
| `POST /api/stock/prefs` | other | 4 | pin, stock, stock_tc | 540 | — |
| `GET /api/stock/report` | other | 4 | stock_tc | 49 | — |
| `POST /api/stock/supplier` | JSON | 8 | stock | 146 | — |
| `POST /api/stock/supplier/{sid}/delete` | other | 4 | activity, admin, app_phones, doctors, hardening, lab, license_gate, migrate, odontogram_api, patient_card, perio, perio_api, pin, plan_acord, plan_tpl, privacy, registre, security_screen, settings_api, settings_stale, stock, teeth, theme | 3191 | — |
| `GET /api/stock/tehcard` | other | 4 | stock_tc | 49 | — |
| `POST /api/stock/tehcard/replace` | other | 4 | stock_tc | 49 | — |
| `POST /api/stock/tehcard/{service_id}` | other | 4 | plan_insert, stock_tc | 105 | — |
| `GET /api/tarife` | JSON | 4 | pin, plan_tpl, stats_api, tarife | 585 | — |
| `POST /api/tarife` | JSON | 18 | pin, plan_tpl, stats_api, tarife | 585 | — |
| `POST /api/tarife/import/check` | JSON | 12 | tarife | 90 | — |
| `POST /api/tarife/import/run` | JSON | 23 | tarife | 90 | — |

## Колонки-состояния


`Экран React` — имя РЕАЛИЗОВАННОЙ поверхности; старой страницы у неё нет (сняты по разделам 12–13.10, `legacy-removal.md`; ключ `ui.react` и `?ui=legacy` сняты там же). `—` значит «страница серверная по замыслу» — печать и аварийные экраны.


## Самые тяжёлые обработчики


| стр | Маршрут | Наборов |
|---|---|---|
| 77 | `POST /api/pimport/run` | 1 |
| 58 | `GET /admin/settings/crypt/sheet` | 5 |
| 49 | `POST /admin/update/run` | 3 |
| 48 | `POST /api/pimport/undo` | 1 |
| 45 | `GET /admin/patients.xlsx` | 5 |
| 45 | `GET /admin/export.xlsx` | 5 |
| 43 | `GET /admin/migration` | 3 |
| 42 | `POST /api/pimport/check` | 1 |
| 42 | `POST /api/schedule/appointments` | 28 |
| 41 | `POST /api/settings/backup/auto` | 4 |
