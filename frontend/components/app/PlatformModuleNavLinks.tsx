"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

const NAV_KEY = "smpl.engineNav";
const OPEN_KEY = "smpl.engineNavOpen";
const NAV_EVENT = "smpl:engine-nav";

type NavMode = "labels" | "icons" | "hidden";

const ENGINES = [
  { id: "board", href: "/app/board", label: "Board Platform" },
  { id: "reporting", href: "/reporting-engine", label: "Reporting Engine" },
  { id: "close", href: "/app/board?view=validation", label: "Close Engine" },
  { id: "forecast", href: "/forecast-engine", label: "Forecast Engine" },
  { id: "budget", href: "/budget-engine", label: "Budget Engine" },
] as const;

function readMode(): NavMode {
  try {
    const stored = localStorage.getItem(NAV_KEY);
    if (stored === "icons" || stored === "hidden" || stored === "labels") return stored;
  } catch {
    /* private mode */
  }
  return "labels";
}

function writeMode(mode: NavMode) {
  try {
    if (mode !== "hidden") localStorage.setItem(OPEN_KEY, mode);
    localStorage.setItem(NAV_KEY, mode);
  } catch {
    /* private mode */
  }
  window.dispatchEvent(new Event(NAV_EVENT));
}

function useNavMode(): [NavMode, (mode: NavMode) => void] {
  const [mode, setMode] = useState<NavMode>("labels");
  useEffect(() => {
    setMode(readMode());
    const sync = () => setMode(readMode());
    window.addEventListener(NAV_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(NAV_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);
  return [mode, writeMode];
}

function activeEngine(pathname: string, view: string | null): string | null {
  if (pathname.startsWith("/reporting-engine")) return "reporting";
  if (pathname.startsWith("/forecast-engine")) return "forecast";
  if (pathname.startsWith("/budget-engine")) return "budget";
  if (pathname.startsWith("/app/board")) return view === "validation" ? "close" : "board";
  return null;
}

function Glyph({ children }: { children: ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      {children}
    </svg>
  );
}

function EngineGlyph({ id }: { id: string }) {
  if (id === "board") {
    return (
      <Glyph>
        <rect x="3.5" y="4" width="17" height="12" rx="1.5" />
        <path d="M7.5 13.5v-2.5M12 13.5V8.5M16.5 13.5v-4" />
        <path d="M9 20h6M12 16v4" />
      </Glyph>
    );
  }
  if (id === "reporting") {
    return (
      <Glyph>
        <path d="M7 3.5h7l4 4V20.5H7z" />
        <path d="M14 3.5v4h4" />
        <path d="M9.5 15.5v-2M12.5 15.5V11M15.5 15.5v-3.5" />
      </Glyph>
    );
  }
  if (id === "close") {
    return (
      <Glyph>
        <rect x="4" y="5" width="16" height="15" rx="1.5" />
        <path d="M4 9.5h16M8 3.5v3M16 3.5v3" />
        <path d="M8.5 14.5l2.2 2.2 4.3-4.4" />
      </Glyph>
    );
  }
  if (id === "forecast") {
    return (
      <Glyph>
        <path d="M3.5 16.5l4.5-5 3.5 2.5" />
        <path d="M11.5 14l4-5.5 5 2.5" strokeDasharray="2.4 2.2" />
      </Glyph>
    );
  }
  return (
    <Glyph>
      <circle cx="12" cy="12" r="7.5" />
      <path d="M12 4.5v15M12 12l6.5 3.8" />
    </Glyph>
  );
}

function HelpGlyph() {
  return (
    <Glyph>
      <circle cx="12" cy="12" r="7.5" />
      <path d="M9.5 9.4a2.5 2.5 0 0 1 4.3 1.7c0 1.5-2.3 1.7-2.3 3.2" />
      <path d="M12 17.2h.01" />
    </Glyph>
  );
}

export function EngineNavRestore() {
  const [mode, setMode] = useNavMode();
  if (mode !== "hidden") return null;
  return (
    <button
      type="button"
      className="engine-nav__show"
      onClick={() => {
        let next: NavMode = "labels";
        try {
          const stored = localStorage.getItem(OPEN_KEY);
          if (stored === "icons") next = "icons";
        } catch {
          /* private mode */
        }
        setMode(next);
      }}
    >
      Show navigation
    </button>
  );
}

export function PlatformModuleNavLinks() {
  const pathname = usePathname() || "";
  const [view, setView] = useState<string | null>(null);
  const [mode, setMode] = useNavMode();

  useEffect(() => {
    setView(new URLSearchParams(window.location.search).get("view"));
  }, [pathname]);

  if (mode === "hidden") return null;

  const current = activeEngine(pathname, view);
  const labeled = mode === "labels";

  return (
    <aside className={`engine-nav${labeled ? "" : " engine-nav--icons"}`} aria-label="Engines">
      <div className="engine-nav__mark" title="SMPL.ai">
        <img src="/brand/smpl-mark.png" alt="" />
        {labeled ? <span>SMPL.ai</span> : <span className="engine-nav__sr">SMPL.ai</span>}
      </div>
      <nav className="engine-nav__list">
        {ENGINES.map((engine) => (
          <Link
            key={engine.id}
            href={engine.href}
            className={`engine-nav__item${current === engine.id ? " is-active" : ""}`}
            aria-current={current === engine.id ? "page" : undefined}
            title={engine.label}
          >
            <EngineGlyph id={engine.id} />
            {labeled ? <span>{engine.label}</span> : <span className="engine-nav__sr">{engine.label}</span>}
          </Link>
        ))}
      </nav>
      <div className="engine-nav__foot">
        <button type="button" className="engine-nav__item" title="Help Center">
          <HelpGlyph />
          {labeled ? <span>Help Center</span> : <span className="engine-nav__sr">Help Center</span>}
        </button>
        <button
          type="button"
          className="engine-nav__width"
          title={labeled ? "Icons only" : "Icons and labels"}
          onClick={() => setMode(labeled ? "icons" : "labels")}
        >
          {labeled ? "Icons only" : "Labels"}
        </button>
        <button type="button" className="engine-nav__width" title="Hide sidebar" onClick={() => setMode("hidden")}>
          {labeled ? "Hide sidebar" : "Hide"}
        </button>
      </div>
    </aside>
  );
}
