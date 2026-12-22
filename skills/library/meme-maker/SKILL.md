---
name: meme-maker
description: Generate captioned meme images from templates using local image-processing tools.
tags: [media, creative, openclaw-compat]
---

# Meme Maker

Generate captioned meme images by overlaying top, bottom, or custom-positioned text onto local template images using `Pillow` (Python) or `ImageMagick` (`magick`/`convert`). Always verify the template and fonts exist, write to an explicit workspace path, and confirm the output image is valid.

## When to use
- Creating captioned meme images from a local template image (`.png`, `.jpg`, `.webp`).
- Adding classic Impact-style (white fill with black outline) or custom text overlays to an existing image.

## When NOT to use
- Generating brand-new photorealistic or illustrated artwork from scratch (use `image-generator`).
- Searching and downloading existing animated GIFs (use `gifgrep`).

## Core rules
1. **Verify tools and source image first.** Confirm `python` + `PIL`/`Pillow` or `magick` (`ImageMagick`) is available and the template image path exists before running generation.
2. **Never overwrite templates.** Write the captioned meme to a new explicit output path unless the user explicitly asked to overwrite a file.
3. **Ensure readable typography.** Use high-contrast text (white fill with dark stroke/outline), auto-wrap long lines to fit image width, and scale font size proportionally to image dimensions.
4. **Never invent template files.** If no template path was provided, ask the user or list available templates in the workspace rather than fabricating a path.
5. **Verify the output image.** Confirm the output file exists, is non-empty, and matches expected dimensions/format.
6. **Bounded retries.** Max 3 attempts on font/layout adjustments, then stop and report.

## Workflow

### 1. Check Prerequisites & Inputs
- Verify image tool availability:
  - Python Pillow: `python -c "from PIL import Image, ImageDraw, ImageFont; print('ok')"`
  - Or ImageMagick: `magick --version`
- Verify the source template image exists and inspect its dimensions (`width x height`).
- Confirm top text, bottom text (or custom coordinates), and explicit output path (e.g., `output/meme.png`).

### 2. Render Captioned Image
- Load the template image without mutating the original file.
- Select a bold readable font available on the OS (e.g., `Impact`, `Arial Bold`, or `DejaVuSans-Bold` with fallback to Pillow's default/loaded TTF).
- Wrap text to ~85–90% of image width, center-align, and draw with a crisp dark outline (`stroke_width` / `stroke_fill="black"`) so text is legible over any background.
- Save to the explicit output path.

### 3. Verify Output
- Verify the output file exists, is non-zero bytes, and opens cleanly with Pillow (`Image.open(out).verify()` or reading `.size` and `.format`).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Checking `Pillow`/`magick`, inspecting template dimensions | No approval needed |
| New image file | Writing captioned meme to a new workspace path | Proceed when user requested the meme and path |
| Overwrite / batch | Overwriting an existing image or generating > 5 files | Explicit user approval first |

- Do not include offensive, harassing, or private personal information in generated memes.

## Failure handling
- **Missing `Pillow` and `ImageMagick`**: Stop and report that neither `Pillow` nor `magick` is installed; ask before installing packages.
- **Missing font file (e.g., `impact.ttf` not found)**: Fall back to a verified system sans-bold TTF font rather than failing silently or rendering tiny unreadable bitmap text.
- **Text overflow / clipping**: Auto-wrap and reduce font size iteratively (max 3 attempts) so text stays inside image bounds.

## Report format
- **Template**: source image path and dimensions
- **Captions**: exact top/bottom text applied
- **Output**: clickable output image path, format, and dimensions
- **Verification**: confirmed file exists, non-empty, and readable

## Examples

**Good**
> User: "Put 'WHEN THE TESTS PASS' at the top and 'ON THE FIRST RUN' at the bottom of `templates/cat.jpg` and save to `out/cat-meme.png`."
> Verifies `Pillow` and `templates/cat.jpg` (800x600) → draws wrapped white text with black stroke using bold TTF font → saves `out/cat-meme.png` → verifies `out/cat-meme.png` opens cleanly as 800x600 PNG → reports path.

**Bad**
> Overwrites `templates/cat.jpg` in place, hardcodes `/usr/share/fonts/impact.ttf` on Windows without checking if it exists, or reports success without verifying the output image.

## Quick checklist
- [ ] `Pillow` or `ImageMagick` availability verified
- [ ] Source template exists and is not overwritten
- [ ] Text wrapped, centered, and outlined for contrast
- [ ] Output written to explicit workspace path
- [ ] Output image verified readable and non-empty
- [ ] Retry count <= 3
