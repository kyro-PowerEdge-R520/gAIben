import { FC, useEffect, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
} from "@decky/ui";
import { toaster } from "@decky/api";
import { AuditEvent, clearAuditLog, getAuditLog } from "../api";

const CATEGORY_OPTIONS = [
  { data: "all", label: "All Events" },
  { data: "permission", label: "Permissions" },
  { data: "action", label: "Tool Actions" },
  { data: "voice", label: "Voice & Wake Words" },
  { data: "tts", label: "Piper TTS" },
  { data: "vision", label: "Screen Vision" },
  { data: "llm", label: "Local LLM" },
  { data: "system", label: "System" },
];

function formatTime(ts: number): string {
  try {
    return new Date(ts * 1000).toLocaleTimeString();
  } catch {
    return "";
  }
}

function statusColor(status: string): string {
  const s = status.toLowerCase();
  if (s === "denied" || s === "error" || s === "rejected") return "#ef5350";
  if (s === "pending" || s === "queued") return "#ffb74d";
  return "#66bb6a";
}

export const AuditLogView: FC = () => {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [category, setCategory] = useState<string>("all");
  const [loading, setLoading] = useState<boolean>(false);

  const loadEvents = async (cat: string = category) => {
    setLoading(true);
    try {
      const data = await getAuditLog(100, cat === "all" ? "" : cat);
      setEvents(data);
    } catch (err) {
      console.error("Failed to fetch audit log:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadEvents(category);
  }, [category]);

  const handleClear = async () => {
    try {
      await clearAuditLog();
      toaster.toast({
        title: "gAIben Audit Log",
        body: "Audit log cleared.",
      });
      await loadEvents(category);
    } catch (err) {
      toaster.toast({
        title: "gAIben Error",
        body: String(err),
      });
    }
  };

  return (
    <PanelSection title="Transparency Audit Log">
      <PanelSectionRow>
        <DropdownItem
          label="Filter Category"
          rgOptions={CATEGORY_OPTIONS}
          selectedOption={category}
          onChange={(opt) => setCategory(String(opt.data))}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => loadEvents(category)} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh Audit Log"}
        </ButtonItem>
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem layout="below" onClick={handleClear}>
          Clear Audit Log
        </ButtonItem>
      </PanelSectionRow>

      <PanelSectionRow>
        <div
          style={{
            maxHeight: "320px",
            overflowY: "auto",
            width: "100%",
            display: "flex",
            flexDirection: "column",
            gap: "6px",
          }}
        >
          {events.length === 0 ? (
            <div style={{ fontSize: "12px", opacity: 0.7, padding: "8px 0" }}>
              No audit events recorded for this filter.
            </div>
          ) : (
            events.map((ev) => (
              <div
                key={ev.id}
                style={{
                  padding: "6px 8px",
                  borderRadius: "6px",
                  background: "rgba(255, 255, 255, 0.05)",
                  borderLeft: `3px solid ${statusColor(ev.status)}`,
                  fontSize: "11px",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontWeight: 600,
                    marginBottom: "2px",
                  }}
                >
                  <span>
                    [{ev.category}] {ev.action}
                  </span>
                  <span style={{ color: statusColor(ev.status) }}>
                    {ev.status.toUpperCase()}
                  </span>
                </div>
                <div style={{ opacity: 0.7, fontSize: "10px" }}>
                  {formatTime(ev.timestamp)}
                  {ev.permission ? ` • perm: ${ev.permission}` : ""}
                </div>
                {ev.command && ev.command.length > 0 && (
                  <div
                    style={{
                      marginTop: "3px",
                      fontFamily: "monospace",
                      fontSize: "10px",
                      opacity: 0.9,
                      wordBreak: "break-all",
                    }}
                  >
                    $ {ev.command.join(" ")}
                  </div>
                )}
                {ev.details && Object.keys(ev.details).length > 0 && (
                  <div
                    style={{
                      marginTop: "2px",
                      fontSize: "10px",
                      opacity: 0.8,
                      wordBreak: "break-word",
                    }}
                  >
                    {JSON.stringify(ev.details)}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
};
