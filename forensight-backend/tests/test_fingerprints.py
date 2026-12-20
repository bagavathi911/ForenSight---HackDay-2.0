import io
import zipfile

import cv2
import numpy as np
from openpyxl import Workbook

from services.fingerprint_service import compute_generic_fingerprint
from services.hash_service import hamming_distance


def test_document_text_near_fingerprint():
    a = compute_generic_fingerprint(b"the quick brown fox jumps over the lazy dog", "TXT")
    b = compute_generic_fingerprint(b"the quick brown fox jumps over a lazy dog", "TXT")
    assert hamming_distance(a, b) <= 12


def test_spreadsheet_normalized_cells_near_fingerprint():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 10])
    out = io.BytesIO()
    workbook.save(out)
    a = compute_generic_fingerprint(out.getvalue(), "XLSX")
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 11])
    out = io.BytesIO()
    workbook.save(out)
    b = compute_generic_fingerprint(out.getvalue(), "XLSX")
    assert hamming_distance(a, b) <= 12


def test_zip_content_near_fingerprint():
    def make(content):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr("report.txt", content)
        return out.getvalue()

    a = compute_generic_fingerprint(make("alpha beta gamma"), "ZIP")
    b = compute_generic_fingerprint(make("alpha beta delta"), "ZIP")
    assert hamming_distance(a, b) <= 12


def test_video_frame_fingerprint():
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(suffix=".avi", delete=False) as tmp:
        path = tmp.name
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 64))
    for value in (20, 40, 60, 80):
        writer.write(np.full((64, 64, 3), value, dtype=np.uint8))
    writer.release()
    with open(path, "rb") as f:
        data = f.read()
    os.remove(path)
    assert len(compute_generic_fingerprint(data, "AVI")) == 16


def test_wav_audio_fingerprint():
    import wave

    def wav_bytes(frequency):
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            samples = np.sin(np.arange(16000) * frequency * 2 * np.pi / 16000)
            wav.writeframes((samples * 30000).astype("<i2").tobytes())
        return out.getvalue()

    a = compute_generic_fingerprint(wav_bytes(440), "WAV")
    b = compute_generic_fingerprint(wav_bytes(445), "WAV")
    assert hamming_distance(a, b) <= 12
