import React, { useState } from "react";
import { useLocation, useNavigate, Link } from "react-router-dom";
import { useAuth, formatApiError } from "@/lib/auth";
import NexWordmark from "@/components/NexWordmark";
import { LIFE_LOGO } from "@/lib/assets";
import { Lock, LogIn, Loader2 } from "lucide-react";
import { toast } from "sonner";

const LoginPage = () => {
  const [email, setEmail] = useState("william@nexengines.com");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = location.state?.from?.pathname || "/admin";

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await login(email, password);
      toast.success("Welcome back, William.");
      navigate(from, { replace: true });
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0B0F19] flex items-center justify-center px-6">
      <div className="absolute inset-0 blueprint-bg opacity-40 pointer-events-none" />
      <div className="w-full max-w-md relative">
        <Link to="/" className="flex items-center justify-center gap-4 mb-10">
          <img src={LIFE_LOGO} alt="LIFE" className="h-14 w-14 object-contain" />
          <div className="w-px h-12 bg-nex-border" />
          <div>
            <NexWordmark size="text-3xl" />
            <div className="mono-body text-[10px] tracking-[0.28em] uppercase mt-1">Owner Console</div>
          </div>
        </Link>

        <form onSubmit={submit} className="card-industrial corner-tick p-8 md:p-10 space-y-6">
          <div className="text-center">
            <Lock size={22} className="text-nex-gold mx-auto mb-3" />
            <div className="mono-label mb-2">// SECURE ACCESS</div>
            <h1 className="serif-head text-3xl">Sign in</h1>
          </div>

          <div>
            <label className="mono-label block mb-2">Email</label>
            <input
              data-testid="login-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="input-industrial"
              required
              autoComplete="username"
            />
          </div>
          <div>
            <label className="mono-label block mb-2">Password</label>
            <input
              data-testid="login-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="input-industrial"
              required
              autoComplete="current-password"
            />
          </div>
          <button
            type="submit"
            disabled={busy}
            data-testid="login-submit"
            className="tick-btn-primary w-full justify-center disabled:opacity-50"
          >
            {busy ? <><Loader2 size={16} className="animate-spin" /> Signing in...</> : <>Sign In <LogIn size={16} /></>}
          </button>

          <div className="mono-body text-[10px] uppercase tracking-[0.25em] text-nex-muted text-center pt-2">
            Access restricted to William O. Smith
          </div>
        </form>

        <Link to="/" className="block text-center mt-6 mono-body text-[11px] text-nex-chrome hover:text-nex-gold">
          ← Back to nexengines.com
        </Link>
      </div>
    </div>
  );
};

export default LoginPage;
