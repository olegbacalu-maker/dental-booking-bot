import { roomTag, type Room } from './move'

/* Частые имена Молдовы, румынские и русские: по ним видно, где имя, а где фамилия, — порядок в справочнике
   клиники любой («Dr. Elena Rusu» у засева, «Dr. Nume Prenume» в подсказке поля). */
const GIVEN = new Set(`
adrian alexei alexandra alexandru alina ana anastasia andrei angela anna anatolie anton artiom artur aurel aurelia boris carolina
cezar constantin corina cristian cristina dan daniel daniela denis diana dina dmitri doina dorin dumitru eduard
ecaterina elena eugen eugenia felicia gabriel galina ghenadie gheorghe grigore igor ilie ina inga ion ioana irina iulia
iuliana iurie ivan larisa leonid lidia liliana lilia liviu lucia ludmila marcel maria mariana marina maxim mihaela mihai mircea mihail
nadejda natalia nicolae nichita nicoleta nina octavian oleg olga oxana pavel petru radu roman rodica ruslan
sergiu serghei silvia simion sofia sorin stanislav stefan stela svetlana tatiana teodor tudor valentina valentin valeria valeriu vadim vasile veaceslav
veronica victor victoria viorel viorica vitalie vladimir vladislav vlad zinaida
`.split(/\s+/).filter(Boolean))

const plain = (w: string) => w.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/** Фамилия и имя из одной строки справочника: без «Dr.»; не угадалось — первое слово фамилия, как в поле. */
export function splitName(full: string): { last: string; first: string } {
  const words = full.replace(/^\s*dr\.?\s+/i, '').trim().split(/\s+/).filter(Boolean)
  if (words.length < 2) return { last: words[0] ?? full.trim(), first: '' }
  const head = GIVEN.has(plain(words[0]!))
  const tail = GIVEN.has(plain(words[words.length - 1]!))
  if (head && !tail) return { last: words.slice(1).join(' '), first: words[0]! }
  return { last: words[0]!, first: words.slice(1).join(' ') }
}

/** Чип кабинетов шапки: «Cabinet 1» → «C1», «Chirurgie» → «Chi»; Control и дорожка без id («Principal») — не кабинет. */
export function roomChip(rooms: readonly Room[]): string {
  return rooms.filter((r) => r.id && !r.control && r.name)
    .map((r) => { const t = roomTag(r.name); return /^\d+$/.test(t) ? `C${t}` : t })
    .join(' · ')
}
