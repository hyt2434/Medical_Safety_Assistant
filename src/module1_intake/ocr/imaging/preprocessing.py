"""Second OCR variant: deskew and text-height upscale, without page cropping.

Tesseract reads best when characters are roughly 20-35 px tall, but phone
photos of prescriptions often carry 6-12 px text. Measured on the local
evaluation set (apps/backend/scripts/evaluate_ocr.py), this variant:
1. estimates skew from text-line projection profiles and rotates only for
   0.5-10 degrees (larger angles are more likely layout than tilt), and
2. upscales so the median character height is about 32 px. It never reduces
   resolution, never crops, thresholds or sharpens.
"""
import math

import cv2
import numpy as np
from PIL import Image, ImageOps

TARGET_TEXT_HEIGHT = 32
MAX_SCALE = 4.0
MAX_PIXELS = 20_000_000
MIN_SKEW, MAX_SKEW = 0.5, 10.0


def text_height(gray):
    """Median height of character-like connected components, or None."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    _, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    h = stats[1:, cv2.CC_STAT_HEIGHT]
    w = stats[1:, cv2.CC_STAT_WIDTH]
    area = stats[1:, cv2.CC_STAT_AREA]
    keep = ((h >= 4) & (h <= gray.shape[0] / 15) & (w <= h * 3) & (area >= 8)
            & (area / np.maximum(1, w * h) > 0.12))
    if keep.sum() < 20:
        return None
    return float(np.median(h[keep]))


def skew_angle(gray):
    """Angle (degrees) whose rotation gives the sharpest horizontal text lines."""
    factor = min(1.0, 1000 / max(gray.shape))
    small = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    _, binary = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if not binary.any():
        return 0.0
    centre = (binary.shape[1] / 2, binary.shape[0] / 2)
    best, best_score = 0.0, -1.0
    for angle in np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 0.25):
        matrix = cv2.getRotationMatrix2D(centre, float(angle), 1)
        rotated = cv2.warpAffine(binary, matrix, binary.shape[::-1], flags=cv2.INTER_NEAREST)
        profile = rotated.sum(axis=1, dtype=np.float64)
        score = float(np.sum(np.diff(profile) ** 2))
        if score > best_score:
            best, best_score = float(angle), score
    return best


def _rotation(gray, angle):
    """Rotate on an enlarged canvas so no content is cut. Returns image and 3x3 map."""
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    nw, nh = int(math.ceil(h * sin + w * cos)), int(math.ceil(h * cos + w * sin))
    matrix[0, 2] += nw / 2 - w / 2
    matrix[1, 2] += nh / 2 - h / 2
    rotated = cv2.warpAffine(gray, matrix, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return rotated, np.vstack([matrix, [0, 0, 1]])


def remove_table_lines(gray, text_px):
    """Paint long horizontal/vertical rules with the paper colour.

    Horizontal strokes must span ten character heights and vertical ones six,
    far longer than any letter, digit, dash or blurred word run, so text is
    untouched. Table rules otherwise make Tesseract split cells into separate
    blocks and drop columns; paper edges against a desk add similar noise.
    Measured trade-off: on one 359 px photo, dotted fill lines next to text
    were also removed and one item was lost. Returns (image, removed).
    """
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                  cv2.getStructuringElement(cv2.MORPH_RECT, (max(60, int(text_px * 10)), 1)))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, int(text_px * 6)))))
    mask = cv2.dilate(cv2.bitwise_or(horizontal, vertical), np.ones((3, 3), np.uint8))
    if not mask.any():
        return gray, False
    cleaned = gray.copy()
    cleaned[mask > 0] = int(np.percentile(gray, 90))
    return cleaned, True


def preprocess_document(source, destination):
    with Image.open(source) as image:
        gray = np.asarray(ImageOps.exif_transpose(image).convert('L'))
    h, w = gray.shape
    transform = np.eye(3)
    operations = ['grayscale']

    angle = skew_angle(gray)
    deskew = 'not_applied'
    if MIN_SKEW <= abs(angle) <= MAX_SKEW:
        gray, rotation = _rotation(gray, angle)
        transform = rotation @ transform
        operations.append('deskew')
        deskew = {'angle_degrees': angle, 'canvas': 'expanded_with_replicated_border'}

    height = text_height(gray)
    gh, gw = gray.shape
    scale = 1.0
    if height:
        scale = min(MAX_SCALE, TARGET_TEXT_HEIGHT / height, math.sqrt(MAX_PIXELS / (gw * gh)))
    if scale > 1.05:
        nw, nh = round(gw * scale), round(gh * scale)
        gray = cv2.resize(gray, (nw, nh), interpolation=cv2.INTER_CUBIC)
        transform = np.diag([nw / gw, nh / gh, 1.0]) @ transform
        operations.append('upscale')
    if height:
        gray, removed = remove_table_lines(gray, height * max(scale, 1.0))
        if removed:
            operations.append('table_lines_removed')
    Image.fromarray(gray).save(destination)
    return {'version': 'deskew_text_height_v2', 'operations': operations,
            'source_size': [w, h], 'output_size': [gray.shape[1], gray.shape[0]],
            'source_to_output': [[round(float(v), 6) for v in row] for row in transform],
            'coordinate_space': 'preprocessed_image',
            'page_crop': 'disabled_to_preserve_content', 'deskew': deskew,
            'text_height_px': height, 'target_text_height_px': TARGET_TEXT_HEIGHT}
