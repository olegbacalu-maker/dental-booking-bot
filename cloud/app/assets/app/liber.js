// Свободные часы врача на телефоне: то же правило, что `free_starts` в engine.py, и ещё не записанное с этого телефона занимает место.
const ACTIVE = ["confirmed", "waiting", "arrived"], CONTROL = "~control";
const STEP = 5, OFFER = 15;             // START_STEP и OFFER_STEP программы
const MOVE_FIT = 30;                    // столько минут переносимого визита обязано лежать в приёме
export const DUR_MAX = 240;
export const DURATIONS = [5, 10, 15, 20, 30, 45, 60, 90, 120];

export const durOk = (n) => Number.isInteger(n) && n >= STEP && n <= DUR_MAX && n % STEP === 0;
const over = (a, d, [x, y]) => a < y && x < a + d;

/** Занятое по кабинетам врача: заметка и бронь держат его целиком, дорожка Control — ни одного. */
function lanes(viz, cab) {
  const own = cab?.length ? cab : [""], out = new Map(own.map((id) => [id, []]));
  for (const v of viz) {
    if (!ACTIVE.includes(v.st)) continue;
    const span = [v.m, v.m + (v.d || 60)];
    if (v.tip) for (const lane of out.values()) lane.push(span);
    else if (v.cab !== CONTROL) out.get(out.has(v.cab) ? v.cab : own[0]).push(span);
  }
  return out;
}

/** Старты в минутах дня. `now` — минута дня клиники, null — день не сегодняшний; `move` — визит уже стоит. */
export function starts({ viz, wins, cab, dur, now = null, move = false }) {
  const step = dur < OFFER ? STEP : OFFER, need = move ? Math.min(dur, MOVE_FIT) : dur, busy = [...lanes(viz, cab).values()], out = new Set();
  for (const [a, b] of wins || []) {
    for (let at = a; at + need <= b; at += step) if ((now === null || at > now) && busy.some((lane) => !lane.some((s) => over(at, dur, s)))) out.add(at);
  }
  return [...out].sort((x, y) => x - y);
}

/** Визиты дня вместе со своими ждущими: ждущая запись встаёт в первый свободный кабинет, как её поставит программа. `mine` — [{m, d}]. */
export function withMine(viz, mine, cab) {
  const out = [...viz];
  for (const x of mine) {
    const at = lanes(out, cab), free = [...at].find(([, lane]) => !lane.some((s) => over(x.m, x.d, s)));
    out.push({ m: x.m, d: x.d, st: "confirmed", cab: (free || [...at][0])[0] });
  }
  return out;
}
