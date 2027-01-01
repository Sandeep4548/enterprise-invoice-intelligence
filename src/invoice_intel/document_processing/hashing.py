"""Lightweight perceptual image hashing (`dHash`) using Pillow only."""

from __future__ import annotations

from PIL import Image


def compute_dhash(image: Image.Image, *, hash_size: int = 8) -> str:
    """Compute a difference hash (`dHash`) as a lowercase hexadecimal string.

    With `hash_size=8`, returns a 16-character (64-bit) hex digest suitable for
    detecting visually similar or re-scanned invoice pages.
    """
    if hash_size < 4 or hash_size > 16:
        raise ValueError("hash_size must be between 4 and 16.")

    grayscale = image.convert("L").resize(
        (hash_size + 1, hash_size), Image.Resampling.LANCZOS
    )
    pixels = list(grayscale.getdata())
    width = hash_size + 1

    bits = 0
    for row in range(hash_size):
        row_offset = row * width
        for col in range(hash_size):
            left = pixels[row_offset + col]
            right = pixels[row_offset + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)

    hex_width = (hash_size * hash_size + 3) // 4
    return f"{bits:0{hex_width}x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Compute bit-level Hamming distance between two equal-length hex hashes."""
    if len(hash_a) != len(hash_b):
        raise ValueError("Perceptual hashes must have equal length.")
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
