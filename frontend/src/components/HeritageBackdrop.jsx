import { useState } from "react";

/**
 * Calm, fixed architectural heritage backdrop in warm sandstone gold (#B89B6A).
 * Renders offline SVG silhouettes of Vidhana Soudha, Mysore Palace, and Hampi
 * Stone Chariot with subtle Kasuti corner motifs, while supporting optional local
 * overrides in `/heritage/`.
 */
export default function HeritageBackdrop() {
  const [leftImgLoaded, setLeftImgLoaded] = useState(false);
  const [rightImgLoaded, setRightImgLoaded] = useState(false);

  return (
    <div
      aria-hidden="true"
      className="fixed inset-0 pointer-events-none select-none overflow-hidden z-0 opacity-[0.14] text-[#B89B6A]"
    >
      {/* Faint Kasuti geometric border motif across the top edge */}
      <svg className="absolute inset-x-0 top-0 w-full h-11" preserveAspectRatio="none">
        <defs>
          <pattern id="kasuti-border" width="48" height="44" patternUnits="userSpaceOnUse">
            <path
              d="M24 4 L40 20 L24 36 L8 20 Z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.2"
            />
            <path
              d="M24 11 L33 20 L24 29 L15 20 Z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1"
            />
            <path
              d="M0 20 L8 20 M40 20 L48 20 M24 0 L24 4 M24 36 L24 44"
              fill="none"
              stroke="currentColor"
              strokeWidth="1"
            />
            <circle cx="24" cy="20" r="1.8" fill="currentColor" />
          </pattern>
        </defs>
        <rect width="100%" height="44" fill="url(#kasuti-border)" />
      </svg>

      {/* Subtle Kasuti corner motifs */}
      <KasutiCorner className="absolute top-14 left-4 w-16 h-16" />
      <KasutiCorner className="absolute top-14 right-4 w-16 h-16 scale-x-[-1]" />

      {/* Bottom-left: Optional /heritage/ image or Vidhana Soudha architectural line-art */}
      <div className="absolute bottom-0 left-0 w-[340px] sm:w-[450px] md:w-[540px]">
        <img
          src="/heritage/vidhana-soudha.svg"
          alt=""
          onLoad={() => setLeftImgLoaded(true)}
          onError={() => setLeftImgLoaded(false)}
          className={leftImgLoaded ? "w-full h-auto object-contain" : "hidden"}
        />
        {!leftImgLoaded && (
          <svg
            viewBox="0 0 520 260"
            fill="none"
            className="w-full h-auto"
            xmlns="http://www.w3.org/2000/svg"
          >
            <path
              d="M12 252 H508 M28 242 H492 M44 232 H476 M195 232 L210 212 H310 L325 232"
              stroke="currentColor"
              strokeWidth="1.6"
            />
            <rect x="48" y="156" width="424" height="76" stroke="currentColor" strokeWidth="1.5" />
            <path d="M48 180 H472 M48 206 H472" stroke="currentColor" strokeWidth="1.15" />
            {[68, 92, 116, 140, 164, 356, 380, 404, 428, 452].map((x) => (
              <line
                key={x}
                x1={x}
                y1="156"
                x2={x}
                y2="232"
                stroke="currentColor"
                strokeWidth="1.2"
              />
            ))}
            <rect x="198" y="136" width="124" height="96" stroke="currentColor" strokeWidth="1.6" />
            {[214, 232, 250, 270, 288, 306].map((x) => (
              <line
                key={x}
                x1={x}
                y1="146"
                x2={x}
                y2="232"
                stroke="currentColor"
                strokeWidth="1.25"
              />
            ))}
            <rect x="218" y="106" width="84" height="30" stroke="currentColor" strokeWidth="1.5" />
            <path
              d="M214 106 C214 68, 240 48, 260 44 C280 48, 306 68, 306 106 Z"
              stroke="currentColor"
              strokeWidth="1.7"
            />
            <path d="M260 44 V24 M254 32 H266" stroke="currentColor" strokeWidth="1.5" />
            <circle cx="260" cy="21" r="3" stroke="currentColor" strokeWidth="1.4" />
            <rect x="74" y="132" width="42" height="24" stroke="currentColor" strokeWidth="1.35" />
            <path
              d="M72 132 C74 110, 88 100, 95 98 C102 100, 116 110, 118 132 Z"
              stroke="currentColor"
              strokeWidth="1.45"
            />
            <line x1="95" y1="98" x2="95" y2="86" stroke="currentColor" strokeWidth="1.35" />

            <rect x="404" y="132" width="42" height="24" stroke="currentColor" strokeWidth="1.35" />
            <path
              d="M402 132 C404 110, 418 100, 425 98 C432 100, 446 110, 448 132 Z"
              stroke="currentColor"
              strokeWidth="1.45"
            />
            <line x1="425" y1="98" x2="425" y2="86" stroke="currentColor" strokeWidth="1.35" />
          </svg>
        )}
      </div>

      {/* Bottom-right: Optional /heritage/ image or Mysore Palace Dome & Hampi Stone Chariot line-art */}
      <div className="absolute bottom-0 right-0 w-[320px] sm:w-[430px] md:w-[500px]">
        <img
          src="/heritage/mysore-hampi.svg"
          alt=""
          onLoad={() => setRightImgLoaded(true)}
          onError={() => setRightImgLoaded(false)}
          className={rightImgLoaded ? "w-full h-auto object-contain" : "hidden"}
        />
        {!rightImgLoaded && (
          <svg
            viewBox="0 0 480 260"
            fill="none"
            className="w-full h-auto"
            xmlns="http://www.w3.org/2000/svg"
          >
            <path d="M16 252 H468" stroke="currentColor" strokeWidth="1.6" />
            <rect x="200" y="154" width="248" height="98" stroke="currentColor" strokeWidth="1.45" />
            <path d="M200 182 H448" stroke="currentColor" strokeWidth="1.15" />
            {[224, 260, 296, 332, 368, 404].map((x) => (
              <path
                key={x}
                d={`M${x} 252 V214 C${x} 200, ${x + 24} 200, ${x + 24} 214 V252`}
                stroke="currentColor"
                strokeWidth="1.25"
              />
            ))}
            <rect x="286" y="110" width="76" height="44" stroke="currentColor" strokeWidth="1.45" />
            <path
              d="M292 110 C286 78, 308 58, 324 50 C340 58, 362 78, 356 110 Z"
              stroke="currentColor"
              strokeWidth="1.7"
            />
            <path d="M324 50 V30 M318 38 H330" stroke="currentColor" strokeWidth="1.5" />
            <path
              d="M206 154 V124 M218 154 V124 M203 124 C205 110, 219 110, 221 124 Z"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <path
              d="M430 154 V124 M442 154 V124 M427 124 C429 110, 443 110, 445 124 Z"
              stroke="currentColor"
              strokeWidth="1.25"
            />

            {/* Hampi Stone Chariot */}
            <rect x="52" y="168" width="124" height="58" stroke="currentColor" strokeWidth="1.6" />
            {[70, 94, 134, 158].map((x) => (
              <line
                key={x}
                x1={x}
                y1="168"
                x2={x}
                y2="226"
                stroke="currentColor"
                strokeWidth="1.3"
              />
            ))}
            <path
              d="M62 168 L74 148 H154 L166 168 M78 148 L88 130 H140 L150 148 M92 130 L102 114 H126 L136 130"
              stroke="currentColor"
              strokeWidth="1.45"
            />
            <path
              d="M104 114 C104 102, 124 102, 124 114"
              stroke="currentColor"
              strokeWidth="1.45"
            />
            <line x1="114" y1="104" x2="114" y2="94" stroke="currentColor" strokeWidth="1.45" />
            {[82, 146].map((cx) => (
              <g key={cx}>
                <circle cx={cx} cy="234" r="18" stroke="currentColor" strokeWidth="1.65" fill="#F7F6F2" />
                <circle cx={cx} cy="234" r="13" stroke="currentColor" strokeWidth="1.15" />
                <circle cx={cx} cy="234" r="4" stroke="currentColor" strokeWidth="1.25" />
                <path
                  d={`M${cx - 13} 234 H${cx + 13} M${cx} 221 V247 M${cx - 9} 225 L${cx + 9} 243 M${cx + 9} 225 L${cx - 9} 243`}
                  stroke="currentColor"
                  strokeWidth="1.05"
                />
              </g>
            ))}
          </svg>
        )}
      </div>
    </div>
  );
}

function KasutiCorner({ className }) {
  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M4 4 H52 M4 4 V52" stroke="currentColor" strokeWidth="1.3" />
      <path d="M12 12 L22 22 L12 32 L2 22 Z" stroke="currentColor" strokeWidth="1.1" />
      <path d="M22 12 L32 2 L42 12 L32 22 Z" stroke="currentColor" strokeWidth="1.1" />
      <circle cx="12" cy="22" r="1.8" fill="currentColor" />
      <circle cx="32" cy="12" r="1.8" fill="currentColor" />
    </svg>
  );
}
