/**
 * DemoDirectoryPage (`/demos`)
 *
 * Public, operator-facing directory of client demos. The admin team pulls
 * this up in front of a prospect, picks the right business, and reads
 * the 5-digit code out loud so the client sees them unlock a bespoke
 * dashboard. No codes are ever rendered on this page — the public API
 * explicitly strips them.
 */
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { API } from "@/lib/auth";
import { Building2, KeyRound, ArrowRight } from "lucide-react";

export default function DemoDirectoryPage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const { data } = await axios.get(`${API}/demo-directory`);
        if (alive) setItems(data.items || []);
      } catch {
        if (alive) setError("Could not load directory. Try again.");
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, []);

  return (
    <section
      data-testid="demo-directory-page"
      className="min-h-screen bg-[#0A192F] text-slate-100 py-16 px-6 md:px-10"
    >
      <div className="max-w-5xl mx-auto">
        <div className="flex items-center gap-2 text-brand-cyan font-mono text-[11px] tracking-[0.24em] uppercase mb-3">
          <KeyRound className="w-3.5 h-3.5" /> // CLIENT DEMO DIRECTORY
        </div>
        <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight leading-tight">
          Pick your business.<br />
          <span className="text-brand-cyan">Unlock your demo.</span>
        </h1>
        <p className="text-slate-400 mt-4 max-w-2xl text-base md:text-lg">
          Each demo below is a bespoke engine built for a specific client.
          Your Nexengines operator will read you a 5-digit code to open it.
        </p>

        <div className="mt-10">
          {loading && (
            <div data-testid="demo-directory-loading" className="text-slate-500 font-mono text-sm">
              Loading directory…
            </div>
          )}
          {error && !loading && (
            <div data-testid="demo-directory-error" className="text-rose-400 font-mono text-sm">
              {error}
            </div>
          )}
          {!loading && !error && items.length === 0 && (
            <div
              data-testid="demo-directory-empty"
              className="rounded-xl border border-white/10 bg-navy-900/60 backdrop-blur-md p-8 text-center text-slate-400"
            >
              No demos published yet. Check back soon.
            </div>
          )}
          {!loading && !error && items.length > 0 && (
            <ul
              data-testid="demo-directory-list"
              className="grid grid-cols-1 sm:grid-cols-2 gap-4"
            >
              {items.map((it) => (
                <li key={it.slug}>
                  <Link
                    to={`/demos/${it.slug}/unlock`}
                    data-testid={`demo-tile-${it.slug}`}
                    className="group flex items-center justify-between gap-4 rounded-xl border border-white/10 hover:border-brand-cyan/60 bg-navy-900/60 hover:bg-navy-900/80 backdrop-blur-md px-5 py-5 transition"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-10 h-10 rounded-lg bg-gradient-to-tr from-brand-blue via-brand-cyan to-brand-emerald flex items-center justify-center shrink-0">
                        <Building2 className="w-5 h-5 text-navy-950" />
                      </div>
                      <div className="min-w-0">
                        <div className="font-semibold text-white truncate">{it.business_name}</div>
                        <div className="font-mono text-[10px] tracking-[0.18em] uppercase text-slate-500 mt-1">
                          Requires 5-digit code
                        </div>
                      </div>
                    </div>
                    <ArrowRight className="w-5 h-5 text-slate-500 group-hover:text-brand-cyan transition" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
