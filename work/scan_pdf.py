import cv2
import numpy as np
import glob
import os
import img2pdf

def order_points(pts):
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]      # top-left
    rect[2] = pts[np.argmax(s)]      # bottom-right
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]   # top-right
    rect[3] = pts[np.argmax(diff)]   # bottom-left
    return rect

def find_page_quad(img):
    h, w = img.shape[:2]
    scale = 800.0 / max(h, w)
    small = cv2.resize(img, (int(w * scale), int(h * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    
    # Try Canny edge detection + dilate
    edged = cv2.Canny(blur, 30, 120)
    edged = cv2.dilate(edged, np.ones((5, 5), np.uint8), iterations=2)
    
    cnts, _ = cv2.findContours(edged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = sorted(cnts, key=cv2.contourArea, reverse=True)[:5]
    
    img_area = small.shape[0] * small.shape[1]
    for c in cnts:
        area = cv2.contourArea(c)
        if area < 0.35 * img_area:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4:
            return (approx.reshape(4, 2) / scale).astype("float32")
    
    # Fallback: threshold bright paper region
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        if cv2.contourArea(c) > 0.35 * img_area:
            rect = cv2.minAreaRect(c)
            box = cv2.boxPoints(rect)
            return (box / scale).astype("float32")
    return None

def warp_page(img, quad):
    rect = order_points(quad)
    (tl, tr, br, bl) = rect
    widthA = np.linalg.norm(br - bl)
    widthB = np.linalg.norm(tr - tl)
    maxW = int(max(widthA, widthB))
    heightA = np.linalg.norm(tr - br)
    heightB = np.linalg.norm(tl - bl)
    maxH = int(max(heightA, heightB))
    
    dst = np.array([
        [0, 0],
        [maxW - 1, 0],
        [maxW - 1, maxH - 1],
        [0, maxH - 1]
    ], dtype="float32")
    M = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(img, M, (maxW, maxH), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped

def enhance_scan(img):
    # Convert to grayscale for clean B&W/grayscale document scan look
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    
    # Estimate uneven illumination / shadows using a large median/Gaussian blur
    # Downscale for fast background estimation
    h, w = gray.shape
    small = cv2.resize(gray, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    bg = cv2.medianBlur(small, 51)
    bg = cv2.GaussianBlur(bg, (31, 31), 0)
    bg_full = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
    
    # Divide to flatten lighting: (gray / bg) * 255
    norm = np.clip((gray.astype(np.float32) / np.maximum(bg_full.astype(np.float32), 1.0)) * 245.0, 0, 255).astype(np.uint8)
    
    # Gentle contrast stretch (white point ~ 230 -> 255, black point ~ 35 -> 0)
    # This keeps photos/halftones readable while making paper pure white and ink crisp black
    low, high = 30.0, 232.0
    stretched = np.clip((norm.astype(np.float32) - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)
    
    # Slight unsharp mask for crisp text
    blur = cv2.GaussianBlur(stretched, (0, 0), 1.2)
    sharp = cv2.addWeighted(stretched, 1.35, blur, -0.35, 0)
    return sharp

os.makedirs('/home/user/Justube-Focus-Kit/work/pages', exist_ok=True)
paths = sorted(glob.glob('/tmp/arena-coding-uploads/*.jpg'))
out_imgs = []

for idx, p in enumerate(paths, 1):
    img = cv2.imread(p)
    quad = find_page_quad(img)
    if quad is not None:
        warped = warp_page(img, quad)
        status = f"warped {warped.shape[1]}x{warped.shape[0]}"
    else:
        warped = img
        status = "fallback_no_quad"
    
    scanned = enhance_scan(warped)
    # Resize to standard A4-ish width (e.g. 2000px wide) for crisp, reasonably sized PDF
    target_w = 2000
    target_h = int(scanned.shape[0] * (target_w / scanned.shape[1]))
    scanned_resized = cv2.resize(scanned, (target_w, target_h), interpolation=cv2.INTER_AREA)
    
    out_path = f'/home/user/Justube-Focus-Kit/work/pages/page_{idx:02d}.jpg'
    cv2.imwrite(out_path, scanned_resized, [cv2.IMWRITE_JPEG_QUALITY, 90])
    out_imgs.append(out_path)
    print(f"Page {idx}: {os.path.basename(p)} -> {status} -> {target_w}x{target_h}")

pdf_path = '/home/user/Justube-Focus-Kit/output/scanned_document.pdf'
with open(pdf_path, 'wb') as f:
    f.write(img2pdf.convert(out_imgs))

print("Saved PDF:", pdf_path, os.path.getsize(pdf_path), "bytes")
