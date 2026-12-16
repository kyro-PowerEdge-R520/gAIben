import { FC } from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { useSuggestions } from "../hooks/useSuggestions";

export const SuggestionsPanel: FC = () => {
  const { data, pending, loading, refresh, handleApply, handleApprove, handleReject } =
    useSuggestions();

  return (
    <div>
      {pending.length > 0 && (
        <PanelSection title={`Pending Confirmations (${pending.length})`}>
          {pending.map((card) => (
            <div
              key={card.id}
              style={{
                padding: "var(--gaiben-space-md)",
                marginBottom: "var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-warning)",
                border: "1px solid var(--gaiben-border-warning)",
              }}
            >
              <div style={{ fontSize: "12px", fontWeight: 600 }}>{card.summary}</div>
              <div style={{ fontSize: "10px", opacity: 0.75, marginBottom: "6px" }}>
                Tool: {card.tool_name} • Source: {card.source}
              </div>
              <PanelSectionRow>
                <ButtonItem layout="below" onClick={() => handleApprove(card.id)}>
                  Approve & Execute
                </ButtonItem>
              </PanelSectionRow>
              <PanelSectionRow>
                <ButtonItem layout="below" onClick={() => handleReject(card.id)}>
                  Reject
                </ButtonItem>
              </PanelSectionRow>
            </div>
          ))}
        </PanelSection>
      )}

      <PanelSection title="Proactive Gaming Suggestions">
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={refresh} disabled={loading}>
            {loading ? "Scanning..." : "Refresh Telemetry & Suggestions"}
          </ButtonItem>
        </PanelSectionRow>

        {data?.denied && (
          <PanelSectionRow>
            <div
              style={{
                fontSize: "12px",
                padding: "var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-surface)",
                width: "100%",
              }}
            >
              <strong>System Telemetry is OFF.</strong> Enable{" "}
              <code>System & Game Telemetry</code> in the Permissions tab to read active Steam
              AppID, temperatures, and battery draw.
            </div>
          </PanelSectionRow>
        )}

        {data?.ok && data.telemetry && (
          <PanelSectionRow>
            <div
              style={{
                fontSize: "11px",
                padding: "var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-surface)",
                width: "100%",
              }}
            >
              <div>
                Active Steam AppID:{" "}
                <strong>{data.telemetry.active_app_id || "None detected"}</strong>
              </div>
              <div>
                Max Temp:{" "}
                <strong>
                  {data.telemetry.max_temp_c !== null ? `${data.telemetry.max_temp_c}°C` : "N/A"}
                </strong>
              </div>
              <div>
                Power:{" "}
                <strong>
                  {data.telemetry.battery.present
                    ? `${data.telemetry.battery.percent ?? "?"}% (${data.telemetry.battery.status}${
                        data.telemetry.battery.power_watts
                          ? `, ${data.telemetry.battery.power_watts}W`
                          : ""
                      })`
                    : "AC / Desktop"}
                </strong>
              </div>
            </div>
          </PanelSectionRow>
        )}

        {data?.ok &&
          data.suggestions.map((sug) => (
            <PanelSectionRow key={sug.id}>
              <ButtonItem
                layout="below"
                description={sug.reason}
                onClick={() => handleApply(sug)}
              >
                {sug.title}
              </ButtonItem>
            </PanelSectionRow>
          ))}
      </PanelSection>
    </div>
  );
};
