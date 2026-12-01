"""한글 경로에서도 동작하는 이미지 입출력 (Windows에서 cv.imread는 한글 경로를 못 읽음)."""
import os

import cv2 as cv
import numpy as np

IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def imread(path, flags=cv.IMREAD_COLOR):
    data = np.fromfile(path, dtype=np.uint8)
    return cv.imdecode(data, flags) if data.size else None


def imwrite(path, img):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ok, buf = cv.imencode(os.path.splitext(path)[1] or ".png", img)
    if ok:
        buf.tofile(path)
    return ok


def ask_image_path():
    """파일 선택 창(tkinter). 없으면 콘솔 입력."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title="낙엽/배수구 사진 선택",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp"), ("All", "*.*")])
        root.destroy()
        return path or None
    except Exception:
        p = input("이미지 경로를 입력하세요: ").strip().strip('"')
        return p or None
