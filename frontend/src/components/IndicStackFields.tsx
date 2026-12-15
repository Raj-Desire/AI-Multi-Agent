import React from "react";
import { Input } from "./ui/Input";

export type StackSttChoice = "default" | "sarvam";
export type StackLlmChoice = "azure" | "sarvam";
export type StackTtsChoice = "default" | "sarvam";

/** Per-part provider choice of the Indic voice stack, as edited in the superadmin forms. */
export interface IndicStackValue {
  enabled: boolean;
  /** Show the part-by-part selectors (the Custom mix choice). */
  custom: boolean;
  stt: StackSttChoice;
  llm: StackLlmChoice;
  tts: StackTtsChoice;
  voice: string;
  /** Silence in ms that ends the caller's turn; empty = platform default. */
  silenceMs: string;
  /** Write-only. Never prefilled; cleared after every save attempt. */
  key: string;
}

export const DEFAULT_INDIC_STACK: IndicStackValue = {
  enabled: false,
  custom: false,
  stt: "sarvam",
  llm: "sarvam",
  tts: "sarvam",
  voice: "pooja_gu_conversational",
  silenceMs: "",
  key: "",
};

/** Voices known to work with Gujarati, Hindi and English calls. Any other voice id can still be typed. */
export const INDIC_VOICE_SUGGESTIONS = [
  "pooja_gu_conversational",
  "bhavik_gu_conversation",
  "pooja_gu_customer",
  "ishita_hi_ads",
  "simran_en_customer",
  "shubh_en_narration",
];

export const usesIndic = (v: IndicStackValue) => v.enabled && (v.stt === "sarvam" || v.llm === "sarvam" || v.tts === "sarvam");

/** Both speech parts on the Indic provider: no platform engine key and no Cartesia key are needed. */
export const indicCoversSpeech = (v: IndicStackValue) => v.enabled && v.stt === "sarvam" && v.tts === "sarvam";

/** The `stack` and `indic_key` fields of the API body (empty when the stack is off). */
export function indicApiFields(v: IndicStackValue): Record<string, unknown> {
  if (!usesIndic(v)) return {};
  const silence = parseInt(v.silenceMs, 10);
  return {
    stack: {
      preset: v.stt === "sarvam" && v.llm === "sarvam" && v.tts === "sarvam" ? "indic" : "custom",
      stt: { provider: v.stt, ...(v.stt === "sarvam" && silence ? { silence_ms: silence } : {}) },
      llm: { provider: v.llm },
      tts: { provider: v.tts, ...(v.tts === "sarvam" ? { voice: v.voice.trim() } : {}) },
    },
    ...(v.key.trim() ? { indic_key: v.key.trim() } : {}),
  };
}

const selectCls =
  "h-8 px-2 text-xs bg-[var(--color-surface)] border border-[var(--color-border)] rounded text-[var(--color-heading)]";

/* ---------------- architecture choice ---------------- */
export type Architecture = "standard" | "economy" | "indic" | "indic_voice" | "custom";

interface ArchOption {
  id: Architecture;
  title: string;
  summary: string;
  needs: string;
  badge?: string;
}

const ARCH_OPTIONS: ArchOption[] = [
  {
    id: "standard",
    title: "Standard",
    summary: "One managed voice assistant. The simplest setup.",
    needs: "Needs: voice engine key",
  },
  {
    id: "economy",
    title: "Economy",
    summary: "Lower cost. Own listening and language model with an Aura or Cartesia voice.",
    needs: "Needs: voice engine key, language model settings (added after creation), Cartesia key if using Cartesia voices",
  },
  {
    id: "indic",
    title: "Indic Full (Sarvam)",
    badge: "Lowest cost for Gujarati / Hindi",
    summary: "Listening, language model and voice all run on Sarvam.",
    needs: "Needs: only the Sarvam key",
  },
  {
    id: "indic_voice",
    title: "Indic Voice only (Sarvam)",
    summary: "Keep today's listening and language model. Only the speaking voice moves to Sarvam.",
    needs: "Needs: voice engine key, language model settings, Sarvam key",
  },
  {
    id: "custom",
    title: "Custom mix",
    summary: "Choose Sarvam or the default for each part yourself.",
    needs: "Keys depend on your choices",
  },
];

/** Which architecture the current choices amount to. */
export function archOf(voiceEngine: "managed" | "custom", v: IndicStackValue): Architecture {
  if (voiceEngine === "managed") return "standard";
  if (!v.enabled) return "economy";
  if (v.custom) return "custom";
  if (v.stt === "sarvam" && v.llm === "sarvam" && v.tts === "sarvam") return "indic";
  if (v.stt === "default" && v.llm === "azure" && v.tts === "sarvam") return "indic_voice";
  return "custom";
}

/** The stack value that an architecture stands for (the voice, pause and key already typed are kept). */
export function stackForArch(arch: Architecture, v: IndicStackValue): IndicStackValue {
  switch (arch) {
    case "standard":
    case "economy":
      return { ...v, enabled: false, custom: false };
    case "indic":
      return { ...v, enabled: true, custom: false, stt: "sarvam", llm: "sarvam", tts: "sarvam" };
    case "indic_voice":
      return { ...v, enabled: true, custom: false, stt: "default", llm: "azure", tts: "sarvam" };
    default:
      return { ...v, enabled: true, custom: true };
  }
}

/** Radio cards: pick how calls run. `includePlans` adds Standard (create form); the edit screen has its own plan switch. */
export function ArchitecturePicker({
  value,
  onChange,
  includeStandard = true,
}: {
  value: Architecture;
  onChange: (a: Architecture) => void;
  includeStandard?: boolean;
}) {
  const name = `architecture-${React.useId()}`;
  const options = ARCH_OPTIONS.filter((o) => includeStandard || o.id !== "standard");
  return (
    <div role="radiogroup" aria-label="How calls run" className="space-y-2">
      {options.map((o) => {
        const selected = o.id === value;
        return (
          <label
            key={o.id}
            className={`flex items-start gap-3 p-3 rounded-[var(--radius-main,0.375rem)] border cursor-pointer transition-colors ${
              selected
                ? "border-[var(--color-primary)] bg-[var(--color-primary-light)]"
                : "border-[var(--color-border)] bg-[var(--color-surface)] hover:border-[var(--color-border-strong)]"
            }`}
          >
            <input
              type="radio"
              name={name}
              aria-label={o.title}
              className="mt-0.5"
              checked={selected}
              onChange={() => onChange(o.id)}
            />
            <span className="min-w-0 space-y-0.5">
              <span className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-[var(--color-heading)]">{o.title}</span>
                {o.badge && (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--color-success)]/15 text-[var(--color-success)] font-medium">
                    {o.badge}
                  </span>
                )}
              </span>
              <span className="block text-[11px] text-[var(--color-text)]">{o.summary}</span>
              <span className="block text-[11px] text-[var(--color-muted)]">{o.needs}</span>
            </span>
          </label>
        );
      })}
    </div>
  );
}

/**
 * The Indic details that follow the architecture choice (superadmin only). Only what the chosen architecture needs is
 * shown. Fully controlled; the key never leaves memory except in the save request.
 */
export function IndicDetails({
  value,
  onChange,
  keyIsSaved = false,
  keyRequired = true,
}: {
  value: IndicStackValue;
  onChange: (v: IndicStackValue) => void;
  /** Edit screen: a key is already stored, so leaving the field empty keeps it. */
  keyIsSaved?: boolean;
  keyRequired?: boolean;
}) {
  const set = (patch: Partial<IndicStackValue>) => onChange({ ...value, ...patch });
  if (!value.enabled) return null;
  return (
    <div className="space-y-3">
      {value.custom && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <label className="text-[11px] text-[var(--color-muted)] space-y-1 block">
            Speech recognition
            <select className={`${selectCls} w-full`} value={value.stt} onChange={(e) => set({ stt: e.target.value as StackSttChoice })}>
              <option value="sarvam">Sarvam</option>
              <option value="default">Default</option>
            </select>
          </label>
          <label className="text-[11px] text-[var(--color-muted)] space-y-1 block">
            Language model
            <select className={`${selectCls} w-full`} value={value.llm} onChange={(e) => set({ llm: e.target.value as StackLlmChoice })}>
              <option value="sarvam">Sarvam</option>
              <option value="azure">Azure (own settings)</option>
            </select>
          </label>
          <label className="text-[11px] text-[var(--color-muted)] space-y-1 block">
            Voice
            <select className={`${selectCls} w-full`} value={value.tts} onChange={(e) => set({ tts: e.target.value as StackTtsChoice })}>
              <option value="sarvam">Sarvam</option>
              <option value="default">Default (Aura / Cartesia)</option>
            </select>
          </label>
        </div>
      )}
      {value.custom && !usesIndic(value) && (
        <p className="text-[11px] text-amber-600">Every part is on Default, so this has no effect. Choose Economy instead.</p>
      )}
      {value.tts === "sarvam" && (
        <>
          <Input
            label="Voice"
            type="text"
            list="indic-voice-suggestions"
            value={value.voice}
            onChange={(e) => set({ voice: e.target.value })}
            placeholder="e.g. pooja_gu_conversational"
          />
          <datalist id="indic-voice-suggestions">
            {INDIC_VOICE_SUGGESTIONS.map((v) => <option key={v} value={v} />)}
          </datalist>
        </>
      )}
      {value.stt === "sarvam" && (
        <Input
          label="Caller pause before reply (ms, optional)"
          type="number"
          min={100}
          max={2000}
          value={value.silenceMs}
          onChange={(e) => set({ silenceMs: e.target.value })}
          placeholder="Default 300. Lower = faster, but may cut callers off"
        />
      )}
      {usesIndic(value) && (
        <Input
          label="Sarvam key"
          type="password"
          autoComplete="new-password"
          required={keyRequired && !keyIsSaved}
          value={value.key}
          onChange={(e) => set({ key: e.target.value })}
          placeholder={keyIsSaved ? "Leave empty to keep the saved key" : "Paste the Sarvam key"}
        />
      )}
    </div>
  );
}

/** Edit screen: the architecture cards (Economy family) and their details in one block. */
export function IndicStackFields({
  value,
  onChange,
  keyIsSaved = false,
  keyRequired = true,
}: {
  value: IndicStackValue;
  onChange: (v: IndicStackValue) => void;
  keyIsSaved?: boolean;
  keyRequired?: boolean;
}) {
  return (
    <div className="space-y-3">
      <ArchitecturePicker
        includeStandard={false}
        value={archOf("custom", value)}
        onChange={(a) => onChange(stackForArch(a, value))}
      />
      <IndicDetails value={value} onChange={onChange} keyIsSaved={keyIsSaved} keyRequired={keyRequired} />
    </div>
  );
}
