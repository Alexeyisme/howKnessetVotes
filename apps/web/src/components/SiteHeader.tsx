"use client";

import Link from "next/link";
import { sectionPath, switchTerm, termNumber } from "@/lib/termScope";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { LANG_NAME, LOCALES, localize, type Locale } from "@/i18n/config";
import { SearchBox, type SearchBoxLabels } from "./SearchBox";

/** Layouts survive client navigation; everything dependent on the URL belongs here. */
// On a phone the row holds this many sections; the rest are under "more". Seven in a scrolling row showed three and
// a half with no hint of the others (79% of visitors are on a phone).
const PRIMARY = 4;

export function SiteHeader({ locale, brand, language, navigation, more, items, search, terms, termLabel, allTerms }:
  { locale: Locale; brand: string; language: string; navigation: string; more: string; items: [string, string, string?][]; search: SearchBoxLabels; terms: { value: string; label: string; dates: string; start: string; end: string | null }[]; termLabel: string; allTerms: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const params = useSearchParams();
  const query = params.toString();
  const term = termNumber(params.get("term"));
  const path = pathname.replace(/^\/(he|en|ru|ar)(?=\/|$)/, "") || "/";
  const section = path.split("/")[1] === "factions" ? "parties" : path.split("/")[1];
  const here = path + (query ? `?${query}` : "");
  return (
    <header className="site-header">
      <div className="wrap">
        <div className="header-row">
          <Link href={localize(locale, sectionPath("", term))} className="brand">{brand}</Link>
          <div className="header-tools">
            {path !== "/" && <>
              <div className="header-search"><SearchBox term={term} locale={locale} action={localize(locale, "/search")} labels={search} /></div>
              <Link href={localize(locale, sectionPath("search", term))} className="header-search-icon" aria-label={search.label}>
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
                  <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
                </svg>
              </Link>
            </>}
            <details className="lang-menu" key={pathname}>
              <summary aria-label={language}>{LANG_NAME[locale]}</summary>
              <nav aria-label={language}>
                {LOCALES.map((l) => (
                  <a key={l} href={localize(l, here)} hrefLang={l} lang={l} aria-current={l === locale ? "true" : undefined}
                     onClick={(event) => {
                       // Read at click time too: the quiz can pin the question order via history.replaceState.
                       event.currentTarget.href = localize(l, path + window.location.search) + window.location.hash;
                     }}>{LANG_NAME[l]}</a>
                ))}
              </nav>
            </details>
          </div>
        </div>
        {terms.length > 0 && <div className="term-scope">
          <label>{termLabel} <select value={term ?? ""} onChange={e => router.push(localize(locale, switchTerm(path, query, e.target.value, terms.find(x => x.value === e.target.value))))}>
            <option value="">{allTerms}</option>
            {terms.map(x => <option key={x.value} value={x.value} title={x.dates}>{x.label} · {"\u2066"}{x.start.slice(0, 4)}{x.end ? "–" + x.end.slice(0, 4) : ""}{"\u2069"}</option>)}
          </select></label>
          {term && <span className="term-dates">{terms.find(x => x.value === term)?.dates}</span>}
        </div>}
        <nav className="nav" aria-label={navigation}>
          {items.map(([key, label, short], i) => (
            <Link key={key} href={localize(locale, sectionPath(key, term))} aria-current={section === key ? "page" : undefined} className={i >= PRIMARY ? "nav-extra" : undefined}>
              {short ? <><span className="nav-long">{label}</span><span className="nav-short">{short}</span></> : label}
            </Link>
          ))}
          <details className="nav-more" key={pathname}>
            <summary aria-current={items.slice(PRIMARY).some(([key]) => key === section) ? "page" : undefined}>{more}</summary>
            <div>
              {items.slice(PRIMARY).map(([key, label]) => (
                <Link key={key} href={localize(locale, sectionPath(key, term))} aria-current={section === key ? "page" : undefined}>{label}</Link>
              ))}
            </div>
          </details>
        </nav>
      </div>
    </header>
  );
}
