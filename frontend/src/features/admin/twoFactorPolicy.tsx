/**
 * Whether a second factor is mandatory, as set per account and per permission
 * group. The account's own setting comes first, then its groups ("required"
 * before "not required"), then the default from the configuration.
 */
import type { components } from "../../api/schema";

export type TwoFactorSetting = components["schemas"]["AuthGroupOut"]["two_factor_requirement"];

const LABELS: Record<NonNullable<TwoFactorSetting>, string> = {
  inherit: "Übernehmen",
  required: "Vorgeschrieben",
  not_required: "Nicht vorgeschrieben",
};

export function settingLabel(value: TwoFactorSetting): string {
  return LABELS[value ?? "inherit"];
}

/** Why it is mandatory or not: "durch …", "für dieses Konto", "für alle". */
export function sourceLabel(
  source: "user" | "group" | "default" | null | undefined,
  groups: string[],
  own: string,
): string {
  if (source === "user") return own;
  if (source === "group") {
    return `durch ${groups.length > 1 ? "die Rechtegruppen" : "die Rechtegruppe"} ${groups.join(", ")}`;
  }
  return "für alle (Voreinstellung)";
}

export function TwoFactorSettingSelect({
  value,
  onChange,
}: {
  value: TwoFactorSetting;
  onChange: (value: NonNullable<TwoFactorSetting>) => void;
}) {
  return (
    <select
      aria-label="Zwei-Faktor-Pflicht"
      value={value ?? "inherit"}
      onChange={(e) => onChange(e.target.value as NonNullable<TwoFactorSetting>)}
    >
      {Object.entries(LABELS).map(([key, label]) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </select>
  );
}
