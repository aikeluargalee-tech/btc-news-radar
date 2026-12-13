import json
import re
import shutil
import subprocess

import pytest
import yaml

from conftest import REPO_ROOT

SITE = REPO_ROOT / "site"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node.js not available; JS logic tests skipped")
def test_dashboard_javascript_logic_under_node():
    """Relative data paths under a project-site base path, filters, keyword search, freshness, MYT display."""
    out = subprocess.run([NODE, str(REPO_ROOT / "tests" / "js" / "dashboard_logic.js")],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "dashboard logic OK" in out.stdout


def test_dashboard_uses_only_relative_paths_and_no_external_calls():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    js = (SITE / "assets" / "app.js").read_text(encoding="utf-8")
    css = (SITE / "assets" / "app.css").read_text(encoding="utf-8")
    for src in re.findall(r'(?:src|href)="([^"#]+)"', html):
        assert not src.startswith(("/", "http://", "https://", "//")), src
    assert "fetch(" in js and "document.baseURI" in js
    assert not re.search(r"""fetch\(\s*['"]/""", js)
    for text in (html, js, css):
        assert not re.search(r"https?://[a-z0-9]", text), "dashboard must not call external hosts"
    assert "@import" not in css and "fonts.googleapis" not in html


def test_dashboard_never_renders_feed_text_as_html():
    js = (SITE / "assets" / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js


def test_dashboard_has_required_sections_and_no_live_claims():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    js = (SITE / "assets" / "app.js").read_text(encoding="utf-8")
    for needle in ("BTC NEWS RADAR", "Scheduled refresh is best-effort; not a real-time feed.",
                   'id="f-category"', 'id="f-tier"', 'id="f-source"', 'id="f-window"', 'id="f-query"', 'id="f-reset"',
                   'id="source-list"', "About this radar", 'id="tab-archive"', "viewport"):
        assert needle in html, needle
    assert not re.search(r"\b(LIVE|REAL-TIME)\b", html.replace("not a real-time feed", ""))
    assert not re.search(r"'(LIVE|REAL-TIME)'", js)


def test_workflow_yaml_is_valid_and_follows_the_spec():
    path = REPO_ROOT / ".github" / "workflows" / "refresh-and-deploy.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    triggers = wf.get("on", wf.get(True))  # YAML 1.1 parses the key `on` as boolean True
    assert triggers["schedule"][0]["cron"] == "7,22,37,52 * * * *"
    assert "workflow_dispatch" in triggers and "push" in triggers
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    refresh, deploy = wf["jobs"]["refresh"], wf["jobs"]["deploy"]
    assert refresh["permissions"] == {"contents": "write"}
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    assert refresh["timeout-minutes"] <= 10 and deploy["timeout-minutes"] <= 10
    assert deploy["environment"]["name"] == "github-pages"
    text = path.read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses, "expected action references"
    for ref in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), f"action not pinned to a full commit SHA: {ref}"
    assert "secrets." not in text and "GITHUB_PAT" not in text
    assert "--force" not in text and "push -f" not in text
