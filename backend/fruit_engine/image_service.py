"""Validate uploads and prepare diagnostic images without altering originals."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageCms, ImageFilter, ImageOps, ImageStat

from config import Settings

FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}


@dataclass(frozen=True)
class UploadedImage:
    image_id: str
    filename: str
    digest: str
    original: bytes
    width: int
    height: int
    preview: bytes
    quality_issues: tuple[str, ...]


@dataclass(frozen=True)
class Media:
    source_id: str
    image_id: str
    filename: str
    label: str
    data: bytes
    size: tuple[int, int]
    box: tuple[int, int, int, int] | None = None


def oriented_rgb(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as source:
        # Only orientation affects the pixels. Re-serializing unrelated camera GPS
        # metadata can fail even when the JPEG itself decodes correctly.
        orientation = source.getexif().get(274)
        transform = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                     4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
                     6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
                     8: Image.Transpose.ROTATE_90}.get(orientation)
        image = source.transpose(transform) if transform is not None else source
        rgba = image.convert("RGBA")
        color = rgba.convert("RGB")
        profile = source.info.get("icc_profile")
        if profile:
            try:
                profile_source = image if image.mode in {"RGB", "CMYK", "L"} else color
                color = ImageCms.profileToProfile(
                    profile_source, BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
                )
            except (ImageCms.PyCMSError, OSError, ValueError):
                pass
        return Image.composite(color, Image.new("RGB", color.size, "white"), rgba.getchannel("A"))


def jpeg(image: Image.Image, quality: int = 95) -> bytes:
    with BytesIO() as buffer:
        image.save(buffer, "JPEG", quality=quality, subsampling=0)
        return buffer.getvalue()


def validate_upload(data: bytes, filename: str, settings: Settings) -> UploadedImage:
    expected = FORMATS.get(Path(filename).suffix.lower())
    if expected is None:
        raise ValueError("Choose a JPEG, PNG, or WebP image.")
    if not data or len(data) > settings.max_mb * 1024**2:
        raise ValueError(f"Choose a nonempty image no larger than {settings.max_mb} MB.")
    try:
        with Image.open(BytesIO(data)) as source:
            if source.format != expected:
                raise ValueError("The file contents do not match the filename extension.")
            if getattr(source, "is_animated", False):
                raise ValueError("Choose a still image.")
            if source.width * source.height > settings.max_megapixels * 1_000_000:
                raise ValueError(f"Choose an image within {settings.max_megapixels} megapixels.")
            source.verify()
        image = oriented_rgb(data)
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("The image could not be decoded. Export a fresh copy and try again.") from None

    width, height = image.size
    issues = []
    if min(image.size) < 384:
        issues.append("Low source resolution")
    gray = image.convert("L")
    gray.thumbnail((640, 640))
    histogram = gray.histogram()
    if sum(histogram[:35]) / (gray.width * gray.height) > 0.65:
        issues.append("Mostly dark pixels")
    if sum(histogram[231:]) / (gray.width * gray.height) > 0.65:
        issues.append("Mostly bright pixels")
    edges = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(1)))
    if ImageStat.Stat(edges).mean[0] < 1.5:
        issues.append("Low edge detail or possible blur")
    image.thumbnail((600, 600))
    digest = sha256(data).hexdigest()
    return UploadedImage(
        f"IMG-{digest[:16]}", filename, digest, data, width, height, jpeg(image, 88), tuple(issues)
    )


def prepare_media(
    item: UploadedImage, settings: Settings, crop_mode: str = "Off",
    roi: tuple[int, int, int, int] | None = None,
) -> list[Media]:
    image = oriented_rgb(item.original)
    full = image.copy()
    full.thumbnail((settings.max_side, settings.max_side))
    media = [Media(item.image_id, item.image_id, item.filename, "Full image", jpeg(full), full.size)]
    width, height = image.size
    if crop_mode == "Selected region":
        if roi is None:
            raise ValueError("Select a crop before starting.")
        x0, y0, x1, y1 = roi
        if not (0 <= x0 < x1 <= 100 and 0 <= y0 < y1 <= 100):
            raise ValueError("Crop bounds must be increasing percentages between 0 and 100.")
        boxes = [(width * x0 // 100, height * y0 // 100, width * x1 // 100, height * y1 // 100)]
    elif crop_mode == "Overlapping regions" and min(width, height) >= 480:
        left, top = width * 2 // 5, height * 2 // 5
        boxes = [
            (0, 0, width - left, height - top), (left, 0, width, height - top),
            (0, top, width - left, height), (left, top, width, height),
        ]
    else:
        boxes = []

    for index, box in enumerate(boxes, 1):
        if box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError("The selected crop is too small at the source resolution.")
        crop = image.crop(box)
        crop.thumbnail((settings.max_side, settings.max_side))
        media.append(Media(
            f"{item.image_id}-C{index}", item.image_id, item.filename,
            f"Crop {index}", jpeg(crop), crop.size, box,
        ))
    return media
