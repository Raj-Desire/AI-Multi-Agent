import { CampaignStats } from "../types";

export interface CampaignProgressView {
  /** Tailwind class for the filled part of the bar */
  barClass: string;
  /** Short status text next to the bar, e.g. "Completed - 0 connected" */
  note?: string;
}

/** A run that finished with nobody connected must not look like a success. */
export function getCampaignProgressView(stats: Pick<CampaignStats, "completed" | "connected" | "failed" | "total_prospects" | "queued" | "calling" | "retrying">): CampaignProgressView {
  const finished = Math.max(0, (stats.total_prospects || 0) - (stats.queued || 0) - (stats.calling || 0) - (stats.retrying || 0));
  const allDone = stats.total_prospects > 0 && finished >= stats.total_prospects;
  if (allDone && (stats.connected || 0) === 0) {
    return { barClass: "bg-red-500", note: "Completed - 0 connected" };
  }
  if ((stats.failed || 0) > 0 && (stats.connected || 0) === 0) {
    return { barClass: "bg-red-500" };
  }
  return { barClass: "bg-[var(--color-primary)]" };
}
