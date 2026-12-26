# -*- coding: utf-8 -*-
"""
2D engineering drawings with ezdxf for the two POC screws.
Per screw: DXF (side+top views, true thread profile teeth, manual dimension
lines with exact values, title block), then PDF + PNG rendered from the DXF
via the ezdxf matplotlib backend, and JPG converted from PNG.
Views drawn at SCALE 2:1 (coordinates x2), dimension texts show true mm.
"""
import math, time, sys
import ezdxf
from ezdxf.enums import TextEntityAlignment

OUT = "/home/hatch/workspace/工具研究/CAD-POC_2026-12-26"
S = 2.0  # drawing scale 2:1

def dim_h(msp, x1, x2, y, text, ext_y1=None, ext_y2=None, text_dy=1.2):
    """Horizontal dimension line at height y between x1..x2 (drawing coords)."""
    for x in (x1, x2):
        msp.add_line((x, y - 1.5), (x, y + 1.5), dxfattribs={"layer": "DIM"})
    msp.add_line((x1, y), (x2, y), dxfattribs={"layer": "DIM"})
    for x, d in ((x1, 1), (x2, -1)):
        msp.add_solid([(x, y), (x + d * 2.2, y + 0.55), (x + d * 2.2, y - 0.55)],
                      dxfattribs={"layer": "DIM"})
    msp.add_text(text, height=3.0, dxfattribs={"layer": "DIM"}).set_placement(
        ((x1 + x2) / 2, y + text_dy), align=TextEntityAlignment.MIDDLE_CENTER)

def dim_v(msp, y1, y2, x, text, text_dx=-1.2):
    """Vertical dimension line at x between y1..y2."""
    for y in (y1, y2):
        msp.add_line((x - 1.5, y), (x + 1.5, y), dxfattribs={"layer": "DIM"})
    msp.add_line((x, y1), (x, y2), dxfattribs={"layer": "DIM"})
    for y, d in ((y1, 1), (y2, -1)):
        msp.add_solid([(x, y), (x + 0.55, y + d * 2.2), (x - 0.55, y + d * 2.2)],
                      dxfattribs={"layer": "DIM"})
    t = msp.add_text(text, height=3.0, dxfattribs={"layer": "DIM"})
    t.dxf.rotation = 90
    t.set_placement((x + text_dx, (y1 + y2) / 2), align=TextEntityAlignment.MIDDLE_CENTER)

def thread_teeth(msp, x_start, x_end, r_root, r_out, pitch, sign=1):
    """True trapezoid thread profile silhouette along the shank (drawing coords in mm*S)."""
    pts_top = []
    x = x_start
    pts_top.append((x * S, sign * r_root * S))
    while x < x_end - 1e-9:
        # root flat p/4, rise, crest flat p/8, fall  (phase aligned silhouettes)
        seg = [(x + pitch * 0.25, sign * r_root), ]
        pts_top.append(((x + pitch * 0.25) * S, sign * r_root * S))
        pts_top.append(((x + pitch * 0.25 + pitch * 0.3125) * S, sign * r_out * S))
        pts_top.append(((x + pitch * 0.25 + pitch * 0.3125 + pitch * 0.125) * S, sign * r_out * S))
        pts_top.append(((x + pitch * 0.75) * S, sign * r_root * S))
        x += pitch
    pts_top.append((x_end * S, sign * r_root * S))
    msp.add_lwpolyline(pts_top, dxfattribs={"layer": "OBJ"})

def title_block(msp, x0, y0, spec_text, name_text):
    W, H = 110.0, 32.0
    msp.add_lwpolyline([(x0, y0), (x0 + W, y0), (x0 + W, y0 + H), (x0, y0 + H)],
                       close=True, dxfattribs={"layer": "TB"})
    for dy in (6.4, 12.8, 19.2, 25.6):
        msp.add_line((x0, y0 + dy), (x0 + W, y0 + dy), dxfattribs={"layer": "TB"})
    msp.add_line((x0 + 62, y0), (x0 + 62, y0 + 12.8), dxfattribs={"layer": "TB"})
    rows = [
        ("YATAI HARDWARE CO., LTD.  (ABCD123)", x0 + 2, y0 + 27.4, 3.0),
        (f"NAME: {name_text}", x0 + 2, y0 + 21.0, 3.0),
        (f"SPEC: {spec_text}", x0 + 2, y0 + 14.6, 3.0),
        ("MATERIAL: ", x0 + 2, y0 + 8.2, 3.0),
        ("UNIT: mm", x0 + 64, y0 + 8.2, 3.0),
        ("SCALE: 2:1", x0 + 2, y0 + 1.8, 3.0),
        ("DATE: 2026-12-26", x0 + 64, y0 + 1.8, 3.0),
    ]
    for txt, tx, ty, th in rows:
        msp.add_text(txt, height=th, dxfattribs={"layer": "TB"}).set_placement(
            (tx, ty), align=TextEntityAlignment.MIDDLE_LEFT)

def base_doc():
    doc = ezdxf.new("R2010", setup=True)
    for layer in ("OBJ", "DIM", "TB", "CTR"):
        doc.layers.add(layer)
    doc.layers.get("CTR").dxf.linetype = "CENTER"
    return doc

def draw_a():
    doc = base_doc(); msp = doc.modelspace()
    Md, P, L, hd, hh = 4.0, 0.7, 20.0, 7.0, 2.6
    r_out, r_root = Md / 2, Md / 2 - 0.54127 * P
    ox, oy = 30.0, 130.0   # side view origin (head left face), axis at oy
    hx = ox + hh * S       # head underside x
    tipx = hx + L * S
    # head outline (dome approximated)
    _r = hd / 2 * S
    msp.add_lwpolyline([(ox, oy - _r + 1.2), (ox + 1.2, oy - _r), (hx, oy - _r),
                        (hx, oy + _r), (ox + 1.2, oy + _r), (ox, oy + _r - 1.2)],
                       close=True, dxfattribs={"layer": "OBJ"})
    # shank major-dia lines + true teeth silhouettes
    msp.add_line((hx, oy - r_out * S), (tipx, oy - r_out * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((hx, oy + r_out * S), (tipx, oy + r_out * S), dxfattribs={"layer": "OBJ"})
    # teeth drawn in local frame: reuse helper with offset transform manually
    for sign in (1, -1):
        pts = []
        n = int(L / P)
        for i in range(n + 1):
            x = i * P
            pts.append((hx + x * S, oy + sign * r_root * S))
            pts.append((hx + (x + P * 0.25) * S, oy + sign * r_root * S))
            pts.append((hx + (x + P * 0.5625) * S, oy + sign * r_out * S))
            pts.append((hx + (x + P * 0.6875) * S, oy + sign * r_out * S))
            pts.append((hx + (x + P) * S, oy + sign * r_root * S))
        msp.add_lwpolyline(pts, dxfattribs={"layer": "OBJ"})
    # tip chamfer + end line
    msp.add_line((tipx, oy - r_out * S), (tipx - 0.6 * S, oy - (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((tipx, oy + r_out * S), (tipx - 0.6 * S, oy + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((tipx - 0.6 * S, oy - (r_root - 0.3) * S), (tipx - 0.6 * S, oy + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    # centerline
    msp.add_line((ox - 8, oy), (tipx + 8, oy), dxfattribs={"layer": "CTR"})
    # dimensions
    dim_v(msp, oy - hd / 2 * S, oy + hd / 2 * S, ox - 6, "%%c7.0")
    dim_h(msp, ox, hx, oy + hd / 2 * S + 7, "2.6")
    dim_h(msp, hx, tipx, oy - hd / 2 * S - 9, "20", text_dy=2.2)
    msp.add_text("M4x0.7", height=3.5, dxfattribs={"layer": "DIM"}).set_placement(
        (hx + 26, oy + 12), align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((hx + 24, oy + 11), (hx + 16, oy + r_out * S + 1), dxfattribs={"layer": "DIM"})
    # top view: head circle + Phillips cross
    cx, cy = 45.0, 55.0
    msp.add_circle((cx, cy), hd / 2 * S, dxfattribs={"layer": "OBJ"})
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
    msp.add_line((cx - 14, cy), (cx + 14, cy), dxfattribs={"layer": "CTR"})
    msp.add_line((cx, cy - 14), (cx, cy + 14), dxfattribs={"layer": "CTR"})
    dim_h(msp, cx - 4.1 / 2 * S, cx + 4.1 / 2 * S, cy - 13, "4.1", text_dy=2.2)
    msp.add_text("PHILLIPS DEPTH 1.7", height=3.0, dxfattribs={"layer": "DIM"}).set_placement(
        (cx + 18, cy - 6), align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_text("TOP VIEW", height=3.5, dxfattribs={"layer": "TB"}).set_placement(
        (cx, cy - 22), align=TextEntityAlignment.MIDDLE_CENTER)
    title_block(msp, 175, 12, "M4x0.7x20 PAN HEAD PHILLIPS", "SCREW, PAN HEAD, PHILLIPS")
    return doc

def draw_b():
    doc = base_doc(); msp = doc.modelspace()
    Md, P, Ltot, hd, hh = 5.0, 0.8, 16.0, 10.0, 2.8
    r_out, r_root = Md / 2, Md / 2 - 0.54127 * P
    ox, oy = 30.0, 130.0
    tipx = ox + Ltot * S
    cone_x = ox + hh * S  # approx: head zone width on drawing (blend end)
    # head cone outline: top width hd at ox, tapering to shank dia at ox+2.5*S
    msp.add_lwpolyline([(ox, oy - hd / 2 * S), (ox + 2.5 * S, oy - r_out * S),
                        (tipx, oy - r_out * S)], dxfattribs={"layer": "OBJ"})
    msp.add_lwpolyline([(ox, oy + hd / 2 * S), (ox + 2.5 * S, oy + r_out * S),
                        (tipx, oy + r_out * S)], dxfattribs={"layer": "OBJ"})
    msp.add_line((ox, oy - hd / 2 * S), (ox, oy + hd / 2 * S), dxfattribs={"layer": "OBJ"})
    shank_start = ox + 2.8 * S
    for sign in (1, -1):
        pts = []
        Ls = Ltot - 2.8
        n = int(Ls / P)
        for i in range(n + 1):
            x = i * P
            pts.append((shank_start + x * S, oy + sign * r_root * S))
            pts.append((shank_start + (x + P * 0.25) * S, oy + sign * r_root * S))
            pts.append((shank_start + (x + P * 0.5625) * S, oy + sign * r_out * S))
            pts.append((shank_start + (x + P * 0.6875) * S, oy + sign * r_out * S))
            pts.append((shank_start + (x + P) * S, oy + sign * r_root * S))
        msp.add_lwpolyline(pts, dxfattribs={"layer": "OBJ"})
    msp.add_line((tipx, oy - r_out * S), (tipx - 0.6 * S, oy - (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((tipx, oy + r_out * S), (tipx - 0.6 * S, oy + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((tipx - 0.6 * S, oy - (r_root - 0.3) * S), (tipx - 0.6 * S, oy + (r_root - 0.3) * S), dxfattribs={"layer": "OBJ"})
    msp.add_line((ox - 8, oy), (tipx + 8, oy), dxfattribs={"layer": "CTR"})
    dim_v(msp, oy - hd / 2 * S, oy + hd / 2 * S, ox - 6, "%%c10.0")
    dim_h(msp, ox, ox + hh * S, oy + hd / 2 * S + 7, "2.8")
    dim_h(msp, ox, tipx, oy - hd / 2 * S - 9, "16 (OVERALL)", text_dy=2.2)
    msp.add_text("M5x0.8", height=3.5, dxfattribs={"layer": "DIM"}).set_placement(
        (ox + 30, oy + 12), align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((ox + 28, oy + 11), (ox + 20, oy + r_out * S + 1), dxfattribs={"layer": "DIM"})
    # top view: head circle + hex socket
    cx, cy = 45.0, 55.0
    msp.add_circle((cx, cy), hd / 2 * S, dxfattribs={"layer": "OBJ"})
    af = 5.0
    circ_r = af / math.cos(math.radians(30)) / 2 * S
    hexpts = [(cx + circ_r * math.cos(math.radians(60 * i)),
               cy + circ_r * math.sin(math.radians(60 * i))) for i in range(6)]
    msp.add_lwpolyline(hexpts, close=True, dxfattribs={"layer": "OBJ"})
    msp.add_line((cx - 15, cy), (cx + 15, cy), dxfattribs={"layer": "CTR"})
    msp.add_line((cx, cy - 15), (cx, cy + 15), dxfattribs={"layer": "CTR"})
    # A/F dimension: flats are horizontal pair after rotation check: vertices at 0,60,... -> flats at 30.. use vertical dim between flats y=+-af/2*S
    dim_h(msp, cx - af / 2 * S, cx + af / 2 * S, cy - 14, "HEX A/F 5.0", text_dy=2.2)
    msp.add_text("SOCKET DEPTH 3.2", height=3.0, dxfattribs={"layer": "DIM"}).set_placement(
        (cx + 18, cy - 6), align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_text("TOP VIEW", height=3.5, dxfattribs={"layer": "TB"}).set_placement(
        (cx, cy - 23), align=TextEntityAlignment.MIDDLE_CENTER)
    title_block(msp, 175, 12, "M5x0.8x16 FLAT HEAD HEX SOCKET", "SCREW, FLAT HEAD, HEX SOCKET")
    return doc

def render(doc, base):
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, ColorPolicy, BackgroundPolicy
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(11.69, 8.27))  # A4 landscape
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    ctx = RenderContext(doc)
    backend = MatplotlibBackend(ax)
    cfg = Configuration(color_policy=ColorPolicy.COLOR,
                        background_policy=BackgroundPolicy.WHITE)
    Frontend(ctx, backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    fig.savefig(f"{OUT}/{base}.pdf")
    fig.savefig(f"{OUT}/{base}.png", dpi=200)
    plt.close(fig)
    from PIL import Image
    Image.open(f"{OUT}/{base}.png").convert("RGB").save(f"{OUT}/{base}.jpg", quality=90)

if __name__ == "__main__":
    for name, fn in (("A_drawing_M4x0.7x20", draw_a), ("B_drawing_M5x0.8x16", draw_b)):
        t0 = time.time()
        doc = fn()
        doc.saveas(f"{OUT}/{name}.dxf")
        render(doc, name)
        print(f"[{name}] dxf+pdf+png+jpg in {time.time()-t0:.1f}s")
    print("DONE")
