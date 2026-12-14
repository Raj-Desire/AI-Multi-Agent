import React, { useState } from "react";
import { fetchApi } from "../api-client";
import { Modal } from "./ui/Modal";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Alert } from "./ui/Alert";
import { PasswordRules } from "./ui/PasswordRules";
import { isPasswordValid } from "../utils/password";

/** A signed-in user changes their own password. Other sessions are signed out; this one continues on a fresh token. */
export const ChangePasswordModal: React.FC<{ isOpen: boolean; onClose: () => void }> = ({ isOpen, onClose }) => {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const close = () => {
    setCurrent(""); setNext(""); setConfirm(""); setError(null); setDone(false);
    onClose();
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await fetchApi<{ access_token: string }>("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: current, new_password: next }),
      });
      localStorage.setItem("desire_token", res.access_token);
      setDone(true);
    } catch (err: any) {
      setError(err?.message || "Could not change the password.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={close} title="Change Password" description="You will stay signed in here; other devices are signed out." maxWidth="sm"
      footer={done ? (
        <Button type="button" variant="primary" size="sm" onClick={() => { close(); window.location.reload(); }}>Done</Button>
      ) : (
        <>
          <Button type="button" variant="outline" size="sm" onClick={close}>Cancel</Button>
          <Button type="button" variant="primary" size="sm" isLoading={busy} onClick={submit as any}
            disabled={!current || !isPasswordValid(next) || next !== confirm}>Update password</Button>
        </>
      )}>
      {done ? (
        <Alert type="success">Your password has been changed.</Alert>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {error && <Alert type="danger" onDismiss={() => setError(null)}>{error}</Alert>}
          <Input label="Current password" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" />
          <Input label="New password" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
          <PasswordRules password={next} />
          <Input label="Confirm new password" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password"
            error={confirm && confirm !== next ? "Passwords do not match." : null} />
        </form>
      )}
    </Modal>
  );
};
