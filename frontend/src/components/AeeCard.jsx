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

  const hasDueViolation = dueDateAudit?.status === "ISSUED_AFTER_DUE";

  return (
    <section className="animate-fade-in-up bg-white border border-[#FECACA] rounded-xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 pb-3.5 border-b border-[#FECACA]/70">
        <div className="flex items-start gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-[#FEF2F2] border border-[#FECACA] flex items-center justify-center shrink-0 mt-0.5">
            <AlertTriangle className="w-4 h-4 text-[#C83E37]" strokeWidth={1.75} />
          </div>
          <div>
            <h3 className="text-sm font-bold text-[#1E2A32]">{t.aee_title}</h3>
            <p className="text-xs text-[#52606D] mt-0.5">{t.aee_subtitle}</p>
          </div>
        </div>

        <span className="inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold bg-[#FEF2F2] border border-[#FECACA] text-[#C83E37]">
          {t.verdict_flagged_badge}
        </span>
      </div>

      {/* Trigger Reasons */}
      {anomalyCard.triggers?.length > 0 && (
        <ul className="mt-3.5 space-y-1.5">
          {anomalyCard.triggers.map((trigger, idx) => (
            <li
              key={idx}
              className="text-xs text-[#C83E37] bg-[#FEF2F2] border border-[#FECACA] rounded-lg px-3 py-2 font-medium"
            >
              {trigger}
            </li>
          ))}
        </ul>
      )}

      {/* KERC 15-Day Due Date Rule Detail */}
      {hasDueViolation && (
        <div className="mt-3 rounded-lg bg-[#FEF2F2] border border-[#FECACA] p-3">
          <p className="text-xs font-semibold text-[#C83E37]">{t.due_date_violation}</p>
          <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
            <div className="bg-white rounded-md border border-[#FECACA] px-2.5 py-1.5">
              <span className="text-[11px] text-[#52606D] block">{t.due_lawful_min}</span>
              <span className="font-mono font-semibold text-[#1E2A32]">
                {dueDateAudit.lawful_min_due_date}
              </span>
            </div>
            <div className="bg-white rounded-md border border-[#FECACA] px-2.5 py-1.5">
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
        <pre className="mt-3.5 font-mono text-xs leading-relaxed text-[#1E2A32] bg-[#F7F6F2] border border-[#E2E5EA] rounded-lg p-3.5 whitespace-pre-wrap overflow-x-auto">
          {anomalyCard.aee_copy_text}
        </pre>
      )}

      {/* Actions */}
      <div className="mt-4 flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold bg-[#C83E37] text-white hover:bg-[#B0342D] cursor-pointer"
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
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold bg-white border border-[#E2E5EA] text-[#1E2A32] hover:bg-[#F7F6F2] cursor-pointer"
        >
          <Printer className="w-3.5 h-3.5 text-[#52606D]" strokeWidth={1.75} />
          <span>{t.aee_print_btn}</span>
        </button>
      </div>
    </section>
  );
}
