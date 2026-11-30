import React from "react";
import { UserLeadStat } from "../../types";
import { Flame, UserRound } from "lucide-react";

interface UserPerformanceSectionProps {
  users: UserLeadStat[];
  isLoading: boolean;
  selectedUserId: string;
  onSelectUser: (userId: string) => void;
}

function formatTalkTime(totalSeconds: number): string {
  if (!totalSeconds || totalSeconds <= 0) return "0m";
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m`;
  return `${totalSeconds}s`;
}

export function UserPerformanceSection({ users, isLoading, selectedUserId, onSelectUser }: UserPerformanceSectionProps) {
  if (isLoading) {
    return (
      <div className="p-4 sm:p-5 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] animate-pulse space-y-3">
        <div className="h-5 bg-[var(--color-border)]/60 rounded w-1/4" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-20 bg-[var(--color-border)]/30 rounded" />
          ))}
        </div>
      </div>
    );
  }

  if (users.length === 0) {
    return null;
  }

  const totalCalls = users.reduce((sum, u) => sum + u.total_calls, 0);

  return (
    <div className="p-4 sm:p-5 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-2xs space-y-3">
      <div className="flex items-center justify-between pb-3 border-b border-[var(--color-border)]">
        <div>
          <div className="flex items-center gap-2">
            <UserRound className="w-4 h-4 text-[var(--color-primary)]" />
            <h3 className="text-sm font-bold text-[var(--color-heading)]">Calls by User</h3>
          </div>
          <p className="text-xs text-[var(--color-muted)] mt-0.5">
            How many calls each person in your organization made, and the leads they produced
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {selectedUserId && selectedUserId !== "all" && (
            <button
              onClick={() => onSelectUser("all")}
              className="text-xs text-[var(--color-primary)] hover:underline font-medium cursor-pointer"
            >
              Show All Users
            </button>
          )}
          <span className="text-[10px] px-2 py-0.5 rounded-full bg-[var(--color-border)]/60 text-[var(--color-muted)] font-mono whitespace-nowrap">
            {totalCalls} {totalCalls === 1 ? "Call" : "Calls"} total
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
        {users.map((user) => {
          const share = totalCalls > 0 ? Math.round((user.total_calls / totalCalls) * 100) : 0;
          const isSelected = selectedUserId === user.user_id;
          return (
            <div
              key={user.user_id}
              role="button"
              tabIndex={0}
              aria-pressed={isSelected}
              title={isSelected ? "Click to show all users" : `Show only ${user.user_name}'s calls`}
              onClick={() => onSelectUser(isSelected ? "all" : user.user_id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelectUser(isSelected ? "all" : user.user_id);
                }
              }}
              className={`p-3.5 rounded-[var(--radius-main,0.375rem)] border transition-all cursor-pointer flex flex-col justify-between hover:shadow-xs ${
                isSelected
                  ? "bg-[var(--color-surface)] ring-2 ring-[var(--color-primary)] border-transparent"
                  : "bg-[var(--color-background)]/50 border-[var(--color-border)] hover:border-[var(--color-border)] hover:bg-[var(--color-surface)]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-2.5">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <div className="w-7 h-7 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center shrink-0 text-xs font-bold uppercase">
                    {user.user_name.charAt(0)}
                  </div>
                  <span className="font-bold text-xs text-[var(--color-heading)] truncate" title={user.user_name}>
                    {user.user_name}
                  </span>
                </div>
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-[var(--color-border)]/60 text-[var(--color-muted)] font-mono shrink-0 whitespace-nowrap">
                  {user.total_calls} {user.total_calls === 1 ? "Call" : "Calls"}
                </span>
              </div>

              <div className="h-1.5 rounded-full bg-[var(--color-border)]/60 overflow-hidden mb-2.5" title={`${share}% of all calls`}>
                <div className="h-full bg-[var(--color-primary)]" style={{ width: `${share}%` }} />
              </div>

              <div className="grid grid-cols-3 gap-1.5 pt-2 border-t border-[var(--color-border)]/60 text-center">
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Connected</div>
                  <div className="font-mono font-bold text-xs text-[var(--color-heading)]">{user.connected_calls}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Talk time</div>
                  <div className="font-mono font-bold text-xs text-[var(--color-heading)]">{formatTalkTime(user.total_talk_seconds)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Campaigns</div>
                  <div className="font-mono font-bold text-xs text-[var(--color-heading)]">{user.campaigns_count}</div>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-1.5 pt-2 mt-2 border-t border-[var(--color-border)]/60 text-center">
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Interested</div>
                  <div className="font-mono font-bold text-xs text-emerald-600 dark:text-emerald-400">{user.interested_leads}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Callbacks</div>
                  <div className="font-mono font-bold text-xs text-purple-600 dark:text-purple-400">{user.callback_leads}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[var(--color-muted)]">Avg Score</div>
                  <div className="font-mono font-bold text-xs text-[var(--color-heading)] flex items-center justify-center gap-0.5">
                    <Flame className="w-3 h-3 text-amber-500 shrink-0" />
                    <span>{user.avg_lead_score}</span>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
