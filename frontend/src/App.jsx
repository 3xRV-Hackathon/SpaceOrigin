import { useEffect, useRef, useState } from "react";
import { Clock, FileText, Pause, Play, ShieldCheck, TrendingUp } from "lucide-react";
import HeritageBackdrop from "./components/HeritageBackdrop";
import BillXRay from "./components/BillXRay";
import { STRINGS } from "./i18n/strings";

const TABS = [
  { id: "xray", labelKey: "tab_xray", icon: FileText },
  { id: "forecaster", labelKey: "tab_forecaster", icon: TrendingUp },
  { id: "creep", labelKey: "tab_creep", icon: Clock },
];

const PLACEHOLDER_PANELS = {
  xray: {
    eyebrowKey: "panel_xray_eyebrow",
    titleKey: "panel_xray_title",
    summaryKey: "panel_xray_summary",
    sampleKey: "valid_bill",
  },
  forecaster: {
    eyebrowKey: "panel_forecaster_eyebrow",
    titleKey: "panel_forecaster_title",
    summaryKey: "panel_forecaster_summary",
    sampleKey: "due_date_violation",
  },
  creep: {
    eyebrowKey: "panel_creep_eyebrow",
    titleKey: "panel_creep_title",
    summaryKey: "panel_creep_summary",
    sampleKey: "load_savings",
  },
};

export default function App() {
  const [activeTab, setActiveTab] = useState("xray");
  const [lang, setLang] = useState("en");
  const [pipelineStatus, setPipelineStatus] = useState("checking");
  const [videoAvailable, setVideoAvailable] = useState(true);
  const [isBannerPlaying, setIsBannerPlaying] = useState(true);
  const bannerVideoRef = useRef(null);

  const t = STRINGS[lang];
  const activePanel = PLACEHOLDER_PANELS[activeTab];

  function toggleBannerPlayback() {
    const videoEl = bannerVideoRef.current;
    if (!videoEl) return;
    if (videoEl.paused) {
      videoEl.play().catch(() => {});
      setIsBannerPlaying(true);
    } else {
      videoEl.pause();
      setIsBannerPlaying(false);
    }
  }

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
                  {t.app_title}
                </span>
                <span className="font-mono text-[11px] font-medium px-2 py-0.5 rounded bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D] whitespace-nowrap">
                  {t.app_subtitle}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5 shrink-0">
              <PipelineStatusPill status={pipelineStatus} t={t} />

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

      {/* Compact Karnataka Civic Heritage Ribbon Banner (~108px height) */}
      <section className="relative z-10 border-b border-[#E2E5EA] bg-[#F7F6F2] overflow-hidden">
        {/* Subtle ambient motion picture background covering only the banner */}
        {videoAvailable && (
          <video
            ref={bannerVideoRef}
            src="/heritage/karnataka-hero.mp4"
            poster="/heritage/vidhana-soudha.jpg"
            autoPlay
            loop
            muted
            playsInline
            onPlay={() => setIsBannerPlaying(true)}
            onPause={() => setIsBannerPlaying(false)}
            onError={() => setVideoAvailable(false)}
            aria-hidden="true"
            className="absolute inset-0 w-full h-full object-cover opacity-25 pointer-events-none"
          />
        )}

        {/* Soft warm alabaster horizontal gradient veil across full banner width */}
        <div
          aria-hidden="true"
          className="absolute inset-0 z-[5] pointer-events-none bg-gradient-to-r from-[#F7F6F2] via-[#F7F6F2]/85 to-[#F7F6F2]/45"
        />

        <div className="relative max-w-5xl mx-auto px-4 sm:px-6">
          <div className="relative min-h-[104px] py-3.5 flex items-center justify-between gap-4 overflow-hidden">
            {/* Warm sandstone Karnataka heritage fallback when video is unavailable */}
            {!videoAvailable && (
              <div
                aria-hidden="true"
                className="hidden sm:grid grid-cols-3 gap-2 absolute inset-y-1.5 right-0 z-0 w-[56%] md:w-[52%] pointer-events-none"
              >
                <HeritageLandmarkPanel
                  src="/heritage/vidhana-soudha.jpg"
                  label={t.landmark_vidhana}
                  variant="vidhana"
                />
                <HeritageLandmarkPanel
                  src="/heritage/mysore-palace.jpg"
                  label={t.landmark_mysore}
                  variant="mysore"
                />
                <HeritageLandmarkPanel
                  src="/heritage/hampi-chariot.jpg"
                  label={t.landmark_hampi}
                  variant="hampi"
                />
              </div>
            )}

            {/* Foreground Civic Headline */}
            <div className="relative z-10 max-w-xl">
              <div className="inline-flex items-center gap-2 mb-1">
                <span className="inline-flex h-2.5 w-1 rounded-full overflow-hidden flex-col">
                  <span className="h-1/2 w-full bg-[#C99B3B]" />
                  <span className="h-1/2 w-full bg-[#C83E37]" />
                </span>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#B87A14]">
                  {t.banner_eyebrow}
                </span>
              </div>

              <h1 className="text-lg sm:text-xl font-bold tracking-tight text-[#1E2A32] leading-snug">
                {t.banner_headline}
              </h1>
              <p className="text-xs sm:text-sm text-[#52606D] mt-0.5 leading-snug">
                {t.banner_tagline}
              </p>
            </div>
          </div>
        </div>

        {/* Quiet Pause / Play accessibility toggle in bottom-right corner of banner */}
        {videoAvailable && (
          <button
            type="button"
            onClick={toggleBannerPlayback}
            aria-label={isBannerPlaying ? "Pause ambient heritage motion" : "Play ambient heritage motion"}
            title={isBannerPlaying ? "Pause ambient motion" : "Play ambient motion"}
            className="absolute bottom-2 right-3 z-20 w-6 h-6 rounded-full bg-white/85 border border-[#E2E5EA] text-[#52606D] hover:text-[#1E2A32] hover:bg-white inline-flex items-center justify-center cursor-pointer"
          >
            {isBannerPlaying ? (
              <Pause className="w-3 h-3" strokeWidth={1.75} />
            ) : (
              <Play className="w-3 h-3" strokeWidth={1.75} />
            )}
          </button>
        )}
      </section>

      {/* Main Centered Workspace */}
      <main className="relative z-10 flex-1 w-full max-w-5xl mx-auto px-4 sm:px-6 py-6 sm:py-7">
        {/* Calm Segmented 3-Tab Switcher */}
        <div className="mb-5 flex justify-start">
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
                  <span>{t[tab.labelKey]}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Active Module Content */}
        {activeTab === "xray" ? (
          <div key="xray" role="tabpanel" className="animate-fade-in-up">
            <BillXRay lang={lang} />
          </div>
        ) : (
          <section
            key={activeTab}
            role="tabpanel"
            className="animate-fade-in-up bg-white border border-[#E2E5EA] rounded-xl p-6 sm:p-8"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-[#E2E5EA]">
              <div>
                <p className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#52606D]">
                  {t[activePanel.eyebrowKey]}
                </p>
                <h2 className="text-xl font-bold text-[#1E2A32] mt-1">
                  {t[activePanel.titleKey]}
                </h2>
              </div>
              <span className="font-mono text-xs px-2.5 py-1 rounded-md bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D]">
                {t.shell_ready}
              </span>
            </div>

            <p className="text-sm text-[#52606D] mt-4 leading-relaxed max-w-2xl">
              {t[activePanel.summaryKey]}
            </p>

            <div className="mt-6 rounded-lg bg-[#F7F6F2] border border-[#E2E5EA] p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-[#52606D]">
                {t.bilingual_preview_label}
              </span>
              <span className="text-sm font-medium text-[#1E2A32]">
                {t[activePanel.sampleKey]}
              </span>
            </div>
          </section>
        )}
      </main>

      {/* Slim Footer with Subtle Kasuti SVG Divider */}
      <footer className="relative z-10 mt-auto bg-white/95 border-t border-[#E2E5EA]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-2.5 pb-3.5">
          <div className="flex items-center justify-center mb-2" aria-hidden="true">
            <svg
              className="w-40 h-3 text-[#C99B3B]/75"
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

          <p className="text-center text-xs text-[#52606D]">{t.footer_text}</p>
        </div>
      </footer>
    </div>
  );
}

function HeritageLandmarkPanel({ src, label, variant }) {
  const [imgLoaded, setImgLoaded] = useState(false);

  return (
    <div className="relative h-full rounded-lg border border-[#E2E5EA]/80 bg-[#F7F6F2] overflow-hidden flex items-end justify-center">
      <img
        src={src}
        alt=""
        onLoad={() => setImgLoaded(true)}
        onError={() => setImgLoaded(false)}
        className={
          imgLoaded
            ? "absolute inset-0 w-full h-full object-cover opacity-55 sepia-[0.25]"
            : "hidden"
        }
      />

      {!imgLoaded && <LandmarkIllustration variant={variant} />}

      <span className="relative z-10 w-full text-center py-0.5 px-1.5 text-[10px] font-medium tracking-wide text-[#52606D] bg-[#FCFBF8]/85 border-t border-[#E2E5EA]/60 truncate">
        {label}
      </span>
    </div>
  );
}

function LandmarkIllustration({ variant }) {
  if (variant === "vidhana") {
    return (
      <svg
        viewBox="0 0 180 96"
        fill="none"
        className="w-full h-full text-[#B89B6A] opacity-80 p-1.5"
        xmlns="http://www.w3.org/2000/svg"
      >
        <path d="M12 86 H168 M22 80 H158" stroke="currentColor" strokeWidth="1.2" />
        <rect x="26" y="52" width="128" height="28" stroke="currentColor" strokeWidth="1.2" />
        {[38, 52, 66, 114, 128, 142].map((x) => (
          <line key={x} x1={x} y1="52" x2={x} y2="80" stroke="currentColor" strokeWidth="1" />
        ))}
        <rect x="70" y="42" width="40" height="38" stroke="currentColor" strokeWidth="1.3" />
        <path
          d="M72 42 C72 24, 82 16, 90 14 C98 16, 108 24, 108 42 Z"
          stroke="#C99B3B"
          strokeWidth="1.3"
        />
        <line x1="90" y1="14" x2="90" y2="7" stroke="#C83E37" strokeWidth="1.2" />
        <path d="M32 52 C34 42, 44 42, 46 52" stroke="currentColor" strokeWidth="1.1" />
        <path d="M134 52 C136 42, 146 42, 148 52" stroke="currentColor" strokeWidth="1.1" />
      </svg>
    );
  }

  if (variant === "mysore") {
    return (
      <svg
        viewBox="0 0 180 96"
        fill="none"
        className="w-full h-full text-[#B89B6A] opacity-80 p-1.5"
        xmlns="http://www.w3.org/2000/svg"
      >
        <path d="M12 86 H168" stroke="currentColor" strokeWidth="1.2" />
        <rect x="24" y="48" width="132" height="38" stroke="currentColor" strokeWidth="1.2" />
        {[34, 54, 74, 94, 114, 134].map((x) => (
          <path
            key={x}
            d={`M${x} 86 V68 C${x} 61, ${x + 12} 61, ${x + 12} 68 V86`}
            stroke="currentColor"
            strokeWidth="1.1"
          />
        ))}
        <rect x="74" y="34" width="32" height="14" stroke="currentColor" strokeWidth="1.2" />
        <path
          d="M76 34 C74 20, 84 14, 90 10 C96 14, 106 20, 104 34 Z"
          stroke="#C99B3B"
          strokeWidth="1.35"
        />
        <line x1="90" y1="10" x2="90" y2="4" stroke="#C83E37" strokeWidth="1.2" />
        <path d="M26 48 V36 M34 48 V36 M24 36 C26 29, 34 29, 36 36 Z" stroke="currentColor" strokeWidth="1.1" />
        <path d="M144 48 V36 M152 48 V36 M142 36 C144 29, 152 29, 154 36 Z" stroke="currentColor" strokeWidth="1.1" />
      </svg>
    );
  }

  return (
    <svg
      viewBox="0 0 180 96"
      fill="none"
      className="w-full h-full text-[#B89B6A] opacity-80 p-1.5"
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M14 86 H166" stroke="currentColor" strokeWidth="1.2" />
      <rect x="46" y="48" width="88" height="26" stroke="currentColor" strokeWidth="1.3" />
      {[58, 74, 106, 122].map((x) => (
        <line key={x} x1={x} y1="48" x2={x} y2="74" stroke="currentColor" strokeWidth="1.1" />
      ))}
      <path
        d="M54 48 L62 36 H118 L126 48 M66 36 L74 25 H106 L114 36 M78 25 L84 16 H96 L102 25"
        stroke="#C99B3B"
        strokeWidth="1.2"
      />
      <line x1="90" y1="16" x2="90" y2="9" stroke="#C83E37" strokeWidth="1.2" />
      {[66, 114].map((cx) => (
        <g key={cx}>
          <circle cx={cx} cy="77" r="9" stroke="currentColor" strokeWidth="1.3" fill="#F7F6F2" />
          <circle cx={cx} cy="77" r="2.5" stroke="currentColor" strokeWidth="1.1" />
          <path
            d={`M${cx - 6} 77 H${cx + 6} M${cx} 71 V83`}
            stroke="currentColor"
            strokeWidth="0.9"
          />
        </g>
      ))}
    </svg>
  );
}

function PipelineStatusPill({ status, t }) {
  if (status === "live") {
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#ECFDF5] border border-[#A7F3D0] text-[#0D7A73]">
        <span className="w-1.5 h-1.5 rounded-full bg-[#0D7A73]" />
        <span className="hidden sm:inline">{t.status_live}</span>
        <span className="sm:hidden">{t.status_live_short}</span>
      </span>
    );
  }

  if (status === "checking") {
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#F7F6F2] border border-[#E2E5EA] text-[#52606D]">
        <span className="w-1.5 h-1.5 rounded-full bg-[#52606D]" />
        <span className="hidden sm:inline">{t.status_checking}</span>
        <span className="sm:hidden">{t.status_checking_short}</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-[#FFFBEB] border border-[#FDE68A] text-[#B87A14]">
      <span className="w-1.5 h-1.5 rounded-full bg-[#B87A14]" />
      <span className="hidden sm:inline">{t.status_standby}</span>
      <span className="sm:hidden">{t.status_standby_short}</span>
    </span>
  );
}
