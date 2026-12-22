"""
OCR (Optical Character Recognition) Module for Arani - Phase 9

Extracts text from images and screenshots for UI analysis and automation.
"""

import logging
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path
import base64
import io

logger = logging.getLogger(__name__)


class OCREngine:
    """Main OCR engine with multiple backend support."""
    
    def __init__(self):
        """Initialize OCR engine with available backend."""
        self.backend = self._detect_backend()
    
    def _detect_backend(self) -> str:
        """Detect available OCR backend."""
        try:
            import pytesseract
            from PIL import Image
            return "tesseract"
        except ImportError:
            pass
        
        try:
            import easyocr
            return "easyocr"
        except ImportError:
            pass
        
        raise ImportError(
            "No OCR backend available. Install: pip install pytesseract pillow easyocr"
        )
    
    def extract_text(
        self,
        image_source: str,
        lang: str = "eng"
    ) -> Dict[str, Any]:
        """
        Extract text from image (file path or base64).
        
        Args:
            image_source: File path or base64 encoded image
            lang: Language code (e.g., "eng", "fra", "deu")
            
        Returns:
            {
                "success": bool,
                "text": str,  # Extracted text
                "confidence": float,
                "blocks": list  # Text blocks with positions
            }
        """
        try:
            if self.backend == "tesseract":
                return self._extract_tesseract(image_source, lang)
            elif self.backend == "easyocr":
                return self._extract_easyocr(image_source, lang)
            else:
                return {"success": False, "error": "No OCR backend"}
        except Exception as e:
            logger.error(f"OCR extraction failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _extract_tesseract(
        self,
        image_source: str,
        lang: str
    ) -> Dict[str, Any]:
        """Extract text using Tesseract."""
        import pytesseract
        from PIL import Image
        
        # Load image
        img = self._load_image(image_source)
        if img is None:
            return {"success": False, "error": "Failed to load image"}
        
        # Extract text
        try:
            text = pytesseract.image_to_string(img, lang=lang)
            
            # Get detailed data
            data = pytesseract.image_to_data(img, lang=lang, output_type="dict")
            
            # Calculate average confidence
            confidences = [int(c) for c in data["conf"] if c != "-1"]
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
            
            # Create blocks
            blocks = []
            for i, word in enumerate(data["text"]):
                if word.strip():
                    blocks.append({
                        "text": word,
                        "confidence": int(data["conf"][i]),
                        "bbox": {
                            "x": int(data["left"][i]),
                            "y": int(data["top"][i]),
                            "width": int(data["width"][i]),
                            "height": int(data["height"][i])
                        }
                    })
            
            return {
                "success": True,
                "text": text.strip(),
                "confidence": avg_confidence / 100.0,
                "blocks": blocks
            }
        except Exception as e:
            logger.error(f"Tesseract OCR failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _extract_easyocr(
        self,
        image_source: str,
        lang: str
    ) -> Dict[str, Any]:
        """Extract text using EasyOCR."""
        import easyocr
        
        # Load image path
        if image_source.startswith("data:"):
            img_path = self._save_base64_image(image_source)
        else:
            img_path = image_source
        
        if not Path(img_path).exists():
            return {"success": False, "error": "Image file not found"}
        
        try:
            reader = easyocr.Reader([lang])
            results = reader.readtext(img_path)
            
            # Extract text
            text = "\n".join([line[1] for line in results])
            
            # Calculate average confidence
            confidences = [line[2] for line in results]
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
            
            # Create blocks
            blocks = []
            for line in results:
                bbox_points = line[0]
                x_coords = [p[0] for p in bbox_points]
                y_coords = [p[1] for p in bbox_points]
                
                blocks.append({
                    "text": line[1],
                    "confidence": float(line[2]),
                    "bbox": {
                        "x": int(min(x_coords)),
                        "y": int(min(y_coords)),
                        "width": int(max(x_coords) - min(x_coords)),
                        "height": int(max(y_coords) - min(y_coords))
                    }
                })
            
            return {
                "success": True,
                "text": text,
                "confidence": avg_confidence,
                "blocks": blocks
            }
        except Exception as e:
            logger.error(f"EasyOCR failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _load_image(self, image_source: str):
        """Load image from file path or base64."""
        from PIL import Image
        
        try:
            if image_source.startswith("data:"):
                # Base64 image
                img_path = self._save_base64_image(image_source)
                return Image.open(img_path)
            else:
                # File path
                return Image.open(image_source)
        except Exception as e:
            logger.error(f"Failed to load image: {e}")
            return None
    
    def _save_base64_image(self, base64_str: str) -> str:
        """Save base64 image to temp file."""
        import tempfile
        from PIL import Image
        
        # Remove data URI prefix if present
        if "," in base64_str:
            base64_str = base64_str.split(",")[1]
        
        try:
            img_data = base64.b64decode(base64_str)
            img = Image.open(io.BytesIO(img_data))
            
            # Save to temp file
            temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
            img.save(temp_file.name)
            
            return temp_file.name
        except Exception as e:
            logger.error(f"Failed to save base64 image: {e}")
            return ""
    
    def find_text_location(
        self,
        image_source: str,
        search_text: str,
        lang: str = "eng"
    ) -> Dict[str, Any]:
        """
        Find location of text in image.
        
        Args:
            image_source: File path or base64 encoded image
            search_text: Text to search for
            lang: Language code
            
        Returns:
            {
                "success": bool,
                "found": bool,
                "location": {"x": int, "y": int, "width": int, "height": int},
                "confidence": float
            }
        """
        ocr_result = self.extract_text(image_source, lang)
        
        if not ocr_result["success"]:
            return {"success": False, "error": ocr_result.get("error")}
        
        search_lower = search_text.lower()
        
        for block in ocr_result.get("blocks", []):
            if search_lower in block["text"].lower():
                return {
                    "success": True,
                    "found": True,
                    "location": block["bbox"],
                    "confidence": block["confidence"],
                    "text": block["text"]
                }
        
        return {
            "success": True,
            "found": False,
            "message": f"Text '{search_text}' not found in image"
        }


class TextAnalyzer:
    """Analyze extracted text for UI patterns."""
    
    @staticmethod
    def find_clickable_elements(ocr_result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Identify potentially clickable elements from OCR text.
        
        Returns list of elements that might be buttons, links, or interactive.
        """
        clickable = []
        
        keywords = {
            "button": ["button", "click", "press", "submit", "ok", "cancel", "save", "delete"],
            "link": ["link", "click here", "more", "see", "visit", "open"],
            "field": ["input", "field", "enter", "type", "password", "email", "search"],
            "menu": ["menu", "file", "edit", "view", "help", "settings", "options"]
        }
        
        for block in ocr_result.get("blocks", []):
            text_lower = block["text"].lower()
            
            for element_type, keywords_list in keywords.items():
                if any(kw in text_lower for kw in keywords_list):
                    clickable.append({
                        "text": block["text"],
                        "type": element_type,
                        "location": block["bbox"],
                        "confidence": block["confidence"]
                    })
                    break
        
        return clickable
    
    @staticmethod
    def extract_form_fields(ocr_result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract potential form fields from OCR text."""
        fields = []
        
        field_keywords = ["name", "email", "password", "phone", "address", "zip", "code"]
        
        for block in ocr_result.get("blocks", []):
            text_lower = block["text"].lower()
            
            if any(kw in text_lower for kw in field_keywords):
                fields.append({
                    "text": block["text"],
                    "location": block["bbox"],
                    "confidence": block["confidence"]
                })
        
        return fields


# Public API for tool registration
def get_ocr_tools():
    """Return dictionary of OCR tools for registration."""
    ocr = OCREngine()
    
    return {
        "ocr_extract_text": {
            "function": ocr.extract_text,
            "description": "Extract text from image using OCR.",
        },
        "ocr_find_text": {
            "function": ocr.find_text_location,
            "description": "Find location of specific text in image.",
        },
        "ocr_find_elements": {
            "function": TextAnalyzer.find_clickable_elements,
            "description": "Find clickable UI elements in OCR result.",
        },
        "ocr_extract_fields": {
            "function": TextAnalyzer.extract_form_fields,
            "description": "Extract form fields from OCR result.",
        },
    }
