import pytest
from PIL import Image

from services.hash_service import (compute_perceptual_hashes, hamming_distance, sha256_hex,
                                   similarity_score)
from services.image_processor import normalize_for_hashing, sanitize_filename
from tests.helpers import make_image, to_bytes


def hashes(img):
    return compute_perceptual_hashes(normalize_for_hashing(img))


def test_sha256_identical_bytes_match_and_differ_otherwise():
    data = to_bytes(make_image(1))
    assert sha256_hex(data) == sha256_hex(bytes(data))
    assert sha256_hex(data) != sha256_hex(to_bytes(make_image(1), "JPEG"))


def test_hamming_distance_values():
    assert hamming_distance("0" * 16, "0" * 16) == 0
    assert hamming_distance("0" * 16, "f" * 16) == 64
    assert hamming_distance("0" * 15 + "1", "0" * 16) == 1
    with pytest.raises(ValueError):
        hamming_distance("00", "0000")


def test_similarity_score_bounds():
    assert similarity_score(0, 0) == 100.0
    assert similarity_score(64, 64) == 0.0
    assert 0 < similarity_score(10, 10) < 100


def test_hash_format_is_64_bit_hex():
    p, d = hashes(make_image(1))
    assert len(p) == 16 and len(d) == 16
    int(p, 16), int(d, 16)


def test_resized_and_compressed_hashes_are_close():
    base = make_image(1)
    p0, d0 = hashes(base)
    p1, d1 = hashes(base.resize((128, 128)))
    jpeg = Image.open(__import__("io").BytesIO(to_bytes(base, "JPEG", quality=30)))
    p2, d2 = hashes(jpeg)
    assert hamming_distance(p0, p1) <= 5 and hamming_distance(d0, d1) <= 5
    assert hamming_distance(p0, p2) <= 5 and hamming_distance(d0, d2) <= 5


def test_unrelated_images_are_far_apart():
    p0, d0 = hashes(make_image(1))
    p1, d1 = hashes(make_image(99))
    assert (hamming_distance(p0, p1) + hamming_distance(d0, d1)) / 2 > 10


def test_normalize_handles_transparency_and_palette():
    rgba = Image.new("RGBA", (64, 64), (255, 0, 0, 0))
    assert normalize_for_hashing(rgba).size == (256, 256)
    assert normalize_for_hashing(make_image(1).convert("P")).mode == "L"


def test_sanitize_filename_blocks_path_traversal():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\win\\evil.png") == "evil.png"
    assert sanitize_filename("a\x00b.png") == "ab.png"
    assert sanitize_filename("") == "unnamed"
    assert len(sanitize_filename("x" * 500 + ".png")) <= 200
