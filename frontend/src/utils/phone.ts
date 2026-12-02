export interface CountryCodeOption {
  value: string;
  label: string;
}

export const COMMON_COUNTRY_CODES: CountryCodeOption[] = [
  { value: "+91", label: "+91  India" },
  { value: "+1", label: "+1  United States / Canada" },
  { value: "+44", label: "+44  United Kingdom" },
  { value: "+61", label: "+61  Australia" },
  { value: "+971", label: "+971  United Arab Emirates" },
  { value: "+65", label: "+65  Singapore" },
  { value: "+92", label: "+92  Pakistan" },
  { value: "+880", label: "+880  Bangladesh" },
  { value: "+94", label: "+94  Sri Lanka" },
];

/** Strip all non-digit characters for reliable comparison across formatting differences. */
export function normalizePhoneDigits(phone: string): string {
  return (phone || "").replace(/\D/g, "");
}

/** Return the matching canonical number from `candidates` if present, or null. */
export function findMatchingPhoneNumber(input: string, candidates: string[]): string | null {
  const inputDigits = normalizePhoneDigits(input);
  if (!inputDigits) return null;
  for (const candidate of candidates) {
    if (normalizePhoneDigits(candidate) === inputDigits) {
      return candidate;
    }
  }
  return null;
}

/** Clean a typed country code (e.g. "91", "0091", "+91") into "+91" or "". */
export function normalizeCountryCode(raw: string): string {
  const digits = (raw || "").replace(/\D/g, "").replace(/^0+/, "");
  return digits ? `+${digits}` : "";
}

export function isValidCountryCode(code: string): boolean {
  return /^\+[1-9]\d{0,2}$/.test((code || "").trim());
}

/** Split an existing phone number into a matching prefix (or "custom") and local digits. */
export function splitPhoneAndPrefix(rawPhone: string): {
  choice: string;
  customCode: string;
  localNumber: string;
} {
  const trimmed = (rawPhone || "").trim();
  if (!trimmed.startsWith("+")) {
    return { choice: "", customCode: "", localNumber: trimmed };
  }
  const digits = trimmed.slice(1).replace(/\D/g, "");
  // Match longest known code first (+971, +880, +91, etc.)
  const sorted = [...COMMON_COUNTRY_CODES].sort((a, b) => b.value.length - a.value.length);
  for (const item of sorted) {
    const codeDigits = item.value.slice(1);
    if (digits.startsWith(codeDigits) && digits.length > codeDigits.length) {
      return {
        choice: item.value,
        customCode: "",
        localNumber: digits.slice(codeDigits.length),
      };
    }
  }
  return { choice: "", customCode: "", localNumber: trimmed };
}

/** Combine a prefix and phone number; if the number already starts with "+", keep its own prefix. */
export function combinePrefixAndPhone(prefix: string, rawPhone: string): string {
  const trimmed = (rawPhone || "").trim();
  if (!trimmed) return "";
  if (trimmed.startsWith("+")) {
    const digits = trimmed.slice(1).replace(/\D/g, "");
    return digits ? `+${digits}` : "";
  }
  const digits = trimmed.replace(/\D/g, "").replace(/^0+/, "");
  if (!digits) return "";
  const cleanPrefix = normalizeCountryCode(prefix);
  if (!cleanPrefix) return digits;
  const codeDigits = cleanPrefix.slice(1);
  if (digits.startsWith(codeDigits) && digits.length >= codeDigits.length + 7) {
    return `+${digits}`;
  }
  return `${cleanPrefix}${digits}`;
}
