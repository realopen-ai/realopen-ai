"""Validate research findings and remember which sources have already been seen."""

import hashlib
import re
from typing import Annotated
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import AutomationFinding
from app.services.web.fetch import requested_url

_JSON_BLOCK = re.compile(r"```json\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_TEXTS = {
    "en": {
        "none": "No new verified matches in this check.",
        "source": "Official source",
        "left_out": "Left out, because their pages were not opened in this check:",
    },
    "fr": {
        "none": "Aucun nouveau résultat vérifié lors de cette vérification.",
        "source": "Source officielle",
        "left_out": "Non retenus, car leurs pages n’ont pas été ouvertes lors de cette vérification :",
    },
    "ar": {
        "none": "لا توجد نتائج جديدة مؤكدة في هذه العملية.",
        "source": "المصدر الرسمي",
        "left_out": "نتائج مستبعدة لأن صفحاتها لم تُفتح في هذه العملية:",
    },
}
_TRACKING = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)]


class FindingReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[Finding] = Field(max_length=30)


def canonical_url(url):
    if any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError("A finding must use a valid web URL.")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or "\\" in parsed.netloc
    ):
        raise ValueError("A finding must use an absolute web URL.")
    host = parsed.hostname.encode("idna").decode().lower().rstrip(".")
    if ":" in host:
        host = f"[{host}]"
    if parsed.port and (parsed.scheme, parsed.port) not in {("http", 80), ("https", 443)}:
        host = f"{host}:{parsed.port}"
    params = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme, host, path, urlencode(sorted(params), doseq=True), ""))


def verify_findings(builder):
    """The findings whose page was opened, and the titles of the others."""
    # Research can contain interim prose. Only the last explicit JSON
    # report is authoritative and each finding needs a successful fetch.
    content = builder.get_text_content().strip()
    reports = _JSON_BLOCK.findall(content)
    report = FindingReport.model_validate_json(reports[-1] if reports else content)
    fetched = {}  # address asked for or reached -> address reached
    researched = False
    for block in builder.blocks:
        call = block.get("tool_call", {})
        if call.get("status") != "completed":
            continue
        if call.get("type") in {"websearch", "webfetch"}:
            researched = True
        if call.get("type") == "webfetch" and isinstance(call.get("query"), str):
            try:
                reached = canonical_url(call["query"])
                fetched[reached] = reached
                if asked := requested_url(call.get("output") or ""):
                    fetched.setdefault(canonical_url(asked), reached)
            except ValueError:
                continue
    if not researched:
        raise ValueError("No successful web research was recorded.")
    verified = {}
    left_out = []
    for finding in report.findings:
        try:
            url = fetched.get(canonical_url(finding.url))
        except ValueError:
            url = None
        if url is None:
            left_out.append(finding.title)
        else:
            verified[url] = finding.model_copy(update={"url": url})
    if left_out and not verified:
        raise ValueError("The reported findings were not fetched successfully.")
    return list(verified.values()), left_out


async def recent_findings(db, automation_id):
    rows = await db.execute(
        select(AutomationFinding.title, AutomationFinding.url)
        .where(AutomationFinding.automation_id == automation_id)
        .order_by(AutomationFinding.first_seen_at.desc(), AutomationFinding.url_key)
        .limit(20)
    )
    return [{"title": title, "url": url} for title, url in rows]


async def remember_findings(db, automation_id, findings, now):
    new = []
    for finding in findings:
        key = hashlib.sha256(finding.url.encode()).hexdigest()
        inserted = await db.scalar(
            insert(AutomationFinding)
            .values(
                automation_id=automation_id,
                url_key=key,
                url=finding.url,
                title=finding.title,
                first_seen_at=now,
            )
            .on_conflict_do_nothing()
            .returning(AutomationFinding.url_key)
        )
        if inserted is not None:
            new.append(finding)
    return new


def render_new_findings(findings, left_out=(), language="en"):
    texts = _TEXTS.get(language, _TEXTS["en"])

    def plain(text):
        return re.sub(r"([\\`*_{}\[\]()<>#|])", r"\\\1", " ".join(text.split()))

    lines = []
    for finding in findings:
        link = quote(finding.url, safe=":/?&=%+@!$,;~")
        lines.append(
            f"- **{plain(finding.title)}** — {plain(finding.summary)} [{texts['source']}]({link})"
        )
    if not findings:
        lines.append(texts["none"])
    if left_out:
        lines += ["", texts["left_out"], "", *(f"- {plain(title)}" for title in left_out)]
    return "\n".join(lines)
