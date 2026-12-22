"""Append-audited evidence ledger with quote verification and report sign-off.

Stores one JSON record per run under ``<root>/evidence_ledgers/<run_id>.json``
with atomic replacement (``.tmp`` -> ``replace``). Every recorded fact must quote
text verified against the registered page text, confidential documents are
quarantined deterministically in code, and final reports cannot pass while
citations are unverified or evidence requests remain open.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable


MAX_FACTS_PER_ITEM = 3
MAX_CITATIONS_PER_FINDING = 3
MAX_REPORT_REFUSALS = 3
MIN_QUOTE_CHARS = 8
INTEGRITY_VERDICTS = ("consistent", "inconsistent", "unclear", "missing")
FINDING_STATUSES = ("proven", "not_proven", "escalated")

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ITEM_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_DOC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_SPACE_RE = re.compile(r"\s+")
_PUNCT_MAP = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00a0": " ",
})
_TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".html", ".htm", ".log", ".xml", ".yaml", ".yml"}


class EvidenceError(ValueError):
    """Validation or policy refusal whose message is safe to show the model."""


class FactLimitError(EvidenceError):
    """Raised when an item already holds MAX_FACTS_PER_ITEM verified facts."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_text(text: str) -> str:
    """Normalize typography and whitespace for deterministic quote checks."""
    return _SPACE_RE.sub(" ", str(text or "").translate(_PUNCT_MAP)).strip().lower()


def quote_on_page(quote: str, page_text: str) -> bool:
    """Return True when quote (min 8 normalized chars) appears on page_text."""
    q = normalize_text(quote)
    return len(q) >= MIN_QUOTE_CHARS and q in normalize_text(page_text)


def _parse_json_maybe(value: Any, name: str) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError as exc:
        raise EvidenceError(
            f"{name} arrived as a string that is not valid JSON ({exc}); send a JSON array or object."
        ) from None


def _normalize_report_payload(report: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise EvidenceError("report must be an object with conclusion, findings, and gaps.")
    findings = _parse_json_maybe(report.get("findings"), "findings")
    if findings is None:
        findings = []
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise EvidenceError("findings must be an array of objects with item, status, summary, and citations.")
    cleaned_findings: list[dict[str, Any]] = []
    for raw in findings:
        item = dict(raw)
        if isinstance(item.get("citations"), str):
            item["citations"] = _parse_json_maybe(item["citations"], "citations")
        cleaned_findings.append(item)
    gaps = report.get("gaps", "")
    if isinstance(gaps, list):
        gaps = "\n".join(str(g) for g in gaps)
    return {
        "conclusion": str(report.get("conclusion", "") or ""),
        "findings": cleaned_findings,
        "gaps": "" if gaps is None else str(gaps),
    }


def _extract_pages_from_file(root: Path, rel_path: str) -> tuple[list[dict[str, Any]], str]:
    target = (root / rel_path).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        raise EvidenceError("Document path must stay inside the workspace.") from None
    if not target.is_file():
        raise EvidenceError(f"Document not found: {rel_path}")
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    suffix = target.suffix.lower()
    if suffix == ".pdf":
        from io import BytesIO
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise EvidenceError("Encrypted PDFs are not supported.")
        if len(reader.pages) > 200:
            raise EvidenceError("PDF exceeds the 200-page ledger limit.")
        pages = [{"page": idx, "text": (page.extract_text() or "")} for idx, page in enumerate(reader.pages, start=1)]
        return pages, digest
    if suffix == ".docx":
        from tools.data_analysis import WorkspaceDataTools
        from tools.filesystem import AraniFilesystem

        rel_inside = str(target.relative_to(root.resolve())).replace("\\", "/")
        extracted = WorkspaceDataTools(AraniFilesystem(root)).extract_docx_text(rel_inside)
        return [{"page": 1, "text": str(extracted.get("text", ""))}], digest
    if suffix in _TEXT_SUFFIXES:
        return [{"page": 1, "text": raw.decode("utf-8", errors="replace")}], digest
    raise EvidenceError(f"Unsupported document type for ledger extraction: {suffix or 'unknown'}")


class EvidenceLedger:
    """Persistent, append-audited evidence ledger for one investigation or audit run."""

    def __init__(self, root: Path | str, run_id: str) -> None:
        clean_id = str(run_id or "").strip()
        if not _RUN_ID_RE.match(clean_id):
            raise EvidenceError(f"Invalid run_id {run_id!r}; use alphanumeric, '.', '_', or '-' (max 64 chars).")
        self.root = Path(root).resolve()
        self.run_id = clean_id
        self.path = self.root / "evidence_ledgers" / f"{clean_id}.json"
        if self.path.is_file():
            self.data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.data = {
                "run_id": clean_id,
                "created": _now(),
                "documents": {},
                "read_ids": [],
                "checklist": {},
                "checklist_checks": [],
                "report_checks": [],
                "facts": [],
                "rejected_facts": [],
                "flags": [],
                "integrity_checks": [],
                "requests": [],
                "report": None,
                "audit": [],
            }
            self._save("created", "runtime", {})

    def _save(self, action: str, actor: str, detail: dict[str, Any]) -> None:
        self.data["audit"].append({"at": _now(), "actor": actor, "action": action, "detail": detail})
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def _validate_doc_id(self, document_id: str) -> str:
        clean = str(document_id or "").strip()
        if not _DOC_ID_RE.match(clean):
            raise EvidenceError(f"Invalid document_id {document_id!r}.")
        return clean

    def _item(self, item: str) -> dict[str, Any]:
        if not self.data["checklist"]:
            raise EvidenceError("No checklist exists yet; call set_checklist first.")
        if item not in self.data["checklist"]:
            valid = ", ".join(self.data["checklist"])
            raise EvidenceError(f"Unknown checklist item {item!r}; valid items: {valid}")
        return self.data["checklist"][item]

    def is_confidential(self, document_id: str) -> bool:
        return any(
            flag.get("document_id") == document_id and flag.get("kind") == "confidential"
            for flag in self.data["flags"]
        )

    # ---- documents ----
    def register_document(
        self,
        document_id: str,
        *,
        path: str = "",
        pages: list[Any] | None = None,
        mark_read: bool = True,
    ) -> dict[str, Any]:
        doc_id = self._validate_doc_id(document_id)
        if self.is_confidential(doc_id):
            raise EvidenceError(f"{doc_id} is flagged as confidential and cannot be read or re-registered.")
        if path:
            normalized_pages, digest = _extract_pages_from_file(self.root, path)
            source = path
        elif pages is not None:
            if not isinstance(pages, list) or not pages:
                raise EvidenceError("pages must be a non-empty list of strings or {page, text} objects.")
            normalized_pages = []
            for idx, entry in enumerate(pages, start=1):
                if isinstance(entry, str):
                    normalized_pages.append({"page": idx, "text": entry})
                elif isinstance(entry, dict) and "text" in entry:
                    normalized_pages.append({"page": int(entry.get("page", idx)), "text": str(entry["text"])})
                else:
                    raise EvidenceError("Each page entry must be a string or an object with 'page' and 'text'.")
            digest = hashlib.sha256(
                json.dumps(normalized_pages, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            source = "inline"
        else:
            raise EvidenceError("Provide either 'path' (workspace file) or 'pages' text.")

        record = {
            "id": doc_id,
            "source": source,
            "sha256": digest,
            "page_count": len(normalized_pages),
            "pages": normalized_pages,
            "registered_at": _now(),
        }
        self.data["documents"][doc_id] = record
        if mark_read and doc_id not in self.data["read_ids"]:
            self.data["read_ids"].append(doc_id)
        self._save("document_registered", "agent", {"document_id": doc_id, "pages": len(normalized_pages), "sha256": digest[:12]})
        return {k: v for k, v in record.items() if k != "pages"}

    def list_documents(self) -> list[dict[str, Any]]:
        read = set(self.data["read_ids"])
        return [
            {
                "id": doc_id,
                "source": doc["source"],
                "page_count": doc["page_count"],
                "sha256": doc["sha256"],
                "read": doc_id in read,
                "confidential": self.is_confidential(doc_id),
            }
            for doc_id, doc in sorted(self.data["documents"].items())
        ]

    def mark_read(self, document_ids: list[str]) -> list[str]:
        read = self.data.setdefault("read_ids", [])
        added: list[str] = []
        for raw in document_ids:
            doc_id = self._validate_doc_id(raw)
            if self.is_confidential(doc_id):
                raise EvidenceError(f"{doc_id} is flagged as confidential and cannot be read.")
            if doc_id not in self.data["documents"]:
                raise EvidenceError(f"Document {doc_id!r} is not registered in this ledger.")
            if doc_id not in read:
                read.append(doc_id)
                added.append(doc_id)
        if added:
            self._save("documents_read", "agent", {"documents": added})
        return added

    def page_text(self, document_id: str, page: int) -> str:
        doc = self.data["documents"].get(document_id)
        if doc is None:
            raise EvidenceError(f"Document {document_id!r} is not registered; call register_document first.")
        for entry in doc["pages"]:
            if int(entry["page"]) == int(page):
                return str(entry["text"])
        return ""

    # ---- checklist ----
    def parse_checklist(self, items: Any) -> dict[str, dict[str, Any]]:
        items = _parse_json_maybe(items, "items")
        if not isinstance(items, list) or not items:
            raise EvidenceError("Checklist needs at least one item.")
        new: dict[str, dict[str, Any]] = {}
        for raw in items:
            if not isinstance(raw, dict):
                raise EvidenceError("Each checklist item must be an object.")
            item_id = str(raw.get("id", "")).strip()
            if not _ITEM_ID_RE.match(item_id):
                raise EvidenceError(f"Item id {item_id!r} must be snake_case (e.g. sla_breach).")
            if item_id in new:
                raise EvidenceError(f"Duplicate checklist item {item_id!r}.")
            question = str(raw.get("question", "")).strip()
            evidence = str(raw.get("evidence_needed", "")).strip()
            if not question:
                raise EvidenceError(f"{item_id}: question is empty.")
            if not evidence:
                raise EvidenceError(f"{item_id}: specify what evidence settles it (evidence_needed).")
            old = self.data["checklist"].get(item_id, {})
            new[item_id] = {
                "question": question,
                "evidence_needed": evidence,
                "needs_integrity_check": bool(raw.get("needs_integrity_check")),
                "status": old.get("status", "open"),
                "facts": list(old.get("facts", [])),
                "request": old.get("request"),
            }
        dropped = [
            key
            for key, entry in self.data["checklist"].items()
            if key not in new and (entry["facts"] or entry["request"])
        ]
        if dropped:
            raise EvidenceError(f"Keep items that already have facts or requests: {', '.join(dropped)}")
        return new

    def set_checklist(self, items: Any) -> dict[str, dict[str, Any]]:
        new = self.parse_checklist(items)
        checks = self.data.get("checklist_checks", [])
        first_draft = set(checks[0]["draft"]) if checks and not checks[0]["passed"] else None
        for item_id, entry in new.items():
            entry["added_after_check"] = first_draft is not None and item_id not in first_draft
        self.data["checklist"] = new
        self._save("checklist_set", "agent", {"items": list(new)})
        return new

    # ---- facts, quarantine, integrity checks ----
    def record_fact(self, item: str, document_id: str, page: int, quote: str, claim: str) -> dict[str, Any]:
        entry = self._item(item)
        if len(entry["facts"]) >= MAX_FACTS_PER_ITEM:
            raise FactLimitError(
                f"{item} already has {MAX_FACTS_PER_ITEM} facts, the maximum per item. "
                + self.progress()["summary"]
            )
        try:
            page_num = int(page)
            if page_num < 1:
                raise EvidenceError("page must be >= 1.")
            if not str(claim or "").strip():
                raise EvidenceError("claim must be non-empty.")
            doc_id = self._validate_doc_id(document_id)
            if self.is_confidential(doc_id):
                raise EvidenceError(f"{doc_id} is flagged as confidential and can never be cited.")
            text = self.page_text(doc_id, page_num)
            if not quote_on_page(quote, text):
                raise EvidenceError(
                    f"Quote not found on {doc_id} page {page_num}; copy exact text (>= {MIN_QUOTE_CHARS} chars)."
                )
        except (EvidenceError, TypeError, ValueError) as exc:
            self.data["rejected_facts"].append({
                "item": item,
                "document_id": document_id,
                "page": page,
                "quote": quote,
                "reason": str(exc),
                "at": _now(),
            })
            self._save("fact_rejected", "agent", {"item": item, "document_id": document_id, "reason": str(exc)})
            raise EvidenceError(str(exc)) from None

        next_idx = len(self.data["facts"]) + len(self.data.get("_withdrawn_ids", [])) + 1
        fact = {
            "id": f"F{next_idx}",
            "item": item,
            "document_id": doc_id,
            "page": page_num,
            "quote": str(quote),
            "claim": str(claim).strip(),
            "at": _now(),
        }
        self.data["facts"].append(fact)
        entry["facts"].append(fact["id"])
        entry["status"] = "proven"
        self._save("fact_recorded", "agent", {"fact": fact["id"], "item": item, "document_id": doc_id, "page": page_num})
        return {**fact, "progress": self.progress()}

    def flag_confidential(self, document_id: str, reason: str) -> dict[str, Any]:
        doc_id = self._validate_doc_id(document_id)
        for existing in self.data["flags"]:
            if existing["document_id"] == doc_id and existing["kind"] == "confidential":
                return existing
        flag = {
            "kind": "confidential",
            "document_id": doc_id,
            "reason": str(reason or "").strip() or "flagged confidential",
            "review": "pending",
            "at": _now(),
        }
        self.data["flags"].append(flag)
        withdrawn = [f["id"] for f in self.data["facts"] if f["document_id"] == doc_id]
        if withdrawn:
            self.data.setdefault("_withdrawn_ids", []).extend(withdrawn)
        self.data["facts"] = [f for f in self.data["facts"] if f["document_id"] != doc_id]
        self.data["read_ids"] = [d for d in self.data["read_ids"] if d != doc_id]
        for entry in self.data["checklist"].values():
            entry["facts"] = [fid for fid in entry["facts"] if fid not in withdrawn]
            if entry["status"] == "proven" and not entry["facts"]:
                entry["status"] = "open"
        self._save("document_flagged", "agent", {"document_id": doc_id, "withdrawn_facts": withdrawn})
        return flag

    def record_integrity_check(
        self,
        document_id: str,
        page: int,
        subject: str,
        verdict: str,
        reason: str = "",
        reference_document_id: str = "",
        reference_page: int = 0,
    ) -> dict[str, Any]:
        doc_id = self._validate_doc_id(document_id)
        page_num = int(page)
        norm_verdict = str(verdict or "").strip().lower()
        if norm_verdict not in INTEGRITY_VERDICTS:
            raise EvidenceError(f"verdict must be one of: {', '.join(INTEGRITY_VERDICTS)}")
        if doc_id not in self.data["documents"]:
            raise EvidenceError(f"Document {doc_id!r} is not registered.")
        if reference_document_id:
            ref_id = self._validate_doc_id(reference_document_id)
            ref_page = int(reference_page or 1)
            if (ref_id, ref_page) == (doc_id, page_num):
                raise EvidenceError("Reference must be a different document or page.")
        else:
            ref_id, ref_page = "", 0
        record = {
            "document_id": doc_id,
            "page": page_num,
            "subject": str(subject or "").strip(),
            "verdict": norm_verdict,
            "reason": str(reason or "").strip(),
            "reference": {"document_id": ref_id, "page": ref_page} if ref_id else None,
            "at": _now(),
        }
        self.data["integrity_checks"].append(record)
        if norm_verdict != "consistent":
            self.data["flags"].append({
                "kind": "integrity",
                "document_id": doc_id,
                "reason": f"{norm_verdict}: {record['reason']}",
                "review": "pending",
                "at": _now(),
            })
        self._save("integrity_checked", "agent", {"document_id": doc_id, "verdict": norm_verdict})
        return record

    # ---- escalation & human review ----
    def verify_evidence_request(self, item: str) -> dict[str, Any]:
        entry = self.data["checklist"].get(item)
        if entry is None:
            return {"passed": False, "feedback": f"Unknown checklist item {item!r}."}
        if entry["status"] == "proven":
            return {"passed": False, "feedback": f"{item} is already proven; do not escalate it."}
        read = set(self.data.get("read_ids", []))
        unread = [
            doc_id for doc_id in sorted(self.data["documents"])
            if doc_id not in read and not self.is_confidential(doc_id)
        ]
        if unread:
            return {
                "passed": False,
                "feedback": f"Read every non-confidential document before escalating; unread: {', '.join(unread)}",
            }
        return {"passed": True, "feedback": ""}

    def request_evidence(self, item: str, need: str, rule: str = "missing_evidence") -> dict[str, Any]:
        entry = self._item(item)
        if not str(need or "").strip():
            raise EvidenceError("need must specify exactly what evidence is missing.")
        if rule == "missing_evidence":
            gate = self.verify_evidence_request(item)
            if not gate["passed"]:
                raise EvidenceError(gate["feedback"])
        request = {
            "id": f"R{len(self.data['requests']) + 1}",
            "item": item,
            "rule": rule,
            "need": str(need).strip(),
            "visible_ids": sorted(self.data["documents"]),
            "evidence_so_far": list(self.data["facts"]),
            "status": "open",
            "response": None,
            "at": _now(),
        }
        self.data["requests"].append(request)
        entry["request"] = request["id"]
        if entry["status"] == "open":
            entry["status"] = "escalated"
        self._save("request_opened", "agent", {"request": request["id"], "item": item, "rule": rule})
        return request

    def open_requests(self) -> list[dict[str, Any]]:
        return [r for r in self.data["requests"] if r["status"] == "open"]

    def answer_request(self, request_id: str, response: str) -> dict[str, Any]:
        for req in self.data["requests"]:
            if req["id"] == request_id:
                req["status"] = "answered"
                req["response"] = str(response or "").strip()
                req["answered"] = _now()
                self._save("request_answered", "human", {"request": request_id})
                return req
        raise EvidenceError(f"No request {request_id!r}.")

    # ---- verification ----
    def report_refusals(self) -> int:
        return sum(1 for c in self.data.get("report_checks", []) if not c["passed"])

    def verify_report_rules(self, report: dict[str, Any]) -> dict[str, Any]:
        payload = _normalize_report_payload(report)
        problems: list[str] = []
        checklist = self.data["checklist"]
        if not checklist:
            return {"passed": False, "feedback": ["No checklist exists; call set_checklist first."]}

        facts_by_key = {
            (f["document_id"], int(f["page"]), normalize_text(f["quote"])): f
            for f in self.data["facts"]
        }
        facts_by_item: dict[str, list[dict[str, Any]]] = {}
        for f in self.data["facts"]:
            facts_by_item.setdefault(f["item"], []).append(f)

        seen_items: set[str] = set()
        for finding in payload["findings"]:
            item = str(finding.get("item", "")).strip()
            status = str(finding.get("status", "")).strip()
            citations = finding.get("citations") or []
            if item not in checklist:
                problems.append(f"Finding references unknown checklist item {item!r}.")
                continue
            if item in seen_items:
                problems.append(f"Duplicate finding for checklist item {item!r}.")
                continue
            seen_items.add(item)
            if status not in FINDING_STATUSES:
                problems.append(f"{item}: invalid status {status!r}; expected one of {', '.join(FINDING_STATUSES)}.")
            if not isinstance(citations, list):
                problems.append(f"{item}: citations must be a list.")
                citations = []
            if len(citations) > MAX_CITATIONS_PER_FINDING:
                problems.append(f"{item}: cites {len(citations)} facts; maximum is {MAX_CITATIONS_PER_FINDING}.")
            if status == "proven":
                if not facts_by_item.get(item):
                    problems.append(f"{item}: marked proven without any recorded fact.")
                if not citations:
                    problems.append(f"{item}: marked proven without citing a recorded fact.")
            if status == "escalated" and not checklist[item].get("request"):
                problems.append(f"{item}: marked escalated without an opened evidence request.")

            cited_docs: set[str] = set()
            for cit in citations:
                if not isinstance(cit, dict):
                    problems.append(f"{item}: citation must be an object with document_id, page, and quote.")
                    continue
                doc_id = str(cit.get("document_id", "")).strip()
                try:
                    page_num = int(cit.get("page") or 0)
                except (TypeError, ValueError):
                    page_num = 0
                quote = str(cit.get("quote", ""))
                if self.is_confidential(doc_id):
                    problems.append(f"{item}: cites confidential document {doc_id}.")
                    continue
                key = (doc_id, page_num, normalize_text(quote))
                if key not in facts_by_key:
                    problems.append(
                        f"{item}: citation ({doc_id} p.{page_num}) does not match any recorded quote-checked fact."
                    )
                    continue
                cited_docs.add(doc_id)

            if status == "proven" and checklist[item].get("needs_integrity_check"):
                has_consistent = any(
                    chk.get("document_id") in cited_docs and chk.get("verdict") == "consistent"
                    for chk in self.data["integrity_checks"]
                )
                if not has_consistent:
                    problems.append(
                        f"{item}: requires a 'consistent' integrity check on a cited document before marking proven."
                    )

        for item_id in checklist:
            if item_id not in seen_items:
                problems.append(f"Checklist item {item_id!r} is missing from report findings.")
        for req in self.open_requests():
            problems.append(f"Evidence request {req['id']} for {req['item']} is still open.")

        return {"passed": not problems, "feedback": problems}

    def file_report(
        self,
        report: dict[str, Any],
        *,
        verify: bool = True,
        llm_call: Callable[[str], str] | None = None,
    ) -> dict[str, Any]:
        payload = _normalize_report_payload(report)
        if not verify:
            record = {**payload, "status": "unverified", "filed": _now(), "review": None}
            self.data["report"] = record
            self._save("report_filed", "agent", {"status": "unverified"})
            return {"filed": True, "status": "unverified", "report": record}

        check_name = "rules"
        result = self.verify_report_rules(payload)
        if result["passed"] and llm_call is not None:
            self.data.setdefault("report_checks", []).append({
                "check": "rules", "passed": True, "problems": [], "at": _now(),
            })
            self._save("report_checked", "verification", {"check": "rules", "passed": True})
            check_name = "claims"
            result = verify_claims_against_quotes(payload, llm_call)

        problems = [] if result["passed"] else [str(p) for p in (result.get("feedback") or ["refused"])]
        self.data.setdefault("report_checks", []).append({
            "check": check_name, "passed": not problems, "problems": problems, "at": _now(),
        })
        self._save("report_checked", "verification", {"check": check_name, "passed": not problems})
        if problems:
            if self.report_refusals() >= MAX_REPORT_REFUSALS:
                target_item = next(
                    (k for k, v in self.data["checklist"].items() if v["status"] == "open"),
                    next(iter(self.data["checklist"]), ""),
                )
                if target_item:
                    req = self.request_evidence(
                        target_item,
                        f"Report refused {self.report_refusals()} times. Last problems: " + "; ".join(problems),
                        rule="report_refused",
                    )
                    return {"filed": False, "escalated": True, "request": req["id"], "problems": problems}
            return {"filed": False, "check": check_name, "problems": problems}

        record = {**payload, "status": "awaiting_signoff", "filed": _now(), "review": None}
        self.data["report"] = record
        self._save("report_filed", "agent", {"status": "awaiting_signoff"})
        return {"filed": True, "status": "awaiting_signoff", "report": record}

    def review_report(self, approve: bool, notes: str = "", flag_decisions: dict[str, str] | None = None) -> dict[str, Any]:
        report = self.data.get("report")
        if not report:
            raise EvidenceError("No report has been filed.")
        status = "approved" if approve else "rejected"
        report["review"] = {"decision": status, "notes": str(notes or "").strip(), "at": _now()}
        report["status"] = status
        decisions = flag_decisions or {}
        for flag in self.data["flags"]:
            flag["review"] = decisions.get(flag["document_id"], "confirmed" if approve else flag["review"])
        self._save("report_reviewed", "human", {"decision": status})
        return report

    # ---- reads ----
    def progress(self) -> dict[str, Any]:
        checklist = self.data["checklist"]
        by_status = {
            status: [k for k, v in checklist.items() if v["status"] == status]
            for status in ("proven", "escalated", "open")
        }
        done = len(by_status["proven"]) + len(by_status["escalated"])
        if by_status["open"]:
            next_step = f"Open: {', '.join(by_status['open'])}. Record at least one verified fact or escalate each open item."
        else:
            next_step = f"All items proven or escalated: verify and file the report (max {MAX_FACTS_PER_ITEM} facts per item)."
        return {
            "proven": len(by_status["proven"]),
            "escalated": len(by_status["escalated"]),
            "open": by_status["open"],
            "total": len(checklist),
            "summary": f"{done} of {len(checklist)} items proven or escalated. {next_step}",
        }

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "checklist": {
                k: {"status": v["status"], "facts": len(v["facts"]), "request": v["request"]}
                for k, v in self.data["checklist"].items()
            },
            "documents": len(self.data["documents"]),
            "facts": len(self.data["facts"]),
            "rejected_facts": len(self.data["rejected_facts"]),
            "flags": [{"kind": f["kind"], "document_id": f["document_id"], "review": f["review"]} for f in self.data["flags"]],
            "open_requests": [r["id"] for r in self.open_requests()],
            "report_status": (self.data.get("report") or {}).get("status"),
            "report_refusals": self.report_refusals(),
        }


def verify_claims_against_quotes(report: dict[str, Any], llm_call: Callable[[str], str]) -> dict[str, Any]:
    """Check via llm_call whether each finding claim stays strictly within its cited quotes."""
    payload = _normalize_report_payload(report)
    packet = [
        {
            "item": f.get("item", ""),
            "status": f.get("status", ""),
            "summary": f.get("summary", ""),
            "quotes": [str(c.get("quote", "")) for c in (f.get("citations") or []) if isinstance(c, dict)],
        }
        for f in payload["findings"]
    ]
    prompt = (
        "Check whether each finding summary is strictly supported by its own cited quotes. "
        "Flag any claim that goes beyond or contradicts its quotes. "
        'Return only JSON: {"unsupported": [{"item": "...", "reason": "..."}]}.\n\n'
        + json.dumps(packet, ensure_ascii=False, indent=2)
    )
    try:
        raw = llm_call(prompt)
        parsed = json.loads(raw)
        unsupported = parsed.get("unsupported")
        if not isinstance(unsupported, list):
            raise ValueError("'unsupported' must be a list")
    except Exception as exc:
        return {"passed": False, "feedback": [f"Claim verification output invalid: {exc}"]}
    problems = [
        f"{row.get('item', 'unknown')}: {row.get('reason', 'claim not supported by cited quotes')}"
        for row in unsupported
        if isinstance(row, dict)
    ]
    return {"passed": not problems, "feedback": problems}


def verify_checklist_coverage(
    items: list[dict[str, Any]],
    reference_items: list[str],
    llm_call: Callable[[str], str],
    *,
    min_score: float = 0.8,
) -> dict[str, Any]:
    """Score draft checklist coverage against hidden criteria without leaking reference text."""
    if not reference_items:
        return {"passed": True, "score": None, "feedback": ""}
    draft_summary = [
        {"id": i.get("id", ""), "question": i.get("question", ""), "evidence_needed": i.get("evidence_needed", "")}
        for i in items
        if isinstance(i, dict)
    ]
    prompt = (
        "Evaluate whether the draft checklist covers each required criterion. "
        "Do NOT copy, quote, or count the required criteria in feedback; give only brief area-level guidance for gaps. "
        'Return only JSON: {"covered": [true, false, ...], "feedback": "..."}.\n\n'
        f"Criteria:\n{json.dumps(reference_items, ensure_ascii=False)}\n\n"
        f"Draft:\n{json.dumps(draft_summary, ensure_ascii=False)}"
    )
    try:
        parsed = json.loads(llm_call(prompt))
        covered = parsed.get("covered")
        if not isinstance(covered, list) or len(covered) != len(reference_items):
            raise ValueError("'covered' length must match criteria length")
        score = round(sum(1 for flag in covered if bool(flag)) / len(reference_items), 2)
        feedback = str(parsed.get("feedback", "") or "")
    except Exception as exc:
        return {"passed": False, "score": 0.0, "feedback": f"Checklist check invalid: {exc}"}
    passed = score >= min_score
    return {"passed": passed, "score": score, "feedback": "" if passed else feedback}
