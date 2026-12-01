"""
ci_annotations.py - The failed suites of a run_all_tests.py output as GitHub Actions annotations (::error), so that
what failed shows on the run's page and through the public API (a job's full log needs a sign-in).

    python .github/ci_annotations.py suite.txt "linux"
"""
import re
import sys

MAX_ANNOTATIONS = 10        # GitHub keeps 10 errors per step
MAX_CHARS = 3500


def failures(text: str):
    """[(suite, its failure text)] from the runner's "FAILURES ENCOUNTERED" part."""
    part = text.split("FAILURES ENCOUNTERED:", 1)
    if len(part) < 2:
        return []
    blocks = re.split(r"(?m)^--- (\S+\.py) \([\d.]+s\) ---$", part[1])
    out = []
    for i in range(1, len(blocks) - 1, 2):
        # the runner closes with 72 "="; unittest's own report lines have 70, and must stay
        body = re.split(r"(?m)^={72}$", blocks[i + 1])[0].strip()
        out.append((blocks[i], body))
    return out


def essential(body: str) -> str:
    """The FAIL/ERROR blocks and their tracebacks first; otherwise the end of the output."""
    lines = body.splitlines()
    starts = [n for n, line in enumerate(lines) if re.match(r"^(FAIL|ERROR): ", line)]
    if starts:
        keep = []
        for n in starts:
            keep += lines[n:n + 40] + ["…"]
        text = "\n".join(keep)
    else:
        text = "\n".join(lines[-60:])
    return text[-MAX_CHARS:]


def escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main() -> int:
    path, label = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "tests")
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        print(f"::error title={label}: no test output::{escape(str(e))}")
        return 0
    found = failures(text)
    if not found:
        print(f"::error title={label}: failed before the suites' summary::{escape(text[-MAX_CHARS:])}")
    for suite, body in found[:MAX_ANNOTATIONS]:
        print(f"::error title={label}: {suite}::{escape(essential(body))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
