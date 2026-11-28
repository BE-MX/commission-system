"use client";
import { useState, type FormEvent } from "react";
import { PasswordField } from "./password-field";
export function ChangePassword({ mode }: { mode: "retail" | "wholesale" }) {
  const [current, setCurrent] = useState(""); const [password, setPassword] = useState(""); const [confirmation, setConfirmation] = useState("");
  const [message, setMessage] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (busy) return;
    if (password !== confirmation) return setMessage("两次输入的新密码不一致");
    setBusy(true); setMessage("");
    try {
      const response = await fetch("/api/customer-password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode, currentPassword: current, password }) });
      const data = await response.json();
      if (response.ok) { window.alert("密码已修改，请用新密码重新登录"); window.location.href = `/${mode}/login`; return; }
      setMessage(data.error ?? "修改失败");
    } catch { setMessage("网络连接失败，请重试"); } finally { setBusy(false); }
  };
  return <details className="change-password"><summary>修改登录密码</summary><form onSubmit={submit}><PasswordField label="原密码" value={current} onChange={setCurrent} /><PasswordField label="新密码（8至64位）" value={password} onChange={setPassword} autoComplete="new-password" /><PasswordField label="再次输入新密码" value={confirmation} onChange={setConfirmation} autoComplete="new-password" /><p>英文区分大小写，修改后所有已登录设备需要重新登录。</p>{message && <p role="alert">{message}</p>}<button className="verify-button" disabled={busy}>{busy ? "正在修改…" : "保存新密码"}</button></form></details>;
}
