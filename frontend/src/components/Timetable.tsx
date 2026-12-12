import { useId } from "react";
import { Link } from "react-router-dom";

import { EmptyState } from "./ui";

/** Weekday labels, indexed like ``members.models.constants.WEEKDAYS`` (0 = Monday). */
export const WEEKDAYS = [
  "Montag",
  "Dienstag",
  "Mittwoch",
  "Donnerstag",
  "Freitag",
  "Samstag",
  "Sonntag",
];

/** One group in the weekly timetable. */
export interface TimetableEntry {
  id: number;
  name: string;
  /** 0 (Monday) to 6 (Sunday). */
  weekday: number;
  /** ``HH:MM`` (longer ``HH:MM:SS`` values are cut), or null if not shown. */
  start: string | null;
  end: string | null;
  /** A short second line, e.g. the years the group is for. */
  detail?: string | null;
  /** Where the group's name links to. */
  to: string;
}

const hhmm = (time: string) => time.slice(0, 5);

/** By weekday, then start time (entries without a time last), then name. */
export function sortTimetable(entries: TimetableEntry[]): TimetableEntry[] {
  return [...entries].sort(
    (a, b) =>
      a.weekday - b.weekday ||
      Number(a.start === null) - Number(b.start === null) ||
      (a.start ?? "").localeCompare(b.start ?? "") ||
      a.name.localeCompare(b.name, "de"),
  );
}

function TimeRange({ start, end }: { start: string; end: string | null }) {
  return (
    <span className="timetable-time">
      <time dateTime={hhmm(start)}>{hhmm(start)}</time>
      {end && (
        <>
          {"–"}
          <time dateTime={hhmm(end)}>{hhmm(end)}</time>
        </>
      )}{" "}
      Uhr
    </span>
  );
}

function TimetableDay({ weekday, entries }: { weekday: number; entries: TimetableEntry[] }) {
  const headingId = useId();
  return (
    <section className="timetable-day" aria-labelledby={headingId}>
      <h3 id={headingId} className="timetable-weekday">
        {WEEKDAYS[weekday]}
      </h3>
      <ul className="timetable-entries">
        {entries.map((entry) => (
          <li key={entry.id} className="timetable-entry">
            {entry.start && <TimeRange start={entry.start} end={entry.end} />}
            <Link to={entry.to} className="timetable-name">
              {entry.name}
            </Link>
            {entry.detail && <span className="timetable-detail">{entry.detail}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The weekly timetable (Stundenplan) of the groups: one row per weekday that
 * has a group, each group with its time, name (linking to ``to``) and detail.
 * On narrow screens the rows stack into a list per day.
 */
export function Timetable({
  entries,
  empty,
}: {
  entries: TimetableEntry[];
  /** Shown instead when no group has a weekday. */
  empty: string;
}) {
  if (entries.length === 0) {
    return <EmptyState>{empty}</EmptyState>;
  }
  const days = new Map<number, TimetableEntry[]>();
  for (const entry of sortTimetable(entries)) {
    days.set(entry.weekday, [...(days.get(entry.weekday) ?? []), entry]);
  }
  return (
    <div className="timetable">
      {[...days].map(([weekday, dayEntries]) => (
        <TimetableDay key={weekday} weekday={weekday} entries={dayEntries} />
      ))}
    </div>
  );
}
