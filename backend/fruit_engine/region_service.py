"""Validate Gemini localization and map regions to the original oriented pixels."""

from hashlib import sha256

from image_service import Media, jpeg, oriented_rgb, validate_upload


def pixels(region, image):
    y0, x0, y1, x1 = region.box_2d
    if region.source_id != image.image_id or not (0 <= x0 < x1 <= 1000 and 0 <= y0 < y1 <= 1000):
        return None
    x0, x1 = image.width * x0 // 1000, image.width * x1 // 1000
    y0, y1 = image.height * y0 // 1000, image.height * y1 // 1000
    return (x0, y0, x1, y1) if min(x1 - x0, y1 - y0) >= 48 else None


def overlap(a, b):
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return intersection / min(area(a), area(b))


def distinct_bunch_boxes(regions, image):
    boxes = [pixels(region, image) for region in regions[:4]]
    if not 2 <= len(boxes) or len(regions) > 4 or any(box is None for box in boxes):
        return []
    if any(overlap(a, b) > 0.25 for i, a in enumerate(boxes) for b in boxes[:i]):
        return []
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def focused_media(image, regions, settings):
    boxes = list(dict.fromkeys(box for region in regions if (box := pixels(region, image))))
    oriented = oriented_rgb(image.original)
    parts = []
    for index, box in enumerate(boxes[:2], 1):
        crop = oriented.crop(box)
        crop.thumbnail((settings.max_side, settings.max_side))
        parts.append(Media(f"{image.image_id}-F{index}", image.image_id, image.filename,
                           "Targeted inspection close-up", jpeg(crop), crop.size, box))
    return parts


def isolate_bunch(image, box, settings):
    if min(box[2] - box[0], box[3] - box[1]) < 48:
        raise ValueError("A bunch region must be at least 48 pixels wide and tall.")
    original = oriented_rgb(image.original)
    cropped = original.crop(box)
    region_key = sha256(f"{image.image_id}/{box}".encode()).hexdigest()[:10]
    return validate_upload(jpeg(cropped), f"{image.filename} · Bunch {region_key}.jpg", settings)
