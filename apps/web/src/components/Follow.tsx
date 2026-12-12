import { getT } from "@/i18n/server";
import styles from "./Follow.module.css";

/** The public Telegram channel of a language (TELEGRAM_CHANNEL_RU=@name in the server's .env, the same value
 *  scripts/digest-post.sh posts to), as a link; null when there is none or the value is not a channel name. */
export function telegramUrl(locale: string): string | null {
  const name = (process.env[`TELEGRAM_CHANNEL_${locale.toUpperCase()}`] ?? "").trim().replace(/^@/, "");
  return /^[A-Za-z][A-Za-z0-9_]{3,31}$/.test(name) ? `https://t.me/${name}` : null;
}

/** "Follow the votes" (roadmap U10): most visitors come once, from a link in a messenger. The card offers the channel
 *  in the page's language and the feed. Without a channel for the language it is not shown: a feed link alone is of
 *  use to few on a phone, and it stays in the footer. */
export async function Follow() {
  const t = await getT();
  const d = t.d.follow;
  const channel = telegramUrl(t.locale);
  if (!channel) return null;
  return (
    <aside className={`card ${styles.follow}`} aria-label={d.title}>
      <p><strong>{d.title}</strong> <span className="muted">{d.lead}</span></p>
      <p className={styles.links}>
        <a href={channel} target="_blank" rel="noopener" className={styles.channel}>{d.telegram}</a>
        <a href={t.href("/feed.xml")} className="small">{d.rss}</a>
      </p>
    </aside>
  );
}
