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
