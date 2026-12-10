import { AURA_VOICES, POPULAR_SONIC_VOICES } from "../components/agent-creator/constants";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface VoiceDisplay {
  name: string;
  /** Upper-case language code such as "EN", when known */
  language?: string;
}

/** Turns a stored voice id (a catalog id or a raw UUID) into a name a person can read. */
export function resolveVoiceDisplay(voiceId?: string | null, language?: string | null): VoiceDisplay {
  const id = (voiceId || "").trim();
  if (!id) return { name: "Not set" };

  const hit = [...AURA_VOICES, ...POPULAR_SONIC_VOICES].find((v: any) => v.id === id) as any;
  if (hit) {
    // "Daniel - Modern Executive" -> "Daniel"
    const short = String(hit.name).split(" - ")[0].trim();
    return { name: short, language: (hit.language || language || "").toUpperCase() || undefined };
  }

  const lang = (language || "").toUpperCase() || undefined;
  if (UUID_RE.test(id)) return { name: "Custom voice", language: lang };
  // Readable ids such as "flux-hannah-en" or "aura-2-thalia-en" -> "Hannah" / "Thalia"
  const parts = id.split("-").filter((p) => !["flux", "aura", "2", "en"].includes(p.toLowerCase()));
  const pretty = (parts[0] || id).replace(/^./, (c) => c.toUpperCase());
  return { name: pretty, language: lang };
}

/** Fills {{placeholders}} in greeting text so a preview never shows raw template tokens. */
export function resolveGreetingPreview(
  text: string | undefined | null,
  vars: { company_name?: string; agent_name?: string; agent_role?: string }
): string {
  return (text || "")
    .replace(/{{\s*caller_name\s*}}/g, "there")
    .replace(/{{\s*contact_name\s*}}/g, "there")
    .replace(/{{\s*company_name\s*}}/g, vars.company_name || "your company")
    .replace(/{{\s*agent_name\s*}}/g, vars.agent_name || "your assistant")
    .replace(/{{\s*agent_role\s*}}/g, vars.agent_role || "assistant")
    .replace(/{{\s*current_time\s*}}/g, "today")
    .replace(/{{\s*[a-z_]+\s*}}/gi, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}
