# Prioritized site improvements

Proposed order from the 30 December 2026 site review. The numbers match the review findings.
The [roadmap](roadmap.md) keeps the agreed release priorities. This release covers P0 items 1–5.
Historical analytics retention is a separate decision. Items 6–13 remain open.

The first changes covered #1 and #4. The API now supplies one vote outcome for #2 and
the passed-only filter in #3. Party pages in #5 use the union of all dated lists for pagination.
The links below identify the review examples on the public site.

Estimates are for one developer and include focused tests. They exclude deployment, historical
data corrections and editorial review. The estimates for #3 and #9 assume the related work
in #2 and #5 is available.

## Immediate priority

- [x] **1. Keep quiz answers private by default** · Web and analytics · 1–2 days

  The [quiz](https://knessetvotes.org/en/match) put vote IDs and answers in both the URL and
  referrer fields of analytics requests before sharing. The review intercepted test requests
  locally. A read-only aggregate check confirmed historical matches in both analytics and access logs.
  See [deployment notes](deploy.md#statistics-umami) for the new safeguards and the remaining retention decision.

  Keep progress in the browser tab. Create a share link only on request and explain that it
  reveals individual answers. Preserve existing shared links and their question order.
  Verify that answering, editing, reloading, switching languages and leaving the page send
  no private answers in requests or analytics. Test restart and shared links separately.

## Other P0 changes in this release

| Rank | Improvement | Acceptance check | Effort |
|---|---|---|---|
| 2 | **Use one sourced verdict and tally across the API and site.** Show official figures where available, label derived results and keep the raw roll call visible. Flag conflicts beside the verdict. | [Bill 2016568](https://knessetvotes.org/en/bills/2016568) and [vote 29068](https://knessetvotes.org/en/votes/29068) agree. [23582](https://knessetvotes.org/en/votes/23582) distinguishes the official 32–0 from the roll call of 40–44. [29345](https://knessetvotes.org/en/votes/29345) shows 62–54 official and 63–54 recorded with one exclusion. Check cards, timelines, quiz results and share images. | 2–3 days |
| 3 | **Separate reaching a third reading from passing it.** Use the outcome from #2 for badges and the passed-only filter. Preserve a way to query by stage. | [Rejected bill 2016679](https://knessetvotes.org/en/bills?q=2016679&passed=1) disappears from passed-only results and remains findable without the filter. Test adopted, rejected and unknown outcomes. | ½–1 day |
| 4 | **Restore abstentions in other bill votes.** Replace the hardcoded zero in the bill timeline with the recorded count. | On [bill 1057303](https://knessetvotes.org/en/bills/1057303), sections 2–3 show 7 for, 1 against and 1 abstention, matching [vote 46693](https://knessetvotes.org/en/votes/46693). Recorded presence and missing records remain separate. | Under ½ day |
| 5 | **Include every dated faction in a party’s term.** Keep the selected party when changing terms. Clearly date current information and avoid counting a vote twice. | [Likud in term 19](https://knessetvotes.org/en/parties/likud?term=19&view=all) covers both the [joint list](https://knessetvotes.org/en/factions/804?term=19) and [later list](https://knessetvotes.org/en/factions/842?term=19). Test pagination across the split, a term change and a term the party did not contest. | 2–4 days |

The 11 December local snapshot helps size the impact. Raw and official tallies differed on
1,978 of 24,739 comparable votes, including legitimate exclusions. Of 15,858 distinct roll-call
votes under other bill votes, 2,171 had abstentions. Of 180 party and term combinations,
43 included multiple factions. These counts describe the snapshot. They do not measure visitor exposure.

The check for #3 also turned up two conflicting records. Bills [2019559](https://knessetvotes.org/en/bills/2019559)
and [2024342](https://knessetvotes.org/en/bills/2024342) have a passed status and a publication date as law.
Neither vote has a published decision in the dataset, and each roll call has more votes against than for.
The filter includes the bills on the strength of both publication and status. The API preserves the inferred
vote in `third_reading_accepted` and identifies the separate basis for passage in `passage_source`.
An explicit official rejection always takes precedence. No recorded ballots were changed.

## Improve interpretation and navigation

Items #6–10 can start independently of the results work. Pair #9 with #5 to cover both
directions of the party–faction relationship. Share the sticky-header fix between #7 and #10.

| Rank | Improvement | Acceptance check | Effort |
|---|---|---|---|
| 6 | **Explain bloc totals.** Include outside support and unresolved alignment when present. Reconcile votes by bloc against the raw roll call. | On [46956](https://knessetvotes.org/en/votes/46956), 44 coalition, 7 opposition and 7 outside-support votes explain all 58 votes for. Verify against and abstained counts too. | 1–2 days |
| 7 | **Make MK history and roll-call filters consistent.** Reset stale filters on “All final votes.” Calculate individual deviations against the other faction voters everywhere. | From [Naor Shiri’s filtered history](https://knessetvotes.org/en/members/30854?term=25&tab=deviated), the jump opens visible final-vote tabs for term 25. On [46629](https://knessetvotes.org/en/votes/46629), his peers split 2–1 and the full faction split 2–2. Both pages explain that distinction. | 1–2 days |
| 8 | **Prevent stale search results and expose filters.** Clear the active suggestion on edit. Keep keyboard focus visible and announce the selection. Show a removable topic filter. | Select Taxes with ↓, replace the query with “education” and immediately press Enter. The new query wins. Clearing [Transport](https://knessetvotes.org/en/bills?topic=transport&q=broadcasting+repeal) keeps the search words and restores [all-topic results](https://knessetvotes.org/en/bills?q=broadcasting+repeal). | ½–1 day |
| 9 | **Find joint lists across terms.** Keep the exact faction match and link every constituent party. | [Likud Yisrael Beytenu](https://knessetvotes.org/en/search?q=Likud%20Yisrael%20Beytenu) shows the term 19 joint list and links both parties. Single-party results stay deduplicated. | ½–1 day |
| 10 | **Stop navigation and quiz controls from covering content.** Keep the answer bar clear of the footer. Offset jump targets and sticky table headings. Clip the hidden spam field and compact narrow headers. | At 320 and 375 px, all [quiz](https://knessetvotes.org/en/match?term=25) footer links are tappable and [Hebrew](https://knessetvotes.org/he/suggest) and [Arabic](https://knessetvotes.org/ar/suggest) forms fit the viewport. At desktop width, roll-call headings remain visible on row 25. | 1–2 days |

## Make common tasks faster

| Rank | Improvement | Acceptance check | Effort |
|---|---|---|---|
| 11 | **Make the latest vote one tap away.** Link the date, show a compact result beneath search and distinguish All votes from Final readings. | The [home page](https://knessetvotes.org/en) leads directly to the latest vote even on a [procedural-only day](https://knessetvotes.org/en/votes?on=2026-12-29). All votes opens the full feed. | ½–1 day |
| 12 | **Offer a longer quiz when a term is too short to rank factions.** Keep the six-comparable-answer minimum. | A [short quiz](https://knessetvotes.org/en/match?term=26) offers a clearly named full quiz before and after the questions. Changing terms requires an explicit choice. | ½–1 day |
| 13 | **Keep bill titles visible in the topic comparison.** Show the selected column’s title and date as readers scan the table. | On a phone, identify column 3 in [Courts and criminal law](https://knessetvotes.org/en/topics/justice?term=25) without scrolling back. Each cell still opens the relevant faction breakdown. | 1–2 days |

## Regression checks

Use fixed examples for historical outcomes and short quizzes so future data updates cannot
invalidate the tests. Cover API changes in pytest and web behavior in the existing web tests,
[historical navigation checks](../apps/web/scripts/historical-navigation.mjs), [quiz and topic checks](../apps/web/scripts/p1-navigation.mjs),
[vote outcomes](../apps/web/scripts/vote-outcomes.mjs) and
[party histories](../apps/web/scripts/party-history.mjs). Verify affected screens in English,
Russian, Hebrew and Arabic, including right-to-left layouts.
