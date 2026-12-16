from pathlib import Path
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError


def validate_login_background(value):
    if not value:
        return
    if value.size > 8 * 1024 * 1024:
        raise ValidationError("Choose a photo smaller than 8 MB.")
    expected = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
    extension = Path(value.name).suffix.lower()
    if extension not in expected:
        raise ValidationError("Upload a JPG, PNG or WebP photograph.")
    try:
        value.seek(0)
        with Image.open(value) as image:
            if image.format != expected[extension] or image.width * image.height > 25000000:
                raise ValidationError("Choose a matching image format, up to 25 megapixels.")
            image.verify()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValidationError("This is not a valid photograph.") from exc
    finally:
        value.seek(0)
