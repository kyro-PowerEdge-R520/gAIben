import { FC, useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { toaster } from "@decky/api";
import {
  approveAction,
  getPendingActions,
  getSuggestions,
  PendingAction,
  proposeAction,
  rejectAction,
  SuggestionItem,
  SuggestionsResponse,
} from "../api";

export const SuggestionsPanel: FC = () => {
  const [data, setData] = useState<SuggestionsResponse | null>(null);
  const [pending, setPending] = useState<PendingAction[]>([]);
  const [loading, setLoading] = useState<boolean>(false);

  const refresh = async () => {
    setLoading(true);
    try {
      const [sugRes, pendRes] = await Promise.allSettled([
        getSuggestions(),
        getPendingActions(),
      ]);
      if (sugRes.status === "fulfilled") {
        setData(sugRes.value);
      } else {
        console.error("Failed to fetch suggestions:", sugRes.reason);
      }
      if (pendRes.status === "fulfilled") {
        setPending(pendRes.value);
      } else {
        console.error("Failed to fetch pending actions:", pendRes.reason);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleApply = async (item: SuggestionItem) => {
    const res = await proposeAction(item.tool_name, item.arguments);
    if (res.queued) {
      toaster.toast({
        title: "gAIben Confirmation Required",
        body: `Queued: ${item.title}`,
      });
    } else if (!res.ok) {
      toaster.toast({
        title: "gAIben Action Blocked",
        body: res.error || String(res.result?.error || "Action failed or permission denied."),
      });
    } else {
      toaster.toast({
        title: "gAIben Applied",
        body: item.title,
      });
    }
    await refresh();
  };

  const handleApprove = async (id: string) => {
    const res = await approveAction(id);
    toaster.toast({
      title: res.ok ? "gAIben Executed" : "gAIben Blocked",
      body: res.ok ? "Action executed." : res.error || "Permission denied or command failed.",
    });
    await refresh();
  };

  const handleReject = async (id: string) => {
    await rejectAction(id);
    await refresh();
  };

  return (
    <div>
      {pending.length > 0 && (
        <PanelSection title={`Pending Confirmations (${pending.length})`}>
          {pending.map((card) => (
            <div
              key={card.id}
              style={{
                padding: "8px",
                marginBottom: "8px",
                borderRadius: "6px",
                background: "rgba(255, 183, 77, 0.12)",
                border: "1px solid rgba(255, 183, 77, 0.35)",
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
                padding: "8px",
                borderRadius: "6px",
                background: "rgba(255, 255, 255, 0.06)",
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
                padding: "8px",
                borderRadius: "6px",
                background: "rgba(255, 255, 255, 0.06)",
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
