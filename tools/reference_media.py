"""Decode browser frames into small metadata-free JPEGs; never store video bytes."""
import base64
import binascii
import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from backend.store import DomainError

MAX_FRAME_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 16_000_000


def normalize_frame(data_url):
    try:
        prefix, encoded = data_url.split(',', 1)
        formats = {'data:image/jpeg;base64': 'JPEG', 'data:image/png;base64': 'PNG',
                   'data:image/webp;base64': 'WEBP'}
        if prefix not in formats or len(encoded) > 4 * ((MAX_FRAME_BYTES + 2) // 3):
            raise ValueError()
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_FRAME_BYTES:
            raise ValueError()
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.format != formats[prefix] or source.width * source.height > MAX_PIXELS:
                    raise ValueError()
                source.load()
                image = ImageOps.exif_transpose(source).convert('RGB')
                image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                output = io.BytesIO()
                # Do not carry source.info, EXIF, ICC or text into the saved file.
                clean = Image.new('RGB', image.size)
                clean.paste(image)
                clean.save(output, format='JPEG', quality=88)
                rgb = clean.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
                return output.getvalue(), {'width': clean.width, 'height': clean.height,
                                          'mean_color': '#%02x%02x%02x' % rgb}, len(raw)
    except (ValueError, TypeError, binascii.Error, OSError, UnidentifiedImageError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise DomainError('REFERENCE_MEDIA_INVALID', '参考帧须为有效图片，每帧不超过2 MiB和1600万像素', 422)


def frame_data_url(path):
    if path.is_symlink() or not path.is_file():
        raise DomainError('REFERENCE_MEDIA_MISSING', '参考帧文件不存在或路径无效', 404)
    return 'data:image/jpeg;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
