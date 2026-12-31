import { ImageResponse } from "next/og";
import { getVote, NotFound } from "@/lib/api";
import { Frame, og, OG_SIZE, OG_TYPE, ogFonts, ogT, PlenumBar, Row, T, visual } from "@/lib/og";
import { verdict, voteTally } from "@/lib/labels";
import { speakerRound } from "@/lib/speaker";
import { DIR } from "@/i18n/config";

export const alt = "How the Knesset voted";
export const size = OG_SIZE;
export const contentType = OG_TYPE;

export default async function Image({ params }: { params: Promise<{ lang: string; id: string }> }) {
  const { lang, id } = await params;
  const t = ogT(lang);
  const L = t.locale;
  const vote = await getVote(Number(id)).then((r) => r.data, (e) => { if (e instanceof NotFound) return null; throw e; });
  const fonts = await ogFonts();
  if (!vote) {
    return new ImageResponse(<Frame locale={L} siteName={t.d.site.name}><div style={{ fontSize: 48 }}><T locale={L}>{t.d.vote.notFound}</T></div></Frame>, { ...size, fonts });
  }
  const { counts, cast, line, source, note, rawLine } = voteTally(vote, t);
  // one vote of a Speaker's election held as several has no outcome of its own (lib/voteKinds.ts)
  const round = await speakerRound(vote);
  const out = round ? { text: t.d.vote.round.one(round.length), accepted: null } : verdict(vote, t);
  const meta = [t.date(vote.occurred_on), vote.stage && vote.stage !== "not_applicable" ? t.d.stage[vote.stage] : null, cast > 0 ? source : null].filter(Boolean).join(" · ");
  // the title in the page's language where there is a translation, like the page itself; else the Hebrew original
  const translated = L === "he" ? null : vote[`title_${L}`];
  const rtl = DIR[L] === "rtl";

  return new ImageResponse(
    (
      <Frame locale={L} siteName={t.d.site.name}>
        <div style={{ display: "flex", fontSize: 28, color: og.MUTED }}><T locale={L}>{meta}</T></div>
        {out && (
          <Row locale={L} style={{ alignItems: "center", gap: 18, fontSize: 60, fontWeight: 700, lineHeight: 1.1 }}>
            <div style={{ width: 26, height: 26, borderRadius: 13, background: out.accepted == null ? "#b5b3aa" : out.accepted ? "#2a78d6" : "#e34948", flexShrink: 0 }} />
            <span><T locale={L}>{out.text}</T></span>
          </Row>
        )}
        {/* the title, clipped to two lines' height: translated, on the side the language reads from; or the Hebrew
            original in visual order, right-aligned */}
        {translated ? (
          <div style={{ display: "flex", width: "100%", justifyContent: rtl ? "flex-end" : "flex-start", fontSize: 40, lineHeight: 1.25, color: og.INK2, maxHeight: 100, overflow: "hidden" }}>
            <span style={{ textAlign: rtl ? "right" : "left" }}><T locale={L}>{translated}</T></span>
          </div>
        ) : (
          <div style={{ display: "flex", width: "100%", justifyContent: "flex-end", fontSize: 40, lineHeight: 1.25, color: og.INK2, maxHeight: 100, overflow: "hidden" }}>
            <span style={{ textAlign: "right" }}>{visual(vote.title_he, "rtl")}</span>
          </div>
        )}
        {cast > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: "auto", width: "100%" }}>
            <PlenumBar c={counts} />
            <Row locale={L} style={{ justifyContent: "space-between", fontSize: 30, color: og.INK2 }}>
              <span><T locale={L}>{line}</T></span>
              <span style={{ color: og.MUTED }}><T locale={L}>{t.d.rc.cast120(cast)}</T></span>
            </Row>
            {rawLine || note ? (
              <Row locale={L} style={{ fontSize: 23, color: og.INK2 }}>
                <T locale={L}>{[rawLine && t.d.vote.rollCallLabel, rawLine, note].filter(Boolean).join(" · ")}</T>
              </Row>
            ) : vote.blocs?.contested && (
              <Row locale={L} style={{ fontSize: 30, fontWeight: 700, color: og.INK2 }}><T locale={L}>{t.d.blocs.short(vote.blocs.coalition, vote.blocs.opposition)}</T></Row>
            )}
          </div>
        )}
      </Frame>
    ),
    { ...size, fonts },
  );
}
