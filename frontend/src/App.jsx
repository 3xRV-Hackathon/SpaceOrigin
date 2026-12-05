import { useEffect, useState } from "react";
import { Clock, FileText, ShieldCheck, TrendingUp } from "lucide-react";
import HeritageBackdrop from "./components/HeritageBackdrop";
import { STRINGS } from "./i18n/strings";

const TABS = [
  { id: "xray", label: "Bill X-Ray", icon: FileText },
  { id: "forecaster", label: "Cliff Forecaster", icon: TrendingUp },
  { id: "creep", label: "1-Hr Creep Audit", icon: Clock },
];

const PLACEHOLDER_PANELS = {
  xray: {
    eyebrow: "Module 01 · Bill Decomposition & OCR Checksum",
    title: "BESCOM LT-1 Bill X-Ray",
    summary:
      "Inspect reading checksums, separate Fixed Load, FY25 True-Up, and Actual Usage charges, and surface sanctioned-load right-sizing savings.",
    sampleKey: "valid_bill",
  },
  forecaster: {
    eyebrow: "Module 02 · Temperature-Adjusted Ridge Forecast",
    title: "Gruha Jyothi Cliff Forecaster",
    summary:
      "Project month-end consumption against the 200-unit subsidy cliff using Bangalore Tmax sensitivity and safe daily kWh budgets.",
    sampleKey: "due_date_violation",
  },
  creep: {
    eyebrow: "Module 03 · 1-Hour Idle Meter Audit",
    title: "1-Hr Creep Audit",
    summary:
      "Measure phantom standby draw across a 60-minute meter window to quantify hidden monthly units and rupee leakage.",
    sampleKey: "load_savings",
  },
};

export default function App() {
  const [activeTab, setActiveTab] = useState("xray");
  const [lang, setLang] = useState("en");
  const [pipelineStatus, setPipelineStatus] = useState("checking");

  const t = STRINGS[lang];
  const activePanel = PLACEHOLDER_PANELS[activeTab];

  useEffect(() => {
    const controller = new AbortController();

    async function checkPipeline() {
      try {
        const res = await fetch("/api/health", { signal: controller.signal });
        setPipelineStatus(res.ok ? "live" : "standby");
      } catch {
        if (!controller.signal.aborted) {
          setPipelineStatus("standby");
        }
      }
    }

    checkPipeline();
    return () => controller.abort();
  }, []);

  return (
    <div className="relative min-h-screen flex flex-col bg-[#F7F6F2] text-[#1E2A32] font-sans">
      <HeritageBackdrop />

      {/* Top Sticky Chrome */}
      <header className="sticky top-0 z-20 bg-white/95 backdrop-blur-[2px]">
        {/* Razor-thin h-1 Karnataka Arishina-Kumkuma ribbon */}
        <div className="w-full h-1 flex flex-col" aria-hidden="true">
          <div className="h-0.5 w-full bg-[#C99B3B]" />
          <div className="h-0.5 w-full bg-[#C83E37]" />
        </div>

        {/* Compact white navbar */}
        <div className="border-b border-[#E2E5EA]">
          <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-[#ECFDF5] border border-[#A7F3D0] flex items-center justify-center shrink-0">
                <ShieldCheck className="w-4 h-4 text-[#0D7A73]" strokeWidth={1.75} />
              </div>
              <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 min-w-0">
                <span className="text-base sm:text-lg font-bold tracking-tight text-[#1E2A32]">
                  VidyuGuard BLR
                </span>
                <span className="font-mono text-[11px] font-medium px-2 py-0.5 rounded bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D] whitespace-nowrap">
                  BESCOM LT-1 · FY 2026–27
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5 shrink-0">
              <PipelineStatusPill status={pipelineStatus} />

              {/* Tactile EN | ಕನ್ನಡ toggle accented in Karnataka Gold / Crimson */}
              <div
                role="group"
                aria-label="Language toggle"
                className="inline-flex items-center rounded-full bg-[#F7F6F2] border border-[#E2E5EA] p-0.5"
              >
                <button
                  type="button"
                  onClick={() => setLang("en")}
                  className={`px-3 py-1 text-xs font-semibold rounded-full transition-all duration-200 cursor-pointer ${
                    lang === "en"
                      ? "bg-[#FFFBEB] text-[#1E2A32] border border-[#C99B3B] shadow-xs"
                      : "text-[#52606D] hover:text-[#1E2A32] border border-transparent"
                  }`}
                >
                  EN
                </button>
                <button
                  type="button"
                  onClick={() => setLang("kn")}
                  className={`px-3 py-1 text-xs font-semibold rounded-full transition-all duration-200 cursor-pointer ${
                    lang === "kn"
                      ? "bg-[#FEF2F2] text-[#C83E37] border border-[#C83E37]/40 shadow-xs"
                      : "text-[#52606D] hover:text-[#1E2A32] border border-transparent"
                  }`}
                >
                  ಕನ್ನಡ
                </button>
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* Main Centered Workspace */}
      <main className="relative z-10 flex-1 w-full max-w-5xl mx-auto px-4 sm:px-6 py-6 sm:py-8">
        {/* Calm Segmented 3-Tab Switcher */}
        <div className="mb-6 flex justify-start">
          <div
            role="tablist"
            aria-label="VidyuGuard modules"
            className="inline-flex flex-wrap items-center gap-1 p-1 rounded-xl bg-white border border-[#E2E5EA]"
          >
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  aria-selected={isActive}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold transition-all duration-200 cursor-pointer ${
                    isActive
                      ? "bg-[#F7F6F2] text-[#1E2A32] border border-[#E2E5EA]"
                      : "text-[#52606D] hover:text-[#1E2A32] hover:bg-[#F7F6F2]/60 border border-transparent"
                  }`}
                >
                  <Icon
                    className={`w-4 h-4 ${isActive ? "text-[#0D7A73]" : "text-[#52606D]"}`}
                    strokeWidth={1.75}
                  />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Placeholder Tab Panel */}
        <section
          key={activeTab}
          role="tabpanel"
          className="animate-fade-in-up bg-white border border-[#E2E5EA] rounded-xl p-6 sm:p-8"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-[#E2E5EA]">
            <div>
              <p className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#52606D]">
                {activePanel.eyebrow}
              </p>
              <h1 className="text-xl font-bold text-[#1E2A32] mt-1">
                {activePanel.title}
              </h1>
            </div>
            <span className="font-mono text-xs px-2.5 py-1 rounded-md bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D]">
              Shell Ready
            </span>
          </div>

          <p className="text-sm text-[#52606D] mt-4 leading-relaxed max-w-2xl">
            {activePanel.summary}
          </p>

          <div className="mt-6 rounded-lg bg-[#F7F6F2] border border-[#E2E5EA] p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-[#52606D]">
              {lang === "en" ? "Verified Bilingual Output Preview" : "ದ್ವಿಭಾಷಾ ಪಠ್ಯ ಪೂರ್ವವೀಕ್ಷಣೆ"}
            </span>
            <span className="text-sm font-medium text-[#1E2A32]">
              {t[activePanel.sampleKey]}
            </span>
          </div>
        </section>
      </main>

      {/* Slim Footer with Subtle Kasuti SVG Divider */}
      <footer className="relative z-10 mt-auto bg-white/90 border-t border-[#E2E5EA]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-2.5 pb-3.5">
          <div className="flex items-center justify-center mb-2" aria-hidden="true">
            <svg
              className="w-40 h-3 text-[#C99B3B]/70"
              viewBox="0 0 160 12"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
            >
              <line x1="0" y1="6" x2="54" y2="6" stroke="#E2E5EA" strokeWidth="1" />
              <path d="M64 6 L68 2 L72 6 L68 10 Z" stroke="currentColor" strokeWidth="1.1" />
              <path d="M76 6 L80 1.5 L84 6 L80 10.5 Z" stroke="#C83E37" strokeWidth="1.1" />
              <path d="M88 6 L92 2 L96 6 L92 10 Z" stroke="currentColor" strokeWidth="1.1" />
              <line x1="106" y1="6" x2="160" y2="6" stroke="#E2E5EA" strokeWidth="1" />
            </svg>
          </div>

          <p className="text-center text-xs text-[#52606D]">
            Bengaluru · Zero Hardware · KERC FY 2026–27 · Final adjudication rests with BESCOM / CGRF
          </p>
        </div>
      </footer>
    </div>
  );
}

function PipelineStatusPill({ status }) {
  if (status === "live") {
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#ECFDF5] border border-[#A7F3D0] text-[#0D7A73]">
        <span className="w-1.5 h-1.5 rounded-full bg-[#0D7A73]" />
        <span className="hidden sm:inline">Pipeline Live</span>
        <span className="sm:hidden">Live</span>
      </span>
    );
  }

  if (status === "checking") {
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D]">
        <span className="w-1.5 h-1.5 rounded-full bg-[#52606D]" />
        <span className="hidden sm:inline">Checking API</span>
        <span className="sm:hidden">Checking</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#FFFBEB] border border-[#FDE68A] text-[#B87A14]">
      <span className="w-1.5 h-1.5 rounded-full bg-[#B87A14]" />
      <span className="hidden sm:inline">Standby / Demo</span>
      <span className="sm:hidden">Demo</span>
    </span>
  );
}
