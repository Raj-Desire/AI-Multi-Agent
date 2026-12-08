import React from "react";
import type { VoiceAccessId } from "../types";
import { Input } from "./ui/Input";

export interface OrgVoiceEngineValue {
  voiceEngine: "managed" | "custom";
  voiceAccess: VoiceAccessId;
  creditPriority?: "credits_first" | "voice_agent_first";
  engineKey: string;
  ttsKey: string;
  importPlatform: boolean;
}

export const DEFAULT_ORG_VOICE: OrgVoiceEngineValue = {
  voiceEngine: "managed",
  voiceAccess: "both",
  creditPriority: "credits_first",
  engineKey: "",
  ttsKey: "",
  importPlatform: false,
};

const PLAN_OPTIONS: { id: "managed" | "custom"; label: string }[] = [
  { id: "managed", label: "Standard" },
  { id: "custom", label: "Economy" },
];

const ACCESS_OPTIONS: { id: VoiceAccessId; label: string }[] = [
  { id: "both", label: "Both (Aura & Cartesia)" },
  { id: "aura", label: "Aura Only" },
  { id: "cartesia", label: "Cartesia Only" },
];

/** Voice plan, allowed voices, and key fields of the create-organization form (superadmin only). */
export function OrgVoiceEngineFields({ value, onChange }: { value: OrgVoiceEngineValue; onChange: (v: OrgVoiceEngineValue) => void }) {
  const set = (patch: Partial<OrgVoiceEngineValue>) => onChange({ ...value, ...patch });
  const needsCartesiaKey = value.voiceEngine === "custom" && (value.voiceAccess === "cartesia" || value.voiceAccess === "both");
  return (
    <fieldset className="space-y-3 border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] p-3">
      <legend className="px-1 text-xs font-medium text-[var(--color-heading)]">Voice plan &amp; access</legend>
      <div className="flex flex-wrap gap-4">
        {PLAN_OPTIONS.map((p) => (
          <label key={p.id} className="inline-flex items-center gap-2 text-xs text-[var(--color-heading)]">
            <input
              type="radio"
              name="org-voice-plan"
              checked={value.voiceEngine === p.id}
              onChange={() => set({ voiceEngine: p.id, ttsKey: p.id === "managed" ? "" : value.ttsKey })}
            />
            {p.label}
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-4">
        {ACCESS_OPTIONS.map((a) => (
          <label key={a.id} className="inline-flex items-center gap-2 text-xs text-[var(--color-heading)]">
            <input
              type="radio"
              name="org-voice-access"
              checked={value.voiceAccess === a.id}
              onChange={() => set({ voiceAccess: a.id, ttsKey: a.id === "aura" ? "" : value.ttsKey })}
            />
            {a.label}
          </label>
        ))}
      </div>
      <p className="text-[11px] text-[var(--color-muted)]">
        {value.voiceEngine === "managed"
          ? "Standard uses one voice engine key for listening, AI conversation, and both Aura and Cartesia voices."
          : needsCartesiaKey
          ? "Economy uses the voice engine key (STT + Aura) and a Cartesia voice key (plus Azure LLM settings after creation)."
          : "Economy with Aura Only uses the voice engine key for both listening and Aura voices (plus Azure LLM settings after creation)."}
      </p>
      <label className="inline-flex items-center gap-2 text-xs text-[var(--color-heading)]">
        <input type="checkbox" checked={value.importPlatform} onChange={(e) => set({ importPlatform: e.target.checked })} />
        Import from superadmin
      </label>
      <Input
        label="Voice engine key"
        type="password"
        autoComplete="new-password"
        required={!value.importPlatform}
        value={value.engineKey}
        onChange={(e) => set({ engineKey: e.target.value })}
        placeholder={value.importPlatform ? "Optional override" : "Paste the voice engine key"}
      />
      {needsCartesiaKey && (
        <Input
          label="Cartesia voice key"
          type="password"
          autoComplete="new-password"
          required={!value.importPlatform}
          value={value.ttsKey}
          onChange={(e) => set({ ttsKey: e.target.value })}
          placeholder={value.importPlatform ? "Optional override" : "Paste the Cartesia voice key"}
        />
      )}
      <p className="text-[11px] text-[var(--color-muted)]">The organization cannot take calls until its keys are verified.</p>
      {needsCartesiaKey && (
        <div className="space-y-1.5 pt-1 border-t border-[var(--color-border)]/60">
          <span className="block text-[11px] font-medium text-[var(--color-muted)]">
            Credit Priority (Economy + Cartesia)
          </span>
          <div className="flex flex-wrap gap-4">
            <label className="inline-flex items-center gap-2 text-xs text-[var(--color-heading)]">
              <input
                type="radio"
                name="org-credit-priority"
                checked={(value.creditPriority || "credits_first") === "credits_first"}
                onChange={() => set({ creditPriority: "credits_first" })}
              />
              <span>Custom Pipeline First (auto-switch &lt; 500)</span>
            </label>
            <label className="inline-flex items-center gap-2 text-xs text-[var(--color-heading)]">
              <input
                type="radio"
                name="org-credit-priority"
                checked={value.creditPriority === "voice_agent_first"}
                onChange={() => set({ creditPriority: "voice_agent_first" })}
              />
              <span>Voice Agent First</span>
            </label>
          </div>
        </div>
      )}
    </fieldset>
  );
}
