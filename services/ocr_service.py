import os
import pytesseract
from PIL import Image

# Point to default Windows Tesseract installation if not already in PATH
DEFAULT_TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if os.path.exists(DEFAULT_TESSERACT_PATH):
    pytesseract.pytesseract.tesseract_cmd = DEFAULT_TESSERACT_PATH


def extract_text_from_image(image_path: str) -> str:
    """Extract text from an image file using Tesseract OCR."""
    with Image.open(image_path) as img:
        text = pytesseract.image_to_string(img)
    return text.strip()
