"""Category-specific near-duplicate fingerprints for non-image evidence."""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import subprocess
import tempfile
import unicodedata
from typing import Iterable

import numpy as np
import py7zr
import rarfile
from PIL import Image
from pypdf import PdfReader
from openpyxl import load_workbook
from xlrd import open_workbook
from docx import Document
from imageio_ffmpeg import get_ffmpeg_exe

from services.hash_service import compute_perceptual_hashes
from services.image_processor import normalize_for_hashing

FFMPEG_EXE = get_ffmpeg_exe()


class FingerprintError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.code = "INVALID_FILE"
        self.message = message


def _simhash(tokens: Iterable[str]) -> str:
    vector = [0] * 64
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        value = int.from_bytes(digest[:8], "big")
        for bit in range(64):
            vector[bit] += 1 if value & (1 << (63 - bit)) else -1
    value = sum(1 << (63 - bit) for bit, score in enumerate(vector) if score >= 0)
    return f"{value:016x}"


def _normalized_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _text_fingerprint(text: str) -> str:
    normalized = _normalized_text(text)
    return _simhash(normalized.split())


def _docx_text(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        parts.extend(" ".join(cell.text for cell in row.cells) for row in table.rows)
    return "\n".join(parts)


def _doc_text(data: bytes) -> str:
    # Legacy DOC files are OLE containers. Extract printable text runs as a fallback.
    runs = []
    for match in re.finditer(rb"[\x20-\x7e]{4,}", data):
        runs.append(match.group().decode("ascii", "ignore"))
    for match in re.finditer(rb"(?:[\x20-\x7e]\x00){4,}", data):
        runs.append(match.group().decode("utf-16le", "ignore").replace("\x00", ""))
    return "\n".join(runs)


def _document_fingerprint(data: bytes, file_format: str) -> str:
    try:
        if file_format == "TXT":
            text = data.decode("utf-8", "replace")
        elif file_format == "PDF":
            text = "\n".join(page.extract_text() or "" for page in PdfReader(
                io.BytesIO(data), strict=False).pages)
        elif file_format == "DOCX":
            text = _docx_text(data)
        elif file_format == "DOC":
            text = _doc_text(data)
        else:
            raise FingerprintError(f"Unsupported document format: {file_format}")
    except Exception as exc:
        raise FingerprintError(f"Document could not be processed: {exc}") from exc
    return _text_fingerprint(text)


def _video_fingerprint(data: bytes, file_format: str) -> str:
    try:
        result = subprocess.run(
            [FFMPEG_EXE, "-v", "error", "-i", "pipe:0",
             "-vf", "thumbnail=8,scale=256:256",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
            input=data, capture_output=True, check=True)
        frame_size = 256 * 256 * 3
        if len(result.stdout) < frame_size:
            raise FingerprintError("Video contains no readable frames.")
        frame_hashes = []
        for offset in range(0, len(result.stdout) - frame_size + 1, frame_size):
            frame = Image.frombytes(
                "RGB", (256, 256), result.stdout[offset:offset + frame_size])
            normalized = normalize_for_hashing(frame)
            phash, _ = compute_perceptual_hashes(normalized)
            frame_hashes.append(phash)
        return _simhash(frame_hashes)
    except FingerprintError:
        raise
    except Exception as exc:
        raise FingerprintError(f"Video could not be processed: {exc}") from exc


def _audio_fingerprint(data: bytes, file_format: str) -> str:
    try:
        result = subprocess.run(
            [FFMPEG_EXE, "-v", "error", "-i", "pipe:0", "-f", "s16le",
             "-ac", "1", "-ar", "16000", "pipe:1"],
            input=data, capture_output=True, check=True)
        samples = np.frombuffer(result.stdout, dtype="<i2").astype(np.float64)
        if len(samples) < 2048:
            raise FingerprintError("Audio is too short to fingerprint.")
        samples /= max(float(np.max(np.abs(samples))), 1.0)
        features = []
        for start in range(0, len(samples) - 2047, 2048):
            spectrum = np.abs(np.fft.rfft(samples[start:start + 2048]))
            peaks = np.argpartition(spectrum, -8)[-8:]
            features.extend(f"{int(p)}" for p in peaks)
        return _simhash(features)
    except FingerprintError:
        raise
    except Exception as exc:
        raise FingerprintError(f"Audio could not be processed: {exc}") from exc


def _archive_entries(data: bytes, file_format: str) -> list[tuple[str, bytes]]:
    entries = []
    if file_format == "ZIP":
        import zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    entries.append((info.filename, archive.read(info)))
    elif file_format == "7Z":
        with tempfile.TemporaryDirectory() as directory:
            with py7zr.SevenZipFile(io.BytesIO(data), mode="r") as archive:
                archive.extractall(path=directory)
            for root, _, filenames in os.walk(directory):
                for filename in filenames:
                    path = os.path.join(root, filename)
                    name = os.path.relpath(path, directory).replace(os.sep, "/")
                    with open(path, "rb") as stream:
                        entries.append((name, stream.read()))
    elif file_format == "RAR":
        with rarfile.RarFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    entries.append((info.filename, info.CRC.to_bytes(4, "big")))
    else:
        raise FingerprintError(f"Unsupported archive format: {file_format}")
    return entries


def _archive_fingerprint(data: bytes, file_format: str) -> str:
    try:
        entries = _archive_entries(data, file_format)
        tokens = []
        for name, content in sorted(entries):
            normalized_name = _normalized_text(name)
            tokens.append(normalized_name)
            try:
                text = content.decode("utf-8")
                tokens.extend(_normalized_text(text).split())
            except UnicodeDecodeError:
                tokens.append(hashlib.sha256(content).hexdigest())
        if not tokens:
            raise FingerprintError("Archive contains no files.")
        return _simhash(tokens)
    except FingerprintError:
        raise
    except Exception as exc:
        raise FingerprintError(f"Archive could not be processed: {exc}") from exc


def _spreadsheet_fingerprint(data: bytes, file_format: str) -> str:
    try:
        values = []
        if file_format == "CSV":
            text = data.decode("utf-8-sig", "replace")
            values = [cell for row in csv.reader(io.StringIO(text)) for cell in row]
        elif file_format == "XLSX":
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            for sheet in workbook:
                values.extend(str(cell.value) for row in sheet.iter_rows() for cell in row
                              if cell.value is not None)
            workbook.close()
        elif file_format == "XLS":
            workbook = open_workbook(file_contents=data)
            for sheet in workbook.sheets():
                values.extend(str(sheet.cell_value(row, col))
                              for row in range(sheet.nrows) for col in range(sheet.ncols))
        else:
            raise FingerprintError(f"Unsupported spreadsheet format: {file_format}")
        normalized = [_normalized_text(value) for value in values]
        return _simhash(token for value in normalized for token in value.split())
    except FingerprintError:
        raise
    except Exception as exc:
        raise FingerprintError(f"Spreadsheet could not be processed: {exc}") from exc


def compute_generic_fingerprint(data: bytes, file_format: str) -> str:
    if file_format in {"PDF", "DOCX", "DOC", "TXT"}:
        return _document_fingerprint(data, file_format)
    if file_format in {"MP4", "AVI", "MOV", "MKV"}:
        return _video_fingerprint(data, file_format)
    if file_format in {"MP3", "WAV", "AAC", "FLAC"}:
        return _audio_fingerprint(data, file_format)
    if file_format in {"ZIP", "RAR", "7Z"}:
        return _archive_fingerprint(data, file_format)
    if file_format in {"XLSX", "XLS", "CSV"}:
        return _spreadsheet_fingerprint(data, file_format)
    raise FingerprintError(f"Unsupported generic format: {file_format}")
