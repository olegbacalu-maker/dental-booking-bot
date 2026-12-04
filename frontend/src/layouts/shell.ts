/**
 * Модель оболочки — то, что сервер кладёт в узел монтирования атрибутом
 * `data-shell` (B1, контракт в docs/dentpilot-2/b1-contract.md).
 *
 * ⛔ Права приезжают РАЗРЕШЁННЫМИ (`can.money`), а не таблицей `PERMS`.
 * Скрытый пункт меню — удобство, а не защита: отказ по-прежнему выдаёт
 * `require()` в самом маршруте, и роль читается из файла по id при каждом
 * запросе, чтобы понижение действовало немедленно. Оболочка на этой модели
 * НЕ становится границей безопасности.
 *
 * ⚠️ Поля `html` у сигналов и `mark` у клиники — серверная проза, как у
 * `lan.py` и `crypt.py`: доказуемо значением здесь УСЛОВИЕ (`shown`), а не
 * формулировка. Второй экземпляр этих текстов в TSX разошёлся бы с первым.
 */

export interface NavItem {
  key: string
  /** Пустая строка — строка без ссылки (пункт-индикатор у того, кому страница закрыта). */
  href: string
  icon: string
  label: string
  /** Индикатор «пакет работает» у SMS: ok | off. */
  dot?: 'ok' | 'off'
  /** Предупреждение вместо точки — треугольник с подсказкой (SMS: осталось мало — правило
   *  «мало SMS» сервера, по штукам: 30 в платном пакете, 10 в пробном). */
  alert?: string
  /** Сколько ждёт человека в разделе (Google Calendar: события к переносу). */
  count?: number
}

export interface Signal {
  shown: boolean
  /** Готовая разметка баннера с сервера; пусто, когда `shown` ложно. */
  html: string
}

export interface ShellModel {
  identity: {
    name: string
    role: string
    role_label: string
    initials: string
    can: { money: boolean; settings: boolean; doctors: boolean; schedule_all: boolean
      /** «Rechemări» (29.10): список отзыва — стойка и директор; не прислано — нет. */
      recall?: boolean
      /** Каталог лабораторий: стойка и директор. */
      labs?: boolean
      /** Склад материалов: стойка и директор. */
      stock?: boolean
      /** Шаблоны клиники (консультации и плана): стойка и директор. */
      templates?: boolean
      /** Настройки клиники и справка: директор и, по его выбору, регистратура;
       *  не прислано — как `settings`. */
      clinic?: boolean }
    /** Ключ СВОЕГО врача, когда журнал сужен до него (роль `medic` с привязкой,
     *  22.10); пусто — журнал всех (`can.schedule_all`) или ничей (учётка без
     *  врача: записывать некуда, кнопки «Programare nouă» нет). Кому что
     *  показывать, решает сервер (`auth.schedule_scope`); это удобство, не
     *  защита — чужой визит отбивает сам маршрут. */
    doctor: string
  } | null
  /** `logo` — логотип карточки входа (экран PIN, B4.4): как у страницы входа,
   *  если клиника его загрузила; `logo_topbar` — тот же файл по галочке шапки. */
  clinic: { name: string; mark: string; logo_topbar: string; logo: string }
  runtime: { version: string; tz: string }
  /**
   * Окно «Despre DentPilot» (Т7, только в окне оболочки Tauri): `data` —
   * настоящая папка клиники (`layout.data_folder()`, ФАКТ, а не пересказ
   * раскладки; пусто у облака и исходников), `license_until` — «Valabil până
   * la» файла лицензии, как на её странице (пусто: файла нет или лицензия в
   * этой сборке не проверяется).
   */
  about: { data: string; license_until: string }
  /**
   * Дверь (B4.4): `pin` — вход по PIN-файлу, и смена человека идёт без
   * перезагрузки (экран PIN клиента); иначе «Ieșire din cont» остаётся
   * ссылкой на `/admin/logout` — в демо тот адрес отдаёт слот посетителя.
   * `backdrop` — фон страниц входа, SVG сервера (как `clinic.mark`).
   */
  entry: { pin: boolean; pin_max: number; backdrop: string }
  nav: { active: string; items: NavItem[]; sync: NavItem[] }
  /** `backup` — копии картотеки не в порядке (17.10): локальная не удалась,
   *  внешняя не удалась или старше трёх дней; только директору. */
  signals: { license: Signal; tamper: Signal; split: Signal; slot: Signal; setup: Signal; demo: Signal; backup: Signal }
  /** Непрочитанные в колокольчике шапки — число с первого кадра, до опроса `/api/notices`.
   *  Не в `signals`: там только полосы. Не прислано или null — никто не вошёл. */
  notices_unread?: number | null
  frame: {
    /** Заголовок страницы — имя РАЗДЕЛА (B5, шаг 10): «Pacienți», «Setări».
     *  Считает сервер по активному пункту меню; до 26.09 здесь стояло
     *  постоянное «Registrul Clinicii». */
    title: string
    sub: string
    /**
     * Навигация раздела — сегодня её печатает `_sec_page`, одну и ту же на всех
     * страницах настроек. Пустой список значит «у этого раздела крошки нет».
     * ⚠️ Форма та же, что у `nav.items`, и это не совпадение: обе — навигация
     * каркаса, и держать их разными структурами значило бы завести две формы
     * одного понятия.
     */
    crumbs: NavItem[]
    rail: boolean
    /** Плашка ответа после 303 с `?msg=`. */
    msg: string
    /** Уголок: знак со словом «DentPilot» — ссылка на сайт (06.10). `mark` —
     *  SVG сервера, как `clinic.mark`; открывать только с target=_blank. */
    site: { href: string; mark: string }
    feedback: { email: string; href: string }
    today: string
  }
}

/**
 * Модель со страницы. `null` — сервер её не положил, значит это ещё страница
 * со старой оболочкой: экран рисуется один, без каркаса.
 */
export function readShell(host: HTMLElement): ShellModel | null {
  const raw = host.dataset.shell
  if (!raw) return null
  try {
    return JSON.parse(raw) as ShellModel
  } catch {
    /* ⚠️ Молча не глотаем: без модели каркаса не будет вовсе, и пустой экран
       без единой строки в консоли — худший из возможных исходов. */
    console.error('DentPilot: data-shell не разбирается', raw.slice(0, 200))
    return null
  }
}
