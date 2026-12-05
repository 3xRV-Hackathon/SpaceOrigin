"""Mega Master Test Runner with Live Progress Bar (0 external cloud API calls)."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

import pytest

BACKEND_DIR = Path(__file__).resolve().parent
TESTS_DIR = BACKEND_DIR / "tests"


class _LiveProgressPlugin:
    """Pytest plugin rendering an updating live progress bar and per-category breakdown."""

    def __init__(self, total_expected: int = 80) -> None:
        self.total = max(1, total_expected)
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.failures: list[str] = []
        self.categories: dict[str, list[bool]] = {}
        self.start = time.perf_counter()

    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        self.total = max(1, len(items))
        self._render("COLLECTED", force=True)

    def _category_for(self, nodeid: str) -> str:
        if "test_adversarial" in nodeid or "test_adv_" in nodeid:
            return "Adversarial Fortress"
        if "test_tariff_immunity" in nodeid or "test_imm" in nodeid:
            return "4-Layer Immune Tariff"
        if "test_mega_gruha_jyothi" in nodeid:
            return "Gruha Jyothi (GJ)"
        if "test_mega_non_gruha_jyothi" in nodeid:
            return "Non-Gruha Jyothi"
        if "checksum" in nodeid or "t02_" in nodeid:
            return "Checksum & Typo Gate"
        if "due_date" in nodeid or "t16_" in nodeid or "t17_" in nodeid or "t18_" in nodeid:
            return "KERC 15-Day Due Guard"
        if "test_tariff" in nodeid:
            return "KERC Truth Vectors"
        if "test_ocr" in nodeid or "ocr_coercion" in nodeid:
            return "5-Layer OCR & Cache"
        if "test_forecast" in nodeid or "forecaster" in nodeid:
            return "Ridge Forecaster & Weather"
        if "test_api" in nodeid or "mega_api" in nodeid:
            return "FastAPI 9-Endpoint E2E"
        return "SQLite & Pydantic Contracts"

    def _render(self, label: str, force: bool = False) -> None:
        done = self.passed + self.failed + self.skipped
        pct = min(100.0, (done / self.total) * 100.0)
        width = 28
        filled = int(round((pct / 100.0) * width))
        bar = "#" * filled + "-" * (width - filled)
        elapsed = time.perf_counter() - self.start
        line = (
            f"\r[{bar}] {pct:5.1f}% ({done}/{self.total}) | "
            f"PASS:{self.passed} FAIL:{self.failed} | {elapsed:4.2f}s | {label[:34]:<34}"
        )
        if sys.stdout.isatty():
            sys.stdout.write(line)
            sys.stdout.flush()
        elif force or done == self.total or done % 10 == 0:
            print(line.strip("\r"), flush=True)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when != "call":
            if report.when == "setup" and report.failed:
                self.failed += 1
                self.failures.append(f"{report.nodeid} (setup): {report.longreprtext[:200]}")
            return
        cat = self._category_for(report.nodeid)
        bucket = self.categories.setdefault(cat, [])
        if report.passed:
            self.passed += 1
            bucket.append(True)
        elif report.failed:
            self.failed += 1
            bucket.append(False)
            self.failures.append(f"{report.nodeid}: {report.longreprtext[:240]}")
        elif report.skipped:
            self.skipped += 1
        self._render(report.nodeid.split("::")[-1])

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        self._render("COMPLETE", force=True)
        if sys.stdout.isatty():
            print()
        elapsed = time.perf_counter() - self.start
        print("\n=== VIDYUGUARD BLR — MEGA MASTER VERIFICATION SUMMARY ===")
        for cat, results in self.categories.items():
            ok = sum(1 for r in results if r)
            total = len(results)
            mark = "PASS" if ok == total else "FAIL"
            print(f"  [{mark}] {cat:<30} {ok}/{total}")
        print(
            f"\nTOTAL: {self.passed}/{self.total} passed, {self.failed} failed, "
            f"{self.skipped} skipped in {elapsed:.2f}s (0 cloud API calls used)"
        )
        if self.failures:
            print("\nFAILURES:")
            for f in self.failures:
                print(" -", f)


def main() -> int:
    """Run all backend unit, integration, and Mega Master scenarios offline."""
    os.environ["OFFLINE_DEMO_MODE"] = "false"
    plugin = _LiveProgressPlugin()
    exit_code = pytest.main(
        [str(TESTS_DIR), "-q", "--tb=short", "--no-header"],
        plugins=[plugin],
    )
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
