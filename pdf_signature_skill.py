#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pdf_signature_skill.py
======================
可复用的 PDF 电子签名处理工具 (Skill)

功能:
    1. 去除签名图片的背景,生成透明 PNG
    2. 将签名插入到 PDF 指定的坐标位置
    3. 支持批量插入多页多位置
    4. 支持命令行与配置文件两种调用方式

依赖:
    pip install pillow pymupdf numpy

使用示例:
    # 命令行 - 多位置插入
    python pdf_signature_skill.py \\
        --pdf paper.pdf \\
        --signature signature.jpg \\
        --output signed.pdf \\
        --positions '[{"page":0,"x0":100,"y0":200,"x1":400,"y1":320}]'

    # 仅处理图片 (去背景)
    python pdf_signature_skill.py \\
        --signature signature.jpg \\
        --process-only \\
        --output signature_clean.png

    # 配置文件
    python pdf_signature_skill.py --config config.json

作者: Claude (Skill Generator)
"""

import os
import sys
import json
import argparse
from typing import List, Dict, Optional, Tuple

import numpy as np
from PIL import Image
import fitz  # PyMuPDF


# =========================================================================
# 1. 签名图片处理模块
# =========================================================================
class SignatureProcessor:
    """去除签名图片背景,生成带 Alpha 通道的透明 PNG。

    实现原理:
        - 灰度阈值 + Alpha 软过渡
            * 深色(签字墨迹) -> 完全不透明
            * 接近白色(背景) -> 完全透明
            * 两者之间线性过渡 (抗锯齿保留)
        - 自动裁剪四周透明边
        - 可选 90° 旋转 (用于将竖排签名转为横排)
    """

    def __init__(
        self,
        threshold: float = 140.0,
        falloff: float = 50.0,
        dark_cutoff: float = 40.0,
        rotate: int = 0,
        auto_crop: bool = True,
    ):
        """
        Args:
            threshold: 灰度高于此值的像素被视为"背景",开始进入透明过渡
            falloff: 软过渡区间宽度 (threshold, threshold+falloff) 内线性变化
            dark_cutoff: 灰度低于此值的像素强制不透明(签字墨迹)
            rotate: 旋转角度,常用 90/270 (将竖排签名转为横排)
            auto_crop: 是否自动裁剪透明边
        """
        self.threshold = threshold
        self.falloff = falloff
        self.dark_cutoff = dark_cutoff
        self.rotate = rotate
        self.auto_crop = auto_crop

    def process(self, input_path: str, output_path: str) -> Tuple[int, int]:
        """处理图片,返回处理后图片的 (宽, 高)。"""
        img = Image.open(input_path).convert("RGB")
        arr = np.array(img)
        gray = arr.mean(axis=2)

        # 计算 Alpha
        # 灰度 <= dark_cutoff -> alpha=1 (深色墨迹)
        # 灰度 >= threshold+falloff -> alpha=0 (背景)
        # 两者之间线性过渡
        alpha = np.clip((self.threshold + self.falloff - gray) / self.falloff, 0, 1)
        alpha = np.where(gray < self.dark_cutoff, 1.0, alpha)

        # 合成 RGBA
        rgba = np.dstack([arr, (alpha * 255).astype(np.uint8)])
        out = Image.fromarray(rgba, mode="RGBA")

        # 旋转
        if self.rotate:
            if self.rotate == 90:
                out = out.transpose(Image.ROTATE_270)  # 顺时针 90°
            elif self.rotate == 270:
                out = out.transpose(Image.ROTATE_90)   # 逆时针 90°
            else:
                out = out.rotate(self.rotate, expand=True)

        # 自动裁剪
        if self.auto_crop:
            out = self._crop_transparent(out)

        out.save(output_path, "PNG")
        return out.size

    @staticmethod
    def _crop_transparent(img: Image.Image, margin: int = 5) -> Image.Image:
        """裁剪四周完全透明的像素,保留少量 margin。"""
        if img.mode != "RGBA":
            return img
        alpha = np.array(img)[:, :, 3]
        rows = np.any(alpha > 0, axis=1)
        cols = np.any(alpha > 0, axis=0)
        if not rows.any() or not cols.any():
            return img
        top, bottom = np.where(rows)[0][[0, -1]]
        left, right = np.where(cols)[0][[0, -1]]
        top = max(0, top - margin)
        left = max(0, left - margin)
        bottom = min(img.height - 1, bottom + margin)
        right = min(img.width - 1, right + margin)
        return img.crop((left, top, right + 1, bottom + 1))


# =========================================================================
# 2. 签名位置定位模块
# =========================================================================
class SignatureLocator:
    """PDF 签名位置定位。

    两种定位方式:
        1. 手动指定: 直接传入坐标 (x0, y0, x1, y1)
        2. 智能检测: 通过图像分析找到签名线
           (本场景PDF为图片型,坐标基于渲染图像)
    """

    @staticmethod
    def render_page(page, dpi: int = 200) -> Tuple[np.ndarray, float, float]:
        """渲染 PDF 页面到 numpy 数组。

        Returns:
            (image_array, scale, page_height_pt)
            scale: 像素/磅 比例
            page_height_pt: PDF 页面高度(磅)
        """
        zoom = dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width, 3
        )
        scale = zoom
        page_height_pt = page.rect.height
        return img, scale, page_height_pt

    @staticmethod
    def find_signature_line(
        img: np.ndarray,
        region: Tuple[int, int, int, int],
        min_line_length: int = 200,
    ) -> Optional[Tuple[int, int, int, int]]:
        """在指定区域内查找横向"签名线" (长条状浅灰或浅色细线)。

        Args:
            img: numpy array of shape (H, W, 3), RGB
            region: (x1, y1, x2, y2) 搜索区域 (像素坐标)
            min_line_length: 最短线长度

        Returns:
            (x1, y1, x2, y2) 签名线位置,若没找到返回 None
        """
        x1, y1, x2, y2 = region
        crop = img[y1:y2, x1:x2]
        gray = crop.mean(axis=2)
        # 签名线特征: 灰度在 180-230 之间的横向连续线
        line_mask = (gray > 180) & (gray < 230)
        # 找行中像素最多的行
        row_counts = line_mask.sum(axis=1)
        if row_counts.max() < min_line_length:
            return None
        line_row = int(np.argmax(row_counts))
        line_x_start = int(np.argmax(line_mask[line_row]))
        line_x_end = int(crop.shape[1] - np.argmax(line_mask[line_row][::-1]))
        return (
            x1 + line_x_start,
            y1 + line_row,
            x1 + line_x_end,
            y1 + line_row,
        )

    @staticmethod
    def image_to_pdf_coords(
        img_rect: Tuple[int, int, int, int],
        scale: float,
        page_height_pt: float,
        img_height: int,
    ) -> fitz.Rect:
        """将像素坐标 (x1, y1, x2, y2) 转换为 PDF 坐标 Rect。

        注意: PyMuPDF 坐标系 y 轴向上,而图像坐标 y 轴向下。
        """
        x1, y1, x2, y2 = img_rect
        # 像素 -> 磅
        x0_pt = x1 / scale
        x1_pt = x2 / scale
        # y 翻转: 图像 y=0 在顶部, 对应 PDF y=page_height
        y_top_pt = (img_height - y1) / scale
        y_bottom_pt = (img_height - y2) / scale
        return fitz.Rect(x0_pt, y_bottom_pt, x1_pt, y_top_pt)


# =========================================================================
# 3. PDF 签名插入模块
# =========================================================================
class SignatureInserter:
    """将签名图片插入到 PDF 页面。"""

    def __init__(self, pdf_path: str, output_path: str):
        self.pdf_path = pdf_path
        self.output_path = output_path
        self.doc = fitz.open(pdf_path)

    def insert(
        self,
        page_index: int,
        image_path: str,
        rect: fitz.Rect,
        keep_proportion: bool = True,
        overlay: bool = True,
    ):
        """在指定页面插入图片。

        Args:
            page_index: 页面索引 (从 0 开始)
            image_path: 签名图片路径 (推荐 PNG 带透明通道)
            rect: 目标区域 fitz.Rect(x0, y0, x1, y1)
            keep_proportion: 是否保持图片比例
            overlay: True 叠加在内容之上, False 插入到内容之下
        """
        page = self.doc[page_index]
        page.insert_image(
            rect,
            filename=image_path,
            keep_proportion=keep_proportion,
            overlay=overlay,
        )

    def insert_multiple(
        self,
        insertions: List[Dict],
        image_path: Optional[str] = None,
    ):
        """批量插入。

        Args:
            insertions: 每项需包含 page_index 与 rect 或 (x0,y0,x1,y1)
            image_path: 默认图片路径,可在 insertion 中覆盖
        """
        for ins in insertions:
            img = ins.get("image", image_path)
            if img is None:
                raise ValueError("必须为每条插入指定 image 或传入 image_path")
            if "rect" in ins:
                rect = ins["rect"]
            else:
                rect = fitz.Rect(ins["x0"], ins["y0"], ins["x1"], ins["y1"])
            self.insert(ins["page_index"], img, rect)

    def save(self):
        """保存并关闭。"""
        self.doc.save(self.output_path)
        self.doc.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if not self.doc.is_closed:
            self.doc.close()


# =========================================================================
# 4. 智能签名查找器 (高级,可选)
# =========================================================================
class SmartSignatureFinder:
    """通过图像分析自动定位 PDF 中的"签字/签名"位置。

    策略:
        1. 渲染整页
        2. 在关键词"签字"、"签名"附近搜索
        3. 寻找空白带(签字线位置)
    """

    KEYWORDS = ["签字", "签名", "Signature", "signature", "签名:"]

    def __init__(self, dpi: int = 200):
        self.dpi = dpi

    def find_in_region(
        self,
        pdf_path: str,
        page_index: int,
        search_box: Tuple[int, int, int, int],
    ) -> Optional[fitz.Rect]:
        """在指定 PDF 页面的指定像素区域内查找签名位置。

        Args:
            pdf_path: PDF 路径
            page_index: 页面索引
            search_box: 搜索区域 (x1, y1, x2, y2) 像素坐标

        Returns:
            fitz.Rect 适合放置签名的位置,若未找到返回 None
        """
        doc = fitz.open(pdf_path)
        page = doc[page_index]
        img, scale, page_h = SignatureLocator.render_page(page, self.dpi)

        line = SignatureLocator.find_signature_line(img, search_box)
        doc.close()
        if line is None:
            return None
        # 签名位置: 在签名线正下方留出 60 像素空白用于落款
        x1, y1, x2, y2 = line
        rect_img = (x1, y1 + 5, x2, y1 + 80)
        return SignatureLocator.image_to_pdf_coords(
            rect_img, scale, page_h, img.shape[0]
        )


# =========================================================================
# 5. CLI 主入口
# =========================================================================
def example_usage():
    """演示程序化 API 用法。"""
    # 处理签名图片
    proc = SignatureProcessor(threshold=140, falloff=50, dark_cutoff=40, rotate=90)
    w, h = proc.process("signature.jpg", "signature_clean.png")
    print(f"已生成透明签名: signature_clean.png  尺寸 {w}x{h}")

    # 插入 PDF
    with SignatureInserter("paper.pdf", "paper_signed.pdf") as inserter:
        # 在第 1 页插入
        rect = fitz.Rect(100, 200, 400, 320)  # (x0, y0, x1, y1) in PDF points
        inserter.insert(0, "signature_clean.png", rect)
        inserter.save()
    print("已生成签名 PDF: paper_signed.pdf")


def main():
    parser = argparse.ArgumentParser(
        description="PDF 电子签名处理 Skill",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 处理签名图片 (去背景)
  %(prog)s --signature sig.jpg --process-only --output sig.png

  # 在 PDF 单个位置插入签名
  %(prog)s --pdf paper.pdf --signature sig.png --output out.pdf \\
           --page 0 --x 100 --y 200 --w 300 --h 120

  # 多个位置插入 (JSON 格式)
  %(prog)s --pdf paper.pdf --signature sig.png --output out.pdf \\
           --positions '[{"page":0,"x0":100,"y0":200,"x1":400,"y1":320}]'
        """,
    )

    # 基础参数
    parser.add_argument("--pdf", help="输入 PDF 路径")
    parser.add_argument("--signature", help="签名图片路径 (输入或处理后输出)")
    parser.add_argument("--output", "-o", help="输出路径 (PDF 或 PNG)")

    # 仅处理图片
    parser.add_argument(
        "--process-only",
        action="store_true",
        help="仅处理签名图片,生成透明 PNG",
    )

    # 单位置插入参数
    parser.add_argument("--page", type=int, default=0, help="插入的页码 (从 0 开始)")
    parser.add_argument("--x", type=float, help="签名框左上角 x (PDF 点)")
    parser.add_argument("--y", type=float, help="签名框左上角 y (PDF 点, 从底部算)")
    parser.add_argument("--w", type=float, help="签名框宽度 (PDF 点)")
    parser.add_argument("--h", type=float, help="签名框高度 (PDF 点)")

    # 多位置插入
    parser.add_argument(
        "--positions",
        help="JSON 数组,每项 {page,x0,y0,x1,y1} 或 {page,rect:[x0,y0,x1,y1]}",
    )

    # 图片处理参数
    parser.add_argument("--threshold", type=float, default=140.0, help="灰度阈值")
    parser.add_argument("--falloff", type=float, default=50.0, help="软过渡宽度")
    parser.add_argument("--dark-cutoff", type=float, default=40.0, help="深色强制不透明阈值")
    parser.add_argument("--rotate", type=int, default=0, help="旋转角度 (90/270)")
    parser.add_argument("--no-crop", action="store_true", help="关闭自动裁剪")

    # 配置文件
    parser.add_argument("--config", help="JSON 配置文件路径")

    # 示例
    parser.add_argument(
        "--example",
        action="store_true",
        help="运行示例代码",
    )

    args = parser.parse_args()

    if args.example:
        example_usage()
        return

    # 加载配置文件
    config = {}
    if args.config:
        with open(args.config, "r", encoding="utf-8") as f:
            config = json.load(f)

    # 合并 CLI 参数与配置
    def cfg(key, default=None):
        return getattr(args, key.replace("-", "_"), None) or config.get(key, default)

    # 仅处理图片模式
    if args.process_only or config.get("process_only"):
        sig_in = cfg("signature", config.get("signature_input"))
        sig_out = cfg("output", "signature_clean.png")
        if not sig_in:
            parser.error("--process-only 模式必须指定 --signature 输入图片")
        proc = SignatureProcessor(
            threshold=cfg("threshold", 140.0),
            falloff=cfg("falloff", 50.0),
            dark_cutoff=cfg("dark_cutoff", 40.0),
            rotate=cfg("rotate", 0),
            auto_crop=not args.no_crop,
        )
        w, h = proc.process(sig_in, sig_out)
        print(f"[OK] 已生成透明签名: {sig_out}  尺寸 {w}x{h}")
        return

    # 完整流程: 处理图片 + 插入 PDF
    pdf_in = cfg("pdf")
    pdf_out = cfg("output", "signed.pdf")
    sig_in = cfg("signature")
    sig_out = config.get("signature_output")  # 可选,处理后的中间文件

    if not pdf_in or not sig_in:
        parser.error("必须提供 --pdf 与 --signature")

    # 处理签名图片
    if sig_out is None:
        sig_out = os.path.splitext(sig_in)[0] + "_clean.png"

    proc = SignatureProcessor(
        threshold=cfg("threshold", 140.0),
        falloff=cfg("falloff", 50.0),
        dark_cutoff=cfg("dark_cutoff", 40.0),
        rotate=cfg("rotate", 0),
        auto_crop=not args.no_crop,
    )
    w, h = proc.process(sig_in, sig_out)
    print(f"[OK] 已生成透明签名: {sig_out}  尺寸 {w}x{h}")

    # 收集插入位置
    insertions = []
    if args.positions:
        insertions = json.loads(args.positions)
    elif config.get("positions"):
        insertions = config["positions"]
    elif args.x is not None and args.y is not None and args.w is not None and args.h is not None:
        insertions = [
            {
                "page": args.page,
                "x0": args.x,
                "y0": args.y,
                "x1": args.x + args.w,
                "y1": args.y + args.h,
            }
        ]
    else:
        parser.error("必须通过 --positions / --x --y --w --h / --config 指定插入位置")

    # 执行插入
    with SignatureInserter(pdf_in, pdf_out) as inserter:
        for ins in insertions:
            page_idx = ins["page"]
            if "rect" in ins:
                rect = fitz.Rect(*ins["rect"])
            else:
                rect = fitz.Rect(ins["x0"], ins["y0"], ins["x1"], ins["y1"])
            img_path = ins.get("image", sig_out)
            inserter.insert(page_idx, img_path, rect)
        inserter.save()
    print(f"[OK] 已生成签名 PDF: {pdf_out}")


if __name__ == "__main__":
    main()
