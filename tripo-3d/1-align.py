from pathlib import Path

# uv pip install --system --break-system-packages -U pillow numpy
# uv pip install --system --break-system-packages -U rembg

import numpy as np
from PIL import Image, ImageDraw, ImageOps

# Target flat background color (#EAEAEA)
TARGET_BG_RGB  = (234, 234, 234)
SUPPORTED_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def resolveImgPath(pth: Path, preferPng: bool = True) -> Path:
    """
    Accepts .png, .jpg, .jpeg, .webp, or extensionless stems.
    If preferPng=True and a lossless .png sibling exists next to a .jpg,
    automatically selects the .png; otherwise falls back to whichever exists.
    """
    parent = pth.parent
    stem   = pth.stem if pth.suffix.lower() in SUPPORTED_EXTS else pth.name

    # 1. Prefer lossless .png if available
    if preferPng:
        for ext in (".png", ".PNG"):
            cand_png = parent / f"{stem}{ext}"
            if cand_png.is_file():
                if pth.suffix.lower() not in ("", ".png"):
                    print(f"[info] Using lossless PNG sibling: {cand_png.name} (instead of {pth.name})")
                return cand_png

    # 2. Exact path as given
    if pth.is_file():
        return pth

    # 3. Fallback across PNG / JPG / JPEG / WEBP (case-insensitive)
    for ext in SUPPORTED_EXTS:
        for cand_ext in (ext, ext.upper()):
            cand = parent / f"{stem}{cand_ext}"
            if cand.is_file():
                print(f"[info] Resolved '{pth.name}' -> '{cand.name}'")
                return cand

    raise FileNotFoundError(
        f"Image not found for '{pth}' (checked {', '.join(SUPPORTED_EXTS)} in '{parent.resolve()}')"
    )


def loadImg(pth: Path) -> tuple[Image.Image, bool]:
    """
    Loads PNG or JPG safely:
      - Applies EXIF orientation (for JPGs)
      - Preserves true transparent PNGs as RGBA (hasBorderAlpha=True)
      - Flattens opaque RGBA/palette/16-bit PNGs & RGB/CMYK JPGs to 8-bit RGB (hasBorderAlpha=False)
    """
    img = ImageOps.exif_transpose(Image.open(pth))

    has_alpha_chan = (
        img.mode in ("RGBA", "LA", "PA")
        or (img.mode == "P" and "transparency" in img.info)
    )
    if has_alpha_chan:
        rgba  = img.convert("RGBA")
        alpha = np.array(rgba.getchannel("A"))
        h, w  = alpha.shape
        pad   = max(8, min(h, w) // 50)
        border_a = np.concatenate([
            alpha[    :pad,  :   ].ravel(),
            alpha[-pad:   ,  :   ].ravel(),
            alpha[    :   ,  :pad].ravel(),
            alpha[    :   , -pad:].ravel(),
        ])
        # True cutout PNG with transparent outer background
        if np.median(border_a) < 250:
            return rgba, True

        # Opaque RGBA PNG (all border A ~ 255) -> composite safely onto TARGET_BG_RGB
        bg = Image.new("RGBA", rgba.size, (*TARGET_BG_RGB, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB"), False

    # 16-bit grayscale PNGs
    if img.mode.startswith("I;16") or img.mode == "I":
        arr16 = np.array(img, dtype=np.float32)
        arr8  = np.clip(arr16 / 257.0, 0, 255).astype(np.uint8)
        return Image.fromarray(arr8, mode="L").convert("RGB"), False

    return img.convert("RGB"), False


def findOuterMask(rgb: np.ndarray, bg_tol: float = 9.0) -> np.ndarray:
    """
    Finds outer background connected to the 4 image borders relative to each
    image's own border median color. Removes JPG block noise & PNG gray-shift
    seams without touching interior off-white sneakers.
    """
    h, w, _ = rgb.shape
    pad = max(8, min(h, w) // 50)
    border_pixels = np.concatenate([
        rgb[    :pad,  :   , :].reshape(-1, 3),
        rgb[-pad:   ,  :   , :].reshape(-1, 3),
        rgb[    :   ,  :pad, :].reshape(-1, 3),
        rgb[    :   , -pad:, :].reshape(-1, 3),
    ], axis=0)
    own_bg_rgb = np.median(border_pixels, axis=0)

    # Euclidean RGB distance from this image's own background shade
    dist = np.linalg.norm(rgb.astype(np.float32) - own_bg_rgb, axis=-1)

    # Add a 1px candidate frame around the outside so all 4 borders connect,
    # then run Pillow's C-speed floodfill from (0, 0).
    cand = np.zeros((h + 2, w + 2), dtype=np.uint8)
    cand[0, :] = cand[-1, :] = cand[:, 0] = cand[:, -1] = 255
    cand[1:-1, 1:-1] = np.where(dist <= bg_tol, 255, 0).astype(np.uint8)

    cand_img = Image.fromarray(cand, mode="L")
    ImageDraw.floodfill(cand_img, (0, 0), 128, thresh=0)
    outer_bg = (np.array(cand_img)[1:-1, 1:-1] == 128)
    return outer_bg


def measureCharacterBounds(
    img:            Image.Image,
    hasBorderAlpha: bool  = False,
    measure_thresh: float = 28.0,
) -> tuple[int, int, float]:
    """
    Returns (y_top_crown, y_bottom_sole, x_mass_center).
    Works on both opaque PNG/JPG backgrounds and transparent RGBA PNGs.
    """
    if hasBorderAlpha and "A" in img.getbands():
        alpha = np.array(img.getchannel("A"))
        h, w  = alpha.shape
        fg    = (alpha > 16).astype(np.uint8)
    else:
        rgb = np.array(img.convert("RGB"))
        h, w, _ = rgb.shape
        pad = max(8, min(h, w) // 50)
        border_pixels = np.concatenate([
            rgb[    :pad,  :   , :].reshape(-1, 3),
            rgb[-pad:   ,  :   , :].reshape(-1, 3),
            rgb[    :   ,  :pad, :].reshape(-1, 3),
            rgb[    :   , -pad:, :].reshape(-1, 3),
        ], axis=0)
        own_bg_rgb = np.median(border_pixels, axis=0)
        dist = np.linalg.norm(rgb.astype(np.float32) - own_bg_rgb, axis=-1)
        fg   = (dist > measure_thresh).astype(np.uint8)

    # 3x3 neighbor filter (pure NumPy) so stray 1px specks cannot skew bounds
    fg_pad = np.pad(fg, 1, mode="constant")
    neighbor_sum = sum(
        fg_pad[dy:dy + h, dx:dx + w]
        for dy in range(3) for dx in range(3)
    )
    fg_clean = neighbor_sum >= 5

    ys, xs = np.where(fg_clean)
    if len(ys) == 0:
        raise ValueError("No character foreground detected — check image background.")

    y_top    = int(ys.min())
    y_bottom = int(ys.max())
    x_center = float(xs.mean())  # Mass centroid aligns spine/torso axis across views
    return y_top, y_bottom, x_center


def cleanImageBg(
    img:            Image.Image,
    hasBorderAlpha: bool = False,
    bg_mode:        str  = "unify_gray",  # "unify_gray" | "rembg_white" | "rembg_alpha"
    rembgSession         = None,
) -> Image.Image:
    """
    bg_mode:
      - "unify_gray" : zero extra dependencies; flattens outer bg to pure #EAEAEA
      - "rembg_white": uses `rembg` (or existing PNG alpha) onto pure #FFFFFF
      - "rembg_alpha": uses `rembg` (or existing PNG alpha) to output transparent RGBA PNG
    """
    # If input PNG already has a clean transparent background, composite directly
    if hasBorderAlpha:
        rgba = img.convert("RGBA")
        if bg_mode == "rembg_alpha":
            return rgba
        bg_rgb = (255, 255, 255) if bg_mode == "rembg_white" else TARGET_BG_RGB
        bg = Image.new("RGBA", rgba.size, (*bg_rgb, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")

    rgb_img = img.convert("RGB")

    if bg_mode in ("rembg_white", "rembg_alpha"):
        from rembg import remove
        rgba = remove(rgb_img, session=rembgSession)
        if bg_mode == "rembg_alpha":
            return rgba
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(white, rgba).convert("RGB")

    arr = np.array(rgb_img)
    outer_bg = findOuterMask(arr, bg_tol=9.0)
    arr[outer_bg] = TARGET_BG_RGB
    return Image.fromarray(arr, mode="RGB")


def align_multiview_set(
    dctRawPaths:   dict[str, Path],
    outDir:        Path,
    minCanvasSize: int  = 1024,          # pads smaller images (e.g. 926->1024) with 0 scaling on 'front'
    bgMode:        str  = "unify_gray",
    preferPng:     bool = True,
) -> dict[str, Path]:
    """
    Accepts PNG or JPG inputs (mixed or matched).
    Keeps 'front' at exact 1.0x native pixel resolution (zero resize/blur), padded onto
    a square canvas >= minCanvasSize, and aligns 'left'/'back'/'right' to 'front's exact
    crown-to-sole pixel height.
    """
    if "front" not in dctRawPaths:
        raise ValueError("'front' view is required.")

    outDir.mkdir(parents=True, exist_ok=True)
    fill_color = (
        (0, 0, 0, 0)         if bgMode == "rembg_alpha"
        else (255, 255, 255) if bgMode == "rembg_white"
        else TARGET_BG_RGB
    )
    img_mode = "RGBA" if bgMode == "rembg_alpha" else "RGB"

    rembg_session = None
    if bgMode in ("rembg_white", "rembg_alpha"):
        from rembg import new_session
        rembg_session = new_session("birefnet-general")

    # 1. Resolve & load all views once
    dctLoaded: dict[str, tuple[Path, Image.Image, bool]] = {}
    for kView, pthRaw in dctRawPaths.items():
        pthResolved = resolveImgPath(pthRaw, preferPng=preferPng)
        imgLoaded, hasAlpha = loadImg(pthResolved)
        dctLoaded[kView] = (pthResolved, imgLoaded, hasAlpha)

    # 2. Keep 'front' at 1.0x native pixel scale; pad square canvas to at least minCanvasSize
    _, front_raw, front_alpha = dctLoaded["front"]
    fw, fh = front_raw.size
    raw_f_top, raw_f_bot, _ = measureCharacterBounds(front_raw, hasBorderAlpha=front_alpha)
    ref_char_h = raw_f_bot - raw_f_top

    # Add at least ~8% breathing margin around 'front' and enforce >= minCanvasSize (e.g. 1024)
    min_safe_box = round(max(fw, fh, ref_char_h / 0.84))
    canvasSize   = max(minCanvasSize, min_safe_box)

    pad_y_offset = (canvasSize - fh) // 2
    ref_y_top    = pad_y_offset + raw_f_top
    ref_y_bot    = ref_y_top + ref_char_h

    dctAlignedPaths: dict[str, Path] = {}
    lstDebugImgs:    list[Image.Image] = []

    # 3. Align & export every view as lossless 1:1 PNG
    for kView, (pthSrc, raw_img, has_alpha) in dctLoaded.items():
        src_y_top, src_y_bot, src_x_ctr = measureCharacterBounds(raw_img, hasBorderAlpha=has_alpha)
        src_char_h = src_y_bot - src_y_top

        cleaned = cleanImageBg(
            raw_img,
            hasBorderAlpha=has_alpha,
            bg_mode=bgMode,
            rembgSession=rembg_session,
        )

        # For 'front', scale is strictly 1.0 (zero interpolation / zero precision loss)
        if kView == "front":
            scale   = 1.0
            resized = cleaned
        else:
            scale = ref_char_h / float(src_char_h)
            new_w = round(cleaned.width  * scale)
            new_h = round(cleaned.height * scale)
            resized = (
                cleaned.resize((new_w, new_h), Image.Resampling.LANCZOS)
                if (new_w, new_h) != cleaned.size
                else cleaned
            )

        # Integer pixel paste: y_top_crown == ref_y_top, x_mass_center == canvasSize // 2
        paste_y = ref_y_top - round(src_y_top * scale)
        paste_x = (canvasSize // 2) - round(src_x_ctr * scale)

        canvas = Image.new(img_mode, (canvasSize, canvasSize), fill_color)
        canvas.paste(resized, (paste_x, paste_y))

        pthOut = outDir / f"{kView}_aligned.png"
        canvas.save(pthOut, format="PNG", compress_level=3)
        dctAlignedPaths[kView] = pthOut

        fy_top, fy_bot, fx_ctr = measureCharacterBounds(
            canvas,
            hasBorderAlpha=(img_mode == "RGBA"),
        )
        print(
            f"[{kView:5s}] {raw_img.width}x{raw_img.height} (scale={scale:.4f}) -> "
            f"{canvasSize}x{canvasSize} | crown_y={fy_top:4d} | sole_y={fy_bot:4d} | "
            f"char_h={fy_bot - fy_top:4d}px | center_x={fx_ctr:6.1f} -> {pthOut.name}"
        )

        if canvas.mode == "RGBA":
            dbg_bg  = Image.new("RGBA", canvas.size, (*TARGET_BG_RGB, 255))
            dbg_rgb = Image.alpha_composite(dbg_bg, canvas).convert("RGB")
        else:
            dbg_rgb = canvas
        lstDebugImgs.append(dbg_rgb)

    # 4. Save side-by-side turnaround check image with horizontal guide lines
    strip_w = canvasSize * len(lstDebugImgs)
    debug_strip = Image.new("RGB", (strip_w, canvasSize), TARGET_BG_RGB)
    for idx, im in enumerate(lstDebugImgs):
        debug_strip.paste(im, (idx * canvasSize, 0))

    draw = ImageDraw.Draw(debug_strip)
    draw.line([(0, ref_y_top), (strip_w, ref_y_top)], fill=(220, 40, 40), width=3)
    draw.line([(0, ref_y_bot), (strip_w, ref_y_bot)], fill=(220, 40, 40), width=3)
    for step in range(1, 8):
        y_guide = round(ref_y_top + ref_char_h * (step / 8.0))
        draw.line([(0, y_guide), (strip_w, y_guide)], fill=(40, 160, 220), width=2)

    pthDebug = outDir / "debug_alignment_check.png"
    debug_strip.save(pthDebug, format="PNG")
    print(f"Saved visual alignment check -> {pthDebug}")

    return dctAlignedPaths


if __name__ == "__main__":
    dctRaw = {
        "front": Path("character-01/stylized/frontal-view--stylized-faceted-low-poly.png"),
        "left":  Path("character-01/stylized/left-view--stylized-faceted-low-poly.png"),
        "back":  Path("character-01/stylized/back-view--stylized-faceted-low-poly.png"),
    }

    align_multiview_set(
        dctRawPaths=dctRaw,
        outDir=Path("../aligned"),
        minCanvasSize=1024,   # 926x926 front is padded cleanly onto 1024x1024 with scale=1.0000
        bgMode="unify_gray",  # "unify_gray" | "rembg_white" | "rembg_alpha"
        preferPng=True,
    )
