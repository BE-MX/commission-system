"use client";
import { useState, type FormEvent } from "react";
import { PasswordField } from "./password-field";
export function AdminPasswordReset() {
  const [phone, setPhone] = useState(""); const [mode, setMode] = useState("retail");
  const [password, setPassword] = useState(""); const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false); const [message, setMessage] = useState("");
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (busy) return;
    if (password !== confirmation) return setMessage("两次密码不一致");
    setBusy(true); setMessage("");
    try {
      const response = await fetch("/api/customer-password/admin", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ phone, mode, password }) });
      const data = await response.json();
      if (!response.ok) setMessage(data.error ?? "设置失败");
      else { setPassword(""); setConfirmation(""); setMessage("密码已设置，该身份所有设备已退出。请将新密码告知已核实身份的客户。"); }
    } catch { setMessage("网络连接失败，请重试"); } finally { setBusy(false); }
  };
  return <section className="admin-panel password-reset-panel"><h2>设置 / 重置客户密码</h2><p>请先通过线下联系方式核对客户身份。已有账户首次设置和忘记密码均在这里处理；原密码无法查看。</p><form onSubmit={submit}><label>客户手机号<input required inputMode="numeric" pattern="1[0-9]{10}" value={phone} onChange={(event) => setPhone(event.target.value.replace(/\D/g, "").slice(0,11))} /></label><label>商城身份<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="retail">零售客户</option><option value="wholesale">批发客户</option></select></label><PasswordField label="设置新密码" value={password} onChange={setPassword} autoComplete="new-password" /><PasswordField label="再次输入新密码" value={confirmation} onChange={setConfirmation} autoComplete="new-password" /><button className="admin-primary" disabled={busy}>{busy ? "正在设置…" : "保存客户密码"}</button>{message && <p role="status">{message}</p>}</form></section>;
}
