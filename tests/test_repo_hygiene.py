"""Repository hygiene: no secrets, no forbidden integrations (X, messaging bots, exchanges, trading, databases)."""
import re
import subprocess

from conftest import REPO_ROOT

SKIP_DIRS = {".venv", ".git", ".pytest_cache", "__pycache__", ".runtime", "node_modules", "btc_news_radar.egg-info", "build"}


def repo_files():
    for p in REPO_ROOT.rglob("*"):
        rel = p.relative_to(REPO_ROOT)
        if any(part.startswith((".venv", "venv")) for part in rel.parts):
            continue  # local virtual environments are git-ignored and not part of the repository
        if p.is_file() and not (set(rel.parts) & SKIP_DIRS) and rel.parts[:2] != ("site", "data"):
            yield p


def test_no_env_files_keys_or_secrets_in_repository_output():
    secret_patterns = [r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"xox[baprs]-[A-Za-z0-9-]{10,}",
                       r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"AIza[0-9A-Za-z_-]{30,}",
                       r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][A-Za-z0-9/+_-]{16,}['\"]"]
    for p in repo_files():
        assert not p.name.startswith(".env"), f"env file present: {p}"
        assert p.suffix not in {".pem", ".key", ".p12"}, p
        text = p.read_text(encoding="utf-8", errors="ignore")
        for pat in secret_patterns:
            assert not re.search(pat, text), f"possible secret in {p}: {pat}"


def test_gitignore_blocks_env_files_runtime_and_generated_site_data():
    lines = {l.strip() for l in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
    assert {".env", ".env.*", ".venv/", ".runtime/", "site/data/"} <= lines


def test_git_would_ignore_sensitive_paths():
    probe = subprocess.run(["git", "--version"], capture_output=True, text=True)
    if probe.returncode != 0 or not (REPO_ROOT / ".git").exists():
        return  # repository not initialised yet; .gitignore content is checked above
    out = subprocess.run(["git", "check-ignore", ".env", "site/data/latest_news.json", ".runtime/x"],
                         cwd=REPO_ROOT, capture_output=True, text=True)
    assert set(out.stdout.split()) == {".env", "site/data/latest_news.json", ".runtime/x"}


def test_source_code_contains_no_forbidden_features():
    forbidden = ["telegram", "sqlite", "fastapi", "flask", "uvicorn", "tweepy", "snscrape", "selenium", "playwright",
                 "x.com", "twitter.com", "api.twitter", "ccxt", "binance", "api_secret", "exchange_key",
                 "openai", "anthropic", "generativeai", "bullish", "bearish", "place_order", "create_order",
                 "systemd", "schedule.every", "apscheduler", "while true"]
    for p in (REPO_ROOT / "src").rglob("*.py"):
        text = p.read_text(encoding="utf-8").lower()
        for word in forbidden:
            assert word not in text, f"forbidden term '{word}' in {p}"
    deps = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    for word in ("telegram", "tweepy", "ccxt", "openai", "fastapi", "flask", "sqlalchemy", "selenium"):
        assert word not in deps


def test_only_documented_hosts_are_contacted_by_source_registry():
    import yaml
    reg = yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    for s in reg["sources"]:
        url = s.get("url", "")
        assert "x.com" not in url and "twitter.com" not in url
        assert s["tier"] in {"T1", "T2", "T3"}  # T4 social is never auto-collected
