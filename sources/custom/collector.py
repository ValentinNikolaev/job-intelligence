from __future__ import annotations

import hashlib
import json
import re
import ssl
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Iterable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPSHandler, Request, build_opener

import certifi
import yaml

from jobintel.html_to_markdown import html_to_markdown
from jobintel.models import NormalizedJob


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")
USER_AGENT = "job-intelligence/0.1"
MAX_WORKERS = 8
_LOG_LOCK = Lock()
_HOSTNAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*")


@dataclass(frozen=True, slots=True)
class SeedJob:
    title: str
    url: str
    description_start: str | None = None
    description_end: str | None = None


@dataclass(frozen=True, slots=True)
class CustomSource:
    name: str
    company: str
    board_url: str
    enabled: bool = True
    company_url: str | None = None
    source_type: str | None = None
    ats: str | None = None
    remote: bool | None = None
    location: str | None = None
    notes: str | None = None
    title_terms: tuple[str, ...] = ()
    heading_title_terms: tuple[str, ...] = ()
    exclude_title_terms: tuple[str, ...] = ()
    location_terms: tuple[str, ...] = ()
    exclude_location_terms: tuple[str, ...] = ()
    extract_headings: bool = False
    allowed_job_hosts: tuple[str, ...] = ()
    seed_jobs: tuple[SeedJob, ...] = ()
    max_detail_pages: int | None = None


@dataclass(frozen=True, slots=True)
class CustomSettings:
    sources: tuple[CustomSource, ...]
    timeout_seconds: float
    analysis_priority: int


@dataclass(frozen=True, slots=True)
class PageData:
    title: str | None = None
    description: str = ""
    anchors: tuple[tuple[str, str], ...] = ()
    headings: tuple[str, ...] = ()
    json_ld_jobs: tuple[dict[str, Any], ...] = ()
    canonical_url: str | None = None


@dataclass(slots=True)
class _SourceResult:
    jobs: list[NormalizedJob]
    opener: Callable[..., Any] | None = None
    requests: int = 0
    errors: int = 0
    completed: bool = False
    elapsed_ms: int = 0


class _PageParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.anchors: list[tuple[str, str]] = []
        self.headings: list[str] = []
        self.json_ld_jobs: list[dict[str, Any]] = []
        self.current_anchor_href: str | None = None
        self.current_anchor_parts: list[str] = []
        self.in_title = False
        self.title_parts: list[str] = []
        self.current_heading_parts: list[str] | None = None
        self.capture_script = False
        self.script_parts: list[str] = []
        self.skip_depth = 0
        self.canonical_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = {name.casefold(): value for name, value in attrs}
        if tag in {"style", "noscript", "svg"}:
            self.skip_depth += 1
            return
        if tag == "script":
            script_type = (attrs_map.get("type") or "").casefold()
            if script_type == "application/ld+json":
                self.capture_script = True
                self.script_parts = []
            else:
                self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.current_heading_parts = []
        elif tag == "link" and (attrs_map.get("rel") or "").casefold() == "canonical":
            href = _clean_string(attrs_map.get("href"))
            if href:
                self.canonical_url = urljoin(self.base_url, href)
        elif tag == "a":
            href = _clean_string(attrs_map.get("href"))
            self.current_anchor_href = urljoin(self.base_url, href) if href else None
            self.current_anchor_parts = []
        if tag in {"p", "div", "section", "article", "main", "br", "hr", "li"}:
            self.parts.append("\n")
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "noscript", "svg"}:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if tag == "script":
            if self.capture_script:
                _collect_json_ld_jobs("".join(self.script_parts), self.json_ld_jobs)
                self.capture_script = False
                self.script_parts = []
            else:
                self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            if self.current_heading_parts is not None:
                heading = _clean_string(" ".join(self.current_heading_parts))
                if heading:
                    self.headings.append(heading)
            self.current_heading_parts = None
        elif tag == "a" and self.current_anchor_href:
            label = _clean_string(" ".join(self.current_anchor_parts))
            if label:
                self.anchors.append((label, self.current_anchor_href))
            self.current_anchor_href = None
            self.current_anchor_parts = []
        elif tag in {"p", "div", "section", "article", "main", "li"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.capture_script:
            self.script_parts.append(data)
            return
        if self.skip_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self.current_heading_parts is not None:
            self.current_heading_parts.append(data)
        if self.current_anchor_href:
            self.current_anchor_parts.append(data)
        self.parts.append(data)

    def page_data(self) -> PageData:
        return PageData(
            title=_clean_string(" ".join(self.title_parts)),
            description=html_to_markdown("\n".join(self.parts)),
            anchors=tuple(self.anchors),
            headings=tuple(self.headings),
            json_ld_jobs=tuple(self.json_ld_jobs),
            canonical_url=self.canonical_url,
        )


class CustomCollector:
    name = "custom"

    def __init__(
        self,
        config: Mapping[str, str],
        *,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        config_path = Path(config.get("CUSTOM_CONFIG", "") or DEFAULT_CONFIG_PATH)
        self.settings = _load_settings(config_path)
        self.timeout = self.settings.timeout_seconds
        self._opener = opener
        self.errors = 0
        self._request_count = 0
        self.sources_total = sum(source.enabled for source in self.settings.sources)
        self.sources_failed = 0

    @property
    def api_requests(self) -> int:
        return self._request_count

    def fetch(self) -> Iterable[NormalizedJob]:
        self.errors = 0
        self._request_count = 0
        self.sources_failed = 0
        seen: set[str] = set()
        active_sources = [source for source in self.settings.sources if source.enabled]
        for source in self.settings.sources:
            if not source.enabled:
                self._log_event("custom.source.skipped", source=source.name, reason=source.notes)
        if not active_sources:
            return
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, self.sources_total)) as executor:
            # Consume in config order so deduplication and emitted jobs are stable.
            for source, result in zip(active_sources, executor.map(self._fetch_source, active_sources)):
                self.errors += result.errors
                self._request_count += result.requests
                if not result.completed:
                    self.sources_failed += 1
                emitted_jobs: list[NormalizedJob] = []
                for job in result.jobs:
                    if job.source_job_id in seen:
                        continue
                    seen.add(job.source_job_id)
                    emitted_jobs.append(job)
                status = "failed" if not result.completed else "partial" if result.errors else "completed"
                self._log_event(
                    "custom.source.finished",
                    source=source.name,
                    status=status,
                    elapsed_ms=result.elapsed_ms,
                    api_requests=result.requests,
                    errors=result.errors,
                    fetched=len(emitted_jobs),
                )
                yield from emitted_jobs

    def _fetch_source(self, source: CustomSource) -> _SourceResult:
        started_at = time.monotonic()
        result = _SourceResult(jobs=[])
        self._log_event(
            "custom.source.started",
            source=source.name,
            board_url=source.board_url,
            seed_jobs=len(source.seed_jobs),
        )
        try:
            result.opener = self._opener if self._opener is not None else build_opener(
                HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
            ).open
            if source.ats == "workday":
                self._fetch_workday(source, result)
                result.completed = True
                return result
            if source.ats == "oracle":
                self._fetch_oracle(source, result)
                result.completed = True
                return result
            board_page: PageData | None = None
            pages: dict[str, PageData] = {}
            try:
                board_page = self._fetch_page_logged(source, source.board_url, "board", result)
                pages[_canonicalize_url(source.board_url)] = board_page
                result.jobs.extend(parse_source_page(source, board_page, self.settings.analysis_priority))
                result.completed = True
                visited_details: set[str] = set()
                for label, url in board_page.anchors:
                    if not _looks_like_job_link(source, label, url):
                        continue
                    if url in visited_details:
                        continue
                    if source.max_detail_pages is not None and len(visited_details) >= source.max_detail_pages:
                        break
                    visited_details.add(url)
                    detail: PageData | None = None
                    try:
                        key = _canonicalize_url(url)
                        detail = pages.get(key)
                        if detail is None:
                            detail = self._fetch_page_logged(source, url, "detail", result)
                            pages[key] = detail
                        job = normalize_linked_job(source, label, url, detail, self.settings.analysis_priority)
                        if job is not None:
                            result.jobs.append(job)
                    except Exception as exc:
                        if detail is not None:
                            self._record_failure(source, url, "detail_parse", exc, 0, result)
            except Exception as exc:
                if board_page is not None:
                    self._record_failure(source, source.board_url, "board_parse", exc, 0, result)
            for seed in source.seed_jobs:
                seed_page: PageData | None = None
                try:
                    key = _canonicalize_url(seed.url)
                    seed_page = pages.get(key)
                    if seed_page is None:
                        seed_page = self._fetch_page_logged(source, seed.url, "seed", result)
                        pages[key] = seed_page
                    job = normalize_seed_job(source, seed, seed_page, self.settings.analysis_priority)
                    if job is not None:
                        result.jobs.append(job)
                    result.completed = True
                except Exception as exc:
                    if seed_page is not None:
                        self._record_failure(source, seed.url, "seed_parse", exc, 0, result)
            if source.extract_headings and board_page is not None:
                existing_titles = {_normalized_title(job.title) for job in result.jobs}
                for heading in board_page.headings:
                    normalized_heading = _normalized_title(heading)
                    if normalized_heading in existing_titles or not _heading_title_allowed(source, heading):
                        continue
                    job = normalize_inline_job(source, heading, board_page, self.settings.analysis_priority)
                    if job is not None:
                        result.jobs.append(job)
                        existing_titles.add(normalized_heading)
        except Exception as exc:
            self._record_failure(source, source.board_url, "source_parse", exc, 0, result)
        finally:
            result.elapsed_ms = round((time.monotonic() - started_at) * 1000)
        return result

    def _fetch_workday(self, source: CustomSource, result: _SourceResult) -> None:
        parsed = urlsplit(source.board_url)
        host = parsed.hostname or ""
        site = parsed.path.strip("/").split("/")[-1]
        if not host.endswith(".myworkdayjobs.com") or not re.fullmatch(r"[A-Za-z0-9_-]+", site):
            raise ValueError("Workday board must use an official myworkdayjobs.com site URL")
        tenant = host.split(".")[0]
        api = f"https://{host}/wday/cxs/{tenant}/{site}"
        for offset in range(0, 1000, 20):
            listing = self._fetch_json(api + "/jobs", result, {
                "appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "",
            })
            rows = listing.get("jobPostings")
            total = listing.get("total")
            if not isinstance(rows, list) or not isinstance(total, int):
                raise ValueError("Workday response is missing jobPostings or total")
            for row in rows:
                title = _clean_string(row.get("title"))
                if not title or not _title_allowed(source, title):
                    continue
                path = row.get("externalPath")
                if not isinstance(path, str) or not path.startswith("/job/") or ".." in path:
                    raise ValueError("Workday job has an invalid externalPath")
                info = self._fetch_json(api + path, result).get("jobPostingInfo")
                if not isinstance(info, dict):
                    raise ValueError("Workday detail is missing jobPostingInfo")
                if info.get("canApply") is False or info.get("posted") is False:
                    continue
                description = html_to_markdown(_clean_string(info.get("jobDescription")))
                locations = [info.get("location"), *(info.get("additionalLocations") or [])]
                location = ", ".join(value for value in locations if isinstance(value, str)) or None
                title = _clean_string(info.get("title")) or title
                if not description or not _location_allowed(source, title, description, location):
                    continue
                url = f"https://{host}/{site}{path}"
                result.jobs.append(NormalizedJob(
                    source="custom", source_job_id=_job_identity(url), source_url=url,
                    title=title, company=source.company, company_url=source.company_url,
                    description=description, location=location,
                    employment_type=_clean_string(info.get("timeType")),
                    published_at=_clean_string(info.get("startDate")),
                    source_metadata=_metadata(source), analysis_priority=self.settings.analysis_priority,
                ))
            if offset + len(rows) >= total:
                return
            if not rows:
                raise RuntimeError("Workday pagination ended before its reported total")
        raise RuntimeError("Workday pagination exceeded 1000 matching listings")

    def _fetch_oracle(self, source: CustomSource, result: _SourceResult) -> None:
        parsed = urlsplit(source.board_url)
        host = parsed.hostname or ""
        site = parsed.path.strip("/").split("/")[-1]
        if not host.endswith(".oraclecloud.com") or not re.fullmatch(r"CX_\d+", site):
            raise ValueError("Oracle board must use an official oraclecloud.com candidate site URL")
        api = f"https://{host}/hcmRestApi/resources/latest"
        for offset in range(0, 1000, 25):
            listing = self._fetch_json(
                api + f"/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList&finder=findReqs;siteNumber={site},limit=25,offset={offset}", result,
            ).get("items")
            if not isinstance(listing, list) or len(listing) != 1:
                raise ValueError("Oracle response is missing its search result")
            rows, total = listing[0].get("requisitionList"), listing[0].get("TotalJobsCount")
            if not isinstance(rows, list) or not isinstance(total, int):
                raise ValueError("Oracle response is missing requisitionList or TotalJobsCount")
            for row in rows:
                title = _clean_string(row.get("Title"))
                if not title or not _title_allowed(source, title):
                    continue
                identity = str(row.get("Id", ""))
                if not identity.isdigit():
                    raise ValueError("Oracle job has an invalid Id")
                details = self._fetch_json(
                    api + f"/recruitingCEJobRequisitionDetails?onlyData=true&expand=all&finder=ById;Id={identity},siteNumber={site}", result,
                ).get("items")
                if not isinstance(details, list) or len(details) != 1 or str(details[0].get("Id")) != identity:
                    raise ValueError("Oracle detail does not match the requested job")
                info = details[0]
                title = _clean_string(info.get("Title")) or title
                description = html_to_markdown("\n".join(_clean_string(info.get(key)) or "" for key in (
                    "ExternalDescriptionStr", "ExternalQualificationsStr", "ExternalResponsibilitiesStr",
                )))
                locations = [info.get("PrimaryLocation"), *(item.get("Name") for item in info.get("secondaryLocations", []))]
                location = ", ".join(value for value in locations if isinstance(value, str)) or None
                if not description or not _title_allowed(source, title) or not _location_allowed(source, title, description, location):
                    continue
                url = source.board_url.rstrip("/") + f"/job/{identity}"
                result.jobs.append(NormalizedJob(
                    source="custom", source_job_id=_job_identity(url), source_url=url,
                    title=title, company=source.company, company_url=source.company_url,
                    description=description, location=location,
                    remote=True if info.get("WorkplaceTypeCode") == "ORA_REMOTE" else None,
                    employment_type=_clean_string(info.get("JobSchedule")),
                    published_at=_clean_string(info.get("ExternalPostedStartDate")),
                    source_metadata=_metadata(source), analysis_priority=self.settings.analysis_priority,
                ))
            if offset + len(rows) >= total:
                return
            if not rows:
                raise RuntimeError("Oracle pagination ended before its reported total")
        raise RuntimeError("Oracle pagination exceeded 1000 matching listings")

    def _fetch_json(self, url: str, result: _SourceResult, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        assert result.opener is not None
        request = Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": USER_AGENT})
        result.requests += 1
        with result.opener(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("ATS response must be a JSON object")
        return data

    def _fetch_page_logged(self, source: CustomSource, url: str, phase: str, result: _SourceResult) -> PageData:
        started_at = time.monotonic()
        try:
            page = self._fetch_page(url, result)
        except Exception as exc:
            self._record_failure(
                source,
                url,
                phase,
                exc,
                round((time.monotonic() - started_at) * 1000),
                result,
            )
            raise
        self._log_event(
            "custom.page.finished",
            source=source.name,
            phase=phase,
            url=url,
            status="completed",
            elapsed_ms=round((time.monotonic() - started_at) * 1000),
            anchors=len(page.anchors),
            headings=len(page.headings),
            json_ld_jobs=len(page.json_ld_jobs),
        )
        return page

    def _record_failure(
        self,
        source: CustomSource,
        url: str,
        phase: str,
        exc: Exception,
        elapsed_ms: int,
        result: _SourceResult,
    ) -> None:
        result.errors += 1
        self._log_event(
            "custom.page.finished",
            source=source.name,
            phase=phase,
            url=url,
            status="failed",
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )

    @staticmethod
    def _log_event(event: str, **payload: Any) -> None:
        with _LOG_LOCK:
            print(json.dumps({"event": event, **payload}, sort_keys=True), file=sys.stderr, flush=True)

    def _fetch_page(self, url: str, result: _SourceResult) -> PageData:
        assert result.opener is not None
        request = Request(url, headers={"Accept": "text/html,application/xhtml+xml", "User-Agent": USER_AGENT})
        try:
            result.requests += 1
            with result.opener(request, timeout=self.timeout) as response:
                html = response.read().decode(_response_charset(response) or "utf-8", errors="replace")
        except HTTPError as exc:
            raise RuntimeError(f"{url} returned HTTP {exc.code}") from exc
        except URLError as exc:
            raise RuntimeError(f"{url} request failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise RuntimeError(f"{url} timed out") from exc
        parser = _PageParser(url)
        parser.feed(html)
        parser.close()
        return parser.page_data()


def parse_source_page(source: CustomSource, page: PageData, analysis_priority: int) -> list[NormalizedJob]:
    jobs: list[NormalizedJob] = []
    for payload in page.json_ld_jobs:
        title = _clean_string(payload.get("title"))
        if not title or not _title_allowed(source, title):
            continue
        source_url = _job_url(payload) or page.canonical_url or source.board_url
        description = html_to_markdown(_clean_string(payload.get("description"))) or page.description
        location = _json_ld_location(payload) or source.location
        if not _location_allowed(source, title, description, location):
            continue
        jobs.append(
            NormalizedJob(
                source="custom",
                source_job_id=_job_identity(source_url),
                source_url=source_url,
                title=title,
                company=_json_ld_company(payload) or source.company,
                company_url=source.company_url,
                description=description,
                location=location,
                remote=source.remote,
                employment_type=_clean_string(payload.get("employmentType")),
                published_at=_clean_string(payload.get("datePosted")),
                source_metadata=_metadata(source),
                analysis_priority=analysis_priority,
            )
        )
    return jobs


def normalize_seed_job(
    source: CustomSource,
    seed: SeedJob,
    page: PageData,
    analysis_priority: int,
) -> NormalizedJob | None:
    title = seed.title.strip()
    if seed.description_start:
        description = _seed_section(page.description, seed)
        if description is None:
            return None
    else:
        description = page.description or f"{title} at {source.company}."
    if not _location_allowed(source, title, description, source.location):
        return None
    return NormalizedJob(
        source="custom",
        source_job_id=(
            _inline_job_identity(seed.url, title) if seed.description_start else _job_identity(seed.url)
        ),
        source_url=seed.url,
        title=title,
        company=source.company,
        company_url=source.company_url,
        description=description,
        location=source.location,
        remote=source.remote,
        source_metadata=_metadata(source),
        analysis_priority=analysis_priority,
    )


def _seed_section(description: str, seed: SeedJob) -> str | None:
    # Match visible text across markup whitespace, then retain original content.
    def marker(value: str) -> re.Pattern[str]:
        return re.compile(r"\s+".join(re.escape(part) for part in value.split()), re.IGNORECASE)

    start = marker(seed.description_start or "").search(description)
    if start is None:
        return None
    end = marker(seed.description_end).search(description, start.end()) if seed.description_end else None
    if seed.description_end and end is None:
        return None
    return description[start.start():end.start() if end else len(description)].strip()


def normalize_inline_job(
    source: CustomSource,
    title: str,
    page: PageData,
    analysis_priority: int,
) -> NormalizedJob | None:
    description = page.description or f"{title} at {source.company}."
    if not _location_allowed(source, title, description, source.location):
        return None
    return NormalizedJob(
        source="custom",
        source_job_id=_inline_job_identity(source.board_url, title),
        source_url=source.board_url,
        title=title,
        company=source.company,
        company_url=source.company_url,
        description=description,
        location=source.location,
        remote=source.remote,
        source_metadata=_metadata(source),
        analysis_priority=analysis_priority,
    )


def normalize_linked_job(
    source: CustomSource,
    label: str,
    url: str,
    page: PageData,
    analysis_priority: int,
    *,
    now: datetime | None = None,
) -> NormalizedJob | None:
    for job in parse_source_page(source, page, analysis_priority):
        if _canonicalize_url(job.source_url) == _canonicalize_url(url):
            return job
    description = page.description
    title = _best_title(label, page.title, description, source, url)
    description = description or f"{title} at {source.company}."
    if not _location_allowed(source, title, description, source.location):
        return None
    published_at, date_metadata = _visible_publication_date(source, page, now=now)
    return NormalizedJob(
        source="custom",
        source_job_id=_job_identity(url),
        source_url=url,
        title=title,
        company=source.company,
        company_url=source.company_url,
        description=description,
        location=source.location,
        remote=source.remote,
        published_at=published_at,
        source_metadata={**_metadata(source), **date_metadata},
        analysis_priority=analysis_priority,
    )


def _visible_publication_date(
    source: CustomSource, page: PageData, *, now: datetime | None = None,
) -> tuple[str | None, dict[str, Any]]:
    if source.ats != "bizneo":
        return None, {}
    match = re.search(
        r"\bPubblicata\s+(\d{1,2})\s+di\s+"
        r"(Gennaio|Febbraio|Marzo|Aprile|Maggio|Giugno|Luglio|Agosto|Settembre|Ottobre|Novembre|Dicembre)"
        r"\b(?:\s+(\d{4})\b)?", page.description, re.IGNORECASE,
    )
    if match is None:
        return None, {}
    months = (
        "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
        "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
    )
    month = months.index(match[2].casefold()) + 1
    reference = (now or datetime.now(timezone.utc)).date()
    metadata: dict[str, Any] = {"publication_date_text": match[0]}
    years = [int(match[3])] if match[3] else range(reference.year, reference.year - 5, -1)
    for year in years:
        try:
            published = date(year, month, int(match[1]))
        except ValueError:
            continue
        if match[3] or published <= reference:
            if not match[3]:
                # Latest possible past date is an upper bound, not a confirmed year.
                metadata["publication_date_year_inferred"] = True
                metadata["publication_date_basis"] = "latest_non_future_occurrence"
            return published.isoformat(), metadata
    return None, metadata


def create_collector(config: Mapping[str, str]) -> CustomCollector:
    return CustomCollector(config)


def _load_settings(path: Path) -> CustomSettings:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read custom source config {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid custom source YAML config {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"custom source config must be a YAML mapping: {path}")
    allowed = {
        "version",
        "timeout_seconds",
        "analysis_priority",
        "default_title_terms",
        "default_exclude_title_terms",
        "sources",
    }
    unknown = sorted(set(loaded) - allowed)
    if unknown:
        raise ValueError(f"unknown custom source config fields: {', '.join(unknown)}")
    if loaded.get("version", 1) != 1:
        raise ValueError("unsupported custom source config version")
    default_terms = tuple(_string_list(loaded.get("default_title_terms")))
    default_excludes = tuple(_string_list(loaded.get("default_exclude_title_terms")))
    sources = tuple(_load_source(item, default_terms, default_excludes) for item in _mapping_list(loaded.get("sources"), "sources"))
    if not sources:
        raise ValueError("custom source registry is empty; edit sources/custom/config.yaml")
    return CustomSettings(
        sources=sources,
        timeout_seconds=_positive_float(loaded.get("timeout_seconds", 30), "timeout_seconds"),
        analysis_priority=_priority(loaded.get("analysis_priority", 100)),
    )


def _load_source(
    payload: Mapping[str, Any],
    default_terms: tuple[str, ...],
    default_excludes: tuple[str, ...],
) -> CustomSource:
    allowed = {
        "name",
        "enabled",
        "company",
        "board_url",
        "company_url",
        "source_type",
        "ats",
        "remote",
        "location",
        "notes",
        "title_terms",
        "heading_title_terms",
        "exclude_title_terms",
        "location_terms",
        "exclude_location_terms",
        "extract_headings",
        "allowed_job_hosts",
        "seed_jobs",
        "max_detail_pages",
    }
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError(f"unknown custom source fields for {payload.get('name')!r}: {', '.join(unknown)}")
    name = _required_string(payload.get("name"), "source name")
    max_detail_pages = payload.get("max_detail_pages")
    if max_detail_pages is not None and (isinstance(max_detail_pages, bool) or not isinstance(max_detail_pages, int) or not 1 <= max_detail_pages <= 100):
        raise ValueError(f"{name} max_detail_pages must be an integer from 1 to 100")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"{name} enabled must be true or false")
    company = _required_string(payload.get("company"), f"{name} company")
    board_url = _required_url(payload.get("board_url"), f"{name} board_url")
    terms = tuple(_string_list(payload.get("title_terms"))) or default_terms
    heading_terms = tuple(_string_list(payload.get("heading_title_terms")))
    excludes = default_excludes + tuple(_string_list(payload.get("exclude_title_terms")))
    location_terms = tuple(_string_list(payload.get("location_terms")))
    excluded_location_terms = tuple(_string_list(payload.get("exclude_location_terms")))
    extract_headings = payload.get("extract_headings", False)
    if not isinstance(extract_headings, bool):
        raise ValueError(f"{name} extract_headings must be true or false")
    if extract_headings and not heading_terms:
        raise ValueError(f"{name} heading_title_terms are required when extract_headings is true")
    allowed_hosts = _hostname_list(payload.get("allowed_job_hosts"), f"{name} allowed_job_hosts")
    if _hostname(board_url) in allowed_hosts:
        raise ValueError(f"{name} allowed_job_hosts must not repeat the board host")
    seeds = tuple(
        SeedJob(
            title=_required_string(item.get("title"), f"{name} seed job title"),
            url=_required_url(item.get("url"), f"{name} seed job url"),
            description_start=_clean_string(item.get("description_start")),
            description_end=_clean_string(item.get("description_end")),
        )
        for item in _mapping_list(payload.get("seed_jobs", []), f"{name} seed_jobs")
    )
    if any(seed.description_end and not seed.description_start for seed in seeds):
        raise ValueError(f"{name} seed description_end requires description_start")
    remote = payload.get("remote")
    if remote is not None and not isinstance(remote, bool):
        raise ValueError(f"{name} remote must be true, false, or null")
    return CustomSource(
        name=name,
        enabled=enabled,
        company=company,
        board_url=board_url,
        company_url=_optional_url(payload.get("company_url"), f"{name} company_url"),
        source_type=_clean_string(payload.get("source_type")),
        ats=_clean_string(payload.get("ats")),
        remote=remote,
        location=_clean_string(payload.get("location")),
        notes=_clean_string(payload.get("notes")),
        title_terms=terms,
        heading_title_terms=heading_terms,
        exclude_title_terms=excludes,
        location_terms=location_terms,
        exclude_location_terms=excluded_location_terms,
        extract_headings=extract_headings,
        allowed_job_hosts=allowed_hosts,
        seed_jobs=seeds,
        max_detail_pages=max_detail_pages,
    )


def _collect_json_ld_jobs(raw: str, jobs: list[dict[str, Any]]) -> None:
    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        return
    for item in _json_ld_items(loaded):
        item_type = item.get("@type")
        types = item_type if isinstance(item_type, list) else [item_type]
        if any(str(value).casefold() == "jobposting" for value in types):
            jobs.append(item)


def _json_ld_items(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        graph = value.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                yield from _json_ld_items(item)
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _json_ld_items(item)


def _looks_like_job_link(source: CustomSource, label: str, url: str) -> bool:
    if not _allowed_job_host(source, url):
        return False
    searchable = f"{label} {url}".casefold()
    if any(term.casefold() in searchable for term in source.exclude_title_terms):
        return False
    return any(term.casefold() in searchable for term in source.title_terms)


def _title_allowed(source: CustomSource, title: str) -> bool:
    return _terms_allowed(source, title, source.title_terms)


def _heading_title_allowed(source: CustomSource, title: str) -> bool:
    return _terms_allowed(source, title, source.heading_title_terms)


def _terms_allowed(source: CustomSource, title: str, terms: tuple[str, ...]) -> bool:
    searchable = title.casefold()
    if any(term.casefold() in searchable for term in source.exclude_title_terms):
        return False
    return any(term.casefold() in searchable for term in terms)


def _location_allowed(
    source: CustomSource,
    title: str,
    description: str,
    location: str | None,
) -> bool:
    if not source.location_terms and not source.exclude_location_terms:
        return True
    searchable = "\n".join(part for part in (title, description, location or "") if part).casefold()
    if any(term.casefold() in searchable for term in source.exclude_location_terms):
        return False
    return not source.location_terms or any(
        term.casefold() in searchable for term in source.location_terms
    )


def _best_title(
    label: str,
    page_title: str | None,
    description: str,
    source: CustomSource,
    url: str,
) -> str:
    body_title = _title_from_description(description, source)
    if body_title:
        return body_title
    label = re.sub(r"\s+", " ", label).strip(" -|")
    if _usable_title(label, source):
        return label
    page_title = re.sub(r"\s+", " ", page_title or "").strip(" -|")
    if _usable_title(page_title, source):
        return page_title
    return _title_from_url(url) or "Open role"


def _title_from_description(description: str, source: CustomSource) -> str | None:
    for raw_line in description.splitlines()[:30]:
        line = _clean_title_line(raw_line)
        if _usable_title(line, source):
            return line
    return None


def _clean_title_line(value: str) -> str:
    line = re.sub(r"^[#>*\-\s]+", "", value)
    line = re.sub(r"\s+", " ", line).strip(" -|")
    line = re.sub(r"(?i)^opening for\s+", "", line).strip()
    if "|" in line:
        line = line.split("|", 1)[0].strip()
    return line


def _usable_title(value: str, source: CustomSource) -> bool:
    if not value:
        return False
    generic = {"apply", "apply now", "jobs", "offices", "read more", "view position"}
    normalized = value.casefold().strip(" .!:-")
    if normalized in generic:
        return False
    if len(value) > 100 or len(value.split()) > 14:
        return False
    return _title_allowed(source, value)


def _title_from_url(url: str) -> str | None:
    slug = urlsplit(url).path.rstrip("/").split("/")[-1]
    slug = re.sub(r"[-_]\d+$", "", slug)
    slug = re.sub(r"[-_]+", " ", slug).strip()
    return slug.title() if slug else None


def _metadata(source: CustomSource) -> dict[str, Any]:
    metadata: dict[str, Any] = {"source_name": source.name, "board_url": source.board_url}
    for key, value in (
        ("source_type", source.source_type),
        ("ats", source.ats),
        ("remote_policy_note", source.notes),
    ):
        if value:
            metadata[key] = value
    if source.location_terms:
        metadata["eligible_location_terms"] = list(source.location_terms)
    if source.exclude_location_terms:
        metadata["excluded_location_terms"] = list(source.exclude_location_terms)
    return metadata


def _job_url(payload: Mapping[str, Any]) -> str | None:
    for key in ("url", "sameAs"):
        value = _clean_string(payload.get(key))
        if value:
            return value
    identifier = payload.get("identifier")
    if isinstance(identifier, Mapping):
        return _clean_string(identifier.get("url"))
    return None


def _json_ld_company(payload: Mapping[str, Any]) -> str | None:
    organization = payload.get("hiringOrganization")
    if isinstance(organization, Mapping):
        return _clean_string(organization.get("name"))
    return None


def _json_ld_location(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("jobLocation")
    locations = value if isinstance(value, list) else [value]
    parts: list[str] = []
    for item in locations:
        if isinstance(item, Mapping):
            address = item.get("address")
            if isinstance(address, Mapping):
                locality = _clean_string(address.get("addressLocality"))
                region = _clean_string(address.get("addressRegion"))
                country = _clean_string(address.get("addressCountry"))
                parts.extend(part for part in (locality, region, country) if part)
    return ", ".join(dict.fromkeys(parts)) or None


def _job_identity(url: str) -> str:
    digest = hashlib.sha256(_canonicalize_url(url).encode("utf-8")).hexdigest()
    return f"url-sha256:{digest}"


def _inline_job_identity(board_url: str, title: str) -> str:
    identity = f"{_canonicalize_url(board_url)}\n{_normalized_title(title)}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"inline-sha256:{digest}"


def _normalized_title(title: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", title).casefold()).strip()


def _canonicalize_url(url: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit(
        (
            parsed.scheme.casefold(),
            parsed.netloc.casefold(),
            parsed.path.rstrip("/") or "/",
            parsed.query,
            "",
        )
    )


def _allowed_job_host(source: CustomSource, candidate_url: str) -> bool:
    candidate = urlsplit(candidate_url)
    if candidate.scheme not in {"http", "https"}:
        return False
    host = _hostname(candidate_url)
    return host == _hostname(source.board_url) or host in source.allowed_job_hosts


def _hostname(url: str) -> str:
    return (urlsplit(url).hostname or "").casefold().rstrip(".")


def _response_charset(response: Any) -> str | None:
    headers = getattr(response, "headers", None)
    if headers is not None:
        get_content_charset = getattr(headers, "get_content_charset", None)
        if callable(get_content_charset):
            return get_content_charset()
    return None


def _mapping_list(value: Any, name: str) -> list[Mapping[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    if not all(isinstance(item, Mapping) for item in value):
        raise ValueError(f"{name} entries must be mappings")
    return value


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("expected a list of strings")
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _hostname_list(value: Any, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list of hostnames")
    hosts: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{name} must contain only hostnames")
        host = item.strip().casefold().rstrip(".")
        if not host or not _HOSTNAME_RE.fullmatch(host):
            raise ValueError(f"{name} contains an invalid hostname: {item!r}")
        if host in hosts:
            raise ValueError(f"{name} contains duplicate hostname: {host}")
        hosts.append(host)
    return tuple(hosts)


def _required_string(value: Any, name: str) -> str:
    result = _clean_string(value)
    if not result:
        raise ValueError(f"{name} is required")
    return result


def _clean_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    result = re.sub(r"\s+", " ", value).strip()
    return result or None


def _required_url(value: Any, name: str) -> str:
    result = _optional_url(value, name)
    if not result:
        raise ValueError(f"{name} is required")
    return result


def _optional_url(value: Any, name: str) -> str | None:
    result = _clean_string(value)
    if not result:
        return None
    parsed = urlsplit(result)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} must be an absolute HTTP(S) URL")
    return result


def _positive_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if result <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return result


def _priority(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("analysis_priority must be an integer from 0 to 100")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("analysis_priority must be an integer from 0 to 100") from exc
    if not 0 <= result <= 100:
        raise ValueError("analysis_priority must be an integer from 0 to 100")
    return result
