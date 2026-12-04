"use client";
import { useState, useEffect, type FormEvent } from "react";
import Link from "next/link";
import { PasswordField } from "./password-field";

export function CustomerLogin({ mode }: { mode: "retail" | "wholesale" }) {
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [register, setRegister] = useState(false);
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(()=>{const code=new URLSearchParams(window.location.search).get('ref');if(code&&code.length<=64)window.sessionStorage.setItem('leshine-referral',code.toUpperCase());},[]);
  const retail = mode === "retail";
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (loading) return;
    if (register && password !== confirmation) return setMessage("两次输入的密码不一致");
    setLoading(true); setMessage("");
    try {
      const response = await fetch(`/api/${mode}-auth`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ phone, password, action: register ? "register" : "login" }) });
      const data = await response.json();
      if (response.ok) { window.location.href = `/${mode}`; return; }
      setMessage(data.error ?? "登录失败，请重试");
    } catch { setMessage("网络连接失败，请稍后重试"); }
    finally { setLoading(false); }
  };
  return <main className={`wholesale-login-page ${retail ? "retail-login-page" : ""}`}><section className="login-brand-panel"><img src="/leshine-brand.jpg" alt="LESHINE 莱莎健康假发" /><div><p>LESHINE</p><h1>莱莎{retail ? "零售" : "批发"}商城</h1><span>{retail ? "挑选适合自己的发型" : "按后台指定的账户等级查看可购款式"}</span></div></section><section className="phone-login-panel"><Link href="/">返回身份入口</Link><div className="phone-login-card customer-login"><span className="login-shield">{retail ? "零" : "批"}</span><h2>{register ? "注册零售账户" : "手机号密码登录"}</h2><p>{register ? "使用本人手机号注册，设置8至64位密码，英文区分大小写。" : "输入手机号和密码进入商城，英文区分大小写。"}</p><form onSubmit={submit}><label>手机号码<input required type="tel" inputMode="numeric" autoComplete="username" pattern="1[0-9]{10}" value={phone} onChange={(event) => setPhone(event.target.value.replace(/\D/g, "").slice(0, 11))} placeholder="请输入11位手机号" /></label><PasswordField label={register ? "设置密码" : "登录密码"} value={password} onChange={setPassword} autoComplete={register ? "new-password" : "current-password"} />{register && <PasswordField label="再次输入密码" value={confirmation} onChange={setConfirmation} autoComplete="new-password" />}{message && <p role="alert" className="login-message">{message}</p>}<button className="verify-button" disabled={loading}>{loading ? "正在处理…" : register ? "注册并进入商城" : "登录商城"}</button></form>{retail && <button className="password-text-button" onClick={() => { setRegister(!register); setMessage(""); setPassword(""); setConfirmation(""); }}>{register ? "已有账户，去登录" : "第一次使用？注册账户"}</button>}<details className="password-help"><summary>忘记密码 / 尚未设置密码</summary><p>{retail ? "手机号仅作为账号，不进行短信验证。已有客户请联系客服核对身份后设置或重置密码。" : "批发账户和初始密码由后台开通，请联系业务员；忘记密码由客服核对身份后重置。"}登录后可在“我的”里修改密码。</p></details></div></section></main>;
}
