import { atomFeed } from "@/lib/digest";
import { digestWords, latestDays, localeOf } from "@/lib/digestWords";

/** "Follow" (roadmap U10): an Atom feed with one entry per sitting day, the laws passed and rejected in their final
 *  reading and the no-confidence motions, in the page's language. The layout links it for feed readers. */
export async function GET(_req: Request, { params }: { params: Promise<{ lang: string }> }) {
  const locale = localeOf((await params).lang);
  if (!locale) return new Response("Not found", { status: 404 });
  const xml = atomFeed(await latestDays(15), digestWords(locale));
  return new Response(xml, { headers: { "Content-Type": "application/atom+xml; charset=utf-8", "Cache-Control": "public, max-age=600" } });
}
