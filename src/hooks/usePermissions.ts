import { useCallback, useEffect, useState } from "react";
import { toaster } from "@decky/api";
import {
  getPermissions,
  PermissionKey,
  PermissionsMap,
  setPermission,
} from "../api";

export function usePermissions() {
  const [perms, setPerms] = useState<PermissionsMap | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const loadPermissions = useCallback(() => {
    getPermissions()
      .then((data) => setPerms(data))
      .catch((err) => console.error("Failed to load permissions:", err));
  }, []);

  useEffect(() => {
    loadPermissions();
  }, [loadPermissions]);

  const togglePermission = useCallback(async (key: PermissionKey, value: boolean) => {
    setBusyKey(key);
    try {
      const res = await setPermission(key, value);
      setPerms(res.permissions);
      if (!res.ok && res.error) {
        toaster.toast({
          title: "gAIben Permission Gate",
          body: res.error,
        });
      }
    } catch (err) {
      toaster.toast({
        title: "gAIben Error",
        body: String(err),
      });
    } finally {
      setBusyKey(null);
    }
  }, []);

  return { perms, busyKey, loadPermissions, togglePermission };
}
