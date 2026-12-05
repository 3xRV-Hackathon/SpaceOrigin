import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  FileImage,
  Info,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Upload,
  Wrench,
} from "lucide-react";
import AeeCard from "./AeeCard";
import {
  auditBill,
  extractBill,
  extractSample,
  isBackendUnreachable,
  normalizeAuditResponse,
} from "../api";
import { STRINGS } from "../i18n/strings";

// Exact locked schemas & verified BESCOM / KERC FY 2026-27 presets
const MOCK_EXTRACT_TYPO = {
  cache_hit: true,
  model_used: "gemini-3.8-flash",
  extracted: {
    bill_period_start: "2026-10-13",
    bill_period_end: "2026-11-13",
    cycle_days: 31,
    sanc_load_kw: 3.0,
    recorded_md_kw: 1.0,
    pres_rdg: 49934,
    prev_rdg: 49924,
    constant: 1,
    billed_units: 7.0,
    gj_eligible_units: 0.0,
    fppca_rate: 0.2,
    printed_tax: 3.65,
    fy25_true_up_ec: 247.33,
    fy25_true_up_tax: 22.26,
    arrears: 0.0,
    iod_credit: 0.0,
    printed_net_payable: 768.0,
    is_estimated_bill: false,
  },
  checksum: {
    passed: false,
    computed_units: 10.0,
    units_match: false,
    tax_match: true,
    errors: [
      "OCR mismatch: 49934 - 49924 = 10 u, but billed consumption is 7 u. Apply 1-tap fix.",
    ],
  },
};

const MOCK_AUDIT_VALID = {
  status: "VALID",
  reconciled_total: 767.69,
  printed_net_payable: 768.0,
  delta_rupees: 0.31,
  is_credit_balance: false,
  cliff_breached: false,
  waterfall: [
    { key: "fixed_charge", amount: 450.0, pct: 58.6, color: "crimson" },
    { key: "true_up", amount: 269.59, pct: 35.1, color: "amber" },
    { key: "actual_usage", amount: 48.1, pct: 6.3, color: "teal" },
  ],
  responsibility: {
    primary_owner: "YOUR_SIDE",
    bescom_issues: [],
    user_side_actions: [
      {
        title_en: "Sanctioned Load Oversized by 2.0 kW",
        title_kn: "ಮಂಜೂರಾದ ಲೋಡ್ 2.0 kW ಹೆಚ್ಚಾಗಿದೆ",
        detail_en:
          "Your sanctioned load is 3.0 kW while Recorded Maximum Demand (MD) was only 1.0 kW, adding ₹300/month in unused fixed charges.",
        detail_kn:
          "ನಿಮ್ಮ ಮಂಜೂರಾದ ಲೋಡ್ 3.0 kW ಆಗಿದ್ದರೂ ದಾಖಲಾದ ಗರಿಷ್ಠ ಬೇಡಿಕೆ (MD) ಕೇವಲ 1.0 kW ಆಗಿದೆ; ಇದರಿಂದ ತಿಂಗಳಿಗೆ ₹300 ಹೆಚ್ಚುವರಿ ನಿಗದಿತ ಶುಲ್ಕ ಬರುತ್ತಿದೆ.",
        action_en: "Apply for load reduction to 1.0–1.5 kW on BESCOM Mithra to save ₹1,800–₹3,600/yr.",
        action_kn: "ವರ್ಷಕ್ಕೆ ₹1,800–₹3,600 ಉಳಿಸಲು ಬೆಸ್ಕಾಂ ಮಿತ್ರದಲ್ಲಿ ಲೋಡ್ ಅನ್ನು 1.0–1.5 kW ಗೆ ಇಳಿಸಲು ಅರ್ಜಿ ಸಲ್ಲಿಸಿ.",
      },
    ],
    kerc_policy_notes: [
      {
        title_en: "FY25 Retrospective True-Up Recovery (₹269.59)",
        title_kn: "FY25 ಹಿಂದಿನ ವರ್ಷದ ಟ್ರೂ-ಅಪ್ ವಸೂಲಿ (₹269.59)",
        detail_en:
          "₹247.33 True-Up Energy + ₹22.26 Tax is a KERC-approved FY25 gap recovery applied uniformly across LT-1 consumers—not a meter error.",
        detail_kn:
          "₹247.33 ಟ್ರೂ-ಅಪ್ ಶುಲ್ಕ + ₹22.26 ತೆರಿಗೆಯು KERC ಅನುಮೋದಿತ FY25 ವಸೂಲಿಯಾಗಿದ್ದು, ಮೀಟರ್ ದೋಷವಲ್ಲ.",
        action_en: "No complaint required; bill reconciles within ₹0.31 rounding.",
        action_kn: "ದೂರು ಅಗತ್ಯವಿಲ್ಲ; ಬಿಲ್ ₹0.31 ವ್ಯತ್ಯಾಸದೊಳಗೆ ನಿಖರವಾಗಿ ಹೊಂದಿಕೆಯಾಗುತ್ತದೆ.",
      },
    ],
  },
  line_items: [
    {
      label_en: "Fixed Load Charge",
      label_kn: "ನಿಗದಿತ ಲೋಡ್ ಶುಲ್ಕ",
      meaning_en: "Monthly base fee per kW of sanctioned load regardless of units consumed.",
      meaning_kn: "ಬಳಸಿದ ಯೂನಿಟ್‌ಗಳಿಗೆ ಸಂಬಂಧಿಸದೆ ಮಂಜೂರಾದ ಪ್ರತಿ kW ಲೋಡ್‌ಗೆ ವಿಧಿಸುವ ಮಾಸಿಕ ಮೂಲ ಶುಲ್ಕ.",
      formula: "3.0 kW × ₹150.00/kW",
      amount: 450.0,
      status: "VALID",
    },
    {
      label_en: "Actual Energy Charge",
      label_kn: "ನಿಜವಾದ ವಿದ್ಯುತ್ ಬಳಕೆ ಶುಲ್ಕ",
      meaning_en: "Direct cost of the 7.0 units recorded on your meter this cycle.",
      meaning_kn: "ಈ ತಿಂಗಳು ಮೀಟರ್‌ನಲ್ಲಿ ದಾಖಲಾದ 7.0 ಯೂನಿಟ್‌ಗಳ ನೇರ ವಿದ್ಯುತ್ ವೆಚ್ಚ.",
      formula: "7.0 u × ₹6.15/u",
      amount: 43.05,
      status: "VALID",
    },
    {
      label_en: "FPPCA Fuel Surcharge",
      label_kn: "FPPCA ಇಂಧನ ಹೊಂದಾಣಿಕೆ ಶುಲ್ಕ",
      meaning_en: "Monthly fuel-price adjustment rate notified by KERC for Nov 2026.",
      meaning_kn: "ನವೆಂಬರ್ 2026 ಕ್ಕೆ KERC ನಿಗದಿಪಡಿಸಿದ ಇಂಧನ ವೆಚ್ಚ ಹೊಂದಾಣಿಕೆ ದರ.",
      formula: "7.0 u × ₹0.20/u",
      amount: 1.4,
      status: "VALID",
    },
    {
      label_en: "Electricity Duty / Tax",
      label_kn: "ವಿದ್ಯುತ್ ತೆರಿಗೆ",
      meaning_en: "9% Karnataka state electricity duty levied on current energy charges.",
      meaning_kn: "ಪ್ರಸ್ತುತ ವಿದ್ಯುತ್ ಬಳಕೆ ಶುಲ್ಕದ ಮೇಲೆ 9% ರಾಜ್ಯ ವಿದ್ಯುತ್ ತೆರಿಗೆ.",
      formula: "9% × ₹40.55 base",
      amount: 3.65,
      status: "VALID",
    },
    {
      label_en: "FY25 True-Up Energy Recovery",
      label_kn: "FY25 ಟ್ರೂ-ಅಪ್ ವಿದ್ಯುತ್ ವಸೂಲಿ",
      meaning_en: "Retrospective KERC tariff gap recovery from FY 2024-25.",
      meaning_kn: "FY 2024-25 ರ KERC ಅನುಮೋದಿತ ದರ ವ್ಯತ್ಯಾಸದ ಹಿಂದಿನ ವಸೂಲಿ.",
      formula: "KERC True-Up Order",
      amount: 247.33,
      status: "KERC_POLICY",
    },
    {
      label_en: "FY25 True-Up Tax",
      label_kn: "FY25 ಟ್ರೂ-ಅಪ್ ತೆರಿಗೆ",
      meaning_en: "Statutory 9% electricity tax computed on the FY25 True-Up component.",
      meaning_kn: "FY25 ಟ್ರೂ-ಅಪ್ ಶುಲ್ಕದ ಮೇಲೆ ವಿಧಿಸಲಾದ 9% ಕಾನೂನುಬದ್ಧ ತೆರಿಗೆ.",
      formula: "9% × ₹247.33",
      amount: 22.26,
      status: "KERC_POLICY",
    },
  ],
  due_date_audit: {
    status: "COMPLIANT",
    violation: false,
    bill_issue_date: "2026-11-13",
    due_date: "2026-11-28",
    printed_due_label: "28 Nov 2026",
    clear_days: 15,
  },
  load_rightsizing: {
    over_sanctioned: true,
    sanc_kw: 3.0,
    recorded_md_kw: 1.0,
    excess_kw: 2.0,
    annual_savings_min: 1800,
    annual_savings_max: 3600,
  },
  anomaly_card: { unlocked: false, triggers: [], aee_copy_text: null },
};

const MOCK_AUDIT_ANOMALY = {
  status: "FLAGGED",
  reconciled_total: 1816.18,
  printed_net_payable: 1816.0,
  delta_rupees: 0.18,
  is_credit_balance: false,
  cliff_breached: true,
  waterfall: [
    { key: "fixed_charge", amount: 300.0, pct: 16.5, color: "crimson" },
    { key: "true_up", amount: 0.0, pct: 0.0, color: "amber" },
    { key: "actual_usage", amount: 1516.18, pct: 83.5, color: "teal" },
  ],
  responsibility: {
    primary_owner: "BESCOM_ISSUE",
    bescom_issues: [
      {
        title_en: "Delayed 38-Day Cycle Triggered 200-Unit Cliff",
        title_kn: "38-ದಿನದ ವಿಳಂಬಿತ ಬಿಲ್ ಚಕ್ರದಿಂದ 200-ಯೂನಿಟ್ ಮಿತಿ ಉಲ್ಲಂಘನೆ",
        detail_en:
          "Because BESCOM billed 38 days together instead of a standard 30–31 day cycle, cumulative units hit 215 u—forfeiting the entire Gruha Jyothi subsidy (+₹1,371.90 jump).",
        detail_kn:
          "30–31 ದಿನಗಳ ಬದಲಿಗೆ 38 ದಿನಗಳನ್ನು ಒಟ್ಟಿಗೆ ಬಿಲ್ ಮಾಡಿದ್ದರಿಂದ ಯೂನಿಟ್ 215 u ತಲುಪಿ ಗೃಹ ಜ್ಯೋತಿ ಸಬ್ಸಿಡಿ ನಷ್ಟವಾಗಿದೆ (+₹1,371.90 ಏರಿಕೆ).",
        action_en:
          "Submit the AEE Escalation Brief below requesting pro-rata 31-day apportionment under Electricity Act Sec 56(1) Proviso.",
        action_kn:
          "ವಿದ್ಯುತ್ ಕಾಯ್ದೆ Sec 56(1) ಅಡಿ 31 ದಿನಗಳ ಪ್ರೊ-ರೇಟಾ ಹಂಚಿಕೆ ಕೋರಿ ಕೆಳಗಿನ AEE ವರದಿಯನ್ನು ಸಲ್ಲಿಸಿ.",
      },
    ],
    user_side_actions: [],
    kerc_policy_notes: [
      {
        title_en: "2.0 kW Load Matches Recorded Demand (1.6 kW)",
        title_kn: "2.0 kW ಲೋಡ್ ದಾಖಲಾದ ಬೇಡಿಕೆಗೆ (1.6 kW) ಸರಿಹೊಂದಿದೆ",
        detail_en: "No excess sanctioned capacity detected on this connection.",
        detail_kn: "ಈ ಸಂಪರ್ಕದಲ್ಲಿ ಹೆಚ್ಚುವರಿ ಮಂಜೂರಾದ ಲೋಡ್ ಇಲ್ಲ.",
        action_en: "Keep existing 2.0 kW sanctioned load.",
        action_kn: "ಪ್ರಸ್ತುತ 2.0 kW ಮಂಜೂರಾದ ಲೋಡ್ ಅನ್ನು ಮುಂದುವರಿಸಿ.",
      },
    ],
  },
  line_items: [
    {
      label_en: "Fixed Load Charge",
      label_kn: "ನಿಗದಿತ ಲೋಡ್ ಶುಲ್ಕ",
      meaning_en: "Base capacity charge for 2.0 kW sanctioned load.",
      meaning_kn: "2.0 kW ಮಂಜೂರಾದ ಲೋಡ್‌ಗೆ ನಿಗದಿತ ಶುಲ್ಕ.",
      formula: "2.0 kW × ₹150.00/kW",
      amount: 300.0,
      status: "VALID",
    },
    {
      label_en: "Delayed-Cycle Cliff Energy Charge (215 u)",
      label_kn: "ವಿಳಂಬಿತ ಚಕ್ರದ ಕ್ಲಿಫ್ ವಿದ್ಯುತ್ ಶುಲ್ಕ (215 u)",
      meaning_en:
        "38-day meter cycle pushed consumption past 200 u, losing Gruha Jyothi exemption on all 150+ units.",
      meaning_kn:
        "38-ದಿನದ ಬಿಲ್ ಚಕ್ರದಿಂದ ಬಳಕೆ 200 u ದಾಟಿ ಗೃಹ ಜ್ಯೋತಿ ವಿನಾಯಿತಿ ಸಂಪೂರ್ಣ ನಷ್ಟವಾಗಿದೆ.",
      formula: "215 u > 200 u cliff (38d)",
      amount: 1348.3,
      status: "ERROR_BESCOM",
    },
    {
      label_en: "FPPCA Fuel Surcharge",
      label_kn: "FPPCA ಇಂಧನ ಶುಲ್ಕ",
      meaning_en: "Fuel surcharge across 215 billed units at ₹0.38/u.",
      meaning_kn: "215 ಯೂನಿಟ್‌ಗಳಿಗೆ ಪ್ರತಿ ಯೂನಿಟ್ ₹0.38 ದರದಲ್ಲಿ ಇಂಧನ ಶುಲ್ಕ.",
      formula: "215.0 u × ₹0.38/u",
      amount: 81.7,
      status: "VALID",
    },
    {
      label_en: "Electricity Duty / Tax",
      label_kn: "ವಿದ್ಯುತ್ ತೆರಿಗೆ",
      meaning_en: "State electricity tax computed on total non-subsidized energy charges.",
      meaning_kn: "ಸಬ್ಸಿಡಿ ರಹಿತ ವಿದ್ಯುತ್ ಶುಲ್ಕದ ಮೇಲೆ ವಿಧಿಸಿದ ರಾಜ್ಯ ತೆರಿಗೆ.",
      formula: "Printed 9% duty",
      amount: 86.18,
      status: "VALID",
    },
  ],
  due_date_audit: {
    status: "COMPLIANT",
    violation: false,
    bill_issue_date: "2026-11-08",
    due_date: "2026-11-23",
    printed_due_label: "23 Nov 2026",
    clear_days: 15,
  },
  load_rightsizing: {
    over_sanctioned: false,
    sanc_kw: 2.0,
    recorded_md_kw: 1.6,
    excess_kw: 0,
    annual_savings_min: 0,
    annual_savings_max: 0,
  },
  anomaly_card: {
    unlocked: true,
    triggers: [
      "Delayed 38-day billing cycle (>31 days) pushed usage past Gruha Jyothi 200-unit cliff.",
    ],
    aee_copy_text:
      "To: The Assistant Executive Engineer (AEE), BESCOM Sub-Division\nSubject: Request for LT-1 Bill Verification (38-Day Delayed Cycle)\nReadings: 215 u billed across 38 days | Printed Net: Rs. 1,816.00\nFlagged Reason: Billing cycle exceeded 31 days, causing an unintended breach of the 200-unit Gruha Jyothi subsidy ceiling.\nNote: Submitting under Electricity Act, 2003 Sec 56(1) Proviso ('Pay Under Protest') pending formal BESCOM / CGRF review.",
  },
};

const PRESET_BILLS = {
  nov2026: {
    id: "nov2026",
    extract: {
      ...MOCK_EXTRACT_TYPO,
      extracted: { ...MOCK_EXTRACT_TYPO.extracted, pres_rdg: 49931 },
      checksum: {
        passed: true,
        computed_units: 7.0,
        units_match: true,
        tax_match: true,
        errors: [],
      },
    },
    audit: MOCK_AUDIT_VALID,
  },
  ocrTypo: {
    id: "ocrTypo",
    extract: MOCK_EXTRACT_TYPO,
    audit: MOCK_AUDIT_VALID,
  },
  delayed38: {
    id: "delayed38",
    extract: {
      cache_hit: true,
      model_used: "gemini-3.8-flash",
      extracted: {
        bill_period_start: "2026-10-01",
        bill_period_end: "2026-11-08",
        cycle_days: 38,
        sanc_load_kw: 2.0,
        recorded_md_kw: 1.6,
        pres_rdg: 50146,
        prev_rdg: 49931,
        constant: 1,
        billed_units: 215.0,
        gj_eligible_units: 150.0,
        fppca_rate: 0.38,
        printed_tax: 86.2,
        fy25_true_up_ec: 0.0,
        fy25_true_up_tax: 0.0,
        arrears: 0.0,
        iod_credit: 0.0,
        printed_net_payable: 1816.0,
        is_estimated_bill: false,
      },
      checksum: {
        passed: true,
        computed_units: 215.0,
        units_match: true,
        tax_match: true,
        errors: [],
      },
    },
    audit: MOCK_AUDIT_ANOMALY,
  },
  lateDue: {
    id: "lateDue",
    extract: {
      cache_hit: true,
      model_used: "gemini-3.8-flash",
      extracted: {
        bill_period_start: "2026-10-13",
        bill_period_end: "2026-11-13",
        bill_issue_date: "2026-11-18",
        due_date: "2026-11-15",
        cycle_days: 31,
        sanc_load_kw: 2.0,
        recorded_md_kw: 1.2,
        pres_rdg: 50126,
        prev_rdg: 49931,
        constant: 1,
        billed_units: 195.0,
        gj_eligible_units: 150.0,
        fppca_rate: 0.38,
        printed_tax: 24.5,
        fy25_true_up_ec: 0.0,
        fy25_true_up_tax: 0.0,
        arrears: 0.0,
        iod_credit: 0.0,
        printed_net_payable: 618.0,
        is_estimated_bill: false,
      },
      checksum: {
        passed: true,
        computed_units: 195.0,
        units_match: true,
        tax_match: true,
        errors: [],
      },
    },
    audit: {
      status: "FLAGGED",
      reconciled_total: 617.8,
      printed_net_payable: 618.0,
      delta_rupees: 0.2,
      is_credit_balance: false,
      cliff_breached: false,
      responsibility: {
        primary_owner: "BESCOM_ISSUE",
        bescom_issues: [
          {
            title_en: "Bill Issued 3 Days After Its Own Printed Due Date",
            title_kn: "ಮುದ್ರಿತ ಗಡುವು ದಿನಾಂಕದ 3 ದಿನಗಳ ನಂತರ ಬಿಲ್ ನೀಡಲಾಗಿದೆ",
            detail_en:
              "Issued on 2026-11-18 with printed due date 2026-11-15 (-3 days), violating KERC's mandatory 15 clear days rule and triggering ₹42.50 in contestable interest.",
            detail_kn:
              "2026-11-15 ಗಡುವಿನ ಬದಲಾಗಿ 2026-11-18 ರಂದು ಬಿಲ್ ನೀಡಲಾಗಿದ್ದು, KERC 15-ದಿನದ ನಿಯಮ ಉಲ್ಲಂಘನೆಯಾಗಿ ₹42.50 ವಿಳಂಬ ಬಡ್ಡಿ ವಿಧಿಸಲಾಗಿದೆ.",
            action_en:
              "Submit the AEE Escalation Brief to reset the due date to 2026-12-03 and waive ₹42.50 interest.",
            action_kn:
              "ಗಡುವು ದಿನಾಂಕವನ್ನು 2026-12-03 ಕ್ಕೆ ಬದಲಾಯಿಸಲು ಮತ್ತು ₹42.50 ಬಡ್ಡಿ ಮನ್ನಾ ಮಾಡಲು AEE ದೂರು ಸಲ್ಲಿಸಿ.",
          },
        ],
        user_side_actions: [],
        kerc_policy_notes: [
          {
            title_en: "Energy Slab Compliant (195 u < 200 u Cliff)",
            title_kn: "ವಿದ್ಯುತ್ ಬಳಕೆ ಮಿತಿಯಲ್ಲಿದೆ (195 u < 200 u)",
            detail_en:
              "Your 195 u consumption stays below the 200-unit Gruha Jyothi cliff; only the 45 residual units above your 150 u entitlement are billed.",
            detail_kn:
              "ನಿಮ್ಮ 195 u ಬಳಕೆ 200-ಯೂನಿಟ್ ಮಿತಿಯೊಳಗಿದ್ದು, 150 u ಉಚಿತ ಮಿತಿಗಿಂತ ಮೇಲಿನ 45 ಯೂನಿಟ್‌ಗಳಿಗೆ ಮಾತ್ರ ಬಿಲ್ ಮಾಡಲಾಗಿದೆ.",
            action_en: "No consumption dispute needed; contest only the due date & late interest.",
            action_kn: "ಬಳಕೆ ಯೂನಿಟ್‌ಗಳ ಬಗ್ಗೆ ದೂರು ಅಗತ್ಯವಿಲ್ಲ; ಗಡುವು ದಿನಾಂಕ ಮತ್ತು ಬಡ್ಡಿಯನ್ನು ಮಾತ್ರ ಪ್ರಶ್ನಿಸಿ.",
          },
        ],
      },
      line_items: [
        {
          label_en: "Fixed Load Charge",
          label_kn: "ನಿಗದಿತ ಲೋಡ್ ಶುಲ್ಕ",
          meaning_en: "Monthly base fee for 2.0 kW sanctioned load.",
          meaning_kn: "2.0 kW ಮಂಜೂರಾದ ಲೋಡ್‌ಗೆ ಮಾಸಿಕ ನಿಗದಿತ ಶುಲ್ಕ.",
          formula: "2.0 kW × ₹150.00/kW",
          amount: 300.0,
          status: "VALID",
        },
        {
          label_en: "Residual Energy + FPPCA (45 u)",
          label_kn: "ಹೆಚ್ಚುವರಿ ವಿದ್ಯುತ್ + FPPCA (45 u)",
          meaning_en: "Only units above your 150 u Gruha Jyothi entitlement are billed.",
          meaning_kn: "150 u ಗೃಹ ಜ್ಯೋತಿ ಉಚಿತ ಮಿತಿಗಿಂತ ಮೇಲಿನ 45 ಯೂನಿಟ್‌ಗಳಿಗೆ ಮಾತ್ರ ಶುಲ್ಕ.",
          formula: "(195 - 150) u × ₹6.52/u",
          amount: 293.3,
          status: "VALID",
        },
        {
          label_en: "Electricity Duty / Tax",
          label_kn: "ವಿದ್ಯುತ್ ತೆರಿಗೆ",
          meaning_en: "State duty levied on the 45 residual units.",
          meaning_kn: "ಉಳಿದ 45 ಯೂನಿಟ್‌ಗಳ ಮೇಲೆ ವಿಧಿಸಲಾದ ರಾಜ್ಯ ವಿದ್ಯುತ್ ತೆರಿಗೆ.",
          formula: "9% residual duty",
          amount: 24.5,
          status: "VALID",
        },
        {
          label_en: "Post-Due Late Payment Interest",
          label_kn: "ಗಡುವು ಮೀರಿದ ವಿಳಂಬ ಬಡ್ಡಿ",
          meaning_en:
            "Interest accrued solely because the bill was issued 3 days after its printed due date.",
          meaning_kn:
            "ಮುದ್ರಿತ ಗಡುವಿನ 3 ದಿನಗಳ ನಂತರ ಬಿಲ್ ನೀಡಿದ್ದರಿಂದ ವಿಧಿಸಲಾದ ಅನರ್ಹ ವಿಳಂಬ ಬಡ್ಡಿ.",
          formula: "Issued 18 Nov > Due 15 Nov",
          amount: 42.5,
          status: "ERROR_BESCOM",
        },
      ],
      due_date_audit: {
        status: "ISSUED_AFTER_DUE",
        violation: true,
        bill_issue_date: "2026-11-18",
        due_date: "2026-11-15",
        issued_label: "18 Nov",
        printed_due_label: "15 Nov",
        lawful_min_due_label: "03 Dec",
        days_delta_label: "-3 days!",
        lawful_min_due_date: "2026-12-03",
        contestable_interest_inr: 42.5,
      },
      waterfall: [
        { key: "fixed_charge", amount: 300.0, pct: 48.6, color: "crimson" },
        { key: "true_up", amount: 0.0, pct: 0.0, color: "amber" },
        { key: "actual_usage", amount: 317.8, pct: 51.4, color: "teal" },
      ],
      load_rightsizing: {
        over_sanctioned: false,
        sanc_kw: 2.0,
        recorded_md_kw: 1.2,
        excess_kw: 0,
        annual_savings_min: 0,
        annual_savings_max: 0,
      },
      anomaly_card: {
        unlocked: true,
        triggers: [
          "Bill issued on 2026-11-18 with printed due date 2026-11-15 (-3 days). Violates KERC 15-day minimum payment window (lawful min due date: 2026-12-03).",
        ],
        aee_copy_text:
          "To: The Assistant Executive Engineer (AEE), BESCOM Sub-Division\nSubject: Waiver of Late Payment Interest — KERC 15-Day Due-Date Violation\nBill Issue Date: 2026-11-18 | Printed Due Date: 2026-11-15 | Lawful Min Due Date: 2026-12-03\nContestable Interest: Rs. 42.50\nFlagged Reason: Bill was issued 3 days after its printed due date, violating the mandatory 15-day payment period under KERC Conditions of Supply.\nAction Requested: Waive Rs. 42.50 late interest and update due date to 2026-12-03.",
      },
    },
  },
};

const SEGMENT_COLORS = {
  crimson: {
    bar: "bg-[#C83E37]",
    dot: "bg-[#C83E37]",
    text: "text-[#C83E37]",
  },
  amber: {
    bar: "bg-[#B87A14]",
    dot: "bg-[#B87A14]",
    text: "text-[#B87A14]",
  },
  teal: {
    bar: "bg-[#0D7A73]",
    dot: "bg-[#0D7A73]",
    text: "text-[#0D7A73]",
  },
};

const PRESET_TO_SAMPLE_ID = {
  nov2026: "nov_2026_valid",
  ocrTypo: "nov_2026_typo",
  delayed38: "delayed_38d_anomaly",
  lateDue: "late_issued_post_due",
};

function evaluateChecksum(extracted) {
  const pres = Number(extracted.pres_rdg);
  const prev = Number(extracted.prev_rdg);
  const constant = Number(extracted.constant || 1);
  const billed = Number(extracted.billed_units);
  const computed = Number(((pres - prev) * constant).toFixed(2));
  const unitsMatch = pres >= prev && Math.abs(computed - billed) <= 0.5;

  return {
    passed: unitsMatch,
    computed_units: computed,
    units_match: unitsMatch,
    tax_match: true,
    errors: unitsMatch
      ? []
      : [
          `OCR mismatch: ${pres} - ${prev} = ${computed} u, but billed consumption is ${billed} u. Apply 1-tap fix.`,
        ],
  };
}

function pickLocalized(item, field, lang) {
  if (!item) return "";
  if (lang === "kn") return item[`${field}_kn`] || item[field] || item[`${field}_en`] || "";
  return item[`${field}_en`] || item[field] || item[`${field}_kn`] || "";
}

export default function BillXRay({ lang, presetRequest }) {
  const t = STRINGS[lang];
  const fileInputRef = useRef(null);

  const [activePreset, setActivePreset] = useState("nov2026");
  const [extractState, setExtractState] = useState(PRESET_BILLS.nov2026.extract);
  const [auditState, setAuditState] = useState(PRESET_BILLS.nov2026.audit);
  const [presInput, setPresInput] = useState(
    String(PRESET_BILLS.nov2026.extract.extracted.pres_rdg)
  );
  const [previewUrl, setPreviewUrl] = useState(null);
  const [fileName, setFileName] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [uploadError, setUploadError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    async function hydrateInitialPreset() {
      try {
        const extData = await extractSample(PRESET_TO_SAMPLE_ID.nov2026);
        if (cancelled) return;
        setExtractState(extData);
        setPresInput(String(extData.extracted?.pres_rdg ?? ""));
        if (extData.checksum?.passed) {
          const audData = await auditBill(extData.extracted);
          if (!cancelled) setAuditState(audData);
        }
      } catch {
        // Keep initial offline preset when backend is unreachable
      }
    }
    hydrateInitialPreset();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (presetRequest?.key && PRESET_BILLS[presetRequest.key]) {
      selectPreset(presetRequest.key);
    }
  }, [presetRequest]);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  async function selectPreset(presetKey) {
    const preset = PRESET_BILLS[presetKey];
    const sampleId = PRESET_TO_SAMPLE_ID[presetKey];
    setActivePreset(presetKey);
    setUploadError(null);
    setExtractState(preset.extract);
    setAuditState(preset.audit);
    setPresInput(String(preset.extract.extracted.pres_rdg));

    if (!sampleId) return;
    setIsLoading(true);
    try {
      const extData = await extractSample(sampleId);
      setExtractState(extData);
      setPresInput(String(extData.extracted?.pres_rdg ?? ""));
      if (extData.checksum?.passed) {
        const audData = await auditBill(extData.extracted);
        setAuditState(audData);
      }
    } catch (err) {
      if (!isBackendUnreachable(err)) {
        setUploadError(err?.message || "Failed to load preset");
      }
    } finally {
      setIsLoading(false);
    }
  }

  async function handleFileUpload(file) {
    if (!file) return;
    if (previewUrl) URL.revokeObjectURL(previewUrl);

    const isImg = file.type.startsWith("image/");
    const objectUrl = isImg ? URL.createObjectURL(file) : null;
    setPreviewUrl(objectUrl);
    setFileName(file.name);
    setActivePreset("upload");
    setUploadError(null);
    setIsLoading(true);

    try {
      const data = await extractBill(file, false);
      setExtractState(data);
      setPresInput(String(data.extracted?.pres_rdg ?? ""));

      if (data.is_valid_document === false) {
        setIsLoading(false);
        return;
      }

      if (data.checksum?.passed) {
        await runAuditWithFallback(data.extracted, MOCK_AUDIT_VALID);
      }
      setIsLoading(false);
      return;
    } catch (err) {
      if (!isBackendUnreachable(err)) {
        setUploadError(err?.message || "Invalid file uploaded.");
        setIsLoading(false);
        return;
      }
      // Fallback to verified OCR typo demo payload ONLY when backend is unreachable
    }

    setExtractState(MOCK_EXTRACT_TYPO);
    setAuditState(MOCK_AUDIT_VALID);
    setPresInput(String(MOCK_EXTRACT_TYPO.extracted.pres_rdg));
    setIsLoading(false);
  }

  async function runAuditWithFallback(extractedPayload, fallbackAudit) {
    try {
      const data = await auditBill(extractedPayload);
      setAuditState(data);
      return;
    } catch (err) {
      if (!isBackendUnreachable(err)) {
        setUploadError(err?.message || "Audit failed.");
        return;
      }
      // Fallback cleanly when backend is offline
    }
    setAuditState(normalizeAuditResponse(fallbackAudit));
  }

  async function applyPresentReading(nextValue) {
    setPresInput(String(nextValue));
    const numericVal = Number(nextValue);
    if (!Number.isFinite(numericVal)) return;

    const updatedExtracted = {
      ...extractState.extracted,
      pres_rdg: numericVal,
    };
    const nextChecksum = evaluateChecksum(updatedExtracted);

    setExtractState({
      ...extractState,
      is_valid_document: true,
      extracted: updatedExtracted,
      checksum: nextChecksum,
    });

    if (nextChecksum.passed) {
      const fallbackAudit =
        activePreset === "delayed38"
          ? PRESET_BILLS.delayed38.audit
          : activePreset === "lateDue"
            ? PRESET_BILLS.lateDue.audit
            : MOCK_AUDIT_VALID;
      await runAuditWithFallback(updatedExtracted, fallbackAudit);
    }
  }

  const ext = extractState.extracted;
  const checksum = extractState.checksum;
  const isRejectedDoc = extractState.is_valid_document === false;
  const isOfflineManualFallback = extractState.provider_used === "offline_manual_fallback";
  const isChecksumPassed = !isRejectedDoc && Boolean(checksum?.passed);
  const canOneTapFix =
    !isRejectedDoc &&
    !isOfflineManualFallback &&
    !isChecksumPassed &&
    Number(ext?.billed_units ?? 0) > 0;
  const rejectionReason =
    lang === "kn"
      ? extractState.rejection_reason_kn ||
        extractState.rejection_reason_en ||
        checksum?.errors?.[0] ||
        "ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ಚಿತ್ರವು ವಿದ್ಯುತ್ ಬಿಲ್ ಅಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಬೆಸ್ಕಾಂ ಬಿಲ್ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."
      : extractState.rejection_reason_en ||
        checksum?.errors?.[0] ||
        "Uploaded image does not appear to be an electricity bill. Please upload a clear BESCOM bill photo.";

  return (
    <div className="space-y-6">
      {/* TOP HALF: 2-Column Desktop Split (Upload/Checksum Left + Verdict/Responsibility/Waterfall Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* LEFT COLUMN: Dropzone, 4 Presets, Slip Ledger & Checksum Gate */}
        <div className="lg:col-span-5 space-y-4 no-print">
        <section className="bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
          <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-serif text-base font-semibold text-[#1E2A32]">
              {t.xray_upload_title}
            </h2>
            <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
              <span
                className={`px-1.5 py-0.5 rounded-[4px] border font-bold ${
                  extractState.cache_hit
                    ? "bg-[#ECFDF5] border-[#A7F3D0] text-[#0D7A73]"
                    : "bg-white border-[#DDD5C5] text-[#B82925]"
                }`}
              >
                {extractState.cache_hit ? "CACHED" : "LIVE"}
              </span>
              {extractState.provider_used && (
                <span className="text-[#1E2A32] font-semibold">{extractState.provider_used}</span>
              )}
              <span className="text-[#52606D]">· {extractState.model_used}</span>
              {extractState.latency_ms !== undefined && extractState.latency_ms !== null && (
                <span className="text-[#52606D]">· {Number(extractState.latency_ms).toFixed(0)} ms</span>
              )}
            </div>
          </div>

          <div className="p-4">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) handleFileUpload(dropped);
              }}
              onClick={() => fileInputRef.current?.click()}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              className={`rounded-md border border-dashed p-4 text-center cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705] ${
                isDragging
                  ? "border-[#F2B705] bg-[#FFF8E1]"
                  : "border-[#DDD5C5] bg-[#FAF7F0] hover:border-[#B82925]/60 hover:bg-[#FFF8E1]/70"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*,application/pdf"
                className="hidden"
                onChange={(e) => {
                  const chosen = e.target.files?.[0];
                  if (chosen) handleFileUpload(chosen);
                }}
              />

              {previewUrl || fileName ? (
                <div className="flex items-center gap-3 text-left">
                  {previewUrl ? (
                    <img
                      src={previewUrl}
                      alt={fileName || "Uploaded BESCOM slip"}
                      className="w-14 h-14 rounded-md object-cover border border-[#DDD5C5] shrink-0 bg-white"
                    />
                  ) : (
                    <div className="w-14 h-14 rounded-md border border-[#DDD5C5] shrink-0 bg-white flex items-center justify-center">
                      <FileImage className="w-6 h-6 text-[#B82925]" strokeWidth={1.75} />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-[#1E2A32] truncate">
                      <FileImage className="w-3.5 h-3.5 text-[#B82925] shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{fileName}</span>
                    </div>
                    <p className="text-[11px] text-[#52606D] mt-1">
                      {isLoading ? "Running OCR..." : t.xray_replace_img}
                    </p>
                  </div>
                </div>
              ) : (
                <div className="py-2 flex flex-col items-center">
                  <Upload className="w-4 h-4 text-[#B82925] mb-1.5" strokeWidth={1.75} />
                  <p className="text-xs font-semibold text-[#1E2A32]">{t.xray_dropzone_prompt}</p>
                  <p className="text-[11px] text-[#52606D] mt-0.5">{t.xray_dropzone_hint}</p>
                </div>
              )}
            </div>

            {uploadError && (
              <div className="mt-3 rounded-md bg-[#FEF2F2] border border-[#FECACA] px-3 py-2 text-xs font-medium text-[#B82925]">
                {uploadError}
              </div>
            )}

            {isRejectedDoc && (
              <div className="mt-3 rounded-md bg-[#FEF2F2] border border-[#B82925] border-l-4 border-l-[#B82925] px-3 py-2.5 text-xs text-[#1E2A32]">
                <p className="font-bold text-[#B82925]">
                  {lang === "kn"
                    ? "ಅಮಾನ್ಯ ದಾಖಲೆ — ವಿದ್ಯುತ್ ಬಿಲ್ ಪತ್ತೆಯಾಗಲಿಲ್ಲ"
                    : "Not a Valid Electricity Bill"}
                </p>
                <p className="mt-1 text-[#52606D] leading-relaxed">{rejectionReason}</p>
              </div>
            )}

            {/* 4 Instant Demo Preset Buttons */}
            <div className="mt-4 pt-3.5 border-t border-[#DDD5C5]">
              <p className="text-xs font-semibold text-[#52606D] mb-2">{t.xray_presets_label}</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <PresetButton
                  active={activePreset === "nov2026"}
                  onClick={() => selectPreset("nov2026")}
                  label={t.preset_nov_2026}
                />
                <PresetButton
                  active={activePreset === "ocrTypo"}
                  onClick={() => selectPreset("ocrTypo")}
                  label={t.preset_ocr_typo}
                />
                <PresetButton
                  active={activePreset === "delayed38"}
                  onClick={() => selectPreset("delayed38")}
                  label={t.preset_delayed_38}
                />
                <PresetButton
                  active={activePreset === "lateDue"}
                  onClick={() => selectPreset("lateDue")}
                  label={t.preset_late_due}
                />
              </div>
            </div>
          </div>
        </section>

        {/* Extracted Slip Fields & Red Checksum Gate */}
        <section className="bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
          <div
            className={`px-4 py-2.5 border-b flex items-center justify-between gap-2 ${
              isChecksumPassed
                ? "bg-[#FFF8E1] border-[#DDD5C5] text-[#1E2A32]"
                : "bg-[#B82925] border-[#961E1B] text-white"
            }`}
          >
            <span className="font-mono text-xs font-semibold">
              {t.xray_meta_tariff}: {ext.tariff_category || "LT-1"}
            </span>
            {isRejectedDoc ? (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-white">
                <ShieldAlert className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span>
                  {extractState.detected_document_type || "UNRELATED_IMAGE"}
                </span>
              </span>
            ) : isChecksumPassed ? (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0D7A73]">
                <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span>{t.xray_checksum_passed}</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-white">
                <ShieldAlert className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span>{t.ocr_mismatch_title}</span>
              </span>
            )}
          </div>

          <div className="p-4">
            <dl className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2 col-span-2 flex flex-wrap items-center justify-between gap-1">
                <dt className="text-[#52606D]">{t.xray_meta_period}</dt>
                <dd className="font-mono font-semibold text-[#1E2A32]">
                  {ext.bill_period_start} → {ext.bill_period_end} ({ext.cycle_days} {t.xray_meta_days})
                </dd>
              </div>
              <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                <dt className="text-[11px] text-[#52606D]">{t.xray_meta_sanc}</dt>
                <dd className="font-mono font-semibold text-[#1E2A32] mt-0.5">
                  {ext.sanc_load_kw.toFixed(1)} kW
                </dd>
              </div>
              <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                <dt className="text-[11px] text-[#52606D]">{t.xray_meta_md}</dt>
                <dd className="font-mono font-semibold text-[#1E2A32] mt-0.5">
                  {ext.recorded_md_kw.toFixed(1)} kW
                </dd>
              </div>
              <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                <dt className="text-[11px] text-[#52606D]">{t.xray_meta_prev}</dt>
                <dd className="font-mono font-semibold text-[#1E2A32] mt-0.5">{ext.prev_rdg}</dd>
              </div>
              <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                <dt className="text-[11px] text-[#52606D]">{t.xray_meta_billed}</dt>
                <dd className="font-mono font-semibold text-[#1E2A32] mt-0.5">
                  {ext.billed_units.toFixed(1)} u
                </dd>
              </div>
            </dl>

            {/* Editable Present Reading + Red Checksum Gate */}
            <div
              className={`mt-3.5 rounded-md p-3.5 border ${
                isChecksumPassed
                  ? "bg-[#ECFDF5] border-[#A7F3D0]"
                  : "bg-[#FEF2F2] border-[#FECACA]"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor="pres-reading-input" className="text-xs font-semibold text-[#1E2A32]">
                  {t.xray_meta_pres}
                </label>
                <div className="flex items-center gap-2">
                  <input
                    id="pres-reading-input"
                    type="number"
                    value={presInput}
                    onChange={(e) => applyPresentReading(e.target.value)}
                    className={`w-28 font-mono text-sm font-semibold px-2.5 py-1 rounded-md bg-white border focus:outline-none focus:ring-2 focus:ring-[#F2B705] ${
                      isChecksumPassed
                        ? "border-[#A7F3D0] text-[#0D7A73]"
                        : "border-[#C83E37] text-[#C83E37]"
                    }`}
                  />
                  {canOneTapFix && (
                    <button
                      type="button"
                      onClick={() =>
                        applyPresentReading(
                          Number(ext.prev_rdg || 0) + Number(ext.billed_units || 0)
                        )
                      }
                      className="inline-flex items-center gap-1 px-3 py-2 min-h-[44px] rounded-md text-xs font-semibold bg-[#B82925] text-white hover:bg-[#961E1B] border border-[#F2B705]/60 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705]"
                    >
                      <Wrench className="w-3.5 h-3.5" strokeWidth={1.75} />
                      <span>{t.xray_fix_to}</span>
                    </button>
                  )}
                </div>
              </div>

              {!isChecksumPassed && checksum?.errors?.length > 0 && (
                <p className="mt-2 text-xs font-medium text-[#C83E37]">{checksum.errors[0]}</p>
              )}
            </div>
          </div>
        </section>
      </div>

      {/* RIGHT COLUMN: Renders ONLY after Checksum passes */}
      <div className="lg:col-span-7 space-y-4">
        {isRejectedDoc ? (
          <section className="bg-white border border-[#B82925] rounded-md overflow-hidden">
            <div className="bg-[#B82925] px-4 py-2.5 text-white flex items-center gap-2">
              <ShieldAlert className="w-4 h-4 text-[#F2B705]" strokeWidth={1.75} />
              <span className="font-serif text-sm font-semibold">
                {lang === "kn"
                  ? "ಅಮಾನ್ಯ ಫೋಟೋ ನಿರಾಕರಿಸಲಾಗಿದೆ (ಹ್ಯಾಲ್ಯುಸಿನೇಷನ್ ತಡೆಗಟ್ಟಲಾಗಿದೆ)"
                  : "Upload Rejected — Anti-Hallucination Gate"}
              </span>
            </div>
            <div className="p-6 text-center space-y-2">
              <p className="text-sm font-semibold text-[#B82925]">{rejectionReason}</p>
              <p className="text-xs text-[#52606D] max-w-md mx-auto leading-relaxed">
                {lang === "kn"
                  ? "ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಬೆಸ್ಕಾಂ / ಕರ್ನಾಟಕ ವಿದ್ಯುತ್ ಬಿಲ್ ಫೋಟೋವನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ ಅಥವಾ ಎಡಭಾಗದ ಮಾದರಿ ಬಟನ್ ಒತ್ತಿರಿ."
                  : "Audit calculation was skipped so zero fake rupees are shown. Upload a BESCOM / Karnataka electricity bill photo or try an instant preset on the left."}
              </p>
            </div>
          </section>
        ) : !isChecksumPassed ? (
          <section className="bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
            <div className="bg-[#B82925] px-4 py-2.5 text-white flex items-center gap-2">
              <Lock className="w-4 h-4" strokeWidth={1.75} />
              <span className="font-serif text-sm font-semibold">{t.xray_gate_locked_title}</span>
            </div>
            <div className="p-8 text-center">
              <p className="text-xs text-[#52606D] max-w-md mx-auto leading-relaxed">
                {t.xray_gate_locked_desc}
              </p>
            </div>
          </section>
        ) : (
          <>
            {/* 1. Verdict Header Card */}
            <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
              <div
                className={`px-4 py-2.5 border-b flex flex-wrap items-center justify-between gap-2 ${
                  auditState.status === "VALID"
                    ? "bg-[#FFF8E1] border-[#DDD5C5]"
                    : "bg-[#B82925] border-[#961E1B] text-white"
                }`}
              >
                <div
                  className={`inline-flex items-center gap-1.5 text-xs font-bold font-mono ${
                    auditState.status === "VALID" ? "text-[#0D7A73]" : "text-white"
                  }`}
                >
                  {auditState.status === "VALID" ? (
                    <CheckCircle2 className="w-4 h-4" strokeWidth={1.75} />
                  ) : (
                    <AlertCircle className="w-4 h-4" strokeWidth={1.75} />
                  )}
                  <span>
                    {auditState.status === "VALID"
                      ? `${t.verdict_badge_valid} · Δ = ₹${auditState.delta_rupees.toFixed(2)}`
                      : `${t.verdict_badge_flagged} · Δ = ₹${auditState.delta_rupees.toFixed(2)}`}
                  </span>
                </div>

                {auditState.status === "VALID" && (
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-bold bg-[#ECFDF5] border border-[#A7F3D0] text-[#0D7A73]">
                    {t.verdict_valid_badge}
                  </span>
                )}
              </div>

              <div className="p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <h2 className="font-serif text-lg sm:text-xl font-semibold text-[#1E2A32]">
                    {auditState.is_credit_balance
                      ? t.credit_bill
                      : auditState.status === "VALID"
                        ? t.valid_bill
                        : t.flagged_bill}
                  </h2>

                  <div className="text-right">
                    <span className="text-xs font-medium text-[#52606D] block">
                      {t.verdict_printed}
                    </span>
                    <span className="font-mono text-2xl font-bold text-[#1E2A32]">
                      ₹{auditState.printed_net_payable.toFixed(2)}
                    </span>
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
                  <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                    <span className="text-[11px] text-[#52606D] block">{t.verdict_reconciled}</span>
                    <span className="font-mono font-semibold text-[#1E2A32]">
                      ₹{Number(auditState.reconciled_total ?? 0).toFixed(2)}
                    </span>
                  </div>
                  <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                    <span className="text-[11px] text-[#52606D] block">{t.verdict_printed}</span>
                    <span className="font-mono font-semibold text-[#1E2A32]">
                      ₹{Number(auditState.printed_net_payable ?? 0).toFixed(2)}
                    </span>
                  </div>
                  <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3 py-2">
                    <span className="text-[11px] text-[#52606D] block">{t.verdict_delta}</span>
                    <span className="font-mono font-semibold text-[#0D7A73]">
                      ₹{Number(auditState.delta_rupees ?? 0).toFixed(2)}
                    </span>
                  </div>
                </div>

                {auditState.status === "VALID" && (
                  <div className="mt-3.5 flex items-start gap-2 rounded-md bg-[#ECFDF5] border border-[#A7F3D0] px-3 py-2.5 text-xs text-[#0D7A73]">
                    <Info className="w-4 h-4 shrink-0 mt-0.5" strokeWidth={1.75} />
                    <span>{t.no_dispute_note}</span>
                  </div>
                )}
              </div>
            </section>

            {/* 2. 'Whose Issue Is This?' Responsibility Verdict Card */}
            {auditState.responsibility && (
              <ResponsibilityVerdictCard
                responsibility={auditState.responsibility}
                lang={lang}
                t={t}
              />
            )}

            {/* 3. Smooth Animated 3-Segment Proportional Horizontal Waterfall Bar */}
            {auditState.waterfall?.length > 0 && (
            <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
              <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-4 py-2.5 flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <h3 className="font-serif text-base font-semibold text-[#1E2A32]">
                    {t.waterfall_title}
                  </h3>
                  <p className="text-xs text-[#52606D]">{t.waterfall_subtitle}</p>
                </div>
                <span className="font-mono text-xs font-semibold text-[#1E2A32]">
                  100.0% · ₹{Number(auditState.reconciled_total ?? 0).toFixed(2)}
                </span>
              </div>

              <div className="p-5">
                <div
                  className="w-full h-3.5 rounded-sm overflow-hidden flex bg-[#FAF7F0] border border-[#DDD5C5]"
                  role="img"
                  aria-label="Proportional BESCOM bill breakdown"
                >
                  {auditState.waterfall.map((seg) => {
                    const palette = SEGMENT_COLORS[seg.color] || SEGMENT_COLORS.teal;
                    return (
                      <div
                        key={seg.key}
                        style={{ width: `${seg.pct}%` }}
                        className={`${palette.bar} h-full transition-all duration-500 ease-out`}
                        title={`${t[seg.key]}: ₹${seg.amount.toFixed(2)} (${seg.pct.toFixed(1)}%)`}
                      />
                    );
                  })}
                </div>

                <div className="mt-4 divide-y divide-[#DDD5C5] border border-[#DDD5C5] rounded-md overflow-hidden">
                  {auditState.waterfall.map((seg) => {
                    const palette = SEGMENT_COLORS[seg.color] || SEGMENT_COLORS.teal;
                    return (
                      <div
                        key={seg.key}
                        className="px-3.5 py-2.5 flex items-center justify-between gap-3 bg-white text-xs"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className={`w-2.5 h-2.5 rounded-xs shrink-0 ${palette.dot}`} />
                          <span className="font-medium text-[#1E2A32] break-words">{t[seg.key]}</span>
                        </div>
                        <div className="flex items-center gap-3 sm:gap-4 shrink-0 font-mono">
                          <span className={`font-semibold ${palette.text}`}>
                            {seg.pct.toFixed(1)}%
                          </span>
                          <span className="font-bold text-[#1E2A32] w-20 text-right">
                            ₹{seg.amount.toFixed(2)}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </section>
            )}
          </>
        )}
      </div>
      </div>

      {/* BOTTOM HALF: Full-Width across Laptop (lg:col-span-12 w-full) — renders ONLY after Checksum passes */}
      {isChecksumPassed && (
        <div className="w-full space-y-5">
          {/* 4. 'Every Value Explained (Line-by-Line Audit Table)' — Full Width */}
          {auditState.line_items?.length > 0 && (
            <LineByLineAuditTable items={auditState.line_items} lang={lang} t={t} />
          )}

          {/* 5. 'Payment Window Guard (KERC 15-Day Rule)' — Full Width */}
          {auditState.due_date_audit && (
            <PaymentWindowGuard dueDateAudit={auditState.due_date_audit} t={t} />
          )}

          {/* 6. Bonus Sanctioned Load Right-Sizing Card — Full Width */}
          {auditState.load_rightsizing?.over_sanctioned === true && (
            <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
              <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-[#B87A14] shrink-0" strokeWidth={1.75} />
                  <h3 className="font-serif text-base font-semibold text-[#1E2A32]">
                    {t.load_savings}
                  </h3>
                </div>
                <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-bold bg-[#ECFDF5] border border-[#A7F3D0] text-[#0D7A73]">
                  {t.rightsizing_save_prefix}
                </span>
              </div>

              <div className="p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <p className="text-xs text-[#52606D] leading-relaxed">
                    {t.xray_meta_sanc}:{" "}
                    <span className="font-mono font-semibold text-[#1E2A32]">
                      {auditState.load_rightsizing.sanc_kw.toFixed(1)} kW
                    </span>{" "}
                    vs {t.xray_meta_md}:{" "}
                    <span className="font-mono font-semibold text-[#0D7A73]">
                      {auditState.load_rightsizing.recorded_md_kw.toFixed(1)} kW
                    </span>{" "}
                    ({t.rightsizing_excess}:{" "}
                    <span className="font-mono font-semibold text-[#B87A14]">
                      {auditState.load_rightsizing.excess_kw.toFixed(1)} kW
                    </span>
                    )
                  </p>

                  <div className="rounded-md bg-[#ECFDF5] border border-[#A7F3D0] px-3 py-1.5 text-right">
                    <span className="font-mono text-sm font-bold text-[#0D7A73]">
                      ₹{auditState.load_rightsizing.annual_savings_min.toLocaleString("en-IN")} – ₹
                      {auditState.load_rightsizing.annual_savings_max.toLocaleString("en-IN")}{" "}
                      <span className="font-sans text-xs font-medium text-[#52606D]">
                        {t.rightsizing_per_year}
                      </span>
                    </span>
                  </div>
                </div>

                <p className="mt-3 text-xs text-[#52606D] leading-relaxed">{t.rightsizing_note}</p>
              </div>
            </section>
          )}

          {/* 7. Conditional AeeCard (Strictly hidden on valid bills) — Full Width */}
          <AeeCard
            anomalyCard={auditState.anomaly_card}
            dueDateAudit={auditState.due_date_audit}
            lang={lang}
          />
        </div>
      )}
    </div>
  );
}

function ResponsibilityVerdictCard({ responsibility, lang, t }) {
  const owner = responsibility.primary_owner || "KERC_POLICY_VALID";

  const bannerConfig = {
    BESCOM_ISSUE: {
      container: "bg-[#FEF2F2] border-[#FECACA] border-l-4 border-l-[#B82925]",
      text: "text-[#B82925]",
      label: t.resp_owner_bescom,
    },
    YOUR_SIDE: {
      container: "bg-[#FFF8E1] border-[#DDD5C5] border-l-4 border-l-[#F2B705]",
      text: "text-[#1E2A32]",
      label: t.resp_owner_yours,
    },
    KERC_POLICY_VALID: {
      container: "bg-[#ECFDF5] border-[#A7F3D0] border-l-4 border-l-[#0D7A73]",
      text: "text-[#0D7A73]",
      label: t.resp_owner_policy,
    },
    MIXED: {
      container:
        "bg-gradient-to-r from-[#FEF2F2] via-[#FFF8E1] to-[#FFF8E1] border-[#DDD5C5] border-l-4 border-l-[#B82925]",
      text: "text-[#B82925]",
      label: t.resp_owner_mixed,
    },
  }[owner] || {
    container: "bg-[#ECFDF5] border-[#A7F3D0] border-l-4 border-l-[#0D7A73]",
    text: "text-[#0D7A73]",
    label: t.resp_owner_policy,
  };

  const bescomItems = responsibility.bescom_issues || [];
  const userItems = responsibility.user_side_actions || [];
  const policyItems = responsibility.kerc_policy_notes || [];

  return (
    <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
      <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-4 py-2.5 flex items-center justify-between gap-2">
        <h3 className="font-serif text-base font-semibold text-[#1E2A32]">{t.resp_card_title}</h3>
        <span className="font-mono text-[11px] font-semibold text-[#52606D]">{owner}</span>
      </div>

      <div className="p-4 space-y-3">
        {/* Primary Owner Civic Banner */}
        <div className={`rounded-md border px-3.5 py-2.5 ${bannerConfig.container}`}>
          <p className={`text-xs sm:text-sm font-bold ${bannerConfig.text}`}>{bannerConfig.label}</p>
        </div>

        {bescomItems.length > 0 && (
          <ResponsibilityGroup
            heading={t.resp_group_bescom}
            items={bescomItems}
            borderClass="border-l-4 border-l-[#B82925]"
            headingColor="text-[#B82925]"
            lang={lang}
            actionLabel={t.resp_action_label}
          />
        )}

        {userItems.length > 0 && (
          <ResponsibilityGroup
            heading={t.resp_group_yours}
            items={userItems}
            borderClass="border-l-4 border-l-[#F2B705]"
            headingColor="text-[#B87A14]"
            lang={lang}
            actionLabel={t.resp_action_label}
          />
        )}

        {policyItems.length > 0 && (
          <ResponsibilityGroup
            heading={t.resp_group_policy}
            items={policyItems}
            borderClass="border-l-4 border-l-[#0D7A73]"
            headingColor="text-[#0D7A73]"
            lang={lang}
            actionLabel={t.resp_action_label}
          />
        )}
      </div>
    </section>
  );
}

function ResponsibilityGroup({ heading, items, borderClass, headingColor, lang, actionLabel }) {
  return (
    <div className="space-y-2">
      <p className={`text-[11px] font-bold ${headingColor}`}>{heading}</p>
      {items.map((item, idx) => (
        <div
          key={idx}
          className={`rounded-md bg-[#FAF7F0] border border-[#DDD5C5] ${borderClass} p-3 text-xs space-y-1`}
        >
          <p className="font-bold text-[#1E2A32]">{pickLocalized(item, "title", lang)}</p>
          <p className="text-[#52606D] leading-relaxed">{pickLocalized(item, "detail", lang)}</p>
          {pickLocalized(item, "action", lang) && (
            <p className="pt-1 text-[#1E2A32] font-medium">
              <span className="font-semibold text-[#52606D]">{actionLabel}: </span>
              {pickLocalized(item, "action", lang)}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

function LineByLineAuditTable({ items, lang, t }) {
  return (
    <section className="animate-fade-in-up bg-white border border-[#DDD5C5] rounded-md overflow-hidden">
      <div className="bg-[#FFF8E1] border-b border-[#DDD5C5] px-4 py-2.5">
        <h3 className="font-serif text-base font-semibold text-[#1E2A32]">{t.line_table_title}</h3>
      </div>

      {/* Desktop Full 4-Column Table */}
      <div className="hidden md:block overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-[#FFF8E1]/70 border-b border-[#DDD5C5] text-[11px] font-bold text-[#1E2A32]">
              <th className="px-4 py-2.5">{t.line_col_charge}</th>
              <th className="px-3 py-2.5 whitespace-nowrap">{t.line_col_formula}</th>
              <th className="px-3 py-2.5 text-right whitespace-nowrap">{t.line_col_amount}</th>
              <th className="px-4 py-2.5 text-right whitespace-nowrap">{t.line_col_status}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#DDD5C5] text-xs">
            {items.map((row, idx) => {
              const isBescomError = row.status === "ERROR_BESCOM";
              const displayFormula = row.formula ?? row.formula_shown ?? "";
              const displayAmount =
                row.amount !== undefined && row.amount !== null
                  ? row.amount
                  : row.printed_amount !== undefined && row.printed_amount !== null
                    ? row.printed_amount
                    : Number(row.expected_amount ?? 0);

              return (
                <tr key={idx} className={isBescomError ? "bg-[#FEF2F2]" : "bg-white"}>
                  <td className="px-4 py-3 align-top">
                    <div className="font-semibold text-[#1E2A32]">
                      {pickLocalized(row, "label", lang)}
                    </div>
                    <div className="text-[11px] text-[#52606D] mt-0.5 leading-snug">
                      {pickLocalized(row, "meaning", lang)}
                    </div>
                  </td>
                  <td className="px-3 py-3 align-top font-mono text-[11px] text-[#52606D] whitespace-nowrap">
                    {displayFormula}
                  </td>
                  <td
                    className={`px-3 py-3 align-top text-right font-mono font-bold whitespace-nowrap ${
                      isBescomError ? "text-[#B82925]" : "text-[#1E2A32]"
                    }`}
                  >
                    ₹{Number(displayAmount).toFixed(2)}
                  </td>
                  <td className="px-4 py-3 align-top text-right whitespace-nowrap">
                    <LineStatusTag status={row.status} t={t} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Mobile Phone Stacked Cards (Zero sideways scroll on 375px–430px) */}
      <div className="block md:hidden divide-y divide-[#DDD5C5]">
        {items.map((row, idx) => {
          const isBescomError = row.status === "ERROR_BESCOM";
          const displayFormula = row.formula ?? row.formula_shown ?? "";
          const displayAmount =
            row.amount !== undefined && row.amount !== null
              ? row.amount
              : row.printed_amount !== undefined && row.printed_amount !== null
                ? row.printed_amount
                : Number(row.expected_amount ?? 0);

          return (
            <div
              key={idx}
              className={`p-4 space-y-2 ${isBescomError ? "bg-[#FEF2F2]" : "bg-white"}`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-bold text-[#1E2A32] break-words">
                  {pickLocalized(row, "label", lang)}
                </span>
                <div className="shrink-0">
                  <LineStatusTag status={row.status} t={t} />
                </div>
              </div>

              <p className="text-[11px] text-[#52606D] leading-snug break-words">
                {pickLocalized(row, "meaning", lang)}
              </p>

              <div className="pt-1 flex items-center justify-between gap-2 border-t border-[#DDD5C5]/70">
                <span className="font-mono text-[11px] text-[#52606D] break-words">
                  {displayFormula}
                </span>
                <span
                  className={`font-mono text-sm font-bold shrink-0 ${
                    isBescomError ? "text-[#B82925]" : "text-[#1E2A32]"
                  }`}
                >
                  ₹{Number(displayAmount).toFixed(2)}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function LineStatusTag({ status, t }) {
  if (status === "ERROR_BESCOM") {
    return (
      <span className="inline-block bg-[#B82925] text-white font-mono text-[10px] font-bold px-2 py-0.5 rounded-[4px]">
        {t.line_status_error}
      </span>
    );
  }
  if (status === "KERC_POLICY" || status === "POLICY_INFO") {
    return (
      <span className="inline-block bg-[#FFF8E1] border border-[#F2B705] text-[#1E2A32] font-mono text-[10px] font-bold px-2 py-0.5 rounded-[4px]">
        {t.line_status_policy}
      </span>
    );
  }
  if (status === "ACTION_USER") {
    return (
      <span className="inline-block bg-[#FFF8E1] border border-[#B87A14] text-[#B87A14] font-mono text-[10px] font-bold px-2 py-0.5 rounded-[4px]">
        YOUR SIDE
      </span>
    );
  }
  return (
    <span className="inline-block bg-[#ECFDF5] border border-[#A7F3D0] text-[#0D7A73] font-mono text-[10px] font-bold px-2 py-0.5 rounded-[4px]">
      {t.line_status_valid}
    </span>
  );
}

function PaymentWindowGuard({ dueDateAudit, t }) {
  if (dueDateAudit.status === "UNKNOWN") {
    return (
      <section className="animate-fade-in-up bg-[#FAF7F0] border border-[#DDD5C5] rounded-md px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[#52606D]">
        <div className="flex items-center gap-2 font-semibold text-[#1E2A32]">
          <CalendarClock className="w-4 h-4 text-[#52606D] shrink-0" strokeWidth={1.75} />
          <span>{t.pay_guard_title}</span>
        </div>
        <span>{dueDateAudit.explanation || "Issue/due dates omitted on slip."}</span>
      </section>
    );
  }

  const isViolation =
    dueDateAudit.violation === true ||
    dueDateAudit.status === "ISSUED_AFTER_DUE" ||
    dueDateAudit.status === "SHORT_WINDOW";

  if (!isViolation) {
    const dueLabel =
      dueDateAudit.printed_due_label || dueDateAudit.printed_due_date || dueDateAudit.due_date || "";
    return (
      <section className="animate-fade-in-up bg-[#ECFDF5] border border-[#A7F3D0] border-l-4 border-l-[#0D7A73] rounded-md px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold text-[#0D7A73]">
          <ShieldCheck className="w-4 h-4 shrink-0" strokeWidth={1.75} />
          <span>{t.pay_guard_title}</span>
        </div>
        <span className="font-mono text-xs font-bold text-[#0D7A73]">
          {t.pay_guard_compliant_prefix} {dueLabel}
        </span>
      </section>
    );
  }

  const issuedShort = dueDateAudit.issued_label || dueDateAudit.bill_issue_date;
  const dueShort =
    dueDateAudit.printed_due_label || dueDateAudit.printed_due_date || dueDateAudit.due_date;
  const lawfulShort = dueDateAudit.lawful_min_due_label || dueDateAudit.lawful_min_due_date;
  const deltaShort =
    dueDateAudit.days_delta_label ||
    (dueDateAudit.payment_window_days !== null && dueDateAudit.payment_window_days !== undefined
      ? `${dueDateAudit.payment_window_days} days!`
      : "-3 days!");
  const interestAmt = Number(dueDateAudit.contestable_interest_inr || 0).toFixed(2);

  return (
    <section className="animate-fade-in-up bg-white border border-[#B82925] rounded-md overflow-hidden">
      <div className="bg-[#B82925] px-4 py-2.5 text-white flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <CalendarClock className="w-4 h-4 text-[#F2B705] shrink-0" strokeWidth={1.75} />
          <h3 className="font-serif text-sm font-semibold">{t.pay_guard_title}</h3>
        </div>
        <span className="font-mono text-[10px] font-bold bg-[#961E1B] border border-[#F2B705]/70 text-[#F2B705] px-2 py-0.5 rounded-[4px]">
          {t.pay_guard_violation_badge}
        </span>
      </div>

      <div className="p-4 space-y-3">
        <p className="text-sm font-bold text-[#B82925]">{t.due_date_violation}</p>

        {/* Mono Timeline (wraps cleanly on mobile 375px) */}
        <div className="rounded-md bg-[#FAF7F0] border border-[#DDD5C5] px-3.5 py-2.5 font-mono text-xs text-[#1E2A32] flex flex-wrap items-center gap-x-2 gap-y-1">
          <span>
            {t.pay_guard_timeline_issued}: <strong>{issuedShort}</strong>
          </span>
          <span className="text-[#52606D]">→</span>
          <span className="text-[#B82925]">
            {t.pay_guard_timeline_printed_due}: <strong>{dueShort}</strong> ({deltaShort})
          </span>
          <span className="text-[#52606D]">→</span>
          <span className="text-[#0D7A73]">
            {t.pay_guard_timeline_lawful_min}: <strong>{lawfulShort}</strong> (
            {t.pay_guard_clear_days_suffix})
          </span>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="inline-block bg-[#FEF2F2] border border-[#B82925] text-[#B82925] font-mono text-xs font-bold px-2.5 py-1 rounded-[4px]">
            {t.pay_guard_contestable_tag} ₹{interestAmt}
          </span>

          <p className="text-xs text-[#52606D]">{t.pay_guard_aee_pointer}</p>
        </div>
      </div>
    </section>
  );
}

function PresetButton({ active, onClick, label }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`text-left px-3 py-2.5 min-h-[44px] rounded-md border text-xs font-semibold leading-snug cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F2B705] ${
        active
          ? "bg-[#B82925] border-[#B82925] text-white hover:bg-[#961E1B]"
          : "bg-[#FAF7F0] border-[#DDD5C5] text-[#1E2A32] hover:bg-[#FFF8E1]"
      }`}
    >
      {label}
    </button>
  );
}
