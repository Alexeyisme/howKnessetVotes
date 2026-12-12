import { israelDate, telegramHtml } from "@/lib/digest";
import { digestWords, latestDays, localeOf } from "@/lib/digestWords";

/** The channel post for the latest sitting day that is over in Israel: the first line is the day (YYYY-MM-DD), the
 *  rest the message in Telegram's HTML. scripts/digest-post.sh reads it and posts a day once; the page itself sends
 *  nothing. 204 while no such day is known. */
export async function GET(_req: Request, { params }: { params: Promise<{ lang: string }> }) {
  const locale = localeOf((await params).lang);
  if (!locale) return new Response("Not found", { status: 404 });
  const today = israelDate();
  const day = (await latestDays(5)).find((x) => x.on < today);
  if (!day) return new Response(null, { status: 204 });
  return new Response(`${day.on}\n${telegramHtml(day, digestWords(locale))}\n`,
    { headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=600" } });
}
