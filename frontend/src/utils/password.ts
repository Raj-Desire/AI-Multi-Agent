// Same rule as the backend (app/core/password_policy.py): 8+ characters, one capital letter, one special symbol,
// no spaces, at most 72 bytes, and not an obviously guessable value.
export const MIN_PASSWORD_LENGTH = 8;
export const MAX_PASSWORD_BYTES = 72;

const COMMON = new Set([
  "password", "password1", "password12", "password123", "password1234", "passw0rd123", "1234567890", "12345678910",
  "0123456789", "qwertyuiop", "qwerty12345", "qwerty123456", "1q2w3e4r5t", "iloveyou123", "welcome123", "welcome1234",
  "admin12345", "administrator", "letmein1234", "changeme123", "abcdefghij", "abcd123456", "aaaaaaaaaa", "0000000000",
]);

export interface PasswordCheck {
  id: "length" | "nospace" | "capital" | "special" | "max" | "common";
  label: string;
  passed: boolean;
}

export function passwordChecks(password: string): PasswordCheck[] {
  const value = password || "";
  const compact = value.toLowerCase().replace(/ /g, "");
  return [
    { id: "length", label: `At least ${MIN_PASSWORD_LENGTH} characters`, passed: value.length >= MIN_PASSWORD_LENGTH },
    { id: "nospace", label: "No spaces", passed: !/\s/.test(value) },
    { id: "capital", label: "At least one capital letter (A-Z)", passed: /\p{Lu}/u.test(value) },
    { id: "special", label: "At least one special symbol (! @ # $ %)", passed: /[^\p{L}\p{N}\s]/u.test(value) },
    { id: "max", label: "No longer than 72 character", passed: new TextEncoder().encode(value).length <= MAX_PASSWORD_BYTES },
    { id: "common", label: "Not an easily guessed password", passed: value.length === 0 || (!COMMON.has(compact) && new Set(compact).size > 2) },
  ];
}

export function isPasswordValid(password: string): boolean {
  return passwordChecks(password).every((c) => c.passed);
}

export const PASSWORD_RULE_MESSAGE = "Password must be at least 8 characters and include one capital letter and one special symbol, with no spaces.";
