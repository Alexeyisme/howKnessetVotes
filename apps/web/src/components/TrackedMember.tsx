"use client";

import Link from "next/link";
import { useState, useSyncExternalStore } from "react";
import type { Dict } from "@/i18n/dict/ru";
import type { BallotRow } from "./BallotTable";
import styles from "./TrackedMember.module.css";

type Labels = Dict["tracking"];
type Member = { id: number; name: string };
const key = "hkv.trackedMember";
const changed = "hkv:trackedMember";

function subscribe(refresh: () => void) {
  window.addEventListener("storage", refresh);
  window.addEventListener(changed, refresh);
  return () => {
    window.removeEventListener("storage", refresh);
    window.removeEventListener(changed, refresh);
  };
}

function read() {
  try { return localStorage.getItem(key); } catch { return null; }
}

function parse(raw: string | null): Member | null {
  if (!raw) return null;
  try {
    const m = JSON.parse(raw);
    return Number.isSafeInteger(m?.id) && m.id > 0 && typeof m.name === "string" ? m : null;
  } catch { return null; }
}

// The selection belongs to this browser. Shared URLs and cached vote pages stay identical for everyone.
function useTracking() {
  const raw = useSyncExternalStore(subscribe, read, () => null);
  const [failed, setFailed] = useState(false);
  function save(member: Member | null) {
    try {
      if (member) localStorage.setItem(key, JSON.stringify({ id: member.id, name: member.name }));
      else localStorage.removeItem(key);
      setFailed(false);
      window.dispatchEvent(new Event(changed));
    } catch { setFailed(true); }
  }
  return { selected: parse(raw), save, failed };
}

export function TrackButton({ member, labels }: { member: Member; labels: Labels }) {
  const { selected, save, failed } = useTracking();
  const active = selected?.id === member.id;
  return <div className="small">
    <button type="button" className={styles.button} onClick={() => save(active ? null : member)}>
      {active ? labels.clear : selected ? labels.replace : labels.track}
    </button>
    {failed && <p role="alert">{labels.error}</p>}
  </div>;
}

type Missing = Member & { faction?: string; href: string };

export function TrackedMember({ rows, missing, labels, locale, noRollCall, noRecord, uncertain, note, membersHref }:
  { rows: BallotRow[]; missing: Missing[]; labels: Labels; locale: string; noRollCall: string | null;
    noRecord: string; uncertain: string; note: string; membersHref: string }) {
  const { selected, save, failed } = useTracking();
  const ballot = rows.find(r => r.id === selected?.id);
  const unrecorded = missing.find(m => m.id === selected?.id);
  const member = ballot ?? unrecorded;
  const options = [...rows, ...missing].sort((a, b) => a.name.localeCompare(b.name, locale));
  const label = noRollCall ?? ballot?.label ?? (unrecorded ? noRecord : labels.outside);
  return <div className={`small ${styles.box}`} data-active={selected ? "" : undefined}>
    {selected && <div role="status">
      <strong>{member ? <Link href={member.href}><bdi>{member.name}</bdi></Link> : <bdi>{selected.name}</bdi>}
        {" · "}{label}</strong>
      {member?.faction && <> · <bdi>{member.faction}</bdi></>}
      {ballot?.ambiguous && <> · {uncertain}</>}
      {ballot?.note && <> · {ballot.note}</>}
      {unrecorded && <p className="muted">{note}</p>}
    </div>}
    <div className={styles.tools}>
      {options.length ? <select aria-label={selected ? labels.change : labels.choose} value=""
          onChange={e => save(options.find(m => m.id === Number(e.target.value)) ?? null)}>
        <option value="" disabled>{selected ? labels.change : labels.choose}</option>
        {options.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
      </select> : <Link href={membersHref}>{labels.choose}</Link>}
      {selected && <button type="button" className={styles.button} onClick={() => save(null)}>{labels.clear}</button>}
    </div>
    {failed && <p role="alert">{labels.error}</p>}
  </div>;
}
