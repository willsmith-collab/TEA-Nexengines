import React, { useState } from "react";
import { Lock, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";

const cls = "w-full px-3 py-2.5 bg-black/40 border border-white/10 focus:border-[#d4a017] outline-none text-sm text-white rounded-sm";

export const ChangePasswordCard = () => {
  const { user, applySession } = useAuth();
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  const forced = user?.must_change_password;

  const submit = async (e) => {
    e.preventDefault();
    if (f.next.length < 8) return toast.error("New password must be at least 8 characters");
    if (f.next !== f.confirm) return toast.error("New passwords don't match");
    setBusy(true);
    try {
      const { data } = await apiClient.post("/auth/change-password", { current_password: f.current, new_password: f.next });
      applySession(data.token, data.user);
      setF({ current: "", next: "", confirm: "" });
      toast.success("Password updated. Your other devices have been signed out.");
    } catch (err) { toast.error(formatApiError(err)); }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} data-testid="change-password-card" className={`card-industrial corner-tick p-8 md:p-10 mb-8 ${forced ? "ring-1 ring-[#d4a017]" : ""}`}>
      <div className="flex items-center gap-3 mb-2"><Lock className="text-nex-gold" size={20} /><div className="mono-label">// CHANGE PASSWORD</div></div>
      <h2 className="serif-head text-2xl mb-2">{forced ? "Choose your own password" : "Change your password"}</h2>
      <p className="text-nex-chrome text-sm mb-6" data-testid="change-password-hint">
        {forced ? "You signed in with a temporary password. Set your own to continue." : "At least 8 characters. Changing it signs out your other devices."}
      </p>
      <div className="space-y-3">
        <input data-testid="cp-current" type="password" autoComplete="current-password" placeholder={forced ? "Temporary password" : "Current password"} className={cls} value={f.current} onChange={set("current")} required />
        <input data-testid="cp-new" type="password" autoComplete="new-password" placeholder="New password" className={cls} value={f.next} onChange={set("next")} required />
        <input data-testid="cp-confirm" type="password" autoComplete="new-password" placeholder="Confirm new password" className={cls} value={f.confirm} onChange={set("confirm")} required />
      </div>
      <button data-testid="cp-submit" type="submit" disabled={busy} className="tick-btn-primary mt-6 inline-flex items-center gap-2 disabled:opacity-50">
        {busy && <Loader2 size={14} className="animate-spin" />} Update password
      </button>
    </form>
  );
};
