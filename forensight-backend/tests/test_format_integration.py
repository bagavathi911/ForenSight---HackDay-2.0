import io
import os
import sqlite3
import subprocess
import tempfile
import zipfile
from pathlib import Path

import py7zr
import pytest
from docx import Document
from imageio_ffmpeg import get_ffmpeg_exe
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from tests.helpers import make_image, to_bytes, upload


FIXTURES = Path(__file__).with_name("fixtures")
FFMPEG = get_ffmpeg_exe()

FORMAT_CASES = [
    ("jpg", "JPEG", "image"),
    ("jpeg", "JPEG", "image"),
    ("png", "PNG", "image"),
    ("webp", "WEBP", "image"),
    ("bmp", "BMP", "image"),
    ("tif", "TIFF", "image"),
    ("tiff", "TIFF", "image"),
    ("gif", "GIF", "image"),
    ("mp4", "MP4", "Videos"),
    ("avi", "AVI", "Videos"),
    ("mov", "MOV", "Videos"),
    ("mkv", "MKV", "Videos"),
    ("pdf", "PDF", "Documents"),
    ("docx", "DOCX", "Documents"),
    ("doc", "DOC", "Documents"),
    ("txt", "TXT", "Documents"),
    ("mp3", "MP3", "Audio"),
    ("wav", "WAV", "Audio"),
    ("aac", "AAC", "Audio"),
    ("flac", "FLAC", "Audio"),
    ("zip", "ZIP", "Archives"),
    ("rar", "RAR", "Archives"),
    ("7z", "7Z", "Archives"),
    ("xlsx", "XLSX", "Spreadsheets"),
    ("xls", "XLS", "Spreadsheets"),
    ("csv", "CSV", "Spreadsheets"),
]


def _pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Type0"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def _docx(text):
    document = Document()
    document.add_paragraph(text)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _xlsx(value):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", value])
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def _zip(text):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("report.txt", text)
    return output.getvalue()


def _7z(text):
    with tempfile.NamedTemporaryFile(delete=False) as source:
        source.write(text.encode())
        source_path = source.name
    output = io.BytesIO()
    try:
        with py7zr.SevenZipFile(output, "w") as archive:
            archive.write(source_path, "report.txt")
    finally:
        os.remove(source_path)
    return output.getvalue()


def _video(ext, quality):
    codec = "mpeg4" if ext == "avi" else "libx264"
    command = [
        FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:d=1:r=10",
        "-c:v", codec,
    ]
    if codec == "libx264":
        command += ["-crf", str(quality)]
    else:
        command += ["-q:v", str(quality)]
    command += ["-pix_fmt", "yuv420p"]
    if ext in {"mp4", "mov"}:
        command += ["-movflags", "frag_keyframe+empty_moov"]
    command += ["-f", {"mp4": "mp4", "mov": "mov", "mkv": "matroska", "avi": "avi"}[ext],
                "pipe:1"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def _audio(ext, frequency):
    fmt = {"mp3": "mp3", "wav": "wav", "aac": "adts", "flac": "flac"}[ext]
    command = [
        FFMPEG, "-v", "error", "-f", "lavfi",
        "-i", f"sine=frequency={frequency}:duration=1",
        "-f", fmt,
    ]
    if ext == "aac":
        command += ["-c:a", "aac"]
    command += ["pipe:1"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def make_pair(ext):
    if ext in {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif"}:
        fmt = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP",
               "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF", "gif": "GIF"}[ext]
        image = make_image(1)
        return to_bytes(image, fmt), to_bytes(image.resize((128, 128)), fmt)
    if ext == "pdf":
        return (_pdf("the quick brown fox jumps over the lazy dog"),
                _pdf("the quick brown fox jumps over a lazy dog"))
    if ext == "docx":
        return (_docx("the quick brown fox jumps over the lazy dog"),
                _docx("the quick brown fox jumps over a lazy dog"))
    if ext == "doc":
        return ((FIXTURES / "legacy-normal.doc").read_bytes(),
                (FIXTURES / "legacy-upper.doc").read_bytes())
    if ext == "txt":
        return (b"the quick brown fox jumps over the lazy dog",
                b"the quick brown fox jumps over a lazy dog")
    if ext in {"mp4", "mov", "mkv"}:
        return _video(ext, 18), _video(ext, 20)
    if ext == "avi":
        return _video(ext, 1), _video(ext, 5)
    if ext in {"mp3", "wav", "aac", "flac"}:
        return _audio(ext, 440), _audio(ext, 445)
    if ext == "zip":
        return _zip("alpha beta gamma"), _zip("alpha beta delta")
    if ext == "7z":
        return _7z("alpha beta gamma"), _7z("alpha beta delta")
    if ext == "rar":
        return ((FIXTURES / "ctime0.rar").read_bytes(),
                (FIXTURES / "ctime1.rar").read_bytes())
    if ext == "xlsx":
        return _xlsx(10), _xlsx(11)
    if ext == "xls":
        return ((FIXTURES / "date1900.xls").read_bytes(),
                (FIXTURES / "date1904.xls").read_bytes())
    if ext == "csv":
        return (b"Name,Value\nAlpha,10", b"Name,Value\nAlpha,11")
    raise AssertionError(f"Missing pair builder for {ext}")


def upload_case(client, case_id, folder_id, filename, data):
    return client.post(
        f"/api/cases/{case_id}/upload",
        data={"folder_id": folder_id, "files": [(io.BytesIO(data), filename)]},
        content_type="multipart/form-data")


@pytest.mark.parametrize("ext,expected_format,category", FORMAT_CASES)
def test_every_format_end_to_end(app, client, ext, expected_format, category):
    base, near = make_pair(ext)
    case = client.post("/api/cases", json={"name": f"Audit {ext}"}).get_json()["data"]
    folder = client.post(
        f"/api/cases/{case['id']}/folders", json={"name": "Evidence"}).get_json()["data"]
    first_res = upload_case(client, case["id"], folder["id"], f"first.{ext}", base)
    exact_res = upload_case(client, case["id"], folder["id"], f"exact.{ext}", base)
    near_res = upload_case(client, case["id"], folder["id"], f"near.{ext}", near)

    assert first_res.status_code == 201
    assert exact_res.status_code == 201
    assert near_res.status_code == 201
    first = first_res.get_json()["data"]["uploaded"][0]
    exact = exact_res.get_json()["data"]["uploaded"][0]
    near_item = near_res.get_json()["data"]["uploaded"][0]

    assert first["file_format"] == expected_format
    assert first["category"] == category
    assert first["case_id"] == case["id"]
    assert first["folder_id"] == folder["id"]
    assert exact["duplicate_status"] == "exact_duplicate"
    assert exact["duplicate_of"] == first["id"]
    assert exact["related_evidence"][0]["sha256_match"] is True
    assert exact["related_evidence"][0]["similarity_score"] == 100.0
    assert near_item["duplicate_status"] == "near_duplicate"
    assert near_item["cluster_id"] is not None

    detail = client.get(f"/api/evidence/{near_item['id']}").get_json()["data"]
    assert detail["file_format"] == expected_format
    assert detail["category"] == category
    assert detail["duplicate_status"] == "near_duplicate"
    assert detail["cluster_id"] == near_item["cluster_id"]
    assert client.get(detail["image_url"]).data == near

    comparisons = client.get("/api/similarities?include_no_match=true").get_json()["data"]["items"]
    exact_pair = next(r for r in comparisons
                      if {r["evidence_id_1"], r["evidence_id_2"]} == {first["id"], exact["id"]})
    near_pair = next(r for r in comparisons
                     if {r["evidence_id_1"], r["evidence_id_2"]} == {first["id"], near_item["id"]})
    assert exact_pair["sha256_match"] is True
    assert exact_pair["classification"] == "Exact Duplicate"
    assert exact_pair["similarity_score"] == 100.0
    assert near_pair["sha256_match"] is False
    assert near_pair["classification"] == "Near Duplicate"
    mean = (near_pair["phash_distance"] + near_pair["dhash_distance"]) / 2
    assert near_pair["similarity_score"] == round(100 * (1 - mean / 64), 1)

    clusters = client.get("/api/clusters").get_json()["data"]["items"]
    cluster = next(c for c in clusters if near_item["id"] in c["member_ids"])
    assert {first["id"], exact["id"], near_item["id"]} <= set(cluster["member_ids"])

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    rows = conn.execute(
        "SELECT id, file_format, sha256, phash, dhash FROM evidence "
        "WHERE id IN (?, ?, ?) ORDER BY id",
        (first["id"], exact["id"], near_item["id"])).fetchall()
    assert len(rows) == 3
    assert all(row[1] == expected_format for row in rows)
    assert conn.execute(
        "SELECT COUNT(*) FROM comparisons").fetchone()[0] == 3


def test_frontend_serves_generic_file_compatibility(client):
    html = client.get("/").get_data(as_text=True)
    assert 'e.category === "image"' in html
    assert "file-preview" in html
    assert "download" in html
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    checked = subprocess.run(
        ["node", "--check", "-"], input=script, text=True, encoding="utf-8",
        capture_output=True)
    assert checked.returncode == 0, checked.stderr
