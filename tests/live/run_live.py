"""
run_live.py - Every live check of BookApp, one after the other: real server, headless Chrome, the real Gemini with the
keys of config/settings.json (never printed), Google's free engine and Microsoft's voices. They use the keys' daily
allowance, so they are not part of run_all_tests.py. Each runs on an isolated copy, deleted at the end; the project's
data, settings and running server are never touched. Logs and screenshots: <temp>/bookapp-live/.

    python tests/live/run_live.py              every check
    python tests/live/run_live.py core upgrade only these (core, accounts, features, visual, languages, upgrade)
"""
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from livelib import WORK_ROOT  # noqa: E402

SCRIPTS = {"core": "live_core.py", "accounts": "live_accounts.py", "features": "live_features.py",
           "visual": "live_visual.py", "languages": "live_languages.py", "upgrade": "live_upgrade.py"}
LOGS = WORK_ROOT / "logs"


def main() -> int:
    wanted = [a for a in sys.argv[1:] if a in SCRIPTS] or list(SCRIPTS)
    LOGS.mkdir(parents=True, exist_ok=True)
    results, t0 = {}, time.time()
    for name in wanted:
        log = LOGS / f"{name}.log"
        start = time.time()
        print(f"### {name} …", flush=True)
        with open(log, "w", encoding="utf-8") as out:
            try:
                code = subprocess.run([sys.executable, str(HERE / SCRIPTS[name])], cwd=HERE, stdout=out,
                                      stderr=subprocess.STDOUT, timeout=3 * 3600).returncode
            except subprocess.TimeoutExpired:
                code = "timeout"
        text = log.read_text(encoding="utf-8", errors="replace")
        m = re.findall(r"=== (\d+)/(\d+) checks passed", text)
        results[name] = (f"{m[-1][0]}/{m[-1][1]}" if m else f"no summary (exit {code})")
        print(f"### {name}: {results[name]} in {time.time() - start:.0f}s  (log: {log})", flush=True)
        for line in re.findall(r"^\s+FAIL\s+.*$", text, re.M)[:15]:
            print("   " + line.strip()[:300], flush=True)
        if "Traceback (most recent call last)" in text and not m:
            print("   " + text[text.rindex("Traceback"):][:1200], flush=True)
    print(f"\n######## {time.time() - t0:.0f}s")
    for name, r in results.items():
        print(f"  {name:10s} {r}")
    return 0 if all(re.fullmatch(r"(\d+)/\1", r) for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
