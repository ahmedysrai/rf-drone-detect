# rf-drone-detect

Finds the control link of a small drone in a 20 MHz wide SDR capture, with
a Wi-Fi channel on the air in the same band, and tells it apart from
Bluetooth, the other hopping emitter in the 2.4 GHz band. With a small
antenna array it also estimates the bearing, for more than one emitter at
a time.

Every capture comes from the simulator in `src/rfdrone`: a frequency
hopping control link (binary CPFSK packets on a 1 MHz grid, 2 ms dwell,
0.5 ms packet), Wi-Fi style OFDM bursts with 802.11a numbers, Bluetooth
basic rate hopping traffic, and complex Gaussian receiver noise. The link parameters are my assumptions for a
2.4 GHz FSK control radio, not a particular protocol. The code only
listens; there is nothing in it that transmits.

## How it decides

The detector looks for the brightest 39 frame x 2 bin patch of a 256-point
spectrogram (about 0.5 ms by 156 kHz, the size of one packet). Before that
it masks the cells a wideband burst raised, sub-band by sub-band, so a
Wi-Fi channel that covers only part of the capture is masked too. A
sub-band stays masked while it stays raised, so a weak burst that only
crosses the limit now and then is masked whole. Masked cells are scaled
by the level of the cells around them, not blanked, so a packet that sits
under a Wi-Fi burst keeps its margin over the Wi-Fi. A
detection then has to occupy 12 bins (940 kHz) or fewer, which a Wi-Fi
burst does not, and its energy in the patch's bins over the 256 frames
around it has to add up to 80 frames (1 ms) of the patch's level or
less, which a carrier that stays on does not. A wideband energy detector
is kept as the baseline.

A second detector does without the packet shape: a bank of 15 tile sizes
(0.13 to 2 ms, 1 to 4 bins), each with its own threshold, the same mask,
the width limit counted only within 1.25 MHz of the winning tile, and in
place of the length limit a check that the winning tile's bins go quiet
somewhere else in the capture, which a hopping link does and a carrier
does not. When the bins either side of
the winning tile sit clearly above the noise floor, the tile is measured
against them instead, so Wi-Fi too weak for the mask cannot lift it over
its threshold.
`HOW_IT_WORKS.md` explains the method, the classifier and the bearing
estimate included. `NOTES.md` has every step of the way there, with the
numbers that led to it.

## Results

Detection rate at 1 % false alarms per capture. Thresholds come from 2000
noise-only captures, each rate from 200 captures of 10 ms, seed 0. SNR is
packet power over noise power in the whole 20 MHz; the Wi-Fi level is the
burst power over the noise.

| case | energy detector | tile with mask and both limits | tile bank |
|---|---|---|---|
| link alone, -22 dB | 0.005 | 0.695 | 0.545 |
| link alone, -20 dB | 0.010 | 1.000 | 0.990 |
| link alone, -8 dB | 0.450 | 1.000 | 1.000 |
| link at -20 dB, Wi-Fi 0 dB centred | 0.800 | 0.965 | 0.935 |
| link at -20 dB, Wi-Fi 0 dB, 15 MHz off centre | 0.530 | 1.000 | 0.975 |
| Wi-Fi alone at -5 dB, centred (false alarms) | 0.795 | 0.000 | 0.020 |
| Wi-Fi alone at -10 dB, 15 MHz off centre (false alarms) | 0.015 | 0.020 | 0.025 |
| carrier alone at -20 dB (false alarms) | 0.010 | 0.000 | 0.000 |
| Bluetooth alone at -15 dB | 0.010 | 0.985 | 0.985 |
| Bluetooth alone at 10 dB | 0.995 | 0.340 | 0.445 |

![Detection rate against link SNR](figures/detection_vs_snr.png)

The figure shows the energy detector and the tile bank on the link-alone
table and the centred 0 dB Wi-Fi table from -30 to 10 dB link SNR, from
the same run as the table above.

The energy detector's high rates with Wi-Fi present are Wi-Fi, not the
link: it fires just as often with no link at all.

With Wi-Fi alone at any level from -20 to 10 dB, centred or up to 15 MHz
off centre, the masked tile's false alarm rate is 0.030 or less. With the
link present and Wi-Fi from -10 to 0 dB, centred or 15 MHz off centre,
the lowest rate is 0.965 (centred 0 dB Wi-Fi, link at -20 dB); it was
0.935 before masked cells were scaled rather than blanked (`NOTES.md`
2026-12-08). From -15 dB link SNR up it is 0.99 or more. The length limit
changes none of these. The 5 and 10 MHz off-centre runs predate the
scaling.

The tile bank gives up about 0.7 dB on this packet, the one the fixed
tile was tuned to, and up to 4 points at -20 dB link SNR with Wi-Fi
present (lowest 0.930, centred -3 dB Wi-Fi). From -15 dB up it is 1.000
in every cell, centred and 15 MHz off centre: the width limit leaves out
Wi-Fi bins far from the packet (`NOTES.md` 2026-12-07), and a packet
under a Wi-Fi burst is no longer masked with it (2026-12-08).
With Wi-Fi alone its false alarm rate is 0.025 or less at any
level from -20 to 10 dB, centred or 5, 10 or 15 MHz off centre. Before
the side check, a channel 15 MHz off centre at -10 dB gave 0.120: the
part of it inside the capture is too weak for the mask and the width
limit, and the bank's long, wide tiles added up enough of it. The side
check costs the bank about 0.2 dB on the link alone and 1 to 3.5 points
at -20 dB with Wi-Fi (`NOTES.md` 2026-12-05 and 2026-12-06).

A carrier that stays on anywhere in the link's channel span is detected
in every capture from -20 dB without the length limit, and in none with
it. Just above the detection threshold some still pass: 0.080 at -25 dB,
where 0.625 are detected without the limit. The tile bank's quiet check
also lets none through from -20 dB, but 0.225 at -27 dB, where the bank
picks up carriers the fixed tile does not see.

Bluetooth is detected as a hopping link too, which is right for a
detector but means a detection alone does not say "drone". With a packet
in every 625 us slot, both tile detectors find it in 0.97 or more of
captures at -15 and -10 dB, and about 5 dB later than the drone link at
the floor. From 0 dB
up the width limit turns some of it down (the bank passes 0.31 to 0.66
at 0 to 20 dB), only because the GFSK packet is about as wide as the
limit (`NOTES.md` 2026-12-09). Telling the two apart is the classifier's
job, below.

How far to trust these numbers:

* The 39 x 2 tile was picked by a sweep on this same link, so the detector
  knows the packet shape in advance. A bank of 15 tile sizes (0.13 to
  2 ms, 1 to 4 bins) does without that: on packets of 0.125, 0.25, 1 and
  2 ms it detects about 1 to 2 dB further down than the fixed tile, and on
  the 0.5 ms packet it loses a fraction of a dB (`experiments/tile_bank.py`,
  `NOTES.md` 2026-12-03). The 80 frame length limit comes from the same
  packet: a link with packets over about 1 ms, or one that stays on its
  channel for the whole dwell, would be rejected. The bank's quiet check
  passes every link from 0.125 to 2 ms that the bank detects
  (`NOTES.md` 2026-12-04). The bank still trails the fixed tile on the
  packet the fixed tile was tuned to.
* The quiet check leans on the simulated link never using a channel in two
  dwells running, with five dwells in a 10 ms capture.
* The drone link's packet has no Gaussian pulse shaping, so its skirts
  are wider than a real GFSK radio's. The Bluetooth packets have it.
* Bluetooth hops uniformly at random, not with the real hop selection
  kernel, and does not avoid the Wi-Fi channel the way adaptive hopping
  would.
* Wi-Fi traffic is light: 2 ms bursts with a 5 ms mean gap, one channel.
  Busier channels, more than one network and short frames are untested. A
  weak burst under 0.8 ms has to raise its sub-band further before the
  mask takes it out.
* The masked threshold equals the plain tile's (4.27 dB) because the mask
  flagged no cell in 500 noise-only test captures.

## Link or Bluetooth

Each emitter the tile bank finds is classified from three measurements on
the tile it picked. The core fraction is the share of its power within
one bin of its peak: about 0.93 for the 250 kbaud link and 0.70 for
Bluetooth's 1 MHz wide GFSK. The slot lock says how closely the bursts in
the capture start on Bluetooth's 625 us slot grid, near 1 for Bluetooth
and about 0.25 for the link. It calls an emitter Bluetooth only when both
agree, because each alone misreads some link: a 500 kbaud link is as wide
as Bluetooth, and a link whose dwell is a whole number of slots locks to
the grid. With fewer than three burst starts in the capture, the core
fraction decides alone. The third, the slot misfit, can only overrule a
Bluetooth answer: it is the share of burst pairs whose timing no
Bluetooth packet type allows, a burst longer than one slot's 366 us
followed by the next start fewer than three slots later, say. At 0.5
or more, over two pairs or more, the emitter is a link.

Share of detected captures classified right, 100 captures a row, seed 0.
The cuts were picked on the link variants marked tuned; the held-out ones
were added before the first run on 2026-12-12 and the core fraction and
slot lock cuts were not changed after it. The slot misfit was added a day
later for the 400 kbaud row, its cut set on a separate seed 1 trial, so
that row now counts as tuned. The 450 kbaud row was added on 2026-12-14
as a held-out test of the misfit. On 2026-12-16 the misfit changed to
measure each burst over the whole patch, and on 2026-12-17 to take each
burst's level from the burst itself (below); the table is the same
captures run again.

| emitter | set | -15 dB | -10 dB | 0 dB | 20 dB |
|---|---|---|---|---|---|
| link (250 kbaud, 2 ms dwell, 0.5 ms packet) | tuned | 1.00 | 1.00 | 1.00 | 1.00 |
| 6 other link variants | tuned | 0.91 to 1.00 | 0.96 to 1.00 | 1.00 | 1.00 |
| link at 400 kbaud, 1.25 ms dwell | tuned | 0.99 | 1.00 | 1.00 | 1.00 |
| 4 held-out link variants | held out | 0.88 to 1.00 | 1.00 | 1.00 | 1.00 |
| link at 450 kbaud, 2.5 ms dwell, 2 ms packet | held out | 0.95 | 1.00 | 1.00 | 1.00 |
| Bluetooth, every slot | tuned | 0.88 | 0.99 | 0.91 | 1.00 |
| Bluetooth, 60 % and 30 % of slots | held out | 0.86, 0.92 | 1.00, 0.97 | 0.97, 1.00 | 1.00, 1.00 |

The 400 kbaud link with a 1.25 ms (2 slot) dwell was picked to break the
first two measurements and did: it is as wide as Bluetooth and starts on
the slot grid, so both say Bluetooth (0.49 right at -15 dB and 0.11 at
0 dB before the slot misfit). Its 0.5 ms packets every two slots fit no
Bluetooth packet, which is what the misfit catches. The 450 kbaud link
breaks the first two in the same way, with 2 ms packets every four
slots. The misfit first measured each burst in one bin of a tile
narrower than the emitter, where the 2 ms packets read in pieces short
enough to fit a 3-slot packet, and caught it in only 0.43 and 0.66 at
-15 and -10 dB. Summing the power over every bin the burst covers raised
that to 0.51 and 0.99. At -15 dB the packets still broke up, as noise
dips in the summed power crossed the level. Smoothing over 16 frames
(205 us) rather than 8 joins them, but read 366 us packets as too long
for one slot while the level was half the tile's mean, which sits well
under the packet's own power when the packet fills only part of the
tile. With the level taken as half the median along the burst, 16
frames and a 6 frame edge allowance, the 450 kbaud link is right in
0.95 at -15 dB. That row was looked at for both changes, so it no
longer tests the misfit on unseen data. A link as wide as Bluetooth whose packets
and gaps happen to fit a Bluetooth packet type, 0.3 ms every slot for
instance, would still be called Bluetooth. The other misreads are at -15 dB, where
only one measurement has a say (two starts with a 4 or 5 ms dwell, or a
dwell on the slot grid) and the core fraction spreads across the cut.
Bluetooth's 0 and 20 dB columns rest on few captures (18 to 65), as the
width limit turns most of it down there. Noise-only false detections, 5
in 100, are classified either way; the classifier has no "nothing" answer
of its own. Moving the 400 kbaud row reordered the random draws, so the
rows after the tuned links are new captures compared with the 2026-12-13
table. Full tables in `NOTES.md` 2026-12-12 to 2026-12-17.

## Bearing

`src/rfdrone/array.py` puts the emitter on a uniform linear array,
elements half a wavelength apart at 2441 MHz, each with its own receiver
noise. The array is simulated as ideal: no coupling between elements and
no gain or phase mismatch between receiver channels. The baseline
estimate is a phase interferometer, the phase step between neighbouring
elements summed over every pair and every sample. Each inner element's
noise cancels between its two pairs, so four elements have about a third
of the error of two at high SNR.

RMS bearing error in degrees for the drone link from bearings within
+/-60 deg, 200 captures a row, seed 0. SNR is packet power over noise in
the whole 20 MHz, per element. "Packets only" keeps the samples the
generator says hold a packet, so it shows what gating on a perfect
detection would give. "Strong cells" is what the receiver can do on its
own: `cell_snapshots` runs every element through the same STFT and keeps
the cells where the power, summed over the elements and averaged over
205 us, is 3 dB above the median, and the phase step is taken over
those cells only. Its frames overlap by three quarters, so every sample
of the packet counts the same. "MUSIC" runs `music_bearings` with one
source on the same cells.

| elements | samples | -20 dB | -15 dB | -10 dB | 0 dB | 10 dB |
|---|---|---|---|---|---|---|
| 2 | whole capture | 25.7 | 4.84 | 1.68 | 0.17 | 0.04 |
| 2 | packets only | 10.4 | 2.37 | 0.89 | 0.12 | 0.04 |
| 2 | strong cells | 1.51 | 0.64 | 0.36 | 0.10 | 0.04 |
| 4 | whole capture | 15.4 | 2.76 | 0.96 | 0.09 | 0.01 |
| 4 | packets only | 4.26 | 1.38 | 0.45 | 0.05 | 0.01 |
| 2 | MUSIC on strong cells | 1.51 | 0.64 | 0.36 | 0.10 | 0.04 |
| 4 | strong cells | 0.62 | 0.25 | 0.12 | 0.03 | 0.01 |
| 4 | MUSIC on strong cells | 0.47 | 0.20 | 0.12 | 0.03 | 0.01 |

![RMS bearing error against SNR](figures/bearing_error_vs_snr.png)

On the whole capture every sample carries the noise of all 20 MHz while
the packet fills about 1 % of it. The strong cells leave most of that
noise out, so at -20 dB four elements read the bearing to under a degree
instead of 15. All three still break down between -25 and -20 dB, where
the packet also drops below the tile detector's floor. At high SNR the
cells match the whole capture rather than beat it, since there the error
comes from the noise in the packet's own bins (`NOTES.md` 2026-12-19
and 2026-12-20).

With two elements MUSIC and the interferometer give the same bearing:
the principal eigenvector's phase step is the angle of the one cross
term the interferometer uses. With four, MUSIC is a little better from
-20 to -15 dB, where the interferometer's noise x noise terms grow, and
level above. It cannot move the breakdown, which comes from the cells
being noise. What MUSIC adds is two emitters at once: each gets its own
peak, where the phase step reads a mix of the two (`NOTES.md`
2026-12-21).

`experiments/two_emitters.py` measures that with four elements: the drone
link and a second emitter, both on the same strong cells. The numbers
are the share of captures where a bearing comes back within 2 deg of
both, MUSIC told to look for two sources, 100 captures a cell, seed 0.

| second emitter | link SNR | its SNR | 5 deg apart | 10 deg | 20 deg | 40 deg |
|---|---|---|---|---|---|---|
| another link | -15 dB | -15 dB | 0.05 | 0.67 | 1.00 | 1.00 |
| another link | -10 dB | -10 dB | 0.20 | 0.96 | 1.00 | 1.00 |
| another link | 0 dB | 0 dB | 0.90 | 1.00 | 1.00 | 1.00 |
| another link | -10 dB | 0 dB | 0.36 | 0.99 | 1.00 | 1.00 |
| Bluetooth | -15 dB | -15 dB | 0.01 | 0.39 | 0.92 | 1.00 |
| Bluetooth | -10 dB | -10 dB | 0.06 | 0.82 | 0.99 | 1.00 |
| Bluetooth | 0 dB | 0 dB | 0.90 | 1.00 | 1.00 | 1.00 |
| Bluetooth | -10 dB | 0 dB | 0.32 | 0.94 | 1.00 | 1.00 |

The interferometer finds the drone link in none of the captures with a
second link, at any of these separations. Told one source when there are
two, MUSIC mostly finds neither or only the stronger one. Told one too
many, it returns an extra bearing where there is no emitter, in every
capture with the link alone (`NOTES.md` 2026-12-22).

So the receiver counts them first. `count_sources` picks the number from
the eigenvalues of the array covariance with the minimum description
length criterion, counting overlapped cells as a quarter of a snapshot
each. It is right in every capture with the link alone at -15, -10 and
0 dB, and in every capture of the table above except these cells:

| second emitter | link SNR | its SNR | apart | counted right |
|---|---|---|---|---|
| another link | -15 dB | -15 dB | 5 deg | 0.21 |
| another link | -10 dB | -10 dB | 5 deg | 0.94 |
| Bluetooth | -15 dB | -15 dB | 5 deg | 0.01 |
| Bluetooth | -15 dB | -15 dB | 10 deg | 0.83 |
| Bluetooth | -10 dB | -10 dB | 5 deg | 0.67 |

With the counted number in place of the true one, no cell of the table
above drops by more than 0.02. A close pair counted as one comes back as
a single bearing with nothing to mark it as a mix. Four elements can
count and place three emitters at most (`NOTES.md` 2026-12-23).

## Run it

```sh
pip install -e .[dev]
pytest                                    # 162 tests, about 30 s
python experiments/detection_curves.py --jobs 4  # all centred tables, about 20 min on 4 cores
python experiments/detection_curves.py --jobs 4 --wifi-fc-mhz 15 --wifi-db -10 -6 0
python experiments/tile_bank.py           # fixed tile against the bank, about 30 min
python experiments/link_features.py       # spread of the classifier's measurements
python experiments/classify_links.py      # classifier table, about 17 min
python experiments/bearing_error.py       # bearing error table, about 10 min
python experiments/two_emitters.py --jobs 4  # two emitters at once, about 5 min on 4 cores
```

To redraw the figures, install the plot extra and add `--plot`:

```sh
pip install -e .[dev,plot]
python experiments/detection_curves.py --jobs 4 --plot figures/detection_vs_snr.png
python experiments/bearing_error.py --plot figures/bearing_error_vs_snr.png
```

The second experiment line gives the off-centre rows, in about 15 min.

## Layout

```
src/rfdrone/links.py     hopping control link, OFDM burst and Bluetooth generators
src/rfdrone/noise.py     receiver noise
src/rfdrone/spectro.py   spectrogram and complex STFT
src/rfdrone/detect.py    energy and tile detectors, tile bank, Wi-Fi mask, width, length,
                         quiet level and side check
src/rfdrone/features.py  core fraction, slot lock and slot misfit of a detected emitter
src/rfdrone/classify.py  link or Bluetooth from those three
src/rfdrone/array.py     uniform linear array snapshots, strong STFT cells, the
                         phase interferometer, source count and MUSIC
experiments/             detection_curves.py prints the detection tables;
                         tile_bank.py the fixed tile against the bank;
                         link_features.py and classify_links.py the classifier's;
                         bearing_error.py the bearing table;
                         two_emitters.py the one with a second emitter
figures/                 detection_vs_snr.png and bearing_error_vs_snr.png, drawn by
                         detection_curves.py and bearing_error.py with --plot
HOW_IT_WORKS.md          the method step by step, what the simulator assumes, limits
NOTES.md                 dated log of what was tried, including what failed
```

MIT licence.
