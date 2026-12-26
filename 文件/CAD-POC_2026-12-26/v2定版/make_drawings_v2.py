# -*- coding: utf-8 -*-
"""
v2 定版工程圖：A4 橫式、比例 4:1、視圖置中、標註補齊、亞鈦定版中文標題欄。
(a) 盤頭十字 M4x0.7x20（原定版參數）
(b) 平頭內六角 M5x0.8x16（修正參數：dk 11.2 理論、k 3.1、對邊 3、穴深 2.0，依 JIS B 1194 / ISO 10642）
產出 DXF + PDF + PNG + JPG 至 v2定版/。
"""
import math, time
import ezdxf
from ezdxf.enums import TextEntityAlignment

OUT = "/home/hatch/workspace/工具研究/CAD-POC_2026-12-26/v2定版"
S = 4.0  # 比例 4:1
DATE = "2026-12-26"

def T(msp, txt, x, y, h=3.5, align=TextEntityAlignment.MIDDLE_LEFT, layer="DIM"):
    t = msp.add_text(txt, height=h, dxfattribs={"layer": layer, "style": "CJK"})
    t.set_placement((x, y), align=align)
    return t

def dim_h(msp, x1, x2, y, text, ext_from=None, text_h=3.5, gap=6.0, text_dy=2.6):
    """水平標註：延伸線自 ext_from（幾何邊 y）拉至標註線，文字置於線上方置中。"""
    if ext_from is not None:
        for x in (x1, x2):
            ylo, yhi = min(ext_from, y), max(ext_from, y)
            msp.add_line((x, ylo + (1.5 if ext_from < y else -1.5) * (1 if ext_from < y else 1) * 0 + (1.5 if y > ext_from else -1.5)),
                         (x, y + (1.5 if y > ext_from else -1.5)), dxfattribs={"layer": "EXT"})
    msp.add_line((x1, y), (x2, y), dxfattribs={"layer": "DIM"})
    span = abs(x2 - x1)
    for x, d in ((x1, 1), (x2, -1)):
        if span > 9:
            msp.add_solid([(x, y), (x + d * 3.0, y + 0.8), (x + d * 3.0, y - 0.8)], dxfattribs={"layer": "DIM"})
        else:  # 窄標註：箭頭放外側
            msp.add_solid([(x, y), (x - d * 3.0, y + 0.8), (x - d * 3.0, y - 0.8)], dxfattribs={"layer": "DIM"})
    T(msp, text, (x1 + x2) / 2, y + text_dy, text_h, TextEntityAlignment.MIDDLE_CENTER)

def dim_v(msp, y1, y2, x, text, text_h=3.5):
    """垂直標註，文字旋轉 90° 置於線左側置中。"""
    msp.add_line((x, y1), (x, y2), dxfattribs={"layer": "DIM"})
    for y, d in ((y1, 1), (y2, -1)):
        msp.add_solid([(x, y), (x + 0.8, y + d * 3.0), (x - 0.8, y + d * 3.0)], dxfattribs={"layer": "DIM"})
    t = msp.add_text(text, height=text_h, dxfattribs={"layer": "DIM", "style": "CJK"})
    t.dxf.rotation = 90
    t.set_placement((x - 2.6, (y1 + y2) / 2), align=TextEntityAlignment.MIDDLE_CENTER)

def teeth(msp, x_from, x_to, axis_y, r_root, r_out, pitch):
    """真實梯形牙型輪廓（上下兩側），座標為圖面 mm。"""
    for sign in (1, -1):
        pts = []
        x = 0.0
        L = (x_to - x_from) / S
        n = int(L / pitch)
        for i in range(n + 1):
            xb = x_from + i * pitch * S
            pts.append((xb, axis_y + sign * r_root * S))
            pts.append((x_from + (i * pitch + pitch * 0.25) * S, axis_y + sign * r_root * S))
            pts.append((x_from + (i * pitch + pitch * 0.5625) * S, axis_y + sign * r_out * S))
            pts.append((x_from + (i * pitch + pitch * 0.6875) * S, axis_y + sign * r_out * S))
            pts.append((x_from + (i * pitch + pitch) * S, axis_y + sign * r_root * S))
        msp.add_lwpolyline(pts, dxfattribs={"layer": "OBJ"})

def frame_and_tb(msp, dwg_no, name, spec, material="—", finish="—", designer="錢萊"):
    # 圖框
    msp.add_lwpolyline([(10, 10), (287, 10), (287, 200), (10, 200)], close=True, dxfattribs={"layer": "TB"})
    # 標題欄 150x42，右下
    x0, y0, W, H = 137.0, 10.0, 150.0, 42.0
    msp.add_lwpolyline([(x0, y0), (x0 + W, y0), (x0 + W, y0 + H), (x0, y0 + H)], close=True, dxfattribs={"layer": "TB"})
    rows_y = [y0 + 8, y0 + 16, y0 + 24, y0 + 32]  # 水平分隔（由下而上）
    for yy in rows_y:
        msp.add_line((x0, yy), (x0 + W, yy), dxfattribs={"layer": "TB"})
    # Row4（下二）垂直分隔：圖號 60 | 設計 40 | 材質 50
    msp.add_line((x0 + 60, y0 + 8), (x0 + 60, y0 + 16), dxfattribs={"layer": "TB"})
    msp.add_line((x0 + 100, y0 + 8), (x0 + 100, y0 + 16), dxfattribs={"layer": "TB"})
    # Row5（最下）垂直分隔：表面處理 55 | 比例 22 | 單位 23 | 日期 50
    msp.add_line((x0 + 55, y0), (x0 + 55, y0 + 8), dxfattribs={"layer": "TB"})
    msp.add_line((x0 + 77, y0), (x0 + 77, y0 + 8), dxfattribs={"layer": "TB"})
    msp.add_line((x0 + 100, y0), (x0 + 100, y0 + 8), dxfattribs={"layer": "TB"})
    ML = TextEntityAlignment.MIDDLE_LEFT
    T(msp, "亞鈦五金有限公司  Yatai Hardware Co., Ltd. (ABCD123)", x0 + 3, y0 + 37, 3.9, ML, "TB")
    T(msp, f"品名：{name}", x0 + 3, y0 + 28, 3.8, ML, "TB")
    T(msp, f"規格：{spec}", x0 + 3, y0 + 20, 3.8, ML, "TB")
    T(msp, f"圖號：{dwg_no}", x0 + 3, y0 + 12, 3.4, ML, "TB")
    T(msp, f"設計：{designer}", x0 + 63, y0 + 12, 3.4, ML, "TB")
    T(msp, f"材質：{material}", x0 + 103, y0 + 12, 3.4, ML, "TB")
    T(msp, f"表面處理：{finish}", x0 + 3, y0 + 4, 3.2, ML, "TB")
    T(msp, "比例：4:1", x0 + 58, y0 + 4, 3.2, ML, "TB")
    T(msp, "單位 mm", x0 + 79, y0 + 4, 3.0, ML, "TB")
    T(msp, f"日期：{DATE}", x0 + 103, y0 + 4, 3.2, ML, "TB")

def notes(msp, lines, x=196.0, y_top=196.0):
    T(msp, "註記：", x, y_top, 3.8, TextEntityAlignment.MIDDLE_LEFT, "TB")
    for i, ln in enumerate(lines):
        T(msp, ln, x, y_top - 6.5 * (i + 1), 3.3, TextEntityAlignment.MIDDLE_LEFT, "TB")

def base_doc():
    doc = ezdxf.new("R2010", setup=True)
    for layer in ("OBJ", "DIM", "TB", "CTR", "EXT"):
        doc.layers.add(layer)
    doc.layers.get("CTR").dxf.linetype = "CENTER"
    # ezdxf FontManager 以「檔名」索引字型（實測：family 名會落到 DejaVu 備援變豆腐字）
    doc.styles.add("CJK", font="NotoSansCJK-Regular.ttc")
    return doc

def draw_a():
    doc = base_doc(); msp = doc.modelspace()
    Md, P, L, hd, hh = 4.0, 0.7, 20.0, 7.0, 2.6
    r_out, r_root = Md / 2, Md / 2 - 0.54127 * P
    axis = 150.0
    x_head = 45.0                      # 頭左面
    x_under = x_head + hh * S          # 頭下（桿起點）55.4
    x_tip = x_under + L * S            # 尖端 135.4
    R = hd / 2 * S                     # 14
    # 頭部輪廓（盤頭：圓柱＋頂部錐台近似）
    msp.add_lwpolyline([(x_head, axis - R + 1.2 * S * 0.3), (x_head + 1.2, axis - R),
                        (x_under, axis - R), (x_under, axis + R),
                        (x_head + 1.2, axis + R), (x_head, axis + R - 1.2)],
                       close=True, dxfattribs={"layer": "OBJ"})
    # 桿身大徑線
    msp.add_line((x_under, axis - r_out * S), (x_tip, axis - r_out * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_under, axis + r_out * S), (x_tip, axis + r_out * S), dxfattribs={"layer": "OBJ"})
    teeth(msp, x_under, x_tip, axis, r_root, r_out, P)
    # 尖端倒角
    msp.add_line((x_tip, axis - r_out * S), (x_tip - 0.6 * S, axis - (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_tip, axis + r_out * S), (x_tip - 0.6 * S, axis + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_tip - 0.6 * S, axis - (r_root - 0.3) * S), (x_tip - 0.6 * S, axis + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    # 中心線
    msp.add_line((x_head - 7, axis), (x_tip + 7, axis), dxfattribs={"layer": "CTR"})
    # 標註：頭徑（左）
    dim_v(msp, axis - R, axis + R, x_head - 8, "%%c7.0")
    # 標註：頭高（上）
    dim_h(msp, x_head, x_under, axis + R + 8, "2.6")
    # 標註：長度 20（下，頭下起算）
    dim_h(msp, x_under, x_tip, axis - R - 10, "20")
    # 牙規格引線
    T(msp, "M4x0.7", 96, axis + 19, 3.8)
    msp.add_line((94, axis + 17.5), (104, axis + r_out * S + 1.5), dxfattribs={"layer": "DIM"})
    msp.add_solid([(104, axis + r_out * S + 1.2), (101.5, axis + r_out * S + 3.4), (105.5, axis + r_out * S + 4.2)], dxfattribs={"layer": "DIM"})
    T(msp, "主視圖", 90, 112, 3.8, TextEntityAlignment.MIDDLE_CENTER, "TB")
    # 俯視圖：頭圓＋十字穴，與頭部中心對齊
    cx, cy = x_head + hh / 2 * S, 76.0
    msp.add_circle((cx, cy), R, dxfattribs={"layer": "OBJ"})
    msp.add_circle((cx, cy), 4.1 / 2 * S, dxfattribs={"layer": "OBJ"})
    for ang in (0, 90):
        r = math.radians(ang)
        dx_, dy_ = math.cos(r), math.sin(r)
        px, py = -dy_, dx_
        L2, W2 = 4.1 / 2 * S, 1.1 / 2 * S
        corners = [(cx + dx_ * L2 + px * W2, cy + dy_ * L2 + py * W2),
                   (cx + dx_ * L2 - px * W2, cy + dy_ * L2 - py * W2),
                   (cx - dx_ * L2 - px * W2, cy - dy_ * L2 - py * W2),
                   (cx - dx_ * L2 + px * W2, cy - dy_ * L2 + py * W2)]
        msp.add_lwpolyline(corners, close=True, dxfattribs={"layer": "OBJ"})
    msp.add_line((cx - R - 6, cy), (cx + R + 6, cy), dxfattribs={"layer": "CTR"})
    msp.add_line((cx, cy - R - 6), (cx, cy + R + 6), dxfattribs={"layer": "CTR"})
    dim_h(msp, cx - 4.1 / 2 * S, cx + 4.1 / 2 * S, cy - R - 8, "4.1")
    T(msp, "十字穴深 1.7", 84, cy + 4, 3.5)
    msp.add_line((82, cy + 3), (cx + 6.5, cy + 2), dxfattribs={"layer": "DIM"})
    T(msp, "俯視圖", cx, cy - R - 17, 3.8, TextEntityAlignment.MIDDLE_CENTER, "TB")
    frame_and_tb(msp, "YT-POC-001", "盤頭十字螺絲", "M4x0.7x20 盤頭 十字穴")
    notes(msp, [
        "1. 未註公差依 ISO 2768-m。",
        "2. 牙型：ISO 公制粗牙，右旋",
        "   （未標 LH 者皆為右旋）。",
        "3. 頭部尺寸依精斌型錄 p12。",
    ])
    return doc

def draw_b():
    doc = base_doc(); msp = doc.modelspace()
    Md, P, Ltot, hd, hh = 5.0, 0.8, 16.0, 11.2, 3.1
    af, t_dep = 3.0, 2.0
    r_out, r_root = Md / 2, Md / 2 - 0.54127 * P
    axis = 148.0
    x_top = 40.0                       # 頭頂面
    x_cone = x_top + hh * S            # 錐底（桿徑處）52.4
    x_tip = x_top + Ltot * S           # 尖端 104
    R = hd / 2 * S                     # 22.4
    # 頭部 90° 錐＋桿身
    msp.add_lwpolyline([(x_top, axis - R), (x_cone, axis - r_out * S), (x_tip, axis - r_out * S)], dxfattribs={"layer": "OBJ"})
    msp.add_lwpolyline([(x_top, axis + R), (x_cone, axis + r_out * S), (x_tip, axis + r_out * S)], dxfattribs={"layer": "OBJ"})
    msp.add_line((x_top, axis - R), (x_top, axis + R), dxfattribs={"layer": "OBJ"})
    teeth(msp, x_cone, x_tip, axis, r_root, r_out, P)
    msp.add_line((x_tip, axis - r_out * S), (x_tip - 0.6 * S, axis - (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_tip, axis + r_out * S), (x_tip - 0.6 * S, axis + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_tip - 0.6 * S, axis - (r_root - 0.3) * S), (x_tip - 0.6 * S, axis + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((x_top - 7, axis), (x_tip + 7, axis), dxfattribs={"layer": "CTR"})
    # 標註：頭徑（左，理論值）
    dim_v(msp, axis - R, axis + R, x_top - 8, "%%c11.2 (理論)")
    # 標註：頭高（上）
    dim_h(msp, x_top, x_cone, axis + R + 8, "3.1 max")
    # 標註：全長 16（含頭，下）
    dim_h(msp, x_top, x_tip, axis - R - 10, "16 (全長)")
    # 牙規格引線
    T(msp, "M5x0.8", 76, axis + 20, 3.8)
    msp.add_line((74, axis + 18.5), (84, axis + r_out * S + 1.5), dxfattribs={"layer": "DIM"})
    msp.add_solid([(84, axis + r_out * S + 1.2), (81.5, axis + r_out * S + 3.4), (85.5, axis + r_out * S + 4.2)], dxfattribs={"layer": "DIM"})
    T(msp, "主視圖", 72, 102, 3.8, TextEntityAlignment.MIDDLE_CENTER, "TB")
    # 俯視圖：頭圓＋六角穴（平邊朝左右，對邊水平量測）
    cx, cy = x_top + hh / 2 * S, 68.0
    msp.add_circle((cx, cy), R, dxfattribs={"layer": "OBJ"})
    circ_r = (3.05 / math.cos(math.radians(30)) / 2) * S
    hexpts = [(cx + circ_r * math.cos(math.radians(30 + 60 * i)),
               cy + circ_r * math.sin(math.radians(30 + 60 * i))) for i in range(6)]
    msp.add_lwpolyline(hexpts, close=True, dxfattribs={"layer": "OBJ"})
    msp.add_line((cx - R - 6, cy), (cx + R + 6, cy), dxfattribs={"layer": "CTR"})
    msp.add_line((cx, cy - R - 6), (cx, cy + R + 6), dxfattribs={"layer": "CTR"})
    dim_h(msp, cx - af / 2 * S, cx + af / 2 * S, cy - R - 9, "對邊 3", text_h=3.2, text_dy=4.8)
    T(msp, "六角穴深 2.0", 84, cy + 4, 3.5)
    msp.add_line((82, cy + 3), (cx + circ_r * 0.8, cy + 2), dxfattribs={"layer": "DIM"})
    T(msp, "俯視圖", cx, cy - R - 17, 3.8, TextEntityAlignment.MIDDLE_CENTER, "TB")
    frame_and_tb(msp, "YT-POC-002", "平頭內六角螺絲", "M5x0.8x16 平頭 內六角穴")
    notes(msp, [
        "1. 未註公差依 ISO 2768-m。",
        "2. 牙型：ISO 公制粗牙，右旋",
        "   （未標 LH 者皆為右旋）。",
        "3. 依 JIS B 1194 / ISO 10642：",
        "   dk 實寸 9.43~10.07、s 3.02~3.08、",
        "   穴深 t min 1.9、頭角 90°。",
    ])
    return doc

def render(doc, base):
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, ColorPolicy, BackgroundPolicy
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager
    for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"):
        try:
            font_manager.fontManager.addfont(f)
        except Exception as e:
            print("font add fail", f, e)
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "Noto Sans CJK TC"
    fig = plt.figure(figsize=(11.69, 8.27))  # A4 landscape
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    ctx = RenderContext(doc)
    backend = MatplotlibBackend(ax, adjust_figure=False)  # 鎖定 A4 頁面，不自動裁切
    cfg = Configuration(color_policy=ColorPolicy.COLOR, background_policy=BackgroundPolicy.WHITE)
    Frontend(ctx, backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    fig.savefig(f"{OUT}/{base}.pdf")
    fig.savefig(f"{OUT}/{base}.png", dpi=200)
    plt.close(fig)
    from PIL import Image
    Image.open(f"{OUT}/{base}.png").convert("RGB").save(f"{OUT}/{base}.jpg", quality=90)

if __name__ == "__main__":
    for name, fn in (("A_drawing_M4x0.7x20_v2", draw_a), ("B_drawing_M5x0.8x16_v2", draw_b)):
        t0 = time.time()
        doc = fn()
        doc.saveas(f"{OUT}/{name}.dxf")
        render(doc, name)
        print(f"[{name}] done in {time.time()-t0:.1f}s")
    print("DONE")
