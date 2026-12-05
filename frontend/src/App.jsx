import { useRef, useState } from "react";
import {
  ArrowRight,
  Clock,
  FileText,
  Pause,
  Phone,
  Play,
  ShieldCheck,
  TrendingUp,
  Zap,
} from "lucide-react";
import BillXRay from "./components/BillXRay";
import Headroom from "./components/Headroom";
import { STRINGS } from "./i18n/strings";

const NAV_TABS = [
  { id: "xray", labelKey: "tab_xray", icon: FileText },
  { id: "forecaster", labelKey: "tab_forecaster", icon: TrendingUp },
  { id: "creep", labelKey: "tab_creep", icon: Clock },
];

const PORTAL_COPY = {
  en: {
    helpline: "BESCOM Helpline: 1912",
    bannerTitle: "AUDIT YOUR BESCOM BILL",
    bannerBody:
      "Verify KERC FY 2026–27 tariff arithmetic, protect your 200-unit Gruha Jyothi cliff, and isolate phantom standby load.",
    bannerCta: "Check My Bill Now",
    servicesHeading: "Citizen Electricity Services",
    tileXray: "Bill X-Ray",
    tileXraySub: "Line-by-Line Audit",
    tileCliff: "200 u Cliff Forecaster",
    tileCliffSub: "Gruha Jyothi Guard",
    tileCreep: "1-Hr Creep Audit",
    tileCreepSub: "Standby Leakage",
    tileLoad: "Load Savings Audit",
    tileLoadSub: "Sanctioned kW Check",
  },
  kn: {
    helpline: "ಬೆಸ್ಕಾಂ ಸಹಾಯವಾಣಿ: 1912",
    bannerTitle: "ನಿಮ್ಮ ಬೆಸ್ಕಾಂ ಬಿಲ್ ಪರಿಶೀಲಿಸಿ",
    bannerBody:
      "KERC FY 2026–27 ದರ ಲೆಕ್ಕಾಚಾರವನ್ನು ಪರಿಶೀಲಿಸಿ, 200-ಯೂನಿಟ್ ಗೃಹ ಜ್ಯೋತಿ ಮಿತಿಯನ್ನು ರಕ್ಷಿಸಿ ಮತ್ತು ಸ್ಟ್ಯಾಂಡ್‌ಬೈ ಸೋರಿಕೆಯನ್ನು ಪತ್ತೆಹಚ್ಚಿ.",
    bannerCta: "ನನ್ನ ಬಿಲ್ ಪರಿಶೀಲಿಸಿ",
    servicesHeading: "ನಾಗರಿಕ ವಿದ್ಯುತ್ ಸೇವೆಗಳು",
    tileXray: "ಬಿಲ್ ಎಕ್ಸ್-ರೇ",
    tileXraySub: "ಸಾಲು-ಸಾಲು ಪರಿಶೀಲನೆ",
    tileCliff: "200 u ಕ್ಲಿಫ್ ಮುನ್ಸೂಚನೆ",
    tileCliffSub: "ಗೃಹ ಜ್ಯೋತಿ ರಕ್ಷಣೆ",
    tileCreep: "1-ಗಂಟೆ ಕ್ರೀಪ್ ತಪಾಸಣೆ",
    tileCreepSub: "ಸ್ಟ್ಯಾಂಡ್‌ಬೈ ಸೋರಿಕೆ",
    tileLoad: "ಲೋಡ್ ಉಳಿತಾಯ ತಪಾಸಣೆ",
    tileLoadSub: "ಮಂಜೂರಾದ kW ಪರಿಶೀಲನೆ",
  },
};

const PLACEHOLDER_PANELS = {
  forecaster: {
    titleKey: "panel_forecaster_title",
    summaryKey: "panel_forecaster_summary",
    sampleKey: "due_date_violation",
  },
  creep: {
    titleKey: "panel_creep_title",
    summaryKey: "panel_creep_summary",
    sampleKey: "load_savings",
  },
};

export default function App() {
  const [activeTab, setActiveTab] = useState("xray");
  const [activeTile, setActiveTile] = useState("xray");
  const [presetRequest, setPresetRequest] = useState(null);
  const [lang, setLang] = useState("en");
  const [videoAvailable, setVideoAvailable] = useState(true);
  const [photoFallbackAvailable, setPhotoFallbackAvailable] = useState(true);
  const [isBannerPlaying, setIsBannerPlaying] = useState(true);

  const bannerVideoRef = useRef(null);
  const workspaceRef = useRef(null);

  const t = STRINGS[lang];
  const p = PORTAL_COPY[lang];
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

  function handleCheckBillClick() {
    setActiveTab("xray");
    setActiveTile("xray");
    workspaceRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function handleTileSelect(tileId, targetTab) {
    setActiveTile(tileId);
    setActiveTab(targetTab);
    if (tileId === "load") {
      setPresetRequest({ key: "nov2026", nonce: Date.now() });
    }
    workspaceRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <div className="min-h-screen flex flex-col bg-[#FAF7F0] text-[#1E2A32] font-sans">
      {/* Two-Tier Official Karnataka / BESCOM Civic Header */}
      <header className="sticky top-0 z-30 bg-white">
        {/* Tier 1: Top Utility Strip (white #FFFFFF, h-14, border-b border-[#E5DEC9]) */}
        <div className="border-b border-[#E5DEC9] bg-white">
          <div className="max-w-5xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <ShieldCheck className="w-6 h-6 text-[#B82925] shrink-0" strokeWidth={1.75} />
              <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 min-w-0">
                <span className="font-serif text-lg sm:text-xl font-bold tracking-tight text-[#1E2A32]">
                  {t.app_title}
                </span>
                <span className="font-mono text-xs text-[#52606D] whitespace-nowrap">
                  {t.app_subtitle}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-4 shrink-0">
              <span className="hidden sm:inline-flex items-center gap-1.5 text-xs font-semibold text-[#0D7A73]">
                <Phone className="w-3.5 h-3.5 text-[#0D7A73]" strokeWidth={1.75} />
                <span className="font-mono">{p.helpline}</span>
              </span>

              <div
                role="group"
                aria-label="Language toggle"
                className="inline-flex items-center rounded-md bg-[#FAF7F0] border border-[#DDD5C5] p-0.5"
              >
                <button
                  type="button"
                  onClick={() => setLang("en")}
                  className={`px-2.5 py-1 text-xs font-bold rounded-[4px] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705] ${
                    lang === "en"
                      ? "bg-[#B82925] text-white"
                      : "text-[#52606D] hover:text-[#1E2A32]"
                  }`}
                >
                  EN
                </button>
                <button
                  type="button"
                  onClick={() => setLang("kn")}
                  className={`px-2.5 py-1 text-xs font-bold rounded-[4px] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705] ${
                    lang === "kn"
                      ? "bg-[#F2B705] text-[#1E2A32]"
                      : "text-[#52606D] hover:text-[#1E2A32]"
                  }`}
                >
                  ಕನ್ನಡ
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Tier 2: Full-Width Solid Vermilion Red Navigation Bar with Turmeric Yellow bottom rule */}
        <div className="bg-[#B82925] border-b-[3px] border-[#F2B705]">
          <nav
            role="tablist"
            aria-label="Primary portal navigation"
            className="max-w-5xl mx-auto px-4 sm:px-6 h-11 flex items-stretch gap-1 sm:gap-4 overflow-x-auto"
          >
            {NAV_TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  aria-selected={isActive}
                  type="button"
                  onClick={() => {
                    setActiveTab(tab.id);
                    setActiveTile(tab.id);
                  }}
                  className={`inline-flex items-center gap-2 px-3 text-xs sm:text-sm font-semibold whitespace-nowrap border-b-[3px] -mb-[3px] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705] ${
                    isActive
                      ? "border-[#F2B705] text-[#F2B705] bg-[#961E1B]/70"
                      : "border-transparent text-white/95 hover:text-[#F2B705] hover:bg-[#961E1B]/40"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                  <span>{t[tab.labelKey]}</span>
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      {/* Full-Clarity Split Civic Banner */}
      <section className="bg-white border-b border-[#E5DEC9]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-5">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-5 items-center">
            {/* Left Side (~55% -> 7/12): Full-Clarity Vidhana Soudha Video / Full-Color SVG */}
            <div className="md:col-span-7">
              <div className="relative aspect-[16/8.2] w-full rounded-md overflow-hidden border-2 border-[#F2B705]/70 bg-[#FAF7F0]">
                {videoAvailable ? (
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
                    className="w-full h-full object-cover opacity-95"
                  />
                ) : photoFallbackAvailable ? (
                  <img
                    src="/heritage/vidhana-soudha.jpg"
                    alt="Vidhana Soudha, Bengaluru"
                    onError={() => setPhotoFallbackAvailable(false)}
                    className="w-full h-full object-cover opacity-95"
                  />
                ) : (
                  <BengaluruCivicIllustration />
                )}

                {videoAvailable && (
                  <button
                    type="button"
                    onClick={toggleBannerPlayback}
                    aria-label={isBannerPlaying ? "Pause banner video" : "Play banner video"}
                    title={isBannerPlaying ? "Pause video" : "Play video"}
                    className="absolute bottom-2.5 right-2.5 z-10 w-7 h-7 rounded-md bg-white/95 border border-[#DDD5C5] text-[#1E2A32] hover:bg-[#FFF8E1] inline-flex items-center justify-center cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705]"
                  >
                    {isBannerPlaying ? (
                      <Pause className="w-3.5 h-3.5" strokeWidth={1.75} />
                    ) : (
                      <Play className="w-3.5 h-3.5" strokeWidth={1.75} />
                    )}
                  </button>
                )}
              </div>
            </div>

            {/* Right Side (~45% -> 5/12): High-Contrast Civic Headline & Primary Action */}
            <div className="md:col-span-5 flex flex-col items-start">
              <h1 className="font-serif text-xl sm:text-2xl font-bold tracking-tight text-[#7A1614] leading-snug">
                {p.bannerTitle}
              </h1>
              <p className="text-sm text-[#1E2A32] mt-2 leading-relaxed">{p.bannerBody}</p>
              <button
                type="button"
                onClick={handleCheckBillClick}
                className="mt-4 inline-flex items-center gap-2 px-5 py-2.5 rounded-md text-sm font-bold bg-[#B82925] hover:bg-[#961E1B] text-white border border-[#F2B705] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705]"
              >
                <span>{p.bannerCta}</span>
                <ArrowRight className="w-4 h-4" strokeWidth={1.75} />
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Janasnehi Civic Services Quick-Action Tile Bar */}
      <section className="bg-[#FAF7F0] pt-5 pb-2">
        <div className="max-w-5xl mx-auto px-4 sm:px-6">
          <h2 className="text-center font-serif text-base font-semibold text-[#1E2A32] mb-2.5">
            {p.servicesHeading}
          </h2>

          <div className="rounded-md overflow-hidden bg-[#B82925] border-t-[3px] border-[#F2B705] border-x border-b border-x-[#961E1B] border-b-[#961E1B]">
            <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 divide-x divide-white/15">
              <ServiceTile
                icon={FileText}
                title={p.tileXray}
                subtitle={p.tileXraySub}
                active={activeTile === "xray"}
                onClick={() => handleTileSelect("xray", "xray")}
              />
              <ServiceTile
                icon={TrendingUp}
                title={p.tileCliff}
                subtitle={p.tileCliffSub}
                active={activeTile === "forecaster"}
                onClick={() => handleTileSelect("forecaster", "forecaster")}
              />
              <ServiceTile
                icon={Clock}
                title={p.tileCreep}
                subtitle={p.tileCreepSub}
                active={activeTile === "creep"}
                onClick={() => handleTileSelect("creep", "creep")}
              />
              <ServiceTile
                icon={Zap}
                title={p.tileLoad}
                subtitle={p.tileLoadSub}
                active={activeTile === "load"}
                onClick={() => handleTileSelect("load", "xray")}
              />
            </div>
          </div>
        </div>
      </section>

      {/* Main Structured Portal Workspace */}
      <main
        ref={workspaceRef}
        className="flex-1 w-full max-w-5xl mx-auto px-4 sm:px-6 py-5 sm:py-6"
      >
        {activeTab === "xray" ? (
          <div key="xray" role="tabpanel" className="animate-fade-in-up">
            <BillXRay lang={lang} presetRequest={presetRequest} />
          </div>
        ) : activeTab === "forecaster" ? (
          <div key="forecaster" role="tabpanel" className="animate-fade-in-up">
            <Headroom lang={lang} />
          </div>
        ) : (
          <section
            key={activeTab}
            role="tabpanel"
            className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden"
          >
            <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-5 py-3">
              <h2 className="font-serif text-lg font-semibold text-[#1E2A32]">
                {t[activePanel.titleKey]}
              </h2>
            </div>

            <div className="p-6">
              <p className="text-sm text-[#52606D] leading-relaxed max-w-2xl">
                {t[activePanel.summaryKey]}
              </p>

              <div className="mt-5 rounded-md bg-[#FAF7F0] border border-[#DDD5C5] border-l-4 border-l-[#F2B705] px-4 py-3 text-sm font-medium text-[#1E2A32]">
                {t[activePanel.sampleKey]}
              </div>
            </div>
          </section>
        )}
      </main>

      {/* Slim Official Portal Footer */}
      <footer className="mt-auto bg-white border-t border-[#DDD5C5]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-3.5">
          <p className="text-center text-xs text-[#52606D]">{t.footer_text}</p>
        </div>
      </footer>
    </div>
  );
}

function ServiceTile({ icon: Icon, title, subtitle, active, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-center gap-3 px-4 py-3 text-left cursor-pointer border-b-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#F2B705] ${
        active
          ? "bg-[#961E1B] border-b-[#F2B705]"
          : "bg-[#B82925] border-b-transparent hover:bg-[#961E1B]/80"
      }`}
    >
      <Icon className="w-5 h-5 text-white shrink-0" strokeWidth={1.75} />
      <div className="min-w-0">
        <div className="text-xs sm:text-sm font-bold text-white truncate">{title}</div>
        <div className="text-[11px] text-white/85 truncate">{subtitle}</div>
      </div>
    </button>
  );
}

function BengaluruCivicIllustration() {
  return (
    <svg
      viewBox="0 0 640 320"
      fill="none"
      className="w-full h-full"
      xmlns="http://www.w3.org/2000/svg"
      role="img"
      aria-label="Vidhana Soudha and Bengaluru power grid civic illustration"
    >
      {/* Warm sunlit sky backdrop */}
      <rect width="640" height="320" fill="#FFF8E1" />
      <rect y="256" width="640" height="64" fill="#F2EAD3" />
      <circle cx="520" cy="68" r="34" fill="#F2B705" fillOpacity="0.28" />

      {/* Power grid transmission pylons & distribution lines */}
      <g stroke="#0D7A73" strokeWidth="1.6" opacity="0.85">
        <path d="M56 256 L72 96 L88 256 M62 140 H82 M58 188 H86 M48 122 H96 M52 152 H92" />
        <path d="M552 256 L568 104 L584 256 M558 144 H578 M554 190 H582 M544 126 H592 M548 156 H588" />
        <path d="M48 122 Q 320 148 544 126" strokeDasharray="4 3" />
        <path d="M96 122 Q 320 156 592 126" />
      </g>

      {/* Vidhana Soudha Neo-Dravidian facade in full sandstone & Karnataka gold/crimson */}
      <g>
        {/* Steps & plinth */}
        <rect x="118" y="242" width="404" height="14" fill="#D9C8A9" stroke="#7A1614" strokeWidth="1.5" />
        <rect x="136" y="230" width="368" height="12" fill="#E6D8BE" stroke="#7A1614" strokeWidth="1.4" />
        <polygon points="274,242 288,224 352,224 366,242" fill="#EFE4CE" stroke="#7A1614" strokeWidth="1.4" />

        {/* Main wings */}
        <rect x="140" y="156" width="360" height="74" fill="#FAF2DF" stroke="#7A1614" strokeWidth="1.6" />
        <line x1="140" y1="180" x2="500" y2="180" stroke="#C99B3B" strokeWidth="1.2" />
        <line x1="140" y1="205" x2="500" y2="205" stroke="#C99B3B" strokeWidth="1.2" />

        {/* Colonnade pillars */}
        {[158, 178, 198, 218, 238, 402, 422, 442, 462, 482].map((x) => (
          <line key={x} x1={x} y1="156" x2={x} y2="230" stroke="#7A1614" strokeWidth="1.4" />
        ))}

        {/* Central Portico */}
        <rect x="262" y="138" width="116" height="92" fill="#FFFDF7" stroke="#7A1614" strokeWidth="1.8" />
        {[276, 294, 312, 328, 346, 364].map((x) => (
          <line key={x} x1={x} y1="146" x2={x} y2="230" stroke="#7A1614" strokeWidth="1.5" />
        ))}

        {/* Central Drum & Grand Dome */}
        <rect x="280" y="110" width="80" height="28" fill="#F2EAD3" stroke="#7A1614" strokeWidth="1.6" />
        <path
          d="M276 110 C276 74, 300 54, 320 48 C340 54, 364 74, 364 110 Z"
          fill="#F2B705"
          fillOpacity="0.85"
          stroke="#7A1614"
          strokeWidth="1.8"
        />
        <line x1="320" y1="48" x2="320" y2="28" stroke="#B82925" strokeWidth="2.2" />
        <circle cx="320" cy="25" r="3.5" fill="#B82925" />

        {/* Flanking Chhatri Domes */}
        <rect x="160" y="136" width="38" height="20" fill="#F2EAD3" stroke="#7A1614" strokeWidth="1.4" />
        <path
          d="M158 136 C160 116, 172 108, 179 106 C186 108, 198 116, 200 136 Z"
          fill="#E0A31C"
          stroke="#7A1614"
          strokeWidth="1.5"
        />
        <line x1="179" y1="106" x2="179" y2="96" stroke="#B82925" strokeWidth="1.6" />

        <rect x="442" y="136" width="38" height="20" fill="#F2EAD3" stroke="#7A1614" strokeWidth="1.4" />
        <path
          d="M440 136 C442 116, 454 108, 461 106 C468 108, 480 116, 482 136 Z"
          fill="#E0A31C"
          stroke="#7A1614"
          strokeWidth="1.5"
        />
        <line x1="461" y1="106" x2="461" y2="96" stroke="#B82925" strokeWidth="1.6" />
      </g>

      {/* Karnataka Arishina-Kumkuma base rule */}
      <rect y="308" width="640" height="6" fill="#F2B705" />
      <rect y="314" width="640" height="6" fill="#B82925" />
    </svg>
  );
}
