# -*- coding: utf-8 -*-
"""
CAD POC v2: parametric ISO metric screws with real helical threads (CadQuery).
Bodies are built from ANALYTIC primitives (cylinder/cone) because OCCT
booleans between a helical sweep solid and a *revolved* (surface-of-revolution)
core silently fail; analytic cylindrical faces fuse reliably (fuzzy tol 0.01).

(a) Pan head Phillips M4x0.7x20  (Jingbin catalog p12)
(b) Flat (countersunk) head hex socket M5x0.8x16 (Jingbin p14/p39)
(b2) Variant of (b) with geometrically feasible socket depth 2.1 (see report).
Exports STEP per screw, prints timing + bounding boxes + solid counts.
"""
import math, time
import cadquery as cq
from cadquery import Vector

OUT = "/home/hatch/workspace/工具研究/CAD-POC_2026-12-26"
Z = Vector(0, 0, 1)

def thread_ridge(major_d, pitch, length, z0=0.0):
    """External ISO metric thread ridge: trapezoidal profile (crest flat p/8,
    root flat p/4, root embedded 0.06 into the core) swept along a right-hand
    helix with a Frenet frame. Profile plane is perpendicular to the helix
    start tangent, radial axis pointing outward."""
    H = pitch * math.sqrt(3) / 2.0
    h = 5.0 * H / 8.0                      # 0.5413*pitch
    r_out = major_d / 2.0
    r_root = r_out - h
    r_mid = r_root + h / 2.0
    pts = [(-(h / 2 + 0.06), -pitch / 8), (h / 2, -pitch / 16),
           (h / 2,  pitch / 16), (-(h / 2 + 0.06),  pitch / 8)]
    t = cq.Vector(0, 2 * math.pi * r_mid, pitch).normalized()
    plane = cq.Plane(origin=(r_mid, 0, z0), xDir=(1, 0, 0), normal=t.toTuple())
    prof = cq.Workplane(plane).polyline(pts).close().wire()
    helix = cq.Workplane("XY").add(cq.Wire.makeHelix(pitch, length, r_mid))
    if z0 != 0.0:
        helix = helix.translate((0, 0, z0))
    ridge = prof.sweep(helix, isFrenet=True)
    return ridge, r_root

def W(shape):
    return cq.Workplane("XY").newObject([shape])

def fuse(a, b, tol=None):
    kw = {} if tol is None else {"tol": tol}
    return W(a.val().fuse(b.val(), **kw))

def cut(a, b):
    return W(a.val().cut(b.val()))

def cyl(r, z_from, z_to):
    return W(cq.Solid.makeCylinder(r, z_to - z_from, Vector(0, 0, z_from), Z))

def cone(r_bottom, r_top, z_from, z_to):
    return W(cq.Solid.makeCone(r_bottom, r_top, z_to - z_from, Vector(0, 0, z_from), Z))

def info(tag, s):
    solids = s.val().Solids()
    bb = s.val().BoundingBox()
    print(f"  [{tag}] solids={len(solids)} vols={[round(x.Volume(),1) for x in solids]} "
          f"bbox X {bb.xmin:.3f}..{bb.xmax:.3f} Y {bb.ymin:.3f}..{bb.ymax:.3f} Z {bb.zmin:.3f}..{bb.zmax:.3f}")
    return bb


def clip_below_zero(s):
    """Remove thread-ridge overhang below the tip plane z=0."""
    tool = W(cq.Solid.makeBox(30, 30, 1.0, Vector(-15, -15, -1.0)))
    return cut(s, tool)

def screw_a():
    """Pan head Phillips M4x0.7x20. Shank 20 under head; head dia 7.0 h 2.6;
    cross width 4.1 depth 1.7 (Jingbin p12)."""
    Md, P, L = 4.0, 0.7, 20.0
    head_d, head_h = 7.0, 2.6
    cross_w, cross_depth, slot_w = 4.1, 1.7, 1.1
    ridge, r_root = thread_ridge(Md, P, L + 0.5)
    body = cone(r_root - 0.3, r_root, 0.0, 0.3)          # tip chamfer
    body = fuse(body, cyl(r_root, 0.3, L + 1.0))         # core (into head)
    body = fuse(body, cyl(head_d / 2, L, L + head_h - 0.7))   # head cylinder
    body = fuse(body, cone(head_d / 2, head_d / 2 - 0.6, L + head_h - 0.7, L + head_h))  # dome frustum
    s = fuse(body, ridge, tol=0.01)                      # helical thread
    top = L + head_h
    for ang in (0, 90):
        box = (cq.Workplane("XY")
               .box(cross_w, slot_w, cross_depth + 0.2)
               .rotate((0, 0, 0), (0, 0, 1), ang)
               .translate((0, 0, top - cross_depth / 2 + 0.1)))
        s = cut(s, box)
    return clip_below_zero(s)

def screw_b(sock_depth=3.2):
    """Flat head hex socket M5x0.8x16. Overall length 16 INCLUDES head;
    head dia 10.0 h 2.8 (90 deg cone); hex A/F 5.00 (Jingbin p39)."""
    Md, P, Ltot = 5.0, 0.8, 16.0
    head_d, head_h = 10.0, 2.8
    af = 5.00
    z_blend = Ltot - head_h                # 13.2
    z_cone_end = Ltot - (head_d - Md) / 2  # 13.5 (90 deg cone reaches shank dia)
    ridge, r_root = thread_ridge(Md, P, z_blend + 0.3)
    body = cone(r_root - 0.3, r_root, 0.0, 0.3)
    body = fuse(body, cyl(r_root, 0.3, z_cone_end))
    body = fuse(body, cyl(Md / 2, z_blend, z_cone_end))          # blend neck dia 5
    body = fuse(body, cone(Md / 2, head_d / 2, z_cone_end, Ltot))  # 90 deg head cone
    s = fuse(body, ridge, tol=0.01)
    circ_d = af / math.cos(math.radians(30))
    hexprism = (cq.Workplane("XY")
                .polygon(6, circ_d)
                .extrude(sock_depth + 0.2)
                .translate((0, 0, Ltot - sock_depth)))
    s = cut(s, hexprism)
    return clip_below_zero(s)

if __name__ == "__main__":
    t0 = time.time()
    a = screw_a()
    info("A pan M4", a)
    cq.exporters.export(a, f"{OUT}/A_pan_phillips_M4x0.7x20.step")
    print(f"[A] total {time.time()-t0:.1f}s")

    t1 = time.time()
    b = screw_b(3.2)
    info("B flat hex M5 (as specified, socket depth 3.2)", b)
    cq.exporters.export(b, f"{OUT}/B_flat_hex_M5x0.8x16.step")
    print(f"[B] total {time.time()-t1:.1f}s")

    t2 = time.time()
    b2 = screw_b(2.1)
    info("B2 variant (socket depth 2.1, geometrically feasible)", b2)
    cq.exporters.export(b2, f"{OUT}/B2_variant_socketdepth2.1.step")
    print(f"[B2] total {time.time()-t2:.1f}s")
    print("DONE")
