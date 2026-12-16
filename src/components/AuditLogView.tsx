import { FC } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
} from "@decky/ui";
import { useAuditLog } from "../hooks/useAuditLog";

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
  if (s === "denied" || s === "error" || s === "rejected") return "var(--gaiben-danger)";
  if (s === "pending" || s === "queued") return "var(--gaiben-warning)";
  return "var(--gaiben-success)";
}

export const AuditLogView: FC = () => {
  const { events, category, setCategory, loading, loadEvents, clearEvents } = useAuditLog();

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
        <ButtonItem layout="below" onClick={clearEvents}>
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
            gap: "var(--gaiben-space-sm)",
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
                  padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
                  borderRadius: "var(--gaiben-radius-md)",
                  background: "var(--gaiben-bg-surface-subtle)",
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
