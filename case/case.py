# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = ["cadquery>=2.4"]
# ///
"""Parametric 3D-printable case for the Waveshare RP2350-Touch-LCD-2.

Run:  uv run case/case.py        -> writes case/out/{case,case_flush}.{stl,step}

Design
------
One-piece "tub". The board drops in from the front, glass face up, and is held
by 4x M2 screws through the back into the board's M2 brass standoffs. The glass
sits in a pocket with a small protective rim. Print back-face-down: no supports.

Coordinates (print orientation): z = 0 is the back face on the bed, +z points
towards the viewer of the screen. x/y are as seen looking at the screen with
the USB-C connector at the bottom (-y).

Each board dimension is tagged with where it came from:
  # drawing   Waveshare dimension drawing
              (https://www.waveshare.com/wiki/RP2350-Touch-LCD-2, "Dimensions")
  # measured  measured on a real board with calipers
  # estimate  guessed from photos; worth checking
"""

from pathlib import Path

import cadquery as cq

# ---------------------------------------------------------------- board ----
GLASS_W, GLASS_H, GLASS_R = 37.10, 58.80, 2.60  # drawing   cover glass outline
PCB_W, PCB_H = 35.00, 48.20                     # drawing   PCB centred under the glass (estimate: centring)
HOLE_DX, HOLE_DY = 29.00, 42.20                 # drawing   M2 hole pitch (3 mm from edges)
D_STANDOFF = 9.70        # drawing   glass front -> end of brass standoffs on the back
D_PCB_BACK = 7.20        # drawing   glass front -> back face of PCB
STANDOFF_LEN = D_STANDOFF - D_PCB_BACK  # drawing   brass standoff length (2.5 mm)

# Features on the bottom (-y) edge. Depths are from the glass front.
USB_D = D_PCB_BACK + 0.8  # measured  USB-C centre, 0.8 mm above PCB back
BTN_X = 18.90 / 2        # drawing   RST/BOOT side buttons, +-9.45 mm from centre
BTN_D = D_PCB_BACK + 1.0  # measured  button plunger centre, 1 mm above PCB back
BTN_TIP_Y = -PCB_H / 2   # measured  plunger tip is flush with the PCB edge

# --------------------------------------------------------------- case ------
CLR = 0.20               # glass-to-pocket clearance per side
WALL = 2.0
FLOOR = 2.0
REAR_CLR = 6.0           # standoffs -> inner floor. The soldered header pins end
                         # ~15.2 mm behind the glass front (estimate), leaving 0.5 mm.
                         # The camera lens drops into the back window (see below).
# Rim height above the glass front, per output file. Printed results: with the
# drawing's stack height, RIM = 1.0 left the rim 1 mm proud of the real glass,
# so RIM = 0.0 puts the glass flush with the rim.
VARIANTS = {"case": 1.0, "case_flush": 0.0}
BOSS_D = 4.8

# M2 countersunk screws (DIN 965 / ISO 7046, 90 degrees, 3.8 mm head) from the
# back, sitting flush. Countersunk length is overall, head included.
SCREW_LEN = 10.0         # M2x10
SCREW_CLR_D = 2.4
CSK_D = 4.2              # countersink diameter (head + clearance)
CSK_RECESS = 1.0         # extra counterbore depth so heads sit below the surface, clear of print sag
PCB_HOLE_ENTRY = 1.0     # estimate  how far the screw tip may pass the standoff into the PCB's M2 hole
                         #           (assumes a through-threaded standoff; the PCB is ~1.6 mm thick)

# USB-C plug opening (big enough for a typical overmold).
USB_SLOT_W, USB_SLOT_H = 12.8, 7.5

# Flexure buttons for RST/BOOT, cut into the bottom wall. Each is a vertical
# tongue anchored at the floor with a thinned hinge. A 45-degree nub on the
# inside reaches across to the button (printable without support). Print in
# PETG if you can, because it survives repeated flexing better than PLA.
FLEX_W = 4.0             # tongue width
FLEX_X_SHIFT = 0.55      # tongue centre offset outward from the button (keeps a web next to the USB slot)
FLEX_SLOT = 0.5          # cut width at the sides of the tongue
FLEX_TOP_SLOT = 1.0      # cut width above the tongue: a bridge, so it needs room to sag
FLEX_HINGE_T = 0.8       # hinge thickness (wall is WALL thick elsewhere)
FLEX_ROOT_Z = 1.0        # hinge root height: below the inner floor, with a relief groove, and above the back chamfer
FLEX_RELIEF = 0.8        # groove width cut into the floor in front of the hinge
NUB_W, NUB_H = 2.4, 2.0  # nub cross-section at the tip
NUB_GAP = 0.3            # gap between nub tip and button at rest
# Raised labels above each button. Seen from the front, RST is on the right (+x)
# and BOOT on the left (-x). The back silkscreen is mirrored.
LABELS = {1: "RST", -1: "BOOT"}
LABEL_SIZE, LABEL_RAISE = 2.6, 0.4

# Camera: OV5640 sitting on the microSD holder on the back of the PCB, lens
# facing out of the back. The lens barrel drops into the back window, which
# also locates it.
CAMERA = True
CAM_BODY = 8.5           # measured  square body
CAM_TOP_FROM_PCB_TOP = 15.0  # measured  in line with the top of the microSD holder
CAM_X = 0.0              # estimate  assumed centred left-right
CAM_Y = PCB_H / 2 - CAM_TOP_FROM_PCB_TOP - CAM_BODY / 2
CAM_HEIGHT = 10.0        # measured  PCB back -> lens tip
CAM_LENS_D = 8.0         # measured
CAM_WINDOW_CLR = 0.15     # per side, around the lens (0.4 printed loose)
CAM_WINDOW_CHAMFER = 1.0  # 45-degree flare on the outside so the case edge stays out of the field of view
# Square socket rising from the floor that grips the camera body on three sides.
# The -y side (towards the FPC connector) is left open for the flex cable.
CAM_SOCKET_CLR = 0.15     # per side, around the body
CAM_SOCKET_WALL = 1.2
CAM_SOCKET_H = 5.0        # above the inner floor
CAM_SOCKET_LEAD = 0.5     # lead-in chamfer at the socket mouth
SD_HOLDER_H = 1.8         # estimate  microSD holder height; the socket must stay clear of it
CAM_MIN_RECESS = 0.3      # lens tip must stay at least this far inside the back face

FRONT_CHAMFER = 0.8      # outer front edge; 0 = square, so the front face mounts flat
BACK_CHAMFER = 1.0       # 45-degree chamfer on the bed edge (a fillet there would overhang)
# Stress-relief chamfers (45 degrees, print without support).
FLOOR_CHAMFER = 0.8      # inside corner where the floor meets the walls
BOSS_BASE_CHAMFER = 0.6  # where the screw bosses meet the floor
BOSS_TOP_CHAMFER = 0.3   # top edge of the bosses

# ------------------------------------------------------------ derived ------
Z_STANDOFF = FLOOR + REAR_CLR
Z_GLASS = Z_STANDOFF + D_STANDOFF       # glass front face
POCKET_W, POCKET_H = GLASS_W + 2 * CLR, GLASS_H + 2 * CLR
POCKET_R = GLASS_R + CLR
OUT_W, OUT_H = POCKET_W + 2 * WALL, POCKET_H + 2 * WALL
OUT_R = POCKET_R + WALL
Y_WALL_IN, Y_WALL_OUT = -POCKET_H / 2, -OUT_H / 2
HOLES = [(sx * HOLE_DX / 2, sy * HOLE_DY / 2) for sx in (-1, 1) for sy in (-1, 1)]

SCREW_ENGAGE = SCREW_LEN - (Z_STANDOFF - CSK_RECESS)
if not 1.5 <= SCREW_ENGAGE <= STANDOFF_LEN + PCB_HOLE_ENTRY:
    lo, hi = Z_STANDOFF - CSK_RECESS + 1.5, Z_STANDOFF - CSK_RECESS + STANDOFF_LEN + PCB_HOLE_ENTRY
    raise SystemExit(f"M2x{SCREW_LEN:g} gives {SCREW_ENGAGE:.1f} mm of thread engaged; "
                     f"pick a length between {lo:g} and {hi:g} mm")


def rr_wire(w, h, r, z):
    face = cq.Sketch().rect(w, h).vertices().fillet(r)._faces.Faces()[0]
    return face.outerWire().translate(cq.Vector(0, 0, z))


def rounded_box(w, h, r, t):
    return cq.Workplane("XY").sketch().rect(w, h).vertices().fillet(r).finalize().extrude(t)


def build_case(rim):
    z_top = Z_GLASS + rim
    body = rounded_box(OUT_W, OUT_H, OUT_R, z_top)
    if FRONT_CHAMFER > 0:
        body = body.faces(">Z").edges().chamfer(FRONT_CHAMFER)
    body = body.faces("<Z").edges().chamfer(BACK_CHAMFER)

    pocket = rounded_box(POCKET_W, POCKET_H, POCKET_R, z_top).translate((0, 0, FLOOR))
    body = body.cut(pocket)

    # Lead-in chamfer on the pocket mouth.
    lead = cq.Solid.makeLoft([rr_wire(POCKET_W, POCKET_H, POCKET_R, z_top - 0.4),
                              rr_wire(POCKET_W + 0.8, POCKET_H + 0.8, POCKET_R + 0.4, z_top)])
    body = body.cut(lead)

    # Bosses that the brass standoffs seat on.
    bosses = (cq.Workplane("XY").workplane(offset=FLOOR - 0.01).pushPoints(HOLES)
              .circle(BOSS_D / 2).extrude(REAR_CLR + 0.01))
    if BOSS_TOP_CHAMFER > 0:
        bosses = bosses.faces(">Z").edges().chamfer(BOSS_TOP_CHAMFER)
    body = body.union(bosses)

    # Stress-relief chamfers: a 45-degree ring round the inside floor edge, and a
    # cone at the foot of each boss. Added before the slots, holes and grooves are cut.
    if FLOOR_CHAMFER > 0:
        c = FLOOR_CHAMFER
        band = rounded_box(POCKET_W, POCKET_H, POCKET_R, c).translate((0, 0, FLOOR - 0.01))
        inner = cq.Solid.makeLoft([rr_wire(POCKET_W - 2 * c, POCKET_H - 2 * c, POCKET_R - c, FLOOR - 0.02),
                                   rr_wire(POCKET_W, POCKET_H, POCKET_R, FLOOR + c - 0.01)])
        body = body.union(band.cut(cq.Workplane().add(inner)))
    if BOSS_BASE_CHAMFER > 0:
        for x, y in HOLES:
            cone = cq.Solid.makeCone(BOSS_D / 2 + BOSS_BASE_CHAMFER, BOSS_D / 2, BOSS_BASE_CHAMFER,
                                     pnt=cq.Vector(x, y, FLOOR - 0.01))
            body = body.union(cq.Workplane().add(cone))

    # Screw clearance + 90-degree countersink from the back. The countersink is
    # an inverted cone on the bed face; its 45-degree walls print without support.
    screws = cq.Workplane("XY").pushPoints(HOLES).circle(SCREW_CLR_D / 2).extrude(Z_STANDOFF + 1)
    body = body.cut(screws)
    csk_depth = (CSK_D - SCREW_CLR_D) / 2
    for x, y in HOLES:
        recess = cq.Solid.makeCylinder(CSK_D / 2 + 0.01, CSK_RECESS + 0.02, pnt=cq.Vector(x, y, -0.01))
        body = body.cut(cq.Workplane().add(recess))
        cone = cq.Solid.makeCone(CSK_D / 2 + 0.01, SCREW_CLR_D / 2, csk_depth + 0.01,
                                 pnt=cq.Vector(x, y, CSK_RECESS - 0.01))
        body = body.cut(cq.Workplane().add(cone))

    # Bottom wall: USB-C slot. Sketch on XZ, cut along y.
    usb = (cq.Workplane("XZ", origin=(0, Y_WALL_OUT - 1, 0))
           .center(0, Z_GLASS - USB_D)
           .sketch().rect(USB_SLOT_W, USB_SLOT_H).vertices().fillet(2.5).finalize()
           .extrude(-(WALL + 2)))
    body = body.cut(usb)

    for sx in (-1, 1):
        body = add_flexure(body, sx, z_top)

    if CAMERA:
        cam_bottom = Z_GLASS - D_PCB_BACK - CAM_HEIGHT
        if cam_bottom < CAM_MIN_RECESS:
            raise SystemExit(f"Lens would stick out of the back: increase REAR_CLR by "
                             f"{CAM_MIN_RECESS - cam_bottom:.1f} mm")
        win_r = CAM_LENS_D / 2 + CAM_WINDOW_CLR
        window = cq.Workplane("XY").workplane(offset=-1).center(CAM_X, CAM_Y) \
            .circle(win_r).extrude(Z_STANDOFF)
        flare = cq.Solid.makeCone(win_r + CAM_WINDOW_CHAMFER + 0.01, win_r - 0.01,
                                  CAM_WINDOW_CHAMFER + 0.02,
                                  pnt=cq.Vector(CAM_X, CAM_Y, -0.01))
        body = body.cut(cq.Workplane().add(flare))

        sock_top = FLOOR + CAM_SOCKET_H
        clear = (Z_GLASS - D_PCB_BACK - SD_HOLDER_H) - sock_top
        if clear < 0.5:
            raise SystemExit(f"Camera socket reaches the microSD holder: reduce CAM_SOCKET_H by {0.5 - clear:.1f} mm")
        inner = CAM_BODY + 2 * CAM_SOCKET_CLR
        outer = inner + 2 * CAM_SOCKET_WALL
        socket = (cq.Workplane("XY").workplane(offset=FLOOR - 0.01).center(CAM_X, CAM_Y)
                  .rect(outer, outer).rect(inner, inner).extrude(CAM_SOCKET_H + 0.01))
        # Open the -y side for the FPC.
        socket = socket.cut(box(CAM_X - outer, CAM_X + outer, CAM_Y - outer, CAM_Y - inner / 2 + 0.01,
                                FLOOR - 1, sock_top + 1))
        lead = cq.Solid.makeLoft([
            cq.Wire.makePolygon([cq.Vector(CAM_X + dx * inner / 2, CAM_Y + dy * inner / 2, sock_top - CAM_SOCKET_LEAD)
                                 for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], close=True),
            cq.Wire.makePolygon([cq.Vector(CAM_X + dx * (inner / 2 + CAM_SOCKET_LEAD), CAM_Y + dy * (inner / 2 + CAM_SOCKET_LEAD), sock_top + 0.01)
                                 for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], close=True)], True)
        body = body.union(socket.cut(cq.Workplane().add(lead)))
        body = body.cut(window)
        where = (f"{cam_bottom - FLOOR:.1f} mm above the inner floor" if cam_bottom >= FLOOR
                 else f"{FLOOR - cam_bottom:.1f} mm into the window, tip {cam_bottom:.1f} mm inside the back face")
        print(f"camera: centre y={CAM_Y:.2f} mm, lens {where}")

    return body


def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def add_flexure(body, sx, z_top):
    """Cut a U-slot tongue into the -y wall at x = sx*BTN_X and add its nub."""
    bz = Z_GLASS - BTN_D                      # button centre height
    top = bz + NUB_H / 2                      # tongue top = nub top (flat, prints as a top surface)
    nub_len = (BTN_TIP_Y - NUB_GAP) - Y_WALL_IN
    nub_base_z = bz - NUB_H / 2 - nub_len     # 45-degree underside meets the wall here
    hinge_top = min(nub_base_z, FLOOR + 3.0)
    if hinge_top - FLEX_ROOT_Z < 1.5:
        raise SystemExit("Flexure hinge too short: increase REAR_CLR or check BTN_D")

    cx = sx * (BTN_X + FLEX_X_SHIFT)
    x0, x1 = cx - FLEX_W / 2, cx + FLEX_W / 2
    if min(abs(x0), abs(x1)) - FLEX_SLOT - USB_SLOT_W / 2 < 0.8:
        raise SystemExit("Flexure slot too close to the USB slot")

    yo, yi = Y_WALL_OUT - 1, Y_WALL_IN + FLOOR_CHAMFER + 0.1
    # U-shaped slot: two sides + top. The tongue stays joined to the wall at the floor.
    slot = (box(x0 - FLEX_SLOT, x0, yo, yi, FLEX_ROOT_Z, top + FLEX_TOP_SLOT)
            .union(box(x1, x1 + FLEX_SLOT, yo, yi, FLEX_ROOT_Z, top + FLEX_TOP_SLOT))
            .union(box(x0 - FLEX_SLOT, x1 + FLEX_SLOT, yo, yi, top, top + FLEX_TOP_SLOT)))
    # Thin the hinge from the inside so the outer face stays flush.
    # The groove into the floor lets the hinge root sit below the inner floor,
    # which keeps the hinge long enough to bend.
    hinge = box(x0, x1, Y_WALL_IN - (WALL - FLEX_HINGE_T), Y_WALL_IN + FLEX_RELIEF,
                FLEX_ROOT_Z, hinge_top)
    body = body.cut(slot).cut(hinge)

    # Raised label on the outer wall, centred between the slot top and the front chamfer.
    label_z = (top + FLEX_TOP_SLOT + z_top - FRONT_CHAMFER) / 2
    label = (cq.Workplane("XZ", origin=(0, Y_WALL_OUT + 0.01, 0)).center(cx, label_z)
             .text(LABELS[sx], LABEL_SIZE, LABEL_RAISE + 0.01, combine=False, kind="bold",
                   halign="center", valign="center"))
    body = body.union(label)

    # Nub: profile in the YZ plane, extruded along x. 45-degree underside.
    nub = (cq.Workplane("YZ", origin=(sx * BTN_X - NUB_W / 2, 0, 0))
           .polyline([(Y_WALL_IN - 0.01, top), (Y_WALL_IN + nub_len, top),
                      (Y_WALL_IN + nub_len, top - NUB_H), (Y_WALL_IN - 0.01, nub_base_z)])
           .close().extrude(NUB_W))
    return body.union(nub)


def main():
    out = Path(__file__).parent / "out"
    out.mkdir(exist_ok=True)
    for name, rim in VARIANTS.items():
        case = build_case(rim)
        cq.exporters.export(case, str(out / f"{name}.stl"), tolerance=0.02, angularTolerance=0.1)
        cq.exporters.export(case, str(out / f"{name}.step"))
        bb = case.val().BoundingBox()
        print(f"{name} (rim {rim:g} mm): {bb.xlen:.1f} x {bb.ylen:.1f} x {bb.zlen:.1f} mm  "
              f"solids: {len(case.solids().vals())}")
    print(f"screws: 4x M2x{SCREW_LEN:g} countersunk ({SCREW_ENGAGE:.1f} mm engaged)")


if __name__ == "__main__":
    main()
