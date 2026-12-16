import { useCallback, useEffect, useState } from "react";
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

export function useSuggestions() {
  const [data, setData] = useState<SuggestionsResponse | null>(null);
  const [pending, setPending] = useState<PendingAction[]>([]);
  const [loading, setLoading] = useState<boolean>(false);

  const refresh = useCallback(async () => {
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
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleApply = useCallback(
    async (item: SuggestionItem) => {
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
    },
    [refresh]
  );

  const handleApprove = useCallback(
    async (id: string) => {
      const res = await approveAction(id);
      toaster.toast({
        title: res.ok ? "gAIben Executed" : "gAIben Blocked",
        body: res.ok ? "Action executed." : res.error || "Permission denied or command failed.",
      });
      await refresh();
    },
    [refresh]
  );

  const handleReject = useCallback(
    async (id: string) => {
      await rejectAction(id);
      await refresh();
    },
    [refresh]
  );

  return {
    data,
    pending,
    loading,
    refresh,
    handleApply,
    handleApprove,
    handleReject,
  };
}
