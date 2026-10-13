import React, { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { PARTNER_TOKEN_KEY, parErr, portalApi } from "@/lib/partnerApi";
import { goldBtn, inputCls, PortalShell } from "@/pages/partner/PartnerLoginPage";

export default function PartnerSetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const nav = useNavigate();
  const [invite, setInvite] = useState(null);
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => { portalApi.get("/auth/invite", { token }).then(setInvite).catch((e) => setInvite({ error: parErr(e) })); }, [token]);
  const submit = async (e) => {
    e.preventDefault();
    if (pw !== pw2) { setError("Passwords don't match"); return; }
    setBusy(true); setError(null);
    try { const d = await portalApi.post("/auth/set-password", { token, password: pw }); localStorage.setItem(PARTNER_TOKEN_KEY, d.token); nav("/partner"); }
    catch (err) { setError(parErr(err)); } finally { setBusy(false); }
  };
  if (!invite) return <PortalShell title="Checking your invite…" testid="partner-setpw-loading"><Loader2 className="h-5 w-5 animate-spin text-[#d4a017]" /></PortalShell>;
  if (invite.error) return <PortalShell title="Invite link unavailable" testid="partner-setpw-invalid"><p className="text-white/70">{invite.error}. Ask your Exchange Alliance contact to resend your invite.</p></PortalShell>;
  return (
    <PortalShell title={`Welcome, ${invite.first_name}`} testid="partner-setpw-page">
      <p className="text-white/60 text-sm">Set a password for <b className="text-white">{invite.email}</b>. At least 8 characters.</p>
      <form onSubmit={submit} className="space-y-4">
        <input type="password" required minLength={8} autoComplete="new-password" placeholder="New password" value={pw} onChange={(e) => setPw(e.target.value)} data-testid="partner-setpw-password" className={inputCls} />
        <input type="password" required minLength={8} autoComplete="new-password" placeholder="Confirm password" value={pw2} onChange={(e) => setPw2(e.target.value)} data-testid="partner-setpw-confirm" className={inputCls} />
        {error && <p data-testid="partner-setpw-error" className="text-sm text-red-300">{error}</p>}
        <button type="submit" disabled={busy} data-testid="partner-setpw-submit" className={goldBtn}>{busy && <Loader2 className="h-4 w-4 animate-spin" />} Set password &amp; continue</button>
      </form>
    </PortalShell>
  );
}
