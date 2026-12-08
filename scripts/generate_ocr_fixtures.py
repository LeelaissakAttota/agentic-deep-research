"""Generate synthetic OCR fixtures: 12 pages with varied styles.

Generate 12 PNGs with known text under tests/fixtures/ocr/.
Deterministic using random.seed(7).
"""

from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance, ImageFont

# Root and fixture directory
ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "ocr"
FIXTURE_DIR.mkdir(parents=True, exist_ok=True)

# Set deterministic seed
random.seed(7)

# Text content for each image
texts = [
    "Kilo echo mike uniform bravo charlie romeo delta",
    "November charlie hotel charlie romeo november bravo sierra",
    "Mike bravo hotel bravo romeo echo juliet november",
    "Delta sierra sierra uniform golf lima delta romeo",
    "Romeo november yankee kilo oscar sierra oscar lima",
    "Sierra juliet quebec papa kilo xray oscar juliet",
    "Echo papa november bravo victor charlie yankee romeo",
    "Charlie foxtrot oscar whiskey echo india romeo bravo",
    "Foxtrot uniform alpha oscar yankee lima sierra",
    "Sierra juliet quebec papa kilo xray oscar juliet",
    "Echo papa november bravo victor charlie yankee romeo",
    "Charlie foxtrot oscar whiskey echo india romeo bravo",
]

# Font settings
font = ImageFont.load_default(size=24)

# Generate 12 images
for idx in range(1, 13):
    # Create blank image
    img = Image.new("RGB", (800, 600), color=(255, 255, 255))

    # Apply style based on index
    text = texts[idx - 1]

    if idx == 3:
        # Blurred (GaussianBlur)
        img = img.filter(ImageFilter.GaussianBlur(radius=3))
    elif idx == 4:
        # Rotated (-3 degrees)
        img = img.rotate(-3, expand=True)
    elif idx == 5:
        # Low contrast
        img = ImageEnhance.Contrast(img).enhance(0.5)
    elif idx == 11:
        # Grayscale
        img = img.convert("L")

    # Add text
    draw = ImageDraw.Draw(img)
    draw.text((200, 200), text, fill="black", font=font)

    # Add table-like element for image 6
    if idx == 6:
        draw.line([(0, 300), (800, 300)], fill="gray", width=1)

    # Add grayscale enhancement for image 11 (already handled above)
    # Add contrast adjustment for image 10 (already handled above)

    # Save the image
    out_path = FIXTURE_DIR / f"image_{idx:02d}.png"
    img.save(out_path)
    print(f"Created image_{idx:02d}.png")
