import io
import os

from PIL import Image
from pypdf import PdfWriter

from tests.helpers import make_image, to_bytes, upload


def uploaded(res):
    return res.get_json()["data"]["uploaded"]


def test_identical_images_different_filenames_are_exact_duplicates(client):
    data = to_bytes(make_image(1))
    first = uploaded(upload(client, [("evidence_a.png", data)]))[0]
    res = upload(client, [("completely_different_name.png", data)])
    second = uploaded(res)[0]
    assert res.status_code == 201
    assert second["duplicate_status"] == "exact_duplicate"
    assert second["duplicate_of"] == first["id"]
    assert second["related_evidence"][0]["classification"] == "Exact Duplicate"
    assert second["related_evidence"][0]["sha256_match"] is True


def test_same_bytes_with_different_extension_are_exact_duplicates(client):
    data = to_bytes(make_image(1), "PNG")
    upload(client, [("photo.png", data)])
    second = uploaded(upload(client, [("photo_renamed.jpg", data)]))[0]   # extension lies, bytes identical
    assert second["duplicate_status"] == "exact_duplicate"
    assert second["file_format"] == "PNG"   # real format is detected from content


def test_same_picture_in_different_formats_is_near_not_exact(client):
    img = make_image(1)
    upload(client, [("a.png", to_bytes(img, "PNG"))])
    second = uploaded(upload(client, [("a.jpg", to_bytes(img, "JPEG", quality=95))]))[0]
    assert second["duplicate_status"] == "near_duplicate"
    assert second["related_evidence"][0]["sha256_match"] is False


def test_resized_version_is_near_duplicate(client):
    img = make_image(1)
    upload(client, [("orig.png", to_bytes(img))])
    second = uploaded(upload(client, [("small.png", to_bytes(img.resize((128, 128))))]))[0]
    assert second["duplicate_status"] == "near_duplicate"
    assert second["related_evidence"][0]["classification"] == "Near Duplicate"


def test_compressed_version_is_near_duplicate(client):
    img = make_image(1)
    upload(client, [("orig.png", to_bytes(img))])
    second = uploaded(upload(client, [("low.jpg", to_bytes(img, "JPEG", quality=25))]))[0]
    assert second["duplicate_status"] == "near_duplicate"


def test_unrelated_images_are_not_matched(client):
    upload(client, [("a.png", to_bytes(make_image(1)))])
    second = uploaded(upload(client, [("b.png", to_bytes(make_image(99)))]))[0]
    assert second["duplicate_status"] == "unique"
    assert second["related_evidence"] == []
    res = client.get("/api/similarities?include_no_match=true").get_json()["data"]
    assert res["items"][0]["classification"] == "No Match"


def test_multiple_images_in_one_upload(client):
    img = make_image(1)
    res = upload(client, [("a.png", to_bytes(img)), ("b.png", to_bytes(img)),
                          ("c.png", to_bytes(make_image(99)))])
    body = res.get_json()["data"]
    assert res.status_code == 201
    assert body["summary"] == {"received": 3, "accepted": 3, "rejected": 0}
    assert len({u["id"] for u in body["uploaded"]}) == 3


def test_partial_failure_keeps_valid_files(client):
    res = upload(client, [("good.png", to_bytes(make_image(1))), ("bad.png", b"not an image at all")])
    body = res.get_json()["data"]
    assert res.status_code == 201
    assert body["summary"]["accepted"] == 1 and body["rejected"][0]["code"] == "INVALID_IMAGE"


def test_invalid_image_content_rejected(client):
    res = upload(client, [("fake.png", b"this is plain text")])
    assert res.status_code == 422
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "INVALID_IMAGE"


def test_corrupted_image_rejected(client):
    data = to_bytes(make_image(1), "JPEG")
    res = upload(client, [("broken.jpg", data[: len(data) // 2])])
    assert res.status_code == 422
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] in {"CORRUPTED_IMAGE", "INVALID_IMAGE"}


def test_unsupported_extension_rejected(client):
    res = upload(client, [("notes.exe", b"hello")])
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "UNSUPPORTED_EXTENSION"


def test_unsupported_format_with_image_extension_rejected(client):
    res = upload(client, [("sneaky.png", b"<svg><text>not an image</text></svg>")])
    assert res.status_code == 422
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "INVALID_IMAGE"


def test_empty_file_rejected(client):
    res = upload(client, [("empty.png", b"")])
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "EMPTY_FILE"


def test_empty_upload_request(client):
    res = client.post("/api/evidence/upload")
    assert res.status_code == 400 and res.get_json()["error"]["code"] == "NO_FILES"
    res = client.post("/api/evidence/upload", data={}, content_type="multipart/form-data")
    assert res.status_code == 400


def test_too_many_files_rejected(app, client):
    app.config["MAX_FILES_PER_UPLOAD"] = 2
    img = to_bytes(make_image(1))
    res = upload(client, [(f"{i}.png", img) for i in range(3)])
    assert res.status_code == 400 and res.get_json()["error"]["code"] == "TOO_MANY_FILES"


def test_oversized_file_rejected(app, client):
    app.config["MAX_FILE_SIZE_MB"] = 1
    res = upload(client, [("big.png", b"0" * (1024 * 1024 + 10))])
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "FILE_TOO_LARGE"


def test_image_dimension_limit(app, client):
    app.config["MAX_IMAGE_DIMENSION"] = 100
    res = upload(client, [("large.png", to_bytes(make_image(1, (256, 256))))])
    assert res.get_json()["error"]["details"]["rejected"][0]["code"] == "IMAGE_TOO_LARGE"


def test_path_traversal_filename_is_safe(app, client):
    data = to_bytes(make_image(1))
    item = uploaded(upload(client, [("../../../etc/evil.png", data)]))[0]
    assert item["original_filename"] == "evil.png"
    stored = os.listdir(app.config["EVIDENCE_DIR"])
    assert len(stored) == 1 and stored[0].startswith(item["id"])
    assert "evil" not in stored[0]


def test_same_filename_never_overwrites(app, client):
    upload(client, [("same.png", to_bytes(make_image(1)))])
    upload(client, [("same.png", to_bytes(make_image(99)))])
    assert len(os.listdir(app.config["EVIDENCE_DIR"])) == 2


def test_stored_file_matches_upload_and_no_paths_leak(app, client):
    data = to_bytes(make_image(1))
    item = uploaded(upload(client, [("a.png", data)]))[0]
    assert "stored_filename" not in item and app.config["EVIDENCE_DIR"] not in str(item)
    assert client.get(item["image_url"]).data == data


def test_transparent_png_and_tiff_bmp_webp_supported(client):
    img = make_image(1)
    files = [("a.png", to_bytes(img.convert("RGBA"))), ("b.bmp", to_bytes(img, "BMP")),
             ("c.tif", to_bytes(img, "TIFF")), ("d.webp", to_bytes(img, "WEBP"))]
    assert upload(client, files).get_json()["data"]["summary"]["accepted"] == 4


def test_gif_supported(client):
    gif = to_bytes(make_image(1), "GIF")
    item = uploaded(upload(client, [("animation.gif", gif)]))[0]
    assert item["file_format"] == "GIF"
    assert item["category"] == "image"


def test_generic_formats_supported_and_exact_duplicates(client):
    formats = [
        "pdf", "docx", "doc", "txt", "mp3", "wav", "aac", "flac",
        "mp4", "avi", "mov", "mkv", "zip", "rar", "7z", "xlsx", "xls", "csv",
    ]
    from services.file_processor import validate_generic_file
    for ext in formats:
        assert validate_generic_file(
            b"content", f"sample.{ext}",
            allowed_extensions=set(formats), max_size_bytes=1024) == ext

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    pdf = io.BytesIO()
    writer.write(pdf)
    first = uploaded(upload(client, [("original.pdf", pdf.getvalue())]))[0]
    duplicate = uploaded(upload(client, [("copy.pdf", pdf.getvalue())]))[0]
    assert duplicate["duplicate_status"] == "exact_duplicate"
    assert duplicate["duplicate_of"] == first["id"]
    assert duplicate["related_evidence"][0]["classification"] == "Exact Duplicate"


def test_generic_files_are_not_visually_matched(client):
    upload(client, [("a.txt", b"alpha")])
    second = uploaded(upload(client, [("b.txt", b"beta")]))[0]
    assert second["duplicate_status"] == "unique"
    assert second["related_evidence"] == []


def test_generic_text_files_can_be_near_matches(client):
    upload(client, [("a.txt", b"the quick brown fox jumps over the lazy dog")])
    second = uploaded(upload(client, [
        ("b.txt", b"the quick brown fox jumps over a lazy dog")
    ]))[0]
    assert second["duplicate_status"] == "near_duplicate"
    assert second["related_evidence"][0]["classification"] == "Near Duplicate"
