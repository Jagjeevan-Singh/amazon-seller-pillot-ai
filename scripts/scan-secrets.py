"""Scan project source and sanitized templates. Report locations, never values."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"node_modules", ".next", ".venv", ".cache", ".git", "data", "__pycache__", "test-results", ".pytest_cache"}
EXTENSIONS = {".py", ".ts", ".tsx", ".mjs", ".json", ".ps1", ".md", ".toml", ".yml", ".yaml", ".ini", ".txt"}
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "LWA refresh token": re.compile(r"\bAtzr\|[A-Za-z0-9_-]{20,}"),
    "Amazon app secret": re.compile(r"\bamzn1\.oa2-cs\.v1\.[A-Za-z0-9_-]{20,}"),
    "GitHub personal token": re.compile(r"\b(?:ghp_|github_pat_)[A-Za-z0-9_]{25,}"),
    "credential URI": re.compile(r"(?:postgres(?:ql)?(?:\+\w+)?|https)://[^ /\t:@]+:[^ @/\t]+@"),
    "credential assignment": re.compile(
        r"(?im)^\s*(?:SELLERPILOT_)?(?:AWS_SECRET_ACCESS_KEY|AMAZON_CLIENT_SECRET|AMAZON_REFRESH_TOKEN|LWA_CLIENT_SECRET|ADS_CLIENT_SECRET|SP_CLIENT_SECRET)\s*=\s*['\"]?[^\s'\"#]{12,}"),
}


def findings(data):
    for name, pattern in PATTERNS.items():
        for match in pattern.finditer(data):
            if name == "credential URI" and "change-this-local-password" in match.group():
                continue
            yield name, data.count("\n", 0, match.start()) + 1


def main():
    errors = 0
    scanned = 0
    for directory in (ROOT, ROOT / "backend", ROOT / "frontend", ROOT / "scripts"):
        files = directory.iterdir() if directory == ROOT else directory.rglob("*")
        for path in files:
            relative = path.relative_to(ROOT)
            if SKIP.intersection(relative.parts) or path.is_symlink() or not path.is_file():
                continue
            if path.suffix not in EXTENSIONS and path.name != ".env.example":
                continue
            scanned += 1
            for kind, line in findings(path.read_text(encoding="utf-8", errors="replace")):
                print(f"{relative}:{line} {kind}")
                errors += 1
    print(f"Checked {scanned} source and template files. Findings: {errors}.")
    return min(errors, 1)


if __name__ == "__main__":
    sys.exit(main())
