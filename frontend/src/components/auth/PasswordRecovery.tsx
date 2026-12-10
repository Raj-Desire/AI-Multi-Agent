import React, { useState } from "react";
import { fetchApi } from "../../api-client";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { Alert } from "../ui/Alert";
import { PasswordRules } from "../ui/PasswordRules";
import { isPasswordValid } from "../../utils/password";

const Shell: React.FC<{ title: string; subtitle: string; children: React.ReactNode }> = ({ title, subtitle, children }) => (
  <div className="relative flex-1 flex items-center justify-center py-8">
    <div className="w-full max-w-[440px] rounded-3xl bg-white/90 backdrop-blur-xl border border-slate-200 shadow-xl px-8 sm:px-10 py-9">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
      <p className="mt-1.5 text-sm text-slate-500">{subtitle}</p>
      <div className="mt-6 space-y-4">{children}</div>
    </div>
  </div>
);

/** "Forgot password?": asks for the account email and sends a reset link. Always shows the same confirmation. */
export const ForgotPasswordForm: React.FC<{ onBack: () => void }> = ({ onBack }) => {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await fetchApi("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email: email.trim() }) });
      setDone(true);
    } catch (err: any) {
      setError(err?.message || "Could not send the reset link. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Shell title="Forgot your password?" subtitle="Enter your account email and we will send you a reset link.">
      {done ? (
        <Alert type="success">If an account exists for that email, a password reset link has been sent. The link works once and expires in 30 minutes.</Alert>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {error && <Alert type="danger" onDismiss={() => setError(null)}>{error}</Alert>}
          <Input label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required autoFocus />
          <Button type="submit" variant="primary" className="w-full" isLoading={busy} disabled={!email.trim()}>Send reset link</Button>
        </form>
      )}
      <button type="button" onClick={onBack} className="text-sm text-[var(--color-primary)] hover:underline cursor-pointer">Back to sign in</button>
    </Shell>
  );
};

/** Opened from the emailed link (?reset_token=...): sets the new password. */
export const ResetPasswordForm: React.FC<{ token: string; onDone: () => void }> = ({ token, onDone }) => {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await fetchApi("/auth/reset-password", { method: "POST", body: JSON.stringify({ token, new_password: password }) });
      setDone(true);
    } catch (err: any) {
      setError(err?.message || "Could not reset the password. Please request a new link.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Shell title="Choose a new password" subtitle="Create a new password for your account.">
      {done ? (
        <>
          <Alert type="success">Your password has been updated. You can now sign in.</Alert>
          <Button type="button" variant="primary" className="w-full" onClick={onDone}>Go to sign in</Button>
        </>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {error && <Alert type="danger" onDismiss={() => setError(null)}>{error}</Alert>}
          <Input label="New password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required autoFocus />
          <PasswordRules password={password} />
          <Input label="Confirm new password" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required
            error={confirm && confirm !== password ? "Passwords do not match." : null} />
          <Button type="submit" variant="primary" className="w-full" isLoading={busy} disabled={!isPasswordValid(password) || password !== confirm}>Update password</Button>
        </form>
      )}
    </Shell>
  );
};
