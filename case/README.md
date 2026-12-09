# Case for the Waveshare RP2350-Touch-LCD-2

Parametric CadQuery model: `uv run case/case.py` writes two variants to `case/out/`:

- `case.{stl,step}`: rim 1 mm proud of the glass (18.7 mm thick).
- `case_flush.{stl,step}`: rim flush with the glass (17.7 mm thick).

The rim heights are set in `VARIANTS` in `case.py`.

- One-piece tub, 41.5 × 63.6 mm. Print back-face-down, no supports.
- The board drops in from the front, glass up. Fix it with **4× M2×10 countersunk** screws (DIN 965 / ISO 7046)
  from the back into the board's brass standoffs.
- USB-C slot on the bottom edge, with RST and BOOT flexure buttons on either
  side. Each is a tongue cut into the wall, hinged at the floor, with a nub on
  the inside that reaches the board's side button. There are no separate parts.
  PETG flexes better than PLA. If a button feels dead or stays pressed, adjust
  `NUB_GAP` (and `BTN_TIP_Y`/`BTN_D`).
- Lens window in the back for the OV5640. The camera sits on the microSD holder,
  15 mm below the PCB's top edge, and is assumed centred left-right. It is
  10 mm tall from the PCB back, so its 8 mm lens drops 1.5 mm into the window
  (8.3 mm, which locates it) and stops 0.5 mm short of the back face. The window
  has a 45° flare on the outside. A 5 mm tall square socket grips the body on
  three sides; the side towards the USB end is open for the flex cable.
- `REAR_CLR = 6` leaves 0.5 mm between the inner floor and the soldered header pins.

Each board dimension in `case.py` is tagged with where it came from: `drawing`
(Waveshare dimension drawing), `measured` (calipers), or `estimate` (still a
guess). The remaining estimates are the camera's left-right position and the
height of the header pins.
