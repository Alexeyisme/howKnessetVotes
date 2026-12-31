// Locale routing (docs/roadmap.md L3). Every page lives under /ru, /en or /he. A path without a locale (old links,
// the bare domain) redirects to the visitor's language: the last one they picked (cookie), else the browser's
// Accept-Language, else Russian. Locale paths pass through with the unprefixed path in a
// request header for the language switcher and hreflang links.

import { NextResponse, type NextRequest } from "next/server";
import { DEFAULT_LOCALE, fromAcceptLanguage, isLocale, LOCALE_COOKIE, PATH_HEADER } from "@/i18n/config";

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const first = pathname.split("/")[1];

  // Old quiz links sent answers in the query. Redirect before rendering or loading analytics.
  if ((pathname === "/match" || (isLocale(first) && pathname === `/${first}/match`)) &&
      (request.nextUrl.searchParams.has("a") || request.nextUrl.searchParams.has("step"))) {
    const url = request.nextUrl.clone();
    const answers = url.searchParams.get("a") ?? "";
    const step = url.searchParams.get("step") ?? "";
    url.searchParams.delete("a");
    url.searchParams.delete("step");
    if (url.searchParams.has("q") && /^[fas]{1,12}$/.test(answers)) {
      url.hash = "a=" + answers + (/^\d{1,2}$/.test(step) ? "&step=" + step : "");
    }
    const res = NextResponse.redirect(url);
    res.headers.set("Cache-Control", "private, no-store");
    res.headers.set("Referrer-Policy", "no-referrer");
    return res;
  }

  if (isLocale(first)) {
    const headers = new Headers(request.headers);
    headers.set(PATH_HEADER, (pathname.slice(first.length + 1) || "/") + search);
    // the language is remembered by the page itself (components/LangCookie): a Set-Cookie here would keep the page
    // out of the HTML cache (infra/nginx-cache.conf)
    return NextResponse.next({ request: { headers } });
  }

  const cookie = request.cookies.get(LOCALE_COOKIE)?.value;
  const locale = isLocale(cookie) ? cookie : fromAcceptLanguage(request.headers.get("accept-language")) ?? DEFAULT_LOCALE;
  const url = request.nextUrl.clone();
  url.pathname = pathname === "/" ? `/${locale}` : `/${locale}${pathname}`;
  const res = NextResponse.redirect(url);
  res.headers.set("Vary", "Accept-Language, Cookie");
  return res;
}

export const config = {
  // API paths (routed to the API by Caddy), Next internals and files are not localized
  matcher: ["/((?!_next/|api/|docs|openapi\\.json|.*\\.[a-z0-9]+$).*)"],
};
