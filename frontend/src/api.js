const API_BASE = "/api/v1";

export class ApiError extends Error {
  constructor(message, { status = 0, code = "API_ERROR", payload = null, isNetwork = false } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.payload = payload;
    this.isNetwork = isNetwork;
  }
}

export function isBackendUnreachable(err) {
  if (!err) return false;
  if (err.isNetwork) return true;
  // Vite returns 502/503/504 when FastAPI on :8000 is down or unreachable
  return err instanceof ApiError && [0, 502, 503, 504].includes(err.status);
}

async function requestJson(path, options = {}) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, options);
  } catch (err) {
    throw new ApiError("Backend server unreachable", {
      status: 0,
      code: "NETWORK_UNREACHABLE",
      isNetwork: true,
      payload: err,
    });
  }

  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }

  if (!res.ok) {
    const code = data?.error || `HTTP_${res.status}`;
    const detail =
      data?.message ||
      (typeof data?.detail === "string" ? data.detail : null) ||
      `Request failed (${res.status})`;
    throw new ApiError(detail, {
      status: res.status,
      code,
      payload: data,
      isNetwork: false,
    });
  }

  return data;
}

export function normalizeAuditResponse(audit) {
  if (!audit) return audit;

  const normalizedItems = Array.isArray(audit.line_items)
    ? audit.line_items.map((row) => ({
        ...row,
        formula: row.formula ?? row.formula_shown ?? "",
        amount:
          row.amount !== undefined && row.amount !== null
            ? row.amount
            : row.printed_amount !== undefined && row.printed_amount !== null
              ? row.printed_amount
              : Number(row.expected_amount ?? 0),
      }))
    : [];

  const due = audit.due_date_audit
    ? {
        ...audit.due_date_audit,
        due_date: audit.due_date_audit.due_date ?? audit.due_date_audit.printed_due_date ?? null,
      }
    : undefined;

  return {
    ...audit,
    reconciled_total:
      audit.reconciled_total !== undefined && audit.reconciled_total !== null
        ? Number(audit.reconciled_total)
        : Number(audit.printed_net_payable ?? 0),
    printed_net_payable: Number(audit.printed_net_payable ?? 0),
    delta_rupees: Number(audit.delta_rupees ?? 0),
    waterfall: Array.isArray(audit.waterfall) ? audit.waterfall : [],
    line_items: normalizedItems,
    due_date_audit: due,
  };
}

export async function getHealth() {
  return requestJson("/health", { method: "GET" });
}

export async function extractBill(file, simulateTypo = false) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("simulate_ocr_typo", String(Boolean(simulateTypo)));
  return requestJson("/extract", {
    method: "POST",
    body: formData,
  });
}

export async function extractSample(sampleId) {
  return requestJson(`/extract-sample/${encodeURIComponent(sampleId)}`, {
    method: "POST",
  });
}

export async function auditBill(extracted) {
  const data = await requestJson("/audit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(extracted),
  });
  return normalizeAuditResponse(data);
}

export async function runForecast(payload) {
  return requestJson("/forecast", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function readMeterPhoto(file, prevBillReading = null) {
  const formData = new FormData();
  formData.append("file", file);
  if (prevBillReading !== null && prevBillReading !== undefined && Number.isFinite(Number(prevBillReading))) {
    formData.append("prev_bill_reading", String(prevBillReading));
  }
  return requestJson("/meter-read", {
    method: "POST",
    body: formData,
  });
}

export async function readMeterSample(sampleId, prevBillReading = null) {
  const query =
    prevBillReading !== null && prevBillReading !== undefined && Number.isFinite(Number(prevBillReading))
      ? `?prev_bill_reading=${encodeURIComponent(String(prevBillReading))}`
      : "";
  return requestJson(`/meter-read-sample/${encodeURIComponent(sampleId)}${query}`, {
    method: "POST",
  });
}

export async function runCreepAudit(payload) {
  return requestJson("/creep", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
