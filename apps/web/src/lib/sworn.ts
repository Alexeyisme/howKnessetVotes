import type { Government } from "./api";
import type { Sworn } from "@/i18n/dict/ru";

/** What the "no coalition yet" texts say about a new Knesset's government: its number, prime minister (in the UI
 *  language) and the day it was sworn in; null while there is none. */
export function swornNote(g: Government | null, t: { person: (p: NonNullable<Government["prime_minister"]>) => string; date: (iso: string) => string }): Sworn | null {
  return g ? { number: g.number, pm: g.prime_minister ? t.person(g.prime_minister) : null, date: t.date(g.valid.valid_from) } : null;
}
