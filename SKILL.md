# PDF Signature Skill

> 一键去除手写签名图片背景,并将其精准填入 PDF 文档的指定位置。

## 功能概述

本 Skill 用于将纸质手写签名的电子化处理全流程自动化,主要解决两个问题:

1. **签名图片背景去除** — 将拍照或扫描的手写签名图片(常带有桌面/纸张阴影)处理成带 Alpha 通道的透明 PNG,可直接合成到任意背景上。
2. **签名精准填入 PDF** — 将透明签名图片按指定坐标插入到 PDF 的指定页、指定位置,生成已签名的 PDF。

适用场景: 授权委托书、合同、协议、申请单等需要"电子签名 + 公章"的纸质文件电子化。

---

## 核心特性

| 特性 | 说明 |
| --- | --- |
| 🪄 **智能去背景** | 基于灰度阈值 + Alpha 软过渡,自动去除浅色阴影、保留墨迹细节 |
| 🧹 **自动裁剪** | 自动去除四周透明边缘,生成紧凑签名图 |
| 🔄 **自动旋转** | 支持 90° / 270° 旋转,处理竖排书写、横屏拍照的签名 |
| 📍 **多位置批量插入** | 单次调用支持在多页、多位置插入同一或不同签名 |
| 📐 **坐标灵活** | 支持像素坐标自动转换为 PDF 坐标系,无需手动换算 |
| 🧠 **智能定位 (可选)** | 通过图像分析自动搜索"签字/签名"关键词附近的留白带 |
| 🛠 **两种调用方式** | 既可作为 Python 库编程调用,也可通过 CLI 命令行使用 |

---

## 依赖环境

```bash
pip install pillow pymupdf numpy
```

| 库 | 用途 |
| --- | --- |
| `pillow` (PIL) | 图片读写、旋转、裁剪 |
| `pymupdf` (fitz) | PDF 渲染与图片插入 |
| `numpy` | 灰度矩阵与 Alpha 通道计算 |

---

## 快速开始

### 方式一: 命令行 (CLI)

```bash
# 1) 仅去除签名背景
python pdf_signature_skill.py \
    --signature signature.jpg \
    --process-only \
    --output signature_clean.png

# 2) 在 PDF 单位置插入签名
python pdf_signature_skill.py \
    --pdf paper.pdf \
    --signature signature_clean.png \
    --output signed.pdf \
    --page 0 --x 100 --y 200 --w 300 --h 120

# 3) 一次性插入到多个位置 (JSON)
python pdf_signature_skill.py \
    --pdf paper.pdf \
    --signature signature_clean.png \
    --output signed.pdf \
    --positions '[
      {"page":0,"x0":281,"y0":493,"x1":511,"y1":577},
      {"page":1,"x0":126,"y0":625,"x1":306,"y1":688},
      {"page":5,"x0":125,"y0":399,"x1":305,"y1":462}
    ]'

# 4) 使用配置文件
python pdf_signature_skill.py --config skill_config.example.json
```

### 方式二: Python 库 API

```python
from pdf_signature_skill import SignatureProcessor, SignatureInserter
import fitz

# 步骤 1: 处理签名图片
proc = SignatureProcessor(threshold=140, falloff=50, dark_cutoff=40, rotate=90)
w, h = proc.process("signature.jpg", "signature_clean.png")
print(f"透明签名尺寸: {w}x{h}")

# 步骤 2: 插入到 PDF
with SignatureInserter("paper.pdf", "paper_signed.pdf") as inserter:
    # 第 1 页(从 0 开始)
    rect = fitz.Rect(281, 493, 511, 577)  # (x0, y0, x1, y1) 单位:磅
    inserter.insert(0, "signature_clean.png", rect)
    
    # 第 2 页
    rect2 = fitz.Rect(126, 625, 306, 688)
    inserter.insert(1, "signature_clean.png", rect2)
    
    inserter.save()
```

---

## 核心 API 详解

### `SignatureProcessor` — 签名图片处理

```python
SignatureProcessor(
    threshold: float = 140.0,   # 灰度高于此值开始进入透明过渡
    falloff: float = 50.0,      # 软过渡区间宽度
    dark_cutoff: float = 40.0,  # 低于此值强制不透明(墨迹)
    rotate: int = 0,            # 旋转角度 0/90/270
    auto_crop: bool = True,     # 是否自动裁剪透明边
)
```

**处理原理**:
- 灰度 `≤ dark_cutoff` → Alpha = 1(深色墨迹完全保留)
- 灰度 `≥ threshold + falloff` → Alpha = 0(背景完全透明)
- 中间区域线性过渡(抗锯齿,避免边缘锯齿)
- 处理后自动旋转和裁剪,产出紧凑的透明 PNG

### `SignatureLocator` — 位置定位辅助

提供两个静态方法:
- `render_page(page, dpi)` — 将 PDF 页面渲染为 numpy 数组,返回 `(图像, 比例尺, 页面高度)`
- `image_to_pdf_coords(rect, scale, page_h, img_h)` — 将像素坐标转换为 PDF 坐标 `fitz.Rect`

### `SmartSignatureFinder` — 智能查找 (可选)

通过在指定像素区域内搜索"签字线"自动返回适合放置签名的 `fitz.Rect`,适合批量处理同类表单。

### `SignatureInserter` — PDF 插入

```python
with SignatureInserter("in.pdf", "out.pdf") as ins:
    ins.insert(page_index, image_path, rect, overlay=True)
    # 或批量:
    ins.insert_multiple([
        {"page": 0, "x0": 100, "y0": 200, "x1": 400, "y1": 320, "image": "sig.png"},
        {"page": 1, "rect": [100, 200, 400, 320]},
    ])
```

参数:
- `page_index`: 页面索引,从 0 开始
- `image_path`: 签名图片路径(推荐带透明通道的 PNG)
- `rect`: `fitz.Rect(x0, y0, x1, y1)`,单位 PDF 磅
- `overlay=True`: 覆盖在原内容之上(公章之上)

---

## 坐标系统说明

PDF 坐标系与图像坐标系 **y 轴方向相反**:

```
图像坐标(像素)              PDF 坐标(磅)
  y=0  ┌──────┐             ┌──────┐  y=高
       │      │             │      │
       │      │   ────>     │      │
       │      │             │      │
  y=H  └──────┘             └──────┘  y=0
       x=0      x=W         x=0      x=W
```

**转换公式**:
```
x_pt = x_pixel / scale
y_pt = (img_height - y_pixel) / scale
```

其中 `scale = dpi / 72` (72 磅 = 1 英寸)。

> 💡 **小贴士**: 在不确定坐标时,可以先用 `fitz.Page.get_pixmap()` 渲染整页查看,再借助 `SignatureLocator` 的辅助方法转换。

---

## 配置文件示例 (JSON)

`skill_config.example.json`:

```json
{
  "pdf": "paper.pdf",
  "signature": "signature.jpg",
  "signature_output": "signature_clean.png",
  "output": "paper_signed.pdf",
  "threshold": 140,
  "falloff": 50,
  "dark_cutoff": 40,
  "rotate": 90,
  "positions": [
    {"page": 0, "x0": 281, "y0": 493, "x1": 511, "y1": 577},
    {"page": 1, "x0": 126, "y0": 625, "x1": 306, "y1": 688},
    {"page": 5, "x0": 125, "y0": 399, "x1": 305, "y1": 462},
    {"page": 9, "x0": 123, "y0": 477, "x1": 303, "y1": 539},
    {"page": 11, "x0": 409, "y0": 722, "x1": 550, "y1": 772}
  ]
}
```

---

## 实战案例: 联通政企授权委托书

对一份 12 页的政企客户业务受理单,在以下位置插入"冷志勇"电子签名:

| 页码 | 位置含义 | 坐标 (x0, y0, x1, y1) |
| --- | --- | --- |
| 1 | 被授权人(签名) | (281, 493, 511, 577) |
| 2 | 授权签字代表(签字) | (126, 626, 306, 688) |
| 6 | 授权签字代表(签字) | (125, 400, 305, 462) |
| 10 | 授权签字代表(签字) | (123, 477, 303, 539) |
| 12 | 承诺方[法定代表人或授权委托人签字] | (409, 722, 550, 772) |

```bash
python pdf_signature_skill.py --config skill_config.example.json
```

输出: 5 处签名全部就位,原 PDF 中的红色公章、表格、文本不受影响,签名以透明叠加方式显示在签名线正上方。

---

## 常见问题

**Q1: 处理后背景还有残留阴影?**
- 调高 `threshold`(如 160)或减小 `falloff`(如 30)让背景更"激进"变透明。
- 调低 `dark_cutoff`(如 25)让深色区域更"保守"保持不透明。

**Q2: 签名被放在错误位置?**
- 确认页码是从 0 开始(Python 风格)。
- 确认坐标 (x0, y0, x1, y1) 顺序,且单位是 PDF 磅(1 英寸 = 72 磅)。
- 可以先用 200 DPI 渲染整页,在图像中目测坐标,再用 `image_to_pdf_coords()` 转换。

**Q3: 旋转方向反了?**
- `rotate=90` 是顺时针 90°(顶部 → 右侧),`rotate=270` 是逆时针 90°。
- 不确定时,先 `--process-only` 跑一次看效果,再调整。

**Q4: 同一页面要放多个签名?**
- 在 `positions` 数组中针对同一 `page` 写多行,每行用不同 `x0/y0/x1/y1`。

**Q5: 签名被公章盖住看不见?**
- 改用 `overlay=False` 插入到内容下层(签名盖在公章之上);或者调大签名的宽高。

---

## 目录结构

```
.
├── pdf_signature_skill.py      # Skill 主程序 (CLI + API)
├── SKILL.md                    # 本说明文档
├── skill_config.example.json   # 配置文件示例
└── README.md                   # (可选) 项目主页
```

> 📁 用户提供的资源文件(原 PDF、签名 JPG/PNG、签名后的 PDF)不会被纳入版本库,见 `.gitignore`。

---

## 许可

MIT License
