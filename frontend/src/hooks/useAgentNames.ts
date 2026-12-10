import { useEffect, useState } from "react";
import { fetchApi } from "../api-client";

/** Maps agent id -> agent name so screens show names instead of raw ids like "agt_add77a58b7". */
export function useAgentNames(): (id?: string | null) => string {
  const [names, setNames] = useState<Record<string, string>>({});

  useEffect(() => {
    let alive = true;
    fetchApi<any>("/agents")
      .then((res) => {
        const list: any[] = Array.isArray(res) ? res : Array.isArray(res?.data) ? res.data : [];
        const map: Record<string, string> = {};
        list.forEach((a) => {
          if (a?.agent_id && a?.name) map[a.agent_id] = a.name;
        });
        if (alive) setNames(map);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  return (id) => (id ? names[id] || "Voice Agent" : "Voice Agent");
}
