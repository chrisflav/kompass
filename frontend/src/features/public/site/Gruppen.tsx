import { Link, useNavigate } from "react-router-dom";

import { client, unwrap } from "../../../api/http";
import { useApiQuery } from "../../../api/hooks";
import { QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { PublicPageHeader, SiteContent } from "./shared";

type PublicGroupBrief = components["schemas"]["PublicGroupBrief"];

export function PublicGruppen() {
  const navigate = useNavigate();
  const query = useApiQuery(["public", "groups"], () =>
    unwrap(client.GET("/api/startpage/public/groups")),
  );

  return (
    <div>
      <PublicPageHeader
        title="Gruppen"
        lead="Unsere Jugendgruppen. Wähle eine Gruppe für weitere Informationen."
      />
      {/* The deployment's own introduction (`startpage/group_introduction.html`). */}
      <SiteContent name="group_introduction" />
      <p>
        <Link to="/gruppen/stundenplan">Stundenplan: wann sich welche Gruppe trifft →</Link>
      </p>
      <QueryBoundary query={query} empty="Zurzeit sind keine Gruppen öffentlich gelistet.">
        {(groups: PublicGroupBrief[]) => (
          <div className="card-grid">
            {groups.map((group) => (
              <button
                key={group.id}
                type="button"
                className="shortcut-card"
                style={{ cursor: "pointer", textAlign: "left" }}
                onClick={() => navigate(`/gruppe/${encodeURIComponent(group.name)}`)}
              >
                <span className="shortcut-title">{group.name}</span>
              </button>
            ))}
          </div>
        )}
      </QueryBoundary>
    </div>
  );
}
