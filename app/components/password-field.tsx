"use client";
import { useState } from "react";
export function PasswordField({ label, value, onChange, autoComplete = "current-password" }: { label: string; value: string; onChange: (value: string) => void; autoComplete?: string }) {
  const [visible, setVisible] = useState(false);
  return <div className="customer-password-field"><label><span>{label}</span><input type={visible ? "text" : "password"} value={value} onChange={(event) => onChange(event.target.value)} autoComplete={autoComplete} required minLength={8} maxLength={64} spellCheck={false} autoCapitalize="none" /></label><button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? `隐藏${label}` : `显示${label}`} aria-pressed={visible}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" />{visible && <path d="m3 3 18 18" />}</svg></button></div>;
}
