"""Previewable, bounded edits for workspace OpenXML documents."""

from datetime import datetime
from hashlib import sha256
from io import BytesIO
import posixpath
import re
from pathlib import Path, PurePath
from xml.etree import ElementTree
from xml.sax.saxutils import escape, unescape
import zipfile


class StructuredDocumentTools:
    MAX_PACKAGE_BYTES = 10_000_000
    MAX_ENTRIES = 1_000
    MAX_UNCOMPRESSED_BYTES = 50_000_000
    MAX_XML_BYTES = 5_000_000
    MAX_TEXT_CHARS = 1_000
    _TEXT_NODE = re.compile(
        r"(?P<open><(?P<tag>(?:[A-Za-z_][\w.-]*:)?t)\b[^>]*>)"
        r"(?P<value>[^<]*)(?P<close></(?P=tag)\s*>)"
    )
    _CELL = re.compile(
        r"(?P<open><(?P<tag>(?:[A-Za-z_][\w.-]*:)?c)\b(?P<attrs>[^>]*)>)"
        r"(?P<body>.*?)</(?P=tag)\s*>", re.DOTALL
    )

    def __init__(self, filesystem):
        self.fs = filesystem

    @classmethod
    def _parse_xml(cls, content: bytes):
        if len(content) > cls.MAX_XML_BYTES:
            raise ValueError("Document XML exceeds the 5 MB edit limit.")
        upper = content.upper()
        if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
            raise ValueError("Document XML declarations are not allowed.")
        return ElementTree.fromstring(content)

    @staticmethod
    def _local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def _read_package(self, relative_path: str):
        if PurePath(relative_path).suffix.casefold() not in {".docx", ".pptx", ".xlsx"}:
            raise ValueError("Only DOCX, PPTX, and XLSX files can be edited.")
        raw = self.fs.read_bytes(relative_path, max_bytes=self.MAX_PACKAGE_BYTES)
        try:
            archive = zipfile.ZipFile(BytesIO(raw))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid OpenXML document package.") from exc
        with archive:
            infos = archive.infolist()
            if len(infos) > self.MAX_ENTRIES:
                raise ValueError("Document package exceeds the file-entry limit.")
            if len({item.filename for item in infos}) != len(infos):
                raise ValueError("Document package contains duplicate paths.")
            if sum(item.file_size for item in infos) > self.MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Document package exceeds the uncompressed-size limit.")
            if any(name.startswith("_xmlsignatures/") for name in archive.namelist()):
                raise ValueError("Digitally signed documents cannot be edited safely.")
            entries = {item.filename: archive.read(item) for item in infos}
            package_comment = archive.comment
        return raw, entries, {item.filename: item for item in infos}, package_comment

    def _edit_text_entries(self, entries: dict[str, bytes], extension: str, old_text: str, replacement: str):
        if not isinstance(old_text, str) or not old_text:
            raise ValueError("old_text must be a non-empty string.")
        updates = {}
        occurrences = 0
        if extension == ".docx":
            names = ["word/document.xml"]
        else:
            names = sorted(
                name for name in entries
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
            )
        for name in names:
            xml = entries.get(name)
            if xml is None:
                continue
            try:
                self._parse_xml(xml)
                text = xml.decode("utf-8")
            except (UnicodeDecodeError, ElementTree.ParseError) as exc:
                raise ValueError(f"Invalid or unsupported UTF-8 XML in {name}.") from exc

            def replace_node(match):
                nonlocal occurrences
                current = unescape(match.group("value"))
                count = current.count(old_text)
                if not count:
                    return match.group(0)
                changed = current.replace(old_text, replacement)
                occurrences += count
                opening = match.group("open")
                if changed[:1].isspace() or changed[-1:].isspace():
                    if "xml:space=" not in opening:
                        opening = opening[:-1] + ' xml:space="preserve">'
                return opening + escape(changed) + match.group("close")

            changed_xml = self._TEXT_NODE.sub(replace_node, text)
            if changed_xml != text:
                updates[name] = changed_xml.encode("utf-8")
        if occurrences == 0:
            raise ValueError("No exact text match was found within a single document text run.")
        return updates, occurrences

    @staticmethod
    def _workbook_sheet(entries: dict[str, bytes], target: str) -> str:
        if "!" not in target:
            raise ValueError("XLSX target must use the SheetName!A1 form.")
        sheet_name, cell_ref = target.rsplit("!", 1)
        if not re.fullmatch(r"[A-Za-z]{1,3}[1-9][0-9]*", cell_ref):
            raise ValueError("XLSX cell reference must be an absolute A1 address.")
        cell_ref = cell_ref.upper()
        column = 0
        for char in re.match(r"[A-Z]+", cell_ref).group(0):
            column = column * 26 + ord(char) - 64
        row = int(re.search(r"[0-9]+$", cell_ref).group(0))
        if column > 16384 or row > 1_048_576:
            raise ValueError("XLSX cell reference is outside the supported worksheet range.")

        try:
            workbook = StructuredDocumentTools._parse_xml(entries["xl/workbook.xml"])
            relationships = StructuredDocumentTools._parse_xml(entries["xl/_rels/workbook.xml.rels"])
        except (KeyError, ElementTree.ParseError) as exc:
            raise ValueError("Invalid XLSX workbook relationships.") from exc
        relationship_id = None
        for sheet in workbook.iter():
            if StructuredDocumentTools._local_name(sheet.tag) == "sheet" and sheet.get("name") == sheet_name:
                relationship_id = next(
                    (value for key, value in sheet.attrib.items() if key.endswith("}id")), None
                )
                break
        if not relationship_id:
            raise ValueError(f"Worksheet not found: {sheet_name}")
        relation = next(
            (item for item in relationships.iter()
             if StructuredDocumentTools._local_name(item.tag) == "Relationship"
             and item.get("Id") == relationship_id),
            None,
        )
        if relation is None or relation.get("TargetMode") == "External":
            raise ValueError("Worksheet relationship is missing or external.")
        relation_target = relation.get("Target", "")
        worksheet = (
            posixpath.normpath(relation_target.lstrip("/"))
            if relation_target.startswith("/")
            else posixpath.normpath(posixpath.join("xl", relation_target))
        )
        if worksheet.startswith("../") or worksheet not in entries:
            raise ValueError("Worksheet relationship escapes the XLSX package.")
        return worksheet, cell_ref

    @staticmethod
    def _xlsx_cell(entries: dict[str, bytes], target: str):
        worksheet_name, cell_ref = StructuredDocumentTools._workbook_sheet(entries, target)
        xml = entries[worksheet_name]
        text = xml.decode("utf-8")
        StructuredDocumentTools._parse_xml(xml)
        for match in StructuredDocumentTools._CELL.finditer(text):
            attrs = match.group("attrs")
            ref = re.search(r"\br\s*=\s*(['\"])(.*?)\1", attrs)
            if not ref or ref.group(2) != cell_ref:
                continue
            body = match.group("body")
            if re.search(r"<(?:[A-Za-z_][\w.-]*:)?f\b", body):
                raise ValueError("Formula cells cannot be overwritten.")
            type_match = re.search(r"\bt\s*=\s*(['\"])(.*?)\1", attrs)
            cell_type = type_match.group(2) if type_match else None
            if cell_type == "inlineStr":
                value = "".join(
                    unescape(item.group("value"))
                    for item in StructuredDocumentTools._TEXT_NODE.finditer(body)
                )
            elif cell_type == "s":
                try:
                    shared = StructuredDocumentTools._parse_xml(entries["xl/sharedStrings.xml"])
                    strings = [
                        "".join(item.text or "" for item in entry.iter() if StructuredDocumentTools._local_name(item.tag) == "t")
                        for entry in shared if StructuredDocumentTools._local_name(entry.tag) == "si"
                    ]
                    index_match = re.search(r"<(?:[A-Za-z_][\w.-]*:)?v\b[^>]*>(.*?)</(?:[A-Za-z_][\w.-]*:)?v\s*>", body, re.DOTALL)
                    if not index_match:
                        raise ValueError("Shared string index is missing.")
                    index = int(index_match.group(1))
                    if not 0 <= index < len(strings):
                        raise ValueError("Shared string index is outside the table.")
                    value = strings[index]
                except (KeyError, ElementTree.ParseError, ValueError, StopIteration, IndexError) as exc:
                    raise ValueError("Invalid XLSX shared-string cell.") from exc
            else:
                value_match = re.search(
                    r"<(?:[A-Za-z_][\w.-]*:)?v\b[^>]*>(.*?)</(?:[A-Za-z_][\w.-]*:)?v\s*>",
                    body,
                    re.DOTALL,
                )
                value = unescape(value_match.group(1)) if value_match else ""
            return worksheet_name, match, value
        raise ValueError(f"Existing XLSX cell not found: {target}")

    def _edit_xlsx_cell(self, entries: dict[str, bytes], target: str, old_text: str, replacement: str):
        if not isinstance(old_text, str):
            raise TypeError("old_text must be a string.")
        worksheet, match, current = self._xlsx_cell(entries, target)
        if current != old_text:
            raise ValueError("XLSX cell changed from the expected preview value.")
        tag = match.group("tag")
        opening = match.group("open")
        attrs = re.sub(r"\s+t\s*=\s*(['\"]).*?\1", "", match.group("attrs"))
        prefix = tag.rsplit(":", 1)[0] + ":" if ":" in tag else ""
        space = ' xml:space="preserve"' if replacement[:1].isspace() or replacement[-1:].isspace() else ""
        new_open = f"<{tag}{attrs} t=\"inlineStr\">"
        new_body = f"<{prefix}is><{prefix}t{space}>{escape(replacement)}</{prefix}t></{prefix}is>"
        new_cell = new_open + new_body + f"</{tag}>"
        xml = entries[worksheet].decode("utf-8")
        changed, count = self._CELL.subn(
            lambda item: new_cell if item.start() == match.start() else item.group(0),
            xml,
        )
        if count < 1:
            raise ValueError("XLSX cell could not be updated.")
        updates = {worksheet: changed.encode("utf-8")}
        updated = dict(entries)
        updated.update(updates)
        if self._xlsx_cell(updated, target)[2] != replacement:
            raise ValueError("XLSX cell failed validation after the proposed edit.")
        return updates, 1

    @staticmethod
    def _write_package(entries: dict[str, bytes], infos: dict, comment: bytes) -> bytes:
        output = BytesIO()
        with zipfile.ZipFile(output, "w", allowZip64=False) as archive:
            archive.comment = comment
            for name, content in entries.items():
                archive.writestr(infos[name], content)
        return output.getvalue()

    def _propose(self, relative_path: str, target: str, old_text: str, replacement: str):
        if not isinstance(replacement, str) or len(replacement) > self.MAX_TEXT_CHARS:
            raise ValueError("replacement must be text of at most 1,000 characters.")
        if not isinstance(old_text, str) or len(old_text) > self.MAX_TEXT_CHARS:
            raise ValueError("old_text must be text of at most 1,000 characters.")
        extension = PurePath(relative_path).suffix.casefold()
        original, entries, infos, comment = self._read_package(relative_path)
        if extension == ".xlsx":
            updates, occurrences = self._edit_xlsx_cell(entries, target, old_text, replacement)
        else:
            updates, occurrences = self._edit_text_entries(entries, extension, old_text, replacement)
        entries.update(updates)
        candidate = self._write_package(entries, infos, comment)
        if len(candidate) > self.MAX_PACKAGE_BYTES:
            raise ValueError("Edited document would exceed the 10 MB package limit.")
        return original, candidate, list(updates), occurrences

    def preview_structured_document_edit(self, relative_path: str, old_text: str, replacement: str, target: str = "") -> dict:
        original, candidate, changed_parts, occurrences = self._propose(
            relative_path, target, old_text, replacement
        )
        return {
            "path": relative_path,
            "changed_parts": changed_parts[:20],
            "changed_part_count": len(changed_parts),
            "occurrences": occurrences,
            "old_text": old_text[: self.MAX_TEXT_CHARS],
            "replacement": replacement,
            "expected_current_sha256": sha256(original).hexdigest(),
            "proposed_sha256": sha256(candidate).hexdigest(),
            "requires_safe_write": True,
        }

    def verify_structured_document_edit(self, relative_path: str, expected_text: str, target: str = "") -> dict:
        if not isinstance(expected_text, str) or not expected_text:
            raise ValueError("expected_text must be a non-empty string.")
        _, entries, _, _ = self._read_package(relative_path)
        extension = PurePath(relative_path).suffix.casefold()
        if extension == ".xlsx":
            found = self._xlsx_cell(entries, target)[2] == expected_text
            occurrences = int(found)
        else:
            _, occurrences = self._edit_text_entries(
                entries, extension, expected_text, expected_text
            )
            found = occurrences > 0
        if not found:
            raise ValueError("Expected edited content was not found in the document.")
        return {
            "verified": True,
            "path": relative_path,
            "target": target or None,
            "matches": occurrences,
            "content_is_untrusted": True,
        }

    def safe_write_structured_document_edit(
        self,
        relative_path: str,
        old_text: str,
        replacement: str,
        expected_current_sha256: str,
        target: str = "",
    ) -> dict:
        current = self.fs.read_bytes(relative_path, max_bytes=self.MAX_PACKAGE_BYTES)
        if sha256(current).hexdigest() != expected_current_sha256:
            raise RuntimeError("Document changed after preview; review the edit again before writing.")
        original, candidate, changed_parts, occurrences = self._propose(
            relative_path, target, old_text, replacement
        )
        if sha256(original).hexdigest() != expected_current_sha256:
            raise RuntimeError("Document changed after preview; review the edit again before writing.")
        path = self.fs._resolve(relative_path)
        backup = None
        target_replaced = False
        if path.exists():
            backup_root = self.fs._resolve(".arani_backups")
            backup_root.mkdir(parents=True, exist_ok=True)
            backup = backup_root / relative_path
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup = backup.with_name(
                backup.name + "." + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".bak"
            )
            backup.write_bytes(original)
        temporary = path.with_name(path.name + ".arani_tmp")
        try:
            temporary.write_bytes(candidate)
            if sha256(path.read_bytes()).hexdigest() != expected_current_sha256:
                raise RuntimeError("Document changed after preview; review the edit again before writing.")
            temporary.replace(path)
            target_replaced = True
            verified = path.read_bytes() == candidate
            if not verified:
                raise IOError("Document write verification failed.")
            with zipfile.ZipFile(BytesIO(path.read_bytes())) as archive:
                if archive.testzip() is not None:
                    raise IOError("Document package failed its post-write integrity check.")
        except Exception:
            temporary.unlink(missing_ok=True)
            if backup is not None and backup.exists():
                if target_replaced:
                    backup.replace(path)
                else:
                    backup.unlink()
            raise
        return {
            "status": "success",
            "path": relative_path,
            "verified": True,
            "occurrences": occurrences,
            "changed_parts": changed_parts[:20],
            "backup": str(backup.relative_to(self.fs.workspace_root)) if backup else None,
        }
