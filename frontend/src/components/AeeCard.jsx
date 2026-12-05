import { useState } from "react";
import { AlertTriangle, Check, Copy, Printer } from "lucide-react";
import { STRINGS } from "../i18n/strings";

export default function AeeCard({ anomalyCard, dueDateAudit, lang }) {
  const [copied, setCopied] = useState(false);
  const t = STRINGS[lang];

  if (!anomalyCard?.unlocked) {
    return null;
  }

  async function handleCopy() {
    if (!anomalyCard.aee_copy_text) return;
    try {
      await navigator.clipboard.writeText(anomalyCard.aee_copy_text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  function handlePrint() {
    window.print();
  }

  const hasDueViolation =
    Boolean(dueDateAudit?.violation) ||
    dueDateAudit?.status === "ISSUED_AFTER_DUE" ||
    dueDateAudit?.status === "SHORT_WINDOW";

  return (
    <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
      <div className="bg-[#B82925] border-b border-[#961E1B] px-4 py-2.5 text-white flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-[#F2B705] shrink-0" strokeWidth={1.75} />
          <h3 className="font-serif text-base font-semibold">{t.aee_title}</h3>
        </div>
        <span className="font-mono text-[11px] font-semibold text-[#F2B705]">
          {t.verdict_flagged_badge}
        </span>
      </div>

      <div className="p-5">
        <p className="text-xs text-[#52606D]">{t.aee_subtitle}</p>

        {/* Trigger Reasons */}
        {anomalyCard.triggers?.length > 0 && (
          <ul className="mt-3 space-y-1.5">
            {anomalyCard.triggers.map((trigger, idx) => (
              <li
                key={idx}
                className="text-xs text-[#C83E37] bg-[#FEF2F2] border border-[#FECACA] rounded-md px-3 py-2 font-medium"
              >
                {trigger}
              </li>
            ))}
          </ul>
        )}

        {/* KERC 15-Day Due Date Rule Detail */}
        {hasDueViolation && (
          <div className="mt-3 rounded-md bg-[#FFF8E1] border border-[#DDD5C5] border-l-4 border-l-[#F2B705] p-3">
            <p className="text-xs font-semibold text-[#B82925]">{t.due_date_violation}</p>
            <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
              <div className="bg-white rounded-md border border-[#DDD5C5] px-2.5 py-1.5">
                <span className="text-[11px] text-[#52606D] block">{t.due_lawful_min}</span>
                <span className="font-mono font-semibold text-[#1E2A32]">
                  {dueDateAudit.lawful_min_due_date}
                </span>
              </div>
              <div className="bg-white rounded-md border border-[#DDD5C5] px-2.5 py-1.5">
                <span className="text-[11px] text-[#52606D] block">{t.due_contestable_int}</span>
                <span className="font-mono font-semibold text-[#C83E37]">
                  ₹{Number(dueDateAudit.contestable_interest_inr).toFixed(2)}
                </span>
              </div>
            </div>
          </div>
        )}

        {/* AEE Copyable Text */}
        {anomalyCard.aee_copy_text && (
          <pre className="mt-3.5 font-mono text-xs leading-relaxed text-[#1E2A32] bg-[#FAF7F0] border border-[#DDD5C5] rounded-md p-3.5 whitespace-pre-wrap overflow-x-auto">
            {anomalyCard.aee_copy_text}
          </pre>
        )}

        {/* Actions */}
        <div className="no-print mt-4 flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 min-h-[44px] rounded-md text-xs font-semibold bg-[#B82925] text-white hover:bg-[#961E1B] border border-[#F2B705]/60 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705]"
          >
            {copied ? (
              <Check className="w-3.5 h-3.5" strokeWidth={1.75} />
            ) : (
              <Copy className="w-3.5 h-3.5" strokeWidth={1.75} />
            )}
            <span>{copied ? t.verdict_copied : t.aee_copy_btn}</span>
          </button>

          <button
            type="button"
            onClick={handlePrint}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 min-h-[44px] rounded-md text-xs font-semibold bg-white border border-[#DDD5C5] text-[#1E2A32] hover:bg-[#FFF8E1] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705]"
          >
            <Printer className="w-3.5 h-3.5 text-[#52606D]" strokeWidth={1.75} />
            <span>{t.aee_print_btn}</span>
          </button>
        </div>
      </div>
    </section>
  );
}
