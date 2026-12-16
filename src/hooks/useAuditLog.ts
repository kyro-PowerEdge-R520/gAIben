import { useCallback, useEffect, useState } from "react";
import { toaster } from "@decky/api";
import { AuditEvent, clearAuditLog, getAuditLog } from "../api";

export function useAuditLog() {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [category, setCategory] = useState<string>("all");
  const [loading, setLoading] = useState<boolean>(false);

  const loadEvents = useCallback(
    async (cat: string = category) => {
      setLoading(true);
      try {
        const data = await getAuditLog(100, cat === "all" ? "" : cat);
        setEvents(data);
      } catch (err) {
        console.error("Failed to fetch audit log:", err);
      } finally {
        setLoading(false);
      }
    },
    [category]
  );

  useEffect(() => {
    loadEvents(category);
  }, [category, loadEvents]);

  const clearEvents = useCallback(async () => {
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
  }, [category, loadEvents]);

  return { events, category, setCategory, loading, loadEvents, clearEvents };
}
