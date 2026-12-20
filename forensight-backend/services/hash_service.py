"""SHA-256 (exact), pHash + dHash (perceptual), Hamming distance and similarity score."""
from __future__ import annotations

import hashlib

import imagehash
from PIL import Image

HASH_SIZE = 8                      # 8x8 -> 64-bit hashes (16 hex characters)
MAX_DISTANCE = HASH_SIZE * HASH_SIZE


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_perceptual_hashes(normalized: Image.Image) -> tuple[str, str]:
    """Return (phash_hex, dhash_hex) for an already-normalised image."""
    return (str(imagehash.phash(normalized, hash_size=HASH_SIZE)),
            str(imagehash.dhash(normalized, hash_size=HASH_SIZE)))


def hamming_distance(hex_a: str, hex_b: str) -> int:
    """Number of differing bits between two equal-length hex hashes."""
    if len(hex_a) != len(hex_b):
        raise ValueError("Hashes must have the same length.")
    return bin(int(hex_a, 16) ^ int(hex_b, 16)).count("1")


def similarity_score(phash_distance: int, dhash_distance: int) -> float:
    """Heuristic 0-100 score: 100 * (1 - mean Hamming distance / 64).

    This is NOT a probability and NOT proof of identical origin.
    """
    mean_distance = (phash_distance + dhash_distance) / 2
    return round(100.0 * (1 - mean_distance / MAX_DISTANCE), 1)
