import React from "react";
import { COMMON_COUNTRY_CODES, normalizeCountryCode } from "../../utils/phone";

interface CountryCodeSelectProps {
  id?: string;
  choice: string;
  customCode: string;
  onChoiceChange: (value: string) => void;
  onCustomCodeChange: (value: string) => void;
  required?: boolean;
  className?: string;
  selectClassName?: string;
}

export const CountryCodeSelect: React.FC<CountryCodeSelectProps> = ({
  id,
  choice,
  customCode,
  onChoiceChange,
  onCustomCodeChange,
  required = true,
  className = "",
  selectClassName = "",
}) => {
  return (
    <div className={`flex items-center gap-1.5 ${className}`}>
      <select
        id={id}
        required={required}
        value={choice}
        onChange={(e) => onChoiceChange(e.target.value)}
        className={`px-2.5 py-2 rounded-md border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)] font-medium focus:outline-hidden focus:ring-1 focus:ring-[var(--color-primary)] ${selectClassName}`}
      >
        <option value="">-- Select Prefix --</option>
        {COMMON_COUNTRY_CODES.map((c) => (
          <option key={c.value} value={c.value}>
            {c.label}
          </option>
        ))}
        <option value="custom">Other…</option>
      </select>
      {choice === "custom" && (
        <input
          type="text"
          inputMode="numeric"
          required={required}
          placeholder="+91"
          value={customCode}
          onChange={(e) => onCustomCodeChange(e.target.value)}
          aria-label="Custom country code"
          className="w-20 px-2.5 py-2 rounded-md border border-[var(--color-border)] bg-[var(--color-surface)] text-xs font-mono text-[var(--color-heading)] focus:outline-hidden focus:ring-1 focus:ring-[var(--color-primary)]"
        />
      )}
    </div>
  );
};

export function resolveCountryCode(choice: string, customCode: string): string {
  return choice === "custom" ? normalizeCountryCode(customCode) : choice;
}
