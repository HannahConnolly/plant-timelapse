import logging
from datetime import date, datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

logger = logging.getLogger(__name__)

# Matches the filename format written by sensors/camera.py
PHOTO_DATE_FORMAT = "%m-%d-%Y"

# Discord webhook uploads fail with 413 above ~8 MB; stay safely under that.
MAX_GIF_BYTES = 7 * 1024 * 1024

# The newest frames are always kept at full quality and cadence.
RECENT_FULL_QUALITY_FRAMES = 30

# Degradation ladder, tried in order until the file fits: sample older frames
# more sparsely first, then shrink resolution, then reduce palette size.
# Each step is (stride for older frames, scale factor, palette colors).
_QUALITY_STEPS = [
    (1, 1.0, 256),
    (2, 1.0, 256),
    (3, 1.0, 256),
    (4, 1.0, 256),
    (6, 1.0, 256),
    (6, 0.75, 256),
    (6, 0.5, 256),
    (6, 0.5, 128),
    (8, 0.5, 64),
    (10, 0.4, 32),
]


def collect_photos(photos_dir: Path) -> list[tuple[date, Path]]:
    """Returns (date, path) pairs for every dated photo, oldest first."""
    photos = []

    for path in Path(photos_dir).glob("*.jpg"):
        try:
            photo_date = datetime.strptime(path.stem, PHOTO_DATE_FORMAT).date()
        except ValueError:
            continue  # Skip files that aren't daily captures (e.g. demo.jpg)
        photos.append((photo_date, path))

    return sorted(photos)


def _load_font(size: int) -> ImageFont.ImageFont:
    """Returns a scalable font; Pillow < 10.1 can't size its built-in default."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        pass
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def _label_frame(image: Image.Image, text: str) -> Image.Image:
    """Draws a date caption in the bottom-left corner of the frame."""
    frame = image.convert("RGB")
    draw = ImageDraw.Draw(frame)
    font_size = max(16, frame.height // 20)
    font = _load_font(font_size)

    margin = font_size // 2
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    x = margin
    y = frame.height - (bottom - top) - margin * 2
    draw.rectangle(
        (x - margin // 2, y - margin // 2, x + right + margin // 2, y + bottom + margin // 2),
        fill=(0, 0, 0),
    )
    draw.text((x, y), text, font=font, fill=(255, 255, 255))
    return frame


def _select_frames(frames: list, stride: int) -> list:
    """Keeps the newest frames intact and every `stride`th older one.

    The first and last frames are always kept.
    """
    if stride <= 1 or len(frames) <= RECENT_FULL_QUALITY_FRAMES:
        return frames
    older = frames[:-RECENT_FULL_QUALITY_FRAMES]
    return older[::stride] + frames[-RECENT_FULL_QUALITY_FRAMES:]


def _render_frames(
    selected: list[tuple[date, Image.Image]], scale: float, colors: int
) -> list[Image.Image]:
    rendered = []
    for photo_date, image in selected:
        if scale != 1.0:
            image = image.resize(
                (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
            )
        frame = _label_frame(image, photo_date.strftime("%a %b %d"))
        if colors < 256:
            frame = frame.quantize(colors=colors)
        rendered.append(frame)
    return rendered


def _save_gif(
    frames: list[Image.Image],
    output_path: Path,
    frame_duration_ms: int,
    final_frame_hold_ms: int,
) -> int:
    durations = [frame_duration_ms] * len(frames)
    durations[-1] = final_frame_hold_ms
    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return output_path.stat().st_size


def create_growth_animation(
    photos: list[tuple[date, Path]],
    output_path: Path,
    frame_duration_ms: int = 175,
    final_frame_hold_ms: int = 2000,
    max_width: int = 640,
    max_bytes: int = MAX_GIF_BYTES,
) -> Path | None:
    """Builds a looping GIF from dated photos. Returns the output path, or None if no frames loaded.

    The whole history is kept, but if the GIF would exceed `max_bytes` older frames
    are sampled more sparsely (newest frames stay intact), then resolution and
    colors are reduced, until the file fits.
    """
    loaded = []
    for photo_date, path in photos:
        try:
            with Image.open(path) as img:
                if img.width > max_width:
                    img = img.resize(
                        (max_width, round(img.height * max_width / img.width))
                    )
                loaded.append((photo_date, img.convert("RGB")))
        except (OSError, UnidentifiedImageError) as e:
            logger.warning(f"Skipping unreadable photo '{path}': {e}")

    if not loaded:
        logger.error("No readable photos available to build an animation.")
        return None

    # Keep every frame the same size as the first so the GIF doesn't jump around
    size = loaded[0][1].size
    loaded = [(d, i if i.size == size else i.resize(size)) for d, i in loaded]

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    for stride, scale, colors in _QUALITY_STEPS:
        frames = _render_frames(_select_frames(loaded, stride), scale, colors)
        size_bytes = _save_gif(frames, output_path, frame_duration_ms, final_frame_hold_ms)
        if size_bytes <= max_bytes:
            break
        logger.info(
            f"Animation is {size_bytes} bytes (> {max_bytes}) with stride={stride}, "
            f"scale={scale}, colors={colors}; reducing quality."
        )
    else:
        logger.warning(
            f"Animation is still {size_bytes} bytes, over the {max_bytes} byte cap, "
            "after maximum reduction."
        )

    logger.info(
        f"Saved {len(frames)}-frame growth animation ({size_bytes} bytes) to {output_path}"
    )
    return output_path
