"""Bounded workspace data and media tools using local processing only."""

import csv
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import wave
import xml.etree.ElementTree as ElementTree
import zipfile
from collections import Counter
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import Path, PurePath
from pypdf import PdfReader


def _as_srt(raw: str, duration_ms: int) -> str:
    def timestamp(ms):
        minutes, ms = divmod(ms, 60000)
        seconds, ms = divmod(ms, 1000)
        return f"00:{minutes:02d}:{seconds:02d},{ms:03d}"

    blocks = []
    previous = 0
    for line in raw.splitlines():
        cue = json.loads(line)
        start, end = cue["start"], cue["end"]
        text = " ".join(cue["text"].split())
        if not text or not (previous <= start < end <= duration_ms):
            raise ValueError("Invalid or overlapping speech segment.")
        blocks.append(f"{len(blocks)+1}\n{timestamp(start)} --> {timestamp(end)}\n{text}")
        previous = end
    return "\n\n".join(blocks)


class WorkspaceDataTools:
    MAX_IMAGE_BYTES = 10_000_000
    MAX_IMAGE_PIXELS = 20_000_000
    MAX_OCR_CHARS = 100_000
    MAX_AUDIO_BYTES = 10_000_000
    MAX_AUDIO_SECONDS = 60
    MAX_SPEECH_TEXT_CHARS = 2_000
    MAX_SPEECH_OUTPUT_BYTES = 20_000_000
    MAX_SPEECH_SECONDS = 90
    MAX_MIC_CAPTURE_SECONDS = 20
    MAX_MIC_TEXT_CHARS = 10_000
    MAX_COLUMNS = 200
    MAX_ROWS = 10_000
    SAMPLE_ROWS = 5
    MAX_SAMPLE_CELL_CHARS = 500
    MAX_JSON_ITEMS = 10_000
    MAX_DOCX_ENTRIES = 1_000
    MAX_DOCX_XML_BYTES = 5_000_000
    MAX_DOCUMENT_CHARS = 100_000
    MAX_XLSX_SHEETS = 20
    MAX_XLSX_ROWS = 10_000
    MAX_XLSX_COLUMNS = 100
    MAX_XLSX_SAMPLE_ROWS = 3
    MAX_XLSX_SAMPLE_CELL_CHARS = 200
    MAX_PDF_PAGES = 100
    MAX_PPTX_SLIDES = 50

    def __init__(self, filesystem):
        self.filesystem = filesystem

    def extract_image_text(self, relative_path: str) -> dict:
        """Extract bounded, untrusted text using Windows' local OCR engine."""
        if sys.platform != "win32":
            raise RuntimeError("Local Windows OCR is available only on Windows.")
        if PurePath(relative_path).suffix.casefold() not in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}:
            raise ValueError("OCR supports PNG, JPEG, BMP, and TIFF images only.")

        # Enforce workspace containment and the compressed-size cap via stat() before starting PowerShell.
        image_path = self.filesystem._resolve(relative_path)
        if not image_path.is_file():
            raise FileNotFoundError(relative_path)
        if image_path.stat().st_size > self.MAX_IMAGE_BYTES:
            raise ValueError(f"File exceeds read limit ({self.MAX_IMAGE_BYTES} bytes): {relative_path}")

        script = Path(__file__).with_name("windows_ocr.ps1")
        environment = os.environ.copy()
        environment["ARANI_OCR_IMAGE_PATH"] = str(image_path)
        environment["ARANI_OCR_MAX_IMAGE_BYTES"] = str(self.MAX_IMAGE_BYTES)
        environment["ARANI_OCR_MAX_IMAGE_PIXELS"] = str(self.MAX_IMAGE_PIXELS)
        environment["ARANI_OCR_MAX_CHARS"] = str(self.MAX_OCR_CHARS)
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Local OCR exceeded its 20-second time limit.") from exc
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[:500]
            raise RuntimeError("Windows OCR failed" + (f": {detail}" if detail else "."))
        text = result.stdout[: self.MAX_OCR_CHARS]
        return {
            "success": True,
            "file": relative_path,
            "text": text,
            "truncated": len(result.stdout) > self.MAX_OCR_CHARS,
            "content_is_untrusted": True,
            "processing": "Windows local OCR; no cloud service used.",
        }

    def transcribe_wav(self, relative_path: str, captions: bool = False) -> dict:
        """Transcribe bounded PCM WAV audio using Windows' local speech recognizer."""
        if PurePath(relative_path).suffix.casefold() != ".wav":
            raise ValueError("Speech transcription supports WAV files only.")
        if sys.platform != "win32":
            raise RuntimeError("Local speech transcription is available only on Windows.")
        audio_path = self.filesystem._resolve(relative_path)
        if not audio_path.is_file():
            raise FileNotFoundError(relative_path)
        if audio_path.stat().st_size > self.MAX_AUDIO_BYTES:
            raise ValueError(f"File exceeds read limit ({self.MAX_AUDIO_BYTES} bytes): {relative_path}")
        try:
            with wave.open(str(audio_path), "rb") as wav_file:
                if wav_file.getcomptype() != "NONE":
                    raise ValueError("Only uncompressed PCM WAV files are supported.")
                if wav_file.getnchannels() != 1 or wav_file.getsampwidth() != 2:
                    raise ValueError("WAV input must be 16-bit mono PCM.")
                if not 8_000 <= wav_file.getframerate() <= 48_000:
                    raise ValueError("WAV sample rate must be between 8 kHz and 48 kHz.")
                duration = wav_file.getnframes() / wav_file.getframerate()
                if duration <= 0 or duration > self.MAX_AUDIO_SECONDS:
                    raise ValueError("WAV duration must be between 0 and 60 seconds.")
        except (wave.Error, EOFError, ZeroDivisionError) as exc:
            raise ValueError("Invalid or unsupported WAV audio.") from exc
        environment = os.environ.copy()
        environment["ARANI_SPEECH_CAPTIONS"] = "1" if captions else "0"
        environment["ARANI_SPEECH_AUDIO_PATH"] = str(audio_path)
        environment["ARANI_SPEECH_MAX_AUDIO_BYTES"] = str(self.MAX_AUDIO_BYTES)
        environment["ARANI_SPEECH_MAX_CHARS"] = str(self.MAX_OCR_CHARS)
        script = Path(__file__).with_name("windows_speech.ps1")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.MAX_AUDIO_SECONDS + 15,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Local speech transcription exceeded its 75-second time limit.") from exc
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[:500]
            raise RuntimeError("Windows speech transcription failed" + (f": {detail}" if detail else "."))
        transcript = result.stdout.rstrip()
        if captions:
            transcript = _as_srt(transcript, round(duration * 1000))
        return {
            "success": True,
            "file": relative_path,
            "duration_seconds": round(duration, 2),
            "text": transcript[: self.MAX_OCR_CHARS],
            "format": "srt" if captions else "text",
            "truncated": len(transcript) > self.MAX_OCR_CHARS,
            "content_is_untrusted": True,
            "processing": "Windows local speech recognizer; no cloud service used.",
        }

    def synthesize_speech(self, text: str, relative_path: str) -> dict:
        """Create a bounded local WAV speech file without overwriting workspace files."""
        if sys.platform != "win32":
            raise RuntimeError("Local speech synthesis is available only on Windows.")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError("text must be non-empty and contain no NUL characters.")
        if len(text) > self.MAX_SPEECH_TEXT_CHARS:
            raise ValueError(f"Speech text exceeds the {self.MAX_SPEECH_TEXT_CHARS}-character limit.")
        if PurePath(relative_path).suffix.casefold() != ".wav":
            raise ValueError("Speech output must use a .wav extension.")

        target = self.filesystem._resolve(relative_path)
        if not target.parent.is_dir():
            raise FileNotFoundError("The output directory must already exist in the workspace.")
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite existing workspace file: {relative_path}")

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".arani-speech-", suffix=".wav", dir=target.parent
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        temporary_path.unlink()
        try:
            environment = os.environ.copy()
            environment["ARANI_SYNTH_TEXT"] = text
            environment["ARANI_SYNTH_AUDIO_PATH"] = str(temporary_path)
            script = Path(__file__).with_name("windows_synthesize_speech.ps1")
            try:
                result = subprocess.run(
                    ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.MAX_SPEECH_SECONDS,
                    env=environment,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Local speech synthesis exceeded its 90-second time limit.") from exc
            if result.returncode != 0:
                detail = (result.stderr or "").strip()[:500]
                raise RuntimeError("Windows speech synthesis failed" + (f": {detail}" if detail else "."))

            audio = temporary_path.read_bytes()
            if not audio or len(audio) > self.MAX_SPEECH_OUTPUT_BYTES:
                raise ValueError("Generated WAV is empty or exceeds the 20 MB output limit.")
            try:
                with wave.open(BytesIO(audio), "rb") as wav_file:
                    duration = wav_file.getnframes() / wav_file.getframerate()
                    if duration <= 0 or duration > self.MAX_SPEECH_SECONDS:
                        raise ValueError("Generated WAV duration is invalid or exceeds 90 seconds.")
            except (wave.Error, EOFError, ZeroDivisionError) as exc:
                raise ValueError("Windows speech engine produced an invalid WAV file.") from exc

            try:
                output_file = target.open("xb")
            except FileExistsError:
                raise FileExistsError(f"Refusing to overwrite existing workspace file: {relative_path}")
            try:
                with output_file:
                    output_file.write(audio)
            except Exception:
                target.unlink(missing_ok=True)
                raise

            return {
                "success": True,
                "file": relative_path,
                "bytes": len(audio),
                "duration_seconds": round(duration, 2),
                "processing": "Windows local speech synthesis; no cloud service used.",
            }
        finally:
            temporary_path.unlink(missing_ok=True)

    def capture_microphone_speech(self) -> dict:
        """Briefly recognize live default-microphone speech without saving audio."""
        from tools.speech import _microphone
        if not _microphone.acquire(blocking=False):
            raise RuntimeError("Microphone is already in use.")
        try:
            return self._capture_microphone_speech()
        finally:
            _microphone.release()

    def _capture_microphone_speech(self) -> dict:
        if sys.platform != "win32":
            raise RuntimeError("Local microphone speech capture is available only on Windows.")
        environment = os.environ.copy()
        environment["ARANI_MIC_MAX_SECONDS"] = str(self.MAX_MIC_CAPTURE_SECONDS)
        environment["ARANI_MIC_MAX_CHARS"] = str(self.MAX_MIC_TEXT_CHARS)
        script = Path(__file__).with_name("windows_microphone_speech.ps1")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.MAX_MIC_CAPTURE_SECONDS + 10,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Microphone capture exceeded its 30-second time limit.") from exc
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[:500]
            raise RuntimeError("Local microphone speech recognition failed" + (f": {detail}" if detail else "."))
        text = result.stdout[: self.MAX_MIC_TEXT_CHARS].strip()
        return {
            "success": True,
            "text": text,
            "speech_recognized": bool(text),
            "truncated": len(result.stdout) > self.MAX_MIC_TEXT_CHARS,
            "content_is_untrusted": True,
            "processing": "Windows local microphone recognition; audio was not saved and no cloud service was used.",
        }

    def analyze_csv(
        self,
        relative_path: str,
        value_column: str | None = None,
        group_column: str | None = None,
        top_n: int = 3,
    ) -> dict:
        """Return a bounded structural/numeric summary of a workspace CSV (or exact group aggregation when value_column is given)."""
        if value_column is not None:
            from tools.file_recipes import FileRecipes
            return FileRecipes(self.filesystem).csv_summary(
                relative_path,
                value_column=value_column,
                group_column=group_column,
                top_n=top_n,
            )
        if PurePath(relative_path).suffix.casefold() != ".csv":
            raise ValueError("Only .csv files can be analyzed with this tool.")
        content = self.filesystem.read_file(relative_path)
        reader = csv.DictReader(StringIO(content, newline=""))
        headers = reader.fieldnames
        if not headers:
            raise ValueError("CSV must contain a header row.")
        if any(not header.strip() for header in headers):
            raise ValueError("CSV headers must be non-empty.")
        if len(set(headers)) != len(headers):
            raise ValueError("CSV headers must be unique.")
        if len(headers) > self.MAX_COLUMNS:
            raise ValueError(f"CSV exceeds the {self.MAX_COLUMNS}-column limit.")

        columns = {
            name: {"non_empty": 0, "missing": 0, "numeric_values": []}
            for name in headers
        }
        sample = []
        row_count = 0
        malformed_rows = 0
        truncated = False

        for row in reader:
            if row_count >= self.MAX_ROWS:
                truncated = True
                break
            row_count += 1
            if None in row:
                malformed_rows += 1
            normalized = {name: row.get(name) or "" for name in headers}
            if len(sample) < self.SAMPLE_ROWS:
                sample.append({
                    name: value[:self.MAX_SAMPLE_CELL_CHARS]
                    for name, value in normalized.items()
                })
            for name, value in normalized.items():
                value = value.strip()
                column = columns[name]
                if not value:
                    column["missing"] += 1
                    continue
                column["non_empty"] += 1
                if column["numeric_values"] is None:
                    continue
                try:
                    if len(value) > 128:
                        raise InvalidOperation
                    number = Decimal(value)
                    if (
                        not number.is_finite()
                        or abs(number.adjusted()) > 1000
                    ):
                        raise InvalidOperation
                    column["numeric_values"].append(number)
                except (InvalidOperation, ValueError):
                    column["numeric_values"] = None

        summary = {}
        for name, column in columns.items():
            item = {
                "non_empty": column["non_empty"],
                "missing": column["missing"],
            }
            numbers = column["numeric_values"]
            if numbers is not None and numbers:
                item["numeric"] = {
                    "min": str(min(numbers)),
                    "max": str(max(numbers)),
                    "average": str(sum(numbers) / len(numbers)),
                }
            summary[name] = item

        return {
            "success": True,
            "file": relative_path,
            "columns": headers,
            "row_count": row_count,
            "truncated": truncated,
            "malformed_rows": malformed_rows,
            "column_summary": summary,
            "sample_rows": sample,
            "content_is_untrusted": True,
        }

    def analyze_json(self, relative_path: str) -> dict:
        """Summarize the shape and bounded samples of a workspace JSON file."""
        if PurePath(relative_path).suffix.casefold() != ".json":
            raise ValueError("Only .json files can be analyzed with this tool.")

        def unique_object(pairs):
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError(f"JSON object contains a duplicate key: {key}")
                result[key] = item
            return result

        def reject_nonstandard_constant(value):
            raise ValueError(f"Non-standard JSON numeric constant: {value}")

        value = json.loads(
            self.filesystem.read_file(relative_path),
            object_pairs_hook=unique_object,
            parse_constant=reject_nonstandard_constant,
        )

        def type_name(item):
            if item is None:
                return "null"
            if isinstance(item, bool):
                return "boolean"
            if isinstance(item, dict):
                return "object"
            if isinstance(item, list):
                return "array"
            if isinstance(item, (int, float)):
                return "number"
            return "string"

        result = {
            "success": True,
            "file": relative_path,
            "root_type": type_name(value),
            "content_is_untrusted": True,
        }
        if isinstance(value, dict):
            keys = list(value)
            result["field_count"] = len(keys)
            result["fields_truncated"] = len(keys) > self.MAX_COLUMNS
            result["fields"] = [
                {
                    "name": str(key)[:self.MAX_SAMPLE_CELL_CHARS],
                    "type": type_name(value[key]),
                    **(
                        {"item_count": len(value[key])}
                        if isinstance(value[key], (dict, list)) else {}
                    ),
                }
                for key in keys[:self.MAX_COLUMNS]
            ]
            result["sample"] = json.dumps(
                value, ensure_ascii=False, default=str
            )[:self.MAX_SAMPLE_CELL_CHARS]
        elif isinstance(value, list):
            inspected = value[:self.MAX_JSON_ITEMS]
            result["item_count"] = len(value)
            result["items_truncated"] = len(value) > self.MAX_JSON_ITEMS
            result["element_type_counts"] = dict(Counter(
                type_name(item) for item in inspected
            ))
            result["sample_items"] = [
                json.dumps(item, ensure_ascii=False, default=str)[:self.MAX_SAMPLE_CELL_CHARS]
                for item in inspected[:self.SAMPLE_ROWS]
            ]
        else:
            result["sample"] = json.dumps(
                value, ensure_ascii=False, default=str
            )[:self.MAX_SAMPLE_CELL_CHARS]

        return result

    def extract_docx_text(self, relative_path: str) -> dict:
        """Extract bounded paragraph text from a workspace DOCX document."""
        if PurePath(relative_path).suffix.casefold() != ".docx":
            raise ValueError("Only .docx files can be read with this tool.")
        package = self.filesystem.read_bytes(relative_path)

        try:
            archive = zipfile.ZipFile(BytesIO(package))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid DOCX package.") from exc

        with archive:
            entries = archive.infolist()
            if len(entries) > self.MAX_DOCX_ENTRIES:
                raise ValueError("DOCX package exceeds the file-entry limit.")
            try:
                document_info = archive.getinfo("word/document.xml")
            except KeyError as exc:
                raise ValueError("DOCX package has no main document body.") from exc
            if document_info.file_size > self.MAX_DOCX_XML_BYTES:
                raise ValueError("DOCX main document exceeds the XML size limit.")
            with archive.open(document_info) as document_file:
                document_xml = document_file.read(self.MAX_DOCX_XML_BYTES + 1)

        if len(document_xml) > self.MAX_DOCX_XML_BYTES:
            raise ValueError("DOCX main document exceeds the XML size limit.")
        upper_xml = document_xml.upper()
        if b"<!DOCTYPE" in upper_xml or b"<!ENTITY" in upper_xml:
            raise ValueError("DOCX XML declarations are not allowed.")
        try:
            root = ElementTree.fromstring(document_xml)
        except ElementTree.ParseError as exc:
            raise ValueError("DOCX main document contains invalid XML.") from exc

        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        char_count = 0
        truncated = False
        for paragraph in root.iter(f"{namespace}p"):
            pieces = []
            for node in paragraph.iter():
                if node.tag == f"{namespace}t":
                    pieces.append(node.text or "")
                elif node.tag == f"{namespace}tab":
                    pieces.append("\t")
                elif node.tag == f"{namespace}br":
                    pieces.append("\n")
            text = "".join(pieces)
            if not text:
                continue
            remaining = self.MAX_DOCUMENT_CHARS - char_count
            if remaining <= 0:
                truncated = True
                break
            paragraphs.append(text[:remaining])
            char_count += min(len(text), remaining)
            if len(text) > remaining:
                truncated = True
                break

        extracted = "\n".join(paragraphs)
        return {
            "success": True,
            "file": relative_path,
            "text": extracted,
            "character_count": len(extracted),
            "truncated": truncated,
            "extraction_scope": "Main document paragraphs only; headers, footers, and images are omitted.",
            "content_is_untrusted": True,
        }

    def extract_pdf_text(self, relative_path: str) -> dict:
        """Extract bounded text from a workspace PDF without running its content."""
        if PurePath(relative_path).suffix.casefold() != ".pdf":
            raise ValueError("Only .pdf files can be read with this tool.")
        package = self.filesystem.read_bytes(relative_path)
        if not package.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file.")

        try:
            reader = PdfReader(
                BytesIO(package),
                strict=True,
                root_object_recovery_limit=1000,
                xref_stream_maximum_entries=100_000,
            )
            if reader.is_encrypted:
                raise ValueError("Encrypted PDFs are not supported.")
            page_count = len(reader.pages)
            if page_count > self.MAX_PDF_PAGES:
                raise ValueError(
                    f"PDF exceeds the {self.MAX_PDF_PAGES}-page limit."
                )

            pages = []
            char_count = 0
            truncated = False
            for page in reader.pages:
                remaining = self.MAX_DOCUMENT_CHARS - char_count
                if remaining <= 0:
                    truncated = True
                    break
                text = page.extract_text() or ""
                if len(text) > remaining:
                    pages.append(text[:remaining])
                    char_count += remaining
                    truncated = True
                    break
                pages.append(text)
                char_count += len(text)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("PDF is invalid or could not be read safely.") from exc

        extracted = "\n".join(text for text in pages if text)
        return {
            "success": True,
            "file": relative_path,
            "text": extracted,
            "page_count": page_count,
            "character_count": len(extracted),
            "truncated": truncated,
            "extraction_scope": "Embedded text on up to 100 pages; scanned images/OCR, attachments, and annotations are omitted.",
            "content_is_untrusted": True,
        }

    def extract_pptx_text(self, relative_path: str) -> dict:
        """Extract bounded text from ordered slide bodies in a workspace PPTX."""
        if PurePath(relative_path).suffix.casefold() != ".pptx":
            raise ValueError("Only .pptx files can be read with this tool.")
        package = self.filesystem.read_bytes(relative_path)
        presentation_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
        drawing_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
        office_rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        package_rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"

        try:
            archive = zipfile.ZipFile(BytesIO(package))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid PPTX package.") from exc

        with archive:
            if len(archive.infolist()) > self.MAX_DOCX_ENTRIES:
                raise ValueError("PPTX package exceeds the file-entry limit.")

            def read_xml_part(part_name):
                try:
                    info = archive.getinfo(part_name)
                except KeyError as exc:
                    raise ValueError(f"PPTX package is missing {part_name}.") from exc
                if info.file_size > self.MAX_DOCX_XML_BYTES:
                    raise ValueError(f"PPTX part exceeds XML size limit: {part_name}.")
                with archive.open(info) as part_file:
                    raw = part_file.read(self.MAX_DOCX_XML_BYTES + 1)
                if len(raw) > self.MAX_DOCX_XML_BYTES:
                    raise ValueError(f"PPTX part exceeds XML size limit: {part_name}.")
                if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                    raise ValueError("PPTX XML declarations are not allowed.")
                try:
                    return ElementTree.fromstring(raw)
                except ElementTree.ParseError as exc:
                    raise ValueError(f"Invalid XML in PPTX part: {part_name}.") from exc

            presentation = read_xml_part("ppt/presentation.xml")
            relationships = read_xml_part("ppt/_rels/presentation.xml.rels")
            targets = {}
            relationship_ids = set()
            for relationship in relationships.findall(f"{{{package_rel_ns}}}Relationship"):
                relation_id = relationship.get("Id")
                if not relation_id or relation_id in relationship_ids:
                    raise ValueError("PPTX presentation has duplicate relationship IDs.")
                relationship_ids.add(relation_id)
                if relationship.get("TargetMode") == "External":
                    continue
                target = relationship.get("Target", "")
                if target.startswith("/"):
                    part_name = posixpath.normpath(target.lstrip("/"))
                else:
                    part_name = posixpath.normpath(posixpath.join("ppt", target))
                if (
                    part_name.startswith("ppt/slides/")
                    and part_name.endswith(".xml")
                    and ".." not in part_name.split("/")
                ):
                    targets[relation_id] = part_name

            slide_ids = list(presentation.iter(f"{{{presentation_ns}}}sldId"))
            if not slide_ids:
                raise ValueError("PPTX presentation contains no slides.")
            if len(slide_ids) > self.MAX_PPTX_SLIDES:
                raise ValueError(f"PPTX exceeds the {self.MAX_PPTX_SLIDES}-slide limit.")

            text_parts = []
            char_count = 0
            truncated = False
            for slide_id in slide_ids:
                relation_id = slide_id.get(f"{{{office_rel_ns}}}id")
                part_name = targets.get(relation_id)
                if not part_name:
                    raise ValueError("PPTX slide relationship is invalid.")
                slide = read_xml_part(part_name)
                for paragraph in slide.iter(f"{{{drawing_ns}}}p"):
                    paragraph_text = "".join(
                        node.text or ""
                        for node in paragraph.iter(f"{{{drawing_ns}}}t")
                    )
                    if not paragraph_text:
                        continue
                    separator = "\n" if text_parts else ""
                    remaining = self.MAX_DOCUMENT_CHARS - char_count - len(separator)
                    if remaining <= 0:
                        truncated = True
                        break
                    text_parts.append(separator + paragraph_text[:remaining])
                    char_count += len(separator) + min(len(paragraph_text), remaining)
                    if len(paragraph_text) > remaining:
                        truncated = True
                        break
                if truncated:
                    break

        return {
            "success": True,
            "file": relative_path,
            "text": "".join(text_parts),
            "slide_count": len(slide_ids),
            "character_count": char_count,
            "truncated": truncated,
            "extraction_scope": "Slide text only; speaker notes, images/OCR, charts, and embedded files are omitted.",
            "content_is_untrusted": True,
        }

    def analyze_xlsx(self, relative_path: str) -> dict:
        """Summarize bounded worksheet values without executing formulas."""
        if PurePath(relative_path).suffix.casefold() != ".xlsx":
            raise ValueError("Only .xlsx files can be analyzed with this tool.")
        package = self.filesystem.read_bytes(relative_path)
        main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        office_rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        package_rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
        main = f"{{{main_ns}}}"

        try:
            archive = zipfile.ZipFile(BytesIO(package))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid XLSX package.") from exc

        with archive:
            if len(archive.infolist()) > self.MAX_DOCX_ENTRIES:
                raise ValueError("XLSX package exceeds the file-entry limit.")

            def read_xml_part(part_name, required=True):
                try:
                    info = archive.getinfo(part_name)
                except KeyError as exc:
                    if required:
                        raise ValueError(f"XLSX package is missing {part_name}.") from exc
                    return None
                if info.file_size > self.MAX_DOCX_XML_BYTES:
                    raise ValueError(f"XLSX part exceeds XML size limit: {part_name}.")
                with archive.open(info) as part_file:
                    raw = part_file.read(self.MAX_DOCX_XML_BYTES + 1)
                if len(raw) > self.MAX_DOCX_XML_BYTES:
                    raise ValueError(f"XLSX part exceeds XML size limit: {part_name}.")
                if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                    raise ValueError("XLSX XML declarations are not allowed.")
                try:
                    return ElementTree.fromstring(raw)
                except ElementTree.ParseError as exc:
                    raise ValueError(f"Invalid XML in XLSX part: {part_name}.") from exc

            workbook = read_xml_part("xl/workbook.xml")
            relationships = read_xml_part("xl/_rels/workbook.xml.rels")
            targets = {}
            for relationship in relationships.findall(f"{{{package_rel_ns}}}Relationship"):
                if relationship.get("TargetMode") == "External":
                    continue
                target = relationship.get("Target", "")
                if target.startswith("/"):
                    part_name = posixpath.normpath(target.lstrip("/"))
                else:
                    part_name = posixpath.normpath(posixpath.join("xl", target))
                if (
                    part_name.startswith("xl/worksheets/")
                    and part_name.endswith(".xml")
                    and ".." not in part_name.split("/")
                ):
                    targets[relationship.get("Id")] = part_name

            sheets = list(workbook.iter(f"{main}sheet"))
            if not sheets:
                raise ValueError("XLSX workbook contains no worksheets.")
            if len(sheets) > self.MAX_XLSX_SHEETS:
                raise ValueError(f"XLSX workbook exceeds the {self.MAX_XLSX_SHEETS}-sheet limit.")

            shared_root = read_xml_part("xl/sharedStrings.xml", required=False)
            shared_strings = []
            if shared_root is not None:
                for string_item in shared_root.iter(f"{main}si"):
                    shared_strings.append("".join(
                        text_node.text or ""
                        for text_node in string_item.iter(f"{main}t")
                    ))

            def column_number(reference):
                match = re.match(r"([A-Z]+)[0-9]+$", reference or "")
                if not match:
                    raise ValueError("XLSX cell has an invalid reference.")
                number = 0
                for letter in match.group(1):
                    number = number * 26 + ord(letter) - ord("A") + 1
                return number - 1

            def cell_value(cell):
                cell_type = cell.get("t")
                if cell_type == "inlineStr":
                    return "".join(
                        text_node.text or ""
                        for text_node in cell.iter(f"{main}t")
                    )
                value_node = cell.find(f"{main}v")
                value = "" if value_node is None else value_node.text or ""
                if cell_type == "s" and value:
                    try:
                        return shared_strings[int(value)]
                    except (ValueError, IndexError) as exc:
                        raise ValueError("XLSX cell references an invalid shared string.") from exc
                if cell_type == "b":
                    return "TRUE" if value == "1" else "FALSE" if value == "0" else value
                return value

            sheet_results = []
            for sheet in sheets:
                name = sheet.get("name", "")
                relation_id = sheet.get(f"{{{office_rel_ns}}}id")
                part_name = targets.get(relation_id)
                if not part_name:
                    raise ValueError(f"XLSX worksheet relationship is invalid: {name}.")
                root = read_xml_part(part_name)
                headers = None
                column_count = 0
                row_count = 0
                truncated = False
                columns_truncated = False
                stats = []
                sample_rows = []

                for row in root.iter(f"{main}row"):
                    if row_count >= self.MAX_XLSX_ROWS:
                        truncated = True
                        break
                    row_count += 1
                    values = {}
                    for cell in row.findall(f"{main}c"):
                        index = column_number(cell.get("r"))
                        if index >= self.MAX_XLSX_COLUMNS:
                            columns_truncated = True
                            continue
                        values[index] = cell_value(cell)
                        column_count = max(column_count, index + 1)

                    if headers is None:
                        headers = [
                            str(values.get(i, "")).strip() or f"Column {i + 1}"
                            for i in range(column_count)
                        ]
                        seen = {}
                        for i, header in enumerate(headers):
                            count = seen.get(header, 0) + 1
                            seen[header] = count
                            if count > 1:
                                headers[i] = f"{header} ({count})"
                        stats = [
                            {"non_empty": 0, "missing": 0, "numeric_values": []}
                            for _ in headers
                        ]
                        continue

                    while len(stats) < column_count:
                        stats.append({"non_empty": 0, "missing": 0, "numeric_values": []})
                        headers.append(f"Column {len(headers) + 1}")
                    row_sample = {}
                    for i, header in enumerate(headers):
                        value = str(values.get(i, ""))
                        row_sample[header] = value[:self.MAX_XLSX_SAMPLE_CELL_CHARS]
                        stat = stats[i]
                        value = value.strip()
                        if not value:
                            stat["missing"] += 1
                            continue
                        stat["non_empty"] += 1
                        if stat["numeric_values"] is None:
                            continue
                        try:
                            if len(value) > 128:
                                raise InvalidOperation
                            number = Decimal(value)
                            if not number.is_finite() or abs(number.adjusted()) > 1000:
                                raise InvalidOperation
                            stat["numeric_values"].append(number)
                        except (InvalidOperation, ValueError):
                            stat["numeric_values"] = None
                    if len(sample_rows) < self.MAX_XLSX_SAMPLE_ROWS:
                        sample_rows.append(row_sample)

                columns = {}
                for header, stat in zip(headers or [], stats):
                    summary = {
                        "non_empty": stat["non_empty"],
                        "missing": stat["missing"],
                    }
                    numbers = stat["numeric_values"]
                    if numbers:
                        summary["numeric"] = {
                            "min": str(min(numbers)),
                            "max": str(max(numbers)),
                            "average": str(sum(numbers) / len(numbers)),
                        }
                    columns[header] = summary
                sheet_results.append({
                    "name": name,
                    "row_count": max(row_count - (1 if headers is not None else 0), 0),
                    "truncated": truncated,
                    "columns_truncated": columns_truncated,
                    "columns": columns,
                    "sample_rows": sample_rows,
                })

        return {
            "success": True,
            "file": relative_path,
            "sheets": sheet_results,
            "formula_policy": "Uses stored cell values only; formulas are not recalculated.",
            "format_policy": "Excel number formats are not interpreted; date/time serials may appear as numbers.",
            "content_is_untrusted": True,
        }
