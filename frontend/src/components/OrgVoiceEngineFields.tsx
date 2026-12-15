import React from "react";
import type { VoiceAccessId } from "../types";
import { Input } from "./ui/Input";
import { ArchitecturePicker, DEFAULT_INDIC_STACK, IndicDetails, IndicStackValue, archOf, stackForArch } from "./IndicStackFields";

export interface OrgVoiceEngineValue {
  voiceEngine: "managed" | "custom";
  voiceAccess: VoiceAccessId;
  creditPriority?: "credits_first" | "voice_agent_first";
  engineKey: string;
  ttsKey: string;
  importPlatform: boolean;
  indic: IndicStackValue;
}

export const DEFAULT_ORG_VOICE: OrgVoiceEngineValue = {
  voiceEngine: "managed",
  voiceAccess: "both",
  creditPriority: "credits_first",
  engineKey: "",
  ttsKey: "",
  importPlatform: false,
  indic: DEFAULT_INDIC_STACK,
};

const ACCESS_OPTIONS: { id: VoiceAccessId; label: string }[] = [
  { id: "both", label: "Both (Aura & Cartesia)" },
  { id: "aura", label: "Aura Only" },
  { id: "cartesia", label: "Cartesia Only" },
];

/** How the organization's calls run (architecture cards), plus only the keys and options that choice needs (superadmin only). */
export function OrgVoiceEngineFields({ value, onChange }: { value: OrgVoiceEngineValue; onChange: (v: OrgVoiceEngineValue) => void }) {
  const set = (patch: Partial<OrgVoiceEngineValue>) => onChange({ ...value, ...patch });
  const economy = value.voiceEngine === "custom";
  const arch = archOf(value.voiceEngine, value.indic);
  const ind = value.indic;
  // The default voices (Aura / Cartesia) only matter when the default voice is in use.
  const defaultVoiceInUse = arch === "standard" || arch === "economy" || (arch === "custom" && ind.tts === "default");
  // The voice engine key is needed unless speech recognition AND voice both run on Sarvam.
  const needsEngineKey = !(arch === "indic" || (arch === "custom" && ind.stt === "sarvam" && ind.tts === "sarvam"));
  const needsCartesiaKey = economy && defaultVoiceInUse && (value.voiceAccess === "cartesia" || value.voiceAccess === "both");
  const usesSarvam = economy && ind.enabled;
  return (
    <fieldset className="space-y-3 border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] p-3">
      <legend className="px-1 text-xs font-medium text-[var(--color-heading)]">How should this organization&apos;s calls run?</legend>
      <ArchitecturePicker
        value={arch}
        onChange={(a) =>
          set({
            voiceEngine: a === "standard" ? "managed" : "custom",
            ttsKey: a === "standard" ? "" : value.ttsKey,
            indic: stackForArch(a, value.indic),
          })
        }
      />

      {usesSarvam && (
        <div className="space-y-3 pt-2 border-t border-[var(--color-border)]/60">
          <IndicDetails value={ind} onChange={(indic) => set({ indic })} />
        </div>
      )}

      {defaultVoiceInUse && (
        <div className="space-y-1.5 pt-2 border-t border-[var(--color-border)]/60">
          <span className="block text-[11px] font-medium text-[var(--color-muted)]">Allowed voices</span>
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
        </div>
      )}

      {needsEngineKey && (
        <div className="space-y-3 pt-2 border-t border-[var(--color-border)]/60">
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
        </div>
      )}

      <p className="text-[11px] text-[var(--color-muted)]">
        {arch === "indic"
          ? "Only the Sarvam key is needed. The organization cannot take calls until it is verified."
          : economy && arch !== "standard"
          ? "Language model settings are added after creation. The organization cannot take calls until its keys are verified."
          : "The organization cannot take calls until its keys are verified."}
      </p>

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
