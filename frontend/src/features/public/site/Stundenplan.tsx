import { Link } from "react-router-dom";

import { client, unwrap } from "../../../api/http";
import { useApiQuery } from "../../../api/hooks";
import { QueryBoundary } from "../../../components/ui";
import { Timetable } from "../../../components/Timetable";
import type { components } from "../../../api/schema";
import { PublicPageHeader } from "./shared";

type PublicTimetableEntry = components["schemas"]["PublicTimetableEntry"];

/** The weekly timetable of the groups on the website (issue #184). */
export function PublicStundenplan() {
  const query = useApiQuery(["public", "timetable"], () =>
    unwrap(client.GET("/api/startpage/public/timetable")),
  );

  return (
    <div>
      <p>
        <Link to="/gruppen">← Alle Gruppen</Link>
      </p>
      <PublicPageHeader
        title="Stundenplan"
        lead="Wann sich unsere Jugendgruppen treffen. Wähle eine Gruppe für weitere Informationen."
      />
      <QueryBoundary query={query}>
        {(entries: PublicTimetableEntry[]) => (
          <Timetable
            empty="Zurzeit sind keine Gruppentermine öffentlich gelistet."
            entries={entries.map((entry) => ({
              id: entry.id,
              name: entry.name,
              weekday: entry.weekday,
              start: entry.start_time ?? null,
              end: entry.end_time ?? null,
              detail: entry.age_info,
              to: `/gruppe/${encodeURIComponent(entry.name)}`,
            }))}
          />
        )}
      </QueryBoundary>
    </div>
  );
}
