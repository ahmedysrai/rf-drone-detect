# Notes

## 2026-11-19

First end to end run: FHSS control link (17 channels on a 1 MHz grid, 0.5 ms
packet every 2 ms dwell, 2-FSK at 250 kbaud with +/-50 kHz deviation, all
assumed) in a 20 MHz wide, 10 ms capture. Detector is the crudest one: total
energy per 256-sample frame, peak over median, threshold at the 99th
percentile of 400 noise-only captures (1.57 dB). 200 trials per SNR, seed 0.
(`python experiments/energy_baseline.py`)

    snr_db  p_detect
       -20  0.005
       -15  0.020
       -10  0.065
        -8  0.315
        -6  0.970
        -4  1.000
         0  1.000

SNR here is over the whole 20 MHz. The packet's main lobe is about 600 kHz
(2 x deviation + 2 x symbol rate), so in its own band it is roughly 15 dB
better off: at -8 dB wideband the packet sits about 7 dB above the noise in
its own bins and the detector still misses two thirds of captures. Summing
all 256 bins throws that away. Next step is a per-bin statistic on the
spectrogram so the noise outside the hop channel stops counting.

The 1 % false alarm figure rests on 4 exceedances out of 400, so it is
rough. Worth more noise trials once the detector is fast enough.

## 2026-11-20

Per-bin detector: average the spectrogram over a sliding tile of n_frames x
n_bins cells and take the peak over the median cell (`tile_statistic`).
Thresholds now from 2000 noise-only captures (about 20 exceedances at 1 %),
which moved the energy threshold from 1.57 to 1.52 dB. Same link and seed
as yesterday, 200 trials per SNR, SNR still over the full 20 MHz.

Tile size sweep, all 39 frames (one 0.5 ms packet) unless stated:

    tile    thr_db  p_det -22 dB  p_det -20 dB
    8x8     4.93    -             0.100
    78x8    2.70    -             0.515
    39x16   2.73    -             0.380
    39x8    3.17    -             0.755
    20x4    4.56    0.165         0.775
    39x4    3.72    0.350         0.970
    39x3    3.95    0.545         1.000
    39x2    4.27    0.695         1.000

(the first four came from a run before -22 and -18 dB were in the SNR list)

Narrower is better, which contradicts yesterday's guess of a 600 kHz main
lobe. Measured on a clean packet: the two strongest 78 kHz bins hold 72 % of
the power, three hold 94 %, five 99.6 %. With +/-50 kHz deviation the two
tones are only 1.3 bins apart, so the packet is about 2 to 3 bins wide, not 8.
Matching the tile length to the packet also matters: 8 frames is far worse
than 39, and 78 frames dilutes it again.

Kept 39x2 as the default (`python experiments/detection_curves.py`):

    snr_db  energy    tile
       -25   0.025   0.055
       -22   0.005   0.695
       -20   0.010   1.000
       -15   0.030   1.000
       -10   0.085   1.000
        -8   0.450   1.000
        -6   1.000   1.000

About 14 dB better than the wideband detector at the point where each first
reaches 0.97+ (-20 vs -6 dB). The tile is tuned to this exact packet, so the
number is optimistic for a link whose packet length and deviation are not
known in advance. A bank of tile sizes with the threshold set on the max over
the bank is the obvious next step once there is a second link type to test.

## 2026-11-21

Wi-Fi interferer: `ofdm_bursts` with the 802.11a 20 MHz numbers (64-point
FFT, 52 used subcarriers, 0.8 us CP) on the capture centre, so it covers
16.6 of the 20 MHz. Bursts of 2 ms (a 1500 byte frame at 6 Mbit/s) with
exponential gaps, mean 5 ms; both assumed. No drone link in these
captures, same thresholds as the link table, 200 trials per SNR, seed 0
(`python experiments/detection_curves.py`, second table):

    snr_db  energy    tile
       -20   0.000   0.010
       -15   0.020   0.010
       -10   0.055   0.055
        -5   0.760   0.830
         0   0.800   0.870
        10   0.790   0.880

From -5 dB up both detectors alarm on Wi-Fi alone. The ceiling is set by the
traffic model: with a 5 ms mean gap, e^-2 = 13.5 % of 10 ms captures hold no
burst, so the tile detector fires on nearly every capture that has one. Not
sure yet why the energy detector sits a few points lower; 200 trials gives
about +/-0.03, so it may be noise. Either way, energy above the floor says
nothing about what made it. A Wi-Fi burst is 2 ms long and 212 bins wide,
the control packet 0.5 ms and 2 to 3 bins, so the shape of the occupied
region should separate them. That is the next thing to measure.

## 2026-11-22

Shape feature, first part: occupied bandwidth of the region the tile detector
found (`occupied_bins`). Average the spectrogram over the 39 frames of the
peak tile, then count bins more than 3 noise sigma above the floor (median
cell / ln 2) and within 20 dB of the strongest bin.

Trial run on seed 1, 10 captures each: noise alone 2 to 4 bins (the peak
tile itself), control packet 2 to 9 from -22 to 0 dB, Wi-Fi 18 to 46 at
-5 dB and 115 to 221 from 0 dB up. Without the 20 dB limit the packet grew
to 15-25 bins at +20 dB and 26-63 at +30 dB, because the CPFSK skirts (no
pulse shaping) rise above the floor; with it the packet stays at 5-6 bins
at any SNR. Picked 12 bins (940 kHz) as the cut between the two. Wi-Fi at
-10 dB already measures 2 to 9, so the cut only helps once Wi-Fi is strong
enough to be seen at all.

Seed 0, 200 trials, same thresholds as before. "narrow" is tile detector
fired and occupied_bins <= 12 (`python experiments/detection_curves.py`).
Link alone: narrow is identical to tile at every SNR from -30 to +20 dB
(1.000 from -20 dB). Wi-Fi alone:

    snr_db  energy    tile  narrow
       -10   0.065   0.080   0.080
        -5   0.805   0.840   0.000
         0   0.805   0.850   0.005
        10   0.790   0.885   0.000

Link and Wi-Fi in the same capture, Wi-Fi at 0 dB:

    snr_db  energy    tile  narrow
       -20   0.810   1.000   0.170
       -10   0.840   1.000   0.400
         0   1.000   1.000   0.580
        10   1.000   1.000   1.000

So the width test removes the Wi-Fi false alarms and costs nothing on a
clean link, but it throws the link away whenever a Wi-Fi burst is on during
the packet's frames: the count is over the whole band, so the Wi-Fi bins
add to the packet's. At +10 dB the packet is more than 20 dB above the
Wi-Fi bins and they drop out. Measuring width only over the bins connected
to the peak, or masking wideband frames first, should fix most of this.
The Wi-Fi-only numbers moved by a point or two from 11-21 because two more
link SNRs now run first and shift the random stream.

## 2026-11-23

Looked at why the width gate loses the link when Wi-Fi is on. Seed 1, 40
mixed captures each (Wi-Fi at 0 dB): the peak tile lands on the packet in
65 % of captures at -20 dB and in all of them at -10 and 0 dB, but a Wi-Fi
burst overlaps the tile's frames in 73 % at -10 dB and 40 % at 0 dB. So the
gate fails mostly because the packet and a burst are on at the same time,
not because the tile picks the Wi-Fi burst. The link channels (-8 to +8 MHz)
all sit inside the +/-8.1 MHz Wi-Fi band, so counting only bins connected to
the peak should not help much, and it did not: 0.60 / 0.77 / 0.83 of
captures under 12 connected bins at -20 / -10 / 0 dB, before the detection
threshold is applied.

Masking wideband frames instead (`detect.wideband_frames`). A Wi-Fi burst
raises the median bin of the frames it covers; the packet's few bins do not.
On seed 1 the per-frame median over the capture median had sd 0.11 on noise
alone, and over burst frames it averaged 1.02 / 1.08 / 1.21 / 1.61 at Wi-Fi
-15 / -10 / -5 / 0 dB. Single frames are too noisy to call, so the median is
averaged over 8 frames and a frame is flagged above median + 4 x 1.4826 MAD.
Flagged frames are set to the median of the frames left, and the floor for
both the tile statistic and the bandwidth count comes from those frames too.
Taking the floor from the whole spectrogram, as before, left mixed detection
at 0.62 at -20 dB in a 100-trial prototype; the masked floor gave 0.88.
Averaging over 16 frames, or widening the mask by 4 or 8 frames each side,
moved nothing by more than 0.01, so it stays at 8 and no widening.

Seed 0, 200 trials, `python experiments/detection_curves.py`. "masked" has its
own noise-only threshold, which came out the same as the tile's (4.27 dB):
on noise alone the mask almost never fires. Link alone: masked is the same as
tile at every SNR. Wi-Fi alone:

    snr_db  energy    tile  narrow  masked
       -10   0.065   0.080   0.080   0.080
        -5   0.805   0.840   0.000   0.020
         0   0.805   0.850   0.005   0.010
        10   0.790   0.885   0.000   0.015

Link with 0 dB Wi-Fi:

    snr_db  energy    tile  narrow  masked
       -20   0.810   1.000   0.170   0.955
       -15   0.750   1.000   0.315   0.925
       -10   0.840   1.000   0.400   0.885
        -5   1.000   1.000   0.530   0.930
         0   1.000   1.000   0.580   0.955
        10   1.000   1.000   1.000   1.000

The masked false alarms on Wi-Fi alone sit at about the 1 % the threshold
was set for: once the burst frames are gone the rest is noise. The narrow
column was below that only because the burst inflated the width of noise
peaks too. The 5 to 12 % still missed with Wi-Fi on is not explained yet.
Two guesses to check: every packet in the capture fell under a burst (5
packets in 10 ms, bursts on about 29 % of the time), or the 8-frame average
leaves burst edges unflagged and those frames win the tile. Wi-Fi weaker
than about -10 dB is not flagged, but at that level it did not upset the
gate either. Columns energy, tile and narrow match 11-22 exactly, since the
mask draws nothing from the random stream.

## 2026-11-24

The 5 to 12 % of links still missed with 0 dB Wi-Fi on (11-23) were neither
of the two guesses. In every miss at -20, -10 and 0 dB (seed 0, 200 trials
each) at least one packet sat in unflagged frames, so packets hidden under
bursts were not it. In 41 of the 45 misses the mask had flagged no frame
at all, while Wi-Fi covered 375 to 584 of the 781 frames. With bursts on for
more than about half the capture the median frame is a Wi-Fi frame, the
threshold rises with it, and occupied_bins then counts the Wi-Fi bins (60 to
142) and the width gate rejects the capture. 2000 draws of the Wi-Fi model
gave more than half the capture busy in 8 % of them, which is about the miss
rate. Of the other 4, all at -20 dB, one had only 246 of 361 burst frames
flagged and failed the width gate, and 3 had the bursts masked and a tile
statistic of 3.8 to 4.3 dB, just under the 4.27 dB threshold: plain misses.

Changed wideband_frames to compare each frame with the 10th percentile of
the 8-frame averages instead of the median and MAD, flagging above 1.3 x
that. On 500 noise-only captures (seed 1) the largest ratio of average to
10th percentile was 1.24 (median 1.18), and 1.25 with a -10 dB link added,
so 1.3 leaves a little room. On 500 more (seed 2) no frame was flagged.
This needs 10 % of the frames to be quiet, which every draw of this Wi-Fi
model had.

`python experiments/detection_curves.py`, seed 0. Link alone and Wi-Fi alone
are the same as 11-23 in every column, masked included. Link with 0 dB
Wi-Fi:

    snr_db  energy    tile  narrow  masked
       -20   0.810   1.000   0.170   0.990
       -15   0.750   1.000   0.315   1.000
       -10   0.840   1.000   0.400   1.000
        -5   1.000   1.000   0.530   1.000
         0   1.000   1.000   0.580   1.000
        10   1.000   1.000   1.000   1.000

The rise of 1.3 is about 1.1 dB above the quiet frames, so Wi-Fi weaker
than about -6 dB over 20 MHz (52 of 64 subcarriers lifting each bin by 0.3)
is still not flagged; at -10 dB it did not upset
the width gate in the 11-23 tables, but the range in between is untested.

## 2026-11-25

Ran the mixed table with weaker Wi-Fi, the range left open on 11-24.
detection_curves.py now takes --wifi-db and prints one link plus Wi-Fi table
per level; the default is -10, -8, -6, -3 and 0 dB (burst power over the
noise). The link-only and Wi-Fi-only tables come first and are drawn the
same way as before, so they match 11-24. The 0 dB mixed table now comes after
four others, so its draws differ: 0.980 at -20 dB where 11-24 had 0.990.

Masked column, seed 0, 200 trials per cell:

    snr_db  -10 dB  -8 dB  -6 dB  -3 dB   0 dB
       -20   0.990  0.935  0.975  0.995  0.980
       -15   0.980  0.935  0.995  1.000  1.000
       -10   0.980  0.955  1.000  1.000  1.000
        -5   0.990  0.980  1.000  1.000  1.000
         0   0.980  0.965  1.000  1.000  1.000
        10   1.000  1.000  1.000  1.000  1.000

The dip is at -8 dB and does not depend on the link SNR, which points at the
width gate rather than the tile statistic. Flagged fraction of the Wi-Fi
frames on 40 captures of Wi-Fi alone (seed 5): 0.00 at -10 dB, 0.03 at -8,
0.52 at -6, 0.88 at -5, 0.99 at -3. Then 300 captures of the link at -20 dB
with -8 dB Wi-Fi (seed 3, threshold 4.33 dB from 600 noise captures): 25
misses, every one with the tile statistic above threshold (4.65 to 6.34 dB)
and 13 to 19 occupied bins against the limit of 12. The mask had flagged 0 to
20 of the 157 to 375 Wi-Fi frames. So the burst is not masked and lifts each
of its bins by about 0.2 of the noise (0.16 x 64 / 52). Against the floor of
the whole capture, which is mostly quiet frames, enough of those bins reach
the 3 sigma line in a 39-frame average to push the count past 12. At -10 dB
the lift is too small to matter often, and from -6 dB the mask takes the
frames out.

Fix: occupied_bins gains local_floor, which takes the floor from the median
bin of the peak tile's spectrum instead of the median cell of the capture.
An unmasked burst in the tile's frames then raises the floor along with its
own bins. The masked column uses it; narrow keeps the capture floor, since
there a Wi-Fi burst filling the tile would set the floor itself and slip
through the gate. On 10 captures of a 1.3 MHz tone under a -10 dB burst (the
new test) the count was 6 to 15 with the capture floor and 3 to 10 with the
local one.

Rerun, `python experiments/detection_curves.py`, seed 0. Link alone and
Wi-Fi alone are unchanged in every column, masked included (Wi-Fi alone
0.010 to 0.020 from -5 dB up). Masked column with Wi-Fi:

    snr_db  -10 dB  -8 dB  -6 dB  -3 dB   0 dB
       -20   0.995  1.000  0.980  0.995  0.980
       -15   1.000  1.000  1.000  1.000  1.000
       -10   1.000  1.000  1.000  1.000  1.000
        -5   1.000  1.000  1.000  0.995  1.000
         0   0.995  1.000  1.000  1.000  1.000
        10   1.000  1.000  1.000  1.000  1.000

The few misses left are at -20 dB or single captures. Not looked at yet:
Wi-Fi on another channel so the bursts cover only part of the band, and
traffic heavier than one burst per 7 ms on average.

## 2026-11-26

Moved the Wi-Fi channel off the capture centre, which every table so far
left out. A 20 MHz capture tuned for the drone link will often sit between
Wi-Fi channels and see only part of one. ofdm_bursts now drops the
subcarriers that fall at or beyond fs / 2 instead of refusing such an fc,
and detection_curves.py takes --wifi-fc-mhz. The Wi-Fi level is still the
power of the whole channel, so at 5 / 10 / 15 MHz the capture holds 41 / 26
/ 10 of the 52 subcarriers, at the same power per subcarrier as before.

`python experiments/detection_curves.py --wifi-fc-mhz F --wifi-db -10 -6 0`,
seed 0, 200 trials per cell. Link alone is the same as 11-25 (the Wi-Fi
model draws nothing there). Masked column, Wi-Fi alone (all false alarms);
the centred run of 11-25 had 0.010 to 0.020 from -5 dB up:

    snr_db   5 MHz  10 MHz  15 MHz
       -10   0.075   0.095   0.040
        -5   0.335   0.345   0.490
         0   0.005   0.005   0.000
        10   0.020   0.010   0.000

Masked column, link with Wi-Fi (centred, 11-25: 0.980 to 1.000):

             -6 dB Wi-Fi             0 dB Wi-Fi
    snr_db   5 MHz 10 MHz 15 MHz    5 MHz 10 MHz 15 MHz
       -20   1.000  0.920  0.965    0.990  0.990  0.175
       -15   0.995  0.915  0.955    1.000  1.000  0.680
       -10   0.990  0.895  0.965    1.000  1.000  0.760
        -5   1.000  0.850  0.910    1.000  1.000  0.735
         0   0.990  0.920  0.920    1.000  1.000  0.775
        10   1.000  1.000  1.000    1.000  1.000  1.000

With -10 dB Wi-Fi every offset stays at 0.990 or above. So the mask breaks
in two ways once the channel covers less of the band. To see why, 40
captures per case on seed 5 (scratch script, not committed), with the
fraction of Wi-Fi frames that wideband_frames flagged and the occupied bin
count of the masked column:

    case                          flagged  bins (median, range)  masked hit
    Wi-Fi -5 dB alone, 0 MHz        0.84   3  (1-5)              0.03
    Wi-Fi -5 dB alone, 5 MHz        0.41   5  (2-10)             0.28
    Wi-Fi -5 dB alone, 10 MHz       0.01   13 (2-21)             0.23
    Wi-Fi -5 dB alone, 15 MHz       0.00   10 (2-19)             0.50
    link -20, Wi-Fi 0 dB, 10 MHz    0.97   3  (2-7)              1.00
    link -20, Wi-Fi 0 dB, 15 MHz    0.00   39 (2-43)             0.17

wideband_frames looks at the median bin of each frame, which rises less
the less of the band a burst covers. At 10 MHz the channel fills 2 to 10
MHz, 40 % of the bins: a 0 dB burst still pushes the median up into the
top of the noise bins, a -5 dB one does not. At 15 MHz (16 % of the bins)
nothing is flagged at either level. An unflagged burst then fails in one of
two ways. At -5 dB its bins sit about 0.4 of the noise above the floor,
under the 3 sigma line of a 39-frame average (0.48), so the width gate
counts only a few of them, while the tile statistic over that block
passes the threshold: a false alarm. At 0 dB the 40-bin block of a 15 MHz
channel is counted in full and the width gate throws out the link.

Next: flag wideband energy per sub-band and frame rather than per frame,
so a channel that covers part of the band is still masked where it is.

## 2026-11-27

Replaced wideband_frames with wideband_cells, which flags sub-bands
instead of whole frames. It took three tries, all measured with the same
four runs (`python experiments/detection_curves.py`, and with
`--wifi-fc-mhz F --wifi-db -10 -6 0` for F = 5, 10, 15), seed 0, 200
trials per cell.

First a scratch study of what a sub-band can see. Per-frame median of 32
bins, then an 8-frame average, spreads far more than the whole-band median:
noise-only maxima of the rise ratio over 200 captures were 1.90 (32 bins,
8 frames), 1.58 (32, 16) and 1.38 (32, 32), against 1.24 for the old
whole-band form. A
-5 dB burst only lifts a sub-band to about 1.2 to 1.45, so it sits at the
noise limit for any 32-bin version. 0 dB lifts it to about 2.

The first try (median of 32 bins, 32-frame average) also flagged the
drone link itself: at 10 dB wideband SNR its own sub-band rose to 1.8
(median of 20 captures), 15 at 30 dB and 135 at 40 dB. The packet has no
pulse shaping, and the 32-frame average of its sub-band at 40 dB runs from 60 dB at the peak to
still 10 dB over the noise 30 bins away. The old frame mask did not have
this problem (masked column 1.00 at 20, 30 and 40 dB in a 100-capture
check with the old code), since 30 skirt bins hardly move a 256-bin
median. Two changes for that: the level is now the lower quartile of the
bins after averaging over 32 frames (noise-only max 1.42 on 500 captures,
seed 1), and inside a flagged sub-band only cells within 15 dB of the
flagged level are masked, so a packet that stands out of its own skirts
stays. The link-only table now goes up to 40 dB to keep this checked.

That version (32-bin sub-bands only, cap from the cell's own sub-band,
flags grown 16 frames and one sub-band each way) fixed the link with
off-centre Wi-Fi but gave two new false alarm cases, masked column, Wi-Fi
alone:

    snr_db   centred  5 MHz  10 MHz  15 MHz
        -5    0.075   0.065   0.070   0.180
        10    0.400   0.740   0.715   0.745

At -5 dB the 32-bin sub-bands miss what the old whole-band median caught
(0.84 of frames flagged on 11-26). At +10 dB the sub-band at the channel
edge holds a few strong Wi-Fi bins but a lower quartile at the noise, so
its own cap let them through. Fixes: flag at widths 32, 64, 128 and 256
bins, each with its own rise above the noise-only maximum on 500 captures
of seed 1 (1.42, 1.26, 1.18, 1.12, so rises 1.45, 1.28, 1.2, 1.13; on
seed 2 the maxima were 1.40, 1.26, 1.18, 1.13 and no capture of 500 had a
flagged cell), and take the cap from the highest flagged level nearby.

That left 15 MHz, Wi-Fi alone at +10 dB, at 0.49. All six false alarms I
looked at (seed 7) had the peak tile in bins 0 and 1: the channel ends
just under +fs/2 and its leakage wraps round to -fs/2, since the DFT is
circular. The flags now grow round the band edge as well.

Final run, masked column. Link alone 1.000 from -20 to 40 dB at every
offset (the extra rows make later tables draw differently from 11-26).
Wi-Fi alone:

    snr_db   centred  5 MHz  10 MHz  15 MHz
       -20    0.025   0.015   0.010   0.025
       -15    0.010   0.015   0.020   0.030
       -10    0.015   0.030   0.040   0.020
        -5    0.000   0.005   0.020   0.140
         0    0.020   0.010   0.000   0.025
        10    0.010   0.000   0.005   0.010

On 11-26 the -5 dB row was 0.020 / 0.335 / 0.345 / 0.490. Link with
Wi-Fi, lowest value over link SNR -20 to 10 dB (always at -20 dB or
-15 dB):

    Wi-Fi    centred  5 MHz  10 MHz  15 MHz
    -10 dB    0.980   0.995   1.000   1.000
     -6 dB    0.975   0.975   0.975   0.980
      0 dB    0.955   0.970   0.965   0.990

On 11-26 the 15 MHz, 0 dB case was 0.175 at -20 dB and 0.68 to 0.78 up to
0 dB. Centred it is a little lower than 11-25 at -20 dB (0.945 to 0.980
against 0.980 to 1.000), likely because more of the band is masked round
each burst now, but the draws also differ, so not settled.

Still open: a -5 dB channel 15 MHz off centre (0.140). Its 45 bins fill
one 32-bin sub-band at a rise of about 1.25, under the 1.45 that noise
needs. Per-run time for the full centred script went from about 11 to
about 15 minutes.

## 2026-12-01

The open case from 11-27, Wi-Fi alone at -5 dB 15 MHz off centre (0.140
false alarms, masked column). The explanation written then was wrong. In
44 false alarms out of 300 captures (seed 5) the top 32-bin sub-band did
cross the 1.45 rise, 1.45 to 1.69 at its peak, but the mask covered only
12 % to 97 % of the burst's cells, and the peak tile sat in the part it
left. Inside a burst the rise of that sub-band has a median of 1.42 (10 %
of frames under 1.31), so it goes over 1.45 in patches.

Noise alone, 100 captures: the 99th percentile of the rise is 1.21, 1.15,
1.11 and 1.08 for 32, 64, 128 and 256-bin sub-bands. Half of each rise
(1.225, 1.14, 1.1, 1.065) sits about there. So the flag now holds through
a run of frames above half the rise when the run crosses the full rise
somewhere. That took the 300 captures from 44 false alarms to 17.

Of those 17, 4 were ordinary noise false alarms away from the channel and
the rest were bursts that never crossed 1.45 or that dipped to about 1.17
mid-burst. A run above half the rise that is long enough is also flagged
now: in noise those runs were 39 frames at the longest (1000 captures,
seeds 1 and 2) against 88 frames or more in 99 % of -5 dB bursts at
15 MHz. Cut at 64 frames. 10 of 300 left.

Full run, masked column, Wi-Fi alone (seed 0, 200 per cell):

    snr_db   centred  5 MHz  10 MHz  15 MHz
       -20    0.025   0.015   0.010   0.025
       -15    0.010   0.015   0.020   0.030
       -10    0.015   0.010   0.025   0.020
        -5    0.000   0.005   0.020   0.020
         0    0.020   0.015   0.000   0.025
        10    0.010   0.000   0.005   0.010

The 15 MHz -5 dB cell went from 0.140 to 0.020; nothing in the table is
over 0.030 now. The noise-only threshold did not move (4.27 dB) and the
link-alone table is the same as 11-27, 1.000 from -20 dB.

The cost is at -20 dB link SNR with Wi-Fi on. Lowest masked value over
link SNR, always at -20 dB:

    Wi-Fi    centred  5 MHz  10 MHz  15 MHz
    -10 dB    0.945   0.990   1.000   1.000
     -6 dB    0.975   0.960   0.965   0.975
      0 dB    0.955   0.965   0.965   0.995

Centred -8 and -3 dB Wi-Fi both give 0.935. The random draws are the same
as on 11-27 (the mask uses no random numbers), so the drop at centred
-10 dB from 0.980 to 0.945 is 7 more captures out of 200 where the longer
flags covered the packet. From -15 dB link SNR up every masked value is
0.99 or more. Bursts shorter than 64 frames (0.8 ms) still need the full
rise; the Wi-Fi model only makes 2 ms bursts, so that is untested.

## 2026-12-02

Packet length as a second shape feature (`detect.burst_frames`): the
excess power in the peak tile's two bins, summed over 256 frames centred
on the tile, over the tile's own excess per frame. A summed power rather
than counting frames over a threshold, because at -20 dB the packet is
about 0 dB over the noise in each cell.

Trial run on seed 1, masked detector, 150 captures each. Link alone:
median 39 frames at every SNR (the packet is 39.06), 99th percentile 62
at -20 dB, 46 at -15 dB, 41 from -10 dB. Link at -20 dB with 0 dB Wi-Fi:
79 at most. Nothing longer.

What it is for: a carrier that stays on. The width gate passes it (it
is narrow) and the Wi-Fi mask leaves it (same reason), so every other
column detects it from -20 dB. The carrier reads short of the 256-frame
window: the peak tile is the luckiest of hundreds of positions along it,
so its level is too high. Detected carriers at -25 dB read 69 and 77 at
the 1st and 5th percentile (median 109), at -20 dB 103 and 108, and from
0 dB about 147 or more, the low end being carriers whose peak tile sat
near a capture end, where the window is cut. Cut at 80 frames.

Full run, seed 0, 200 per cell. New "short" column against "masked":

    carrier dB   masked   short   (centred run; 15 MHz run similar)
       -30        0.025   0.025
       -27        0.120   0.055
       -25        0.625   0.080
       -20        1.000   0.000
      0, 10       1.000   0.000

The 8 % left at -25 dB are carriers only just over the threshold, whose
length reads low. Every link-alone, Wi-Fi-only and link-with-Wi-Fi cell is
the same in both columns, centred and 15 MHz off centre, except one:
15 MHz, -6 dB Wi-Fi, link at -20 dB, 0.975 to 0.970 (one capture). The
masked column reproduced 12-01 exactly.

Caveat: 80 frames is set from the known 0.5 ms packet, like the tile. A
link with packets longer than about 1 ms would be cut by it. A hopping
link that stays on its channel for its whole dwell would read up to its
dwell length. Both need the bank of tile sizes first.

## 2026-12-03

Bank of tile sizes (`detect.tile_bank_statistic`, `detect.bank_thresholds`):
15 tiles, 10, 20, 39, 78 and 156 frames (0.13 to 2 ms) by 1, 2 and 4
bins, all from one masked spectrogram. Each tile is held at the same
quantile of its own noise-only values, the lowest that keeps "any tile
over its threshold" at 1 %. That came out at 0.9990 on 2000 noise
captures, between 0.99 (tiles all alike) and 0.99933 (all independent),
so the tiles are only loosely correlated. It puts the 39 x 2 tile's
threshold at 4.41 dB instead of 4.27 dB on its own. The tile with the
largest margin over its threshold is the winner, and the width gate uses
that tile.

`experiments/tile_bank.py`, seed 0, 200 captures a cell: the fixed 39 x 2
tile against the bank, both masked with the width gate, on the usual link
with only the packet length changed. SNR is still packet power over the
whole capture, so a shorter packet has less energy at the same SNR.

    packet     SNR    fixed   bank
    0.125 ms   -17    0.495   0.880
    0.25 ms    -20    0.395   0.490
    0.5 ms     -23    0.240   0.180
    1 ms       -23    0.710   0.805
    2 ms       -26    0.115   0.355
    2 ms       -23    0.960   1.000

Those are the SNRs where the two differ; a few dB either side both are
at 0 or 1. Seed 1 gives the same picture (0.385 -> 0.785, 0.340 -> 0.510,
0.275 -> 0.205, 0.665 -> 0.890, 0.085 -> 0.450). So the gain is about
1 to 2 dB on packets 2 to 4 times shorter or longer than the one the
fixed tile was tuned to, and the price is a fraction of a dB on that
packet, from the higher threshold. The detection floor moves with packet
length by roughly 6 dB for 16 times the length, about the square root
law of averaging power.

The winning tile's length matched the packet in every row where most
captures were detected: median 10, 20, 39, 78 and 156 frames. Its width
was 1 or 2 bins, 1 from about -14 dB up. So the bank gives a length
estimate for free, which is what the 80 frame limit of 12-02 was missing.

Noise-only check on 1000 fresh captures, before the width gate: fixed
0.018, bank 0.017 (seed 1: 0.013 and 0.011). Both above 1 %, by about
what 20 exceedances in 2000 captures leave as uncertainty in the
threshold. Wi-Fi alone centred, -10 to 10 dB: bank 0.020 at most, fixed
0.020 at most.

The length limit is left out of this script. With the bank it could be
set against the winning tile instead of 80 frames, but a carrier that
stays on would then win the 156 frame tile and read 150 to 256 frames,
which a 2 ms packet also reads. A hopping link that sits on its channel
for the whole dwell and a carrier differ only in that the link leaves;
the burst_frames window would have to see that.

## 2026-12-04

A length limit that works with the bank. The problem from 12-03: a
carrier wins the 156 frame tile, and so does a 2 ms packet that fills its
dwell, and both read 150 frames or more. What differs is that the link
leaves the channel.

First try, on seed 1 (1000 noise captures for the thresholds, 150
captures a cell): the mean excess in the winning tile's bins over every
frame outside the tile and a guard of one tile length, over the tile's
own excess. Links read about 0 and carriers 0.2 to 1, but a link that
comes back to the same channel later in the capture reads the fraction of
the rest of the capture it filled. For 2 ms packets that was up to 0.50
(0.98 once, three visits in five dwells), and carriers just over the
threshold go as low as 0.22. Dropped.

Second try, `detect.quiet_level`: the lowest mean excess over any stretch
of half a tile outside the tile and a guard of a quarter tile, over the
tile's excess. The link never uses a channel in two dwells in a row, so a
dwell of noise follows (or precedes) every dwell-long burst, and half a
tile fits in it. A first version cut the frames into whole-tile stretches
laid out from the tile; its unit test with the tone back two dwells later
read 0.25, because no whole stretch fitted in the gap, so the stretches
became half a tile and sliding.

Trial, seed 1, 200 captures a cell, masked bank with the width gate:

    links detected                   quiet_level, largest
    0.125 ms -17 dB                  -0.167
    0.25 ms -20 dB                   -0.245
    0.5 ms -23 dB                    -0.290
    1 ms -20 dB                      -0.139
    2 ms -20 dB                      -0.037
    any packet at 10 dB              -0.000 (still below 0)

    carriers     5th pct   median
    -27 dB       -0.29     0.05
    -25 dB       -0.02     0.23
    -23 dB        0.23     0.39
    -20 dB        0.44     0.58

The value is the lowest of many noisy stretches, so it is below 0 for a
link at every SNR and is pulled down for a carrier too, which is why
carriers just over the threshold read low. The cut is 0: a link only
fails it if every stretch outside its tile comes out above the floor.

Full run, `experiments/tile_bank.py`, seed 0, 200 captures a cell. The
fixed and bank columns are the same as on 12-03. The new "quiet" column
(bank and quiet_level at or under 0) equals the bank column in every
link row, 0.125 to 2 ms, and in the Wi-Fi-only table. Carrier alone:

    carrier dB   fixed   bank   quiet
       -30       0.025   0.035  0.035
       -28       0.030   0.230  0.155
       -27       0.100   0.560  0.220
       -26       0.280   0.930  0.180
       -25       0.520   1.000  0.055
       -23       0.995   1.000  0.005
    -20, 0       1.000   1.000  0.000

So the bank with this test needs no packet length, keeps every link it
detects, and drops carriers from -23 dB up. Near the threshold it is
weaker than the 80 frame limit on the fixed tile was (0.080 at -25 dB on
12-02, here 0.055, but 0.22 at -27 dB where the bank detects far more
carriers than the fixed tile). The bank detects a carrier about 2 dB
further down than the fixed tile does, as it would a long packet.

Limits: a 10 ms capture of a 2 ms dwell link has only five dwells, so
the test leans on the no-repeat rule of the generator. A link that may
stay on a channel for two dwells running, or a capture shorter than about
two dwells, would need a longer capture. A carrier that switches off for
half a tile somewhere in the capture passes.

## 2026-12-05

The tile bank with the quiet test in `experiments/detection_curves.py`,
as a "bank" column next to the fixed tile's (`detect.bank_detect`: bank
thresholds at 1 % from the same 2000 noise captures, width gate on the
winning tile, quiet_level at or under 0). Seed 0, 200 captures a cell,
full centred run and `--wifi-fc-mhz 15 --wifi-db -10 -6 0`, about 37 min
each side by side. Every other column came out exactly as on 12-02 and
12-04. Bank thresholds run from 2.71 to 7.56 dB over the 15 tiles.

Link alone, the 0.5 ms packet the fixed tile was tuned to:

    link dB   masked   short   bank
      -25     0.055    0.055   0.010
      -22     0.695    0.695   0.590
      -20     1.000    1.000   1.000

So about half a dB lost on this packet, as tile_bank.py showed on 12-03,
and the same 1.000 from -20 dB up.

Link at -20 dB with Wi-Fi, short against bank:

    Wi-Fi           centred          15 MHz off centre
    -10 dB      0.945  0.945        1.000  0.995
     -8 dB      0.935  0.895
     -6 dB      0.975  0.965        0.970  0.970
     -3 dB      0.935  0.900
      0 dB      0.955  0.935        0.995  0.965

From -15 dB link SNR up the bank is 0.990 or more in every mixed cell,
but not always 1.000: it misses one or two strong links in 200 with
Wi-Fi present (link at -10 dB with -6 dB Wi-Fi, 0.995 centred and 0.990
at 15 MHz). Diagnosis on seed 1, 400 captures of the 15 MHz -6 dB case
at link -10 dB: both misses were the width gate, a 39 x 1 winning tile
counting 13 and 15 bins, so Wi-Fi left under the mask adding bins next
to a packet. The quiet test rejected none of them.

Wi-Fi alone: centred 0.025 at most. At 15 MHz off centre the bank lets
through 0.120 at -10 dB, against 0.020 for the masked fixed tile. Seed 1,
200 captures: 39 detections, winning tiles 78 x 4 and 39 x 1 (11 each),
156 x 4 and 156 x 2 (5 each) and a few short wide ones. The part of the
channel inside the capture is about 43 bins at around -9 dB per cell: too
weak for the mask, and under the width gate's 3 sigma over 39 to 156
frames, so it reads as narrow. The long and wide tiles collect enough of
it to cross their thresholds, and the bursts come and go, so the quiet
test passes it. The fixed 39 x 2 tile does not collect enough.

Carrier alone (centred run's draws):

    carrier dB   masked   short   bank
       -27       0.120    0.055   0.225
       -25       0.625    0.080   0.070
       -20       1.000    0.000   0.000

The bank alone detects carriers further down than the fixed tile, and
the quiet test leaves 0.225 at -27 dB, as on 12-04.

Taken together the bank does what it was for, with no packet shape or
length set in advance, at a cost of about half a dB on the tuned packet,
a few points at -20 dB with Wi-Fi, and the weak off-centre Wi-Fi case.
That last one needs fixing before the bank replaces the fixed tile. A
width count over the whole stretch the burst lasts, not only the tile's
frames, might see the Wi-Fi bins over a lower noise spread.

## 2026-12-06

The weak off-centre Wi-Fi case from yesterday. Seed 1 first, 2000 noise
captures for the bank thresholds and 200 captures of Wi-Fi alone at
-10 dB, 15 MHz off centre: the bank let through 31 (0.155), all long or
wide winning tiles (156 x 4, 156 x 2, 78 x 4, 78 x 2) but one 10 x 4,
each over its threshold by 0.33 dB at most. The Wi-Fi rise in those
bins is about 0.12 of the noise mean (-9 dB per cell), which lifts a
tile by 0.5 dB. The bins next to the tile carry the same rise, so the
tile looks like any other noise tile when it is set against them.

First try: the tile's mean over the larger of two side means (16 bins
each side past a 4 bin guard, over the tile's frames), against the same
threshold. Wi-Fi alone 31 -> 1, but the link alone lost 33 of 101
detections at -22 dB and 8 of 199 at -20 dB. The side means are noisy
(624 cells for a 39 frame tile, about 5.6 % spread with the Hann
correlation counted in) and taking the larger of two adds to it, which
sinks links close to the threshold.

Kept: use the side level only when it is clearly over the floor, more
than k sigma, and the floor otherwise (`detect.side_tile_db`). In noise
alone the larger side passes 2 sigma in about 4 % of captures (8 of 200
in a check), so most links never see it. Ring width and k on seed 1,
200 captures a cell:

    ring  k     Wi-Fi -10 dB   Wi-Fi -10 dB   link -22   link -20
                at 15 MHz      at 12 MHz      alone      alone
    (bank alone)  0.135          0.115          0.485      0.995
     16   2.0     0.010          0.020          0.470      0.985
     16   2.5     0.025          0.040          0.475      0.990
     32   2.0     0.025          0.010          0.475      0.990
     32   3.0     0.065          0.025          0.480      0.995
     48   2.5     0.075          0.015          0.485      0.995

Wider rings reach past the 40 or so bins of the channel left inside the
capture at 15 MHz, so 16 bins and 2 sigma. The Hann window's factor of
1.94 on the variance of a mean over bins was checked on noise (a test
holds it to 10 %).

Full runs, seed 0, centred and `--wifi-fc-mhz 15 --wifi-db -10 -6 0`,
side by side (about 45 min each). Every column other than the bank came
out exactly as on 12-05. Bank, before and after:

    case                               12-05    12-06
    Wi-Fi alone -10 dB, 15 MHz         0.120    0.025
    Wi-Fi alone, centred, worst        0.025    0.020
    link alone -22 dB                  0.590    0.545
    link alone -20 dB                  1.000    0.990
    link -20 dB, Wi-Fi centred -10     0.945    0.935
                               -8      0.895    0.890
                               -6      0.965    0.940
                               -3      0.900    0.880
                                0      0.935    0.920
    link -20 dB, Wi-Fi 15 MHz  -10     0.995    0.990
                               -6      0.970    0.945
                                0      0.965    0.960
    carrier alone -25 dB               0.070    0.065

Wi-Fi alone at 5 and 10 MHz off centre (same command, Wi-Fi-only table
only, the runs were stopped after it): bank 0.025 at most, so 0.025 or
less at every offset and level from -20 to 10 dB.

From -15 dB link SNR up the bank is still 0.990 or more in every cell.
One strong link was missed at 15 MHz (link 0 dB, Wi-Fi -10 dB, 0.995);
not looked at yet.

So the false alarm problem is gone, at about 0.2 dB on the link alone
and 1 to 3.5 points at -20 dB with Wi-Fi. Part of that is expected: a
packet sitting on weak Wi-Fi is now measured against the Wi-Fi under it
rather than the noise floor, so the Wi-Fi no longer helps it over the
threshold. The fixed tile is still ahead on its own packet (0.695 at
-22 dB, lowest mixed 0.935 against 0.880).

## 2026-12-07

The rare misses of strong links by the bank. Bank thresholds from 2000
fresh noise captures (seeds 10 to 13), then captures of the link at
-10 dB with -6 dB Wi-Fi 15 MHz off centre, seeds 1 to 5, 1000 in all.
Four misses, all the width gate, all on a 39 x 1 winning tile that sat
on the packet (peak bin 131 to 148 against a floor near 10). The tile's
spectrum counted the packet's 4 to 6 bins plus 7 to 13 bins scattered
over bins 163 to 253, the part of the Wi-Fi channel inside the capture,
30 or more bins away. Those Wi-Fi cells were left by the mask and over
39 frames a few of them pass 3 sigma. On the first of them the 39 x 2
tile counted 4, from slightly different frames, which is why the fixed
tile rarely shows this.

The width gate is there to reject an emitter that covers the tile, so
bins far from it say nothing about the burst found. `occupied_bins`
now takes `span`, and `bank_detect` counts only the tile's bins and 16
either side (1.25 MHz, the reach of side_tile_db's guard and ring). The
floor is still the median over the whole band.

Span 8, 16 or 32 against the whole band, seeds 1 to 14, 200 or 400
captures a cell: Wi-Fi alone at -10, -5, 0 and 10 dB, centred and at
15 MHz, gave exactly the same false alarms with every span (0.005 to
0.035), and so did link -22 dB alone (0.52), link -20 dB with 0 dB
Wi-Fi centred (0.96) and with -6 dB at 15 MHz (0.965). In those cases
the mask, side check and quiet test do the rejecting, not the width.
The four misses above came back with any span, and so did three more
in 400 captures on seed 13. So 16.

One centred miss at link -10 dB with -6 dB Wi-Fi (seed 6) is a different
thing: no tile over its threshold at all. Every packet in that capture
fell under a Wi-Fi burst and was masked with it, since the packet was
about 10 dB over the Wi-Fi around it, inside the mask's 15 dB keep
limit. Left as it is.

Full runs, seed 0, centred and `--wifi-fc-mhz 15 --wifi-db -10 -6 0`.
Every column other than the bank came out as on 12-06, and so did the
bank's link-alone, Wi-Fi-alone and carrier numbers wherever the earlier
entries give them. In the 15 MHz run:

    case                                    12-06    12-07
    link -20 dB, Wi-Fi -6 dB                0.945    0.950
    link 0 dB, Wi-Fi -10 dB                 0.995    1.000

so the bank is 1.000 there from -15 dB up. The centred tables did not
move; two cells there are still 0.995 (link -15 dB with -8 and 0 dB
Wi-Fi), not looked at yet.

## 2026-12-08

The two centred 0.995 cells in the bank column (link -15 dB with -8 and
0 dB Wi-Fi). Bank thresholds from 2000 fresh noise captures, then 1500
captures each of link -15 dB with centred Wi-Fi at -8 and 0 dB, fresh
seeds. Misses: 1 at -8 dB, 9 at 0 dB, every one with no tile over its
threshold. In all nine at 0 dB each of the five packets fell under a
Wi-Fi burst and 82 to 100 % of its cells were masked. Per cell the packet
is about 4 dB over the Wi-Fi and noise around it (link -15 dB in 2 to 3
of 256 bins against 0 dB Wi-Fi in about 208), inside the mask's 15 dB
keep limit, and the mask set those cells to the noise mean. The centred
channel covers every link channel, so a capture misses whenever no packet
finds a gap between bursts.

Setting a masked cell against the level around it instead keeps that
margin. `local_level` averages 8 frames before and 8 after each frame,
takes the median over 9 bins of each and keeps the larger (a burst's
first and last frames would otherwise be set against a level still half
noise). Masked cells are divided by it and multiplied by the noise mean,
never raised.

First try failed a test: a +10 dB channel 15 MHz off centre got a 39 x 2
masked tile of 4.64 dB, over the 4.27 dB threshold. The peak tile sat on
bins 215 and 252, inside the channel. Averaged over the 156 frames of the
burst, the Wi-Fi spectrum has a ripple 4 bins long, the 312.5 kHz
subcarrier spacing, about 2.5 dB peak to trough, and the median of 9 bins
sits in the middle, so peak bins came out 1.3 to 1.55 times the floor.
Each bin's level is now multiplied by the median, over its masked frames,
of its 8-frame average over the level (a bin with under 64 masked frames
keeps its level). The same tile then gave 3.95 dB. A tone at about 4 dB
over 0 dB Wi-Fi in its cells, all masked, gives 5.7 to 6.7 dB masked
tile statistic on 5 seeds (old mask: under the threshold).

Scaled Wi-Fi cells come out at 0.91 to 0.93 of the noise mean (Wi-Fi -5
to 20 dB with a 0 dB link, 20 captures each), and `local_level` of noise
at 1.06 of its mean, from the greater-of rule.

Old and new mask on the same captures, 600 per case, bank_detect,
thresholds from 2000 noise captures (unchanged to 0.01 dB):

    case                                    old      new
    link -15 dB, Wi-Fi 0 dB centred         0.995    1.000
    link -15 dB, Wi-Fi -8 dB centred        1.000    1.000
    link -22 dB alone                       0.503    0.503
    link -20 dB, Wi-Fi 0 dB centred         0.905    0.925
    link -20 dB, Wi-Fi -6 dB at 15 MHz      0.938    0.947
    Wi-Fi alone -10/-5/0 dB centred         0.005/0.002/0.005, same
    Wi-Fi alone 10 dB centred               0.003    0.005
    Wi-Fi alone -10/0/10 dB at 15 MHz       0.023/0.008/0.003, same

The 10 dB line is one capture in 600. The 1500 captures at link -15 dB
with 0 dB Wi-Fi rerun with the new mask: 0 misses (9 before).

The local level costs about 0.1 s per masked spectrogram, and the
detection curves script worked the masked spectrogram out six times per
capture, so its Wi-Fi tables ran at about 1.2 s a capture, several times
slower than before. The last masked spectrogram is now kept, keyed on a
hash of the capture: 0.16 s a capture with Wi-Fi.

Full runs, seed 0, centred and `--wifi-fc-mhz 15 --wifi-db -10 -6 0`,
about 45 min each side by side. Link-alone and carrier tables and every
energy, tile and narrow cell came out as before. Bank at link -20 dB,
12-06/12-07 against now:

    Wi-Fi centred   -10     0.935    0.965
                    -8      0.890    0.945
                    -6      0.940    0.955
                    -3      0.880    0.930
                     0      0.920    0.935
    Wi-Fi 15 MHz    -10     0.990    0.990
                    -6      0.950    0.970
                     0      0.960    0.975

The masked and short columns at -20 dB moved the same way (centred 0 dB
0.955 to 0.965, 15 MHz 0 dB 0.995 to 1.000). The bank is 1.000 from
-15 dB up in every mixed cell of both runs. Wi-Fi alone: bank 0.025 at
most and masked 0.030 at most, as before. The short column now equals
the masked one in every mixed cell. 5 and 10 MHz off centre not rerun.

## 2026-12-09

Bluetooth basic rate as a second hopping emitter, the first one the
detectors should find and a classifier later has to turn down.
`bluetooth_br` in links.py: GFSK at 1 Msym/s, BT 0.5, modulation index
0.32 (160 kHz deviation), one hop per 625 us slot over all 79 channels,
366 us packets. Numbers from bluetooth.com "Bluetooth Technology
Overview" (79 channels, 1 MHz) and sharetechnote "Bluetooth Frame
Structure" (BT, index 0.28 to 0.35, slot and packet lengths). The hop
choice is uniform per slot, not the real hop selection kernel, and there
is no adaptive hopping. With the capture tuned to 2441 MHz, 19 channels
fit, so a busy link (a packet in every slot) puts about 3.8 packets of
0.37 ms into a 10 ms capture. The drone link puts 5 of 0.5 ms. In 200 ms
the generator's packets keep 99.5 % of their power within 0.5 MHz of the
channel centre, and the frequency moves at most 24 kHz between samples
(unshaped FSK would jump 320 kHz).

Trial, seed 1, 100 captures a level, bank thresholds from 600 noise
captures: the bank detects it in 0.98 to 0.99 of captures at -15 and
-10 dB, mostly with 20 frame tiles (0.26 ms, the bank's nearest to a
0.37 ms packet), and only 0.27 to 0.46 at 0 and 10 dB. With a packet in
one slot in four, 0.57 to 0.61 at -15 and -10 dB.

Which gate turns it down, seed 2, 60 captures a level, bank thresholds
from 400 noise captures:

    level   none  width  pass   width bins (min-max)
    -15 dB     2      0    58      3-8
    -10 dB     0      0    60      4-11
      0 dB     0     40    20     11-16
     10 dB     1     39    20      9-14
     20 dB     1     18    41     11-13

The side check and the quiet test never fired. The drone link at the same
levels passed all 60 every time with 3 to 8 bins. So the width limit
turns down strong Bluetooth, but only because 12 bins (940 kHz) is close
to the GFSK packet's width: from 0 dB up its skirts clear the floor by
3 sigma across about 1 MHz, and at 20 dB the 20 dB-below-peak cut in
`occupied_bins` brings the count back to 11-13 bins, right on the limit.
That fits a spec limit of 1 MHz for the 20 dB bandwidth, but it is not a
feature to rely on. The 1 or 2 "none" captures a level hold no packet in
the capture at all: with 16 slots a capture and 19 of 79 channels inside,
that happens in (60/79)^16, about 1.2 % of captures.

Full run, seed 0, last table of detection_curves.py (every older table
came out the same as on 12-08, number for number):

    snr_db  energy  tile   narrow  masked  short  bank
     -25    0.015  0.035  0.035   0.035   0.035  0.020
     -20    0.015  0.280  0.280   0.280   0.280  0.250
     -15    0.010  0.985  0.985   0.985   0.985  0.985
     -10    0.125  1.000  1.000   0.995   0.995  1.000
       0    0.980  0.980  0.175   0.145   0.145  0.330
      10    0.995  0.995  0.130   0.340   0.340  0.445
      20    0.995  0.995  0.365   0.615   0.615  0.650

So none of the detectors tells Bluetooth from the drone link. Near the
floor it is detected about 5 dB later than the link (0.25 at -20 dB
against 0.99), from fewer, shorter packets. That is what the classifier
step is for. Features the two differ in here: width at a fixed level
under the peak (about 13 bins against 5), packet length (0.37 against
0.5 ms) and hop timing (a 625 us grid against 2 ms). The last two are
assumptions of the simulated drone link, so a classifier should be
tested on links that move them.

## 2026-12-10

First classification feature: `core_fraction` in features.py, the share
of the detected emitter's excess power within one bin of its peak bin,
out of the excess within 8 bins (1.33 MHz across), over the frames of
the tile bank_detect picked. I first tried the width read off at 6 and
10 dB under the peak bin (seed 1, 60 captures a level). The link came
out 3 bins at both, Bluetooth 4 at 6 dB and 6 at 10 dB, with the 5th to
95th percentiles touching at 4 bins: at 10 dB down the crossing is
already in the noise near the threshold. A ratio of sums uses every
bin's power, so it was tried next (seed 1, 40 captures a level) and kept.

`experiments/link_features.py`, seed 0, bank thresholds from 1000 noise
captures, 100 captures a row, 5th / 50th / 95th percentile over the
captures the bank detected (it found all 100 of every drone link row):

    emitter          snr_db  found  core fraction       burst frames
    link               -15    100   0.82  0.94  1.11     34   38   44
    link               -10    100   0.89  0.93  0.98     37   39   41
    link                 0    100   0.92  0.94  0.95     39   39   39
    packet 0.25 ms     -15    100   0.77  0.93  1.11     13   20   24
    packet 0.25 ms       0    100   0.90  0.93  0.95     20   20   20
    packet 1 ms          0    100   0.93  0.94  0.94     78   78   78
    dwell 4 ms           0    100   0.92  0.94  0.94    156  156  156
    500 kbaud          -15    100   0.67  0.78  0.92     31   38   47
    500 kbaud          -10    100   0.71  0.78  0.83     37   39   41
    500 kbaud            0    100   0.74  0.77  0.80     39   39   39
    100 kbaud          -10    100   0.95  0.99  1.03     38   39   40
    100 kbaud            0    100   0.98  0.99  1.00     39   39   39
    Bluetooth          -15     98   0.57  0.69  0.88     16   25   45
    Bluetooth          -10     97   0.63  0.71  0.81     22   25   41
    Bluetooth            0     25   0.65  0.72  0.85     24   26   27
    Bluetooth           20     69   0.66  0.71  0.75     24   27   38

(the script prints every link at -15, -10, 0 and 20 dB; the rows left
out here are within 0.02 of the 0 dB row at 20 dB, and between the -15
and 0 dB rows at -10 dB.) Bluetooth's "found" is the bank's own rate: the width limit
turns most of it down at 0 dB (2026-12-09), so those 25 are the ones
that looked narrowest.

What it shows:

* The core fraction measures the symbol rate, not whether the emitter is
  a drone. Packet length and dwell leave it at 0.93 to 0.94; 100 kbaud
  goes to 0.99, 500 kbaud down to 0.77, next to Bluetooth's 0.71 at
  1 Msym/s. A cut at 0.85 separates the 100 and 250 kbaud links from
  Bluetooth from -10 dB up in this run (link 5th percentile 0.87, the
  Bluetooth 95th 0.85), but a 500 kbaud drone link would be called
  Bluetooth.
* Packet length is the same story: Bluetooth's 366 us packet reads 25
  to 27 frames, between the 0.25 ms link (20) and the 0.5 ms one (39).
* At -15 dB the core fraction spreads to 0.77 to 1.11 for the link and
  0.57 to 0.88 for Bluetooth, so near the floor it can only lean one way.

So neither feature separates "drone" from "Bluetooth" on its own once
the link's parameters are allowed to move, which is the point of
running the variants. What Bluetooth has that a drone control link need
not is its timing: a hop every 625 us slot, packets starting on slot
boundaries. That is the next feature to measure, with the same
variants, before any classifier is put together.

## 2026-12-11

Slot lock: do burst starts sit on Bluetooth's 625 us slot grid?

`slot_lock` (features.py) finds every burst in the capture with the
tile size bank_detect picked, reads each start at half the burst's own
level, turns the start time into a phase over one 625 us slot and
returns the length of the mean phase vector: near 1 when every start is
on the grid, 0.25 for the simulated link (2 ms dwell is 3.2 slots, so
the four starts after the first land 0.2 slot apart and cancel to a
quarter). The first version read every start at half the strongest
burst's level; a link packet falling between two bins peaks lower and
crossed late, which put the 0 dB link at 0.375 instead of 0.25 in the
test. Reading each at its own half level fixed it.

`python experiments/link_features.py`, seed 0, 1000 noise captures,
100 per row, slot lock 5th / 50th / 95th percentile, then starts used
(a capture with fewer than two starts counts as 0):

    emitter          snr_db   slot lock           starts
    link                -15   0.12  0.26  0.45    4  4  4
    link                  0   0.16  0.23  0.33    4  4  4
    packet 0.25 ms      -15   0.11  0.28  0.51    3  4  4
    packet 1 ms         -15   0.09  0.31  0.52    4  4  4
    dwell 4 ms          -15   0.04  0.40  0.90    2  2  2
    dwell 4 ms            0   0.02  0.28  0.52    2  2  2
    dwell 2.5 ms        -15   0.90  0.98  1.00    3  3  3
    dwell 2.5 ms          0   0.98  1.00  1.00    3  3  3
    500 kbaud           -15   0.08  0.29  0.51    3  4  4
    100 kbaud           -15   0.08  0.28  0.41    4  4  4
    Bluetooth           -15   0.00  0.95  1.00    1  3  6
    Bluetooth           -10   0.00  0.98  1.00    1  4  6
    Bluetooth            0    0.00  0.99  1.00    1  3  6
    Bluetooth           20    0.00  0.99  1.00    1  3  6

(rows left out sit between the ones shown. The core fraction and burst
length columns repeat 2026-12-10 exactly up to "dwell 4 ms"; the new
2.5 ms variant runs next and takes random draws, so the rows after it
are new samples. They agree within 0.03 and 3 frames, except Bluetooth
at 0 dB, where the bank found 30 captures instead of 25 and the core
fraction's 95th percentile moved from 0.85 to 0.77.)

What it shows:

* Unlike core fraction and burst length, slot lock does not move with
  the link's symbol rate or packet length: every 2 ms dwell variant,
  500 kbaud included, has a median of 0.23 to 0.31 and a 95th
  percentile of 0.52 at most, while Bluetooth's median is 0.95 and up.
  So it separates the 500 kbaud link that core fraction called
  Bluetooth.
* It measures the grid, not the protocol, as expected: a 2.5 ms dwell
  is 4 slots and reads 0.98 to 1.00, like Bluetooth. Core fraction
  still tells that one apart (0.93 against 0.70), so the two features
  together cover each other's gaps in this set of variants.
* The weak point is the number of starts. A 10 ms capture at 20 MHz
  sees about 4 Bluetooth packets (19 of the 79 channels fall inside),
  and at least 5 % of captures have one start or none, so no lock at
  all. Two starts give a lock of |cos(half the phase gap)|, which is
  why the 4 ms dwell (two starts) spreads up to 0.90 at -15 dB. Longer
  captures would give more starts; the length is the same 10 ms as the
  detection tables for now.

Next: put a classifier together on core fraction and slot lock (with
the start count deciding when slot lock is used), and run it on the
same variants with a held-out set of link parameters.

## 2026-12-12

First classifier, `classify_emitter` in src/rfdrone/classify.py: an
emitter bank_detect found is Bluetooth only when its core fraction is
under 0.85 and its burst starts lock to the 625 us slot grid at 0.7 or
more. With under three starts the lock is left out and core fraction
decides alone. Both cuts were read off the 2026-12-10 and 2026-12-11
tables, so the link variants there are the tuning set. Before running
anything I added five held-out link variants and two lighter Bluetooth
loads. One of the five was picked to break the rule: 400 kbaud (about
as wide as Bluetooth) with a 1.25 ms dwell (2 slots, so on the grid).

`python experiments/classify_links.py`, seed 0, 1000 noise captures,
100 per row, captures found by bank_detect and then classified as link
or Bluetooth (rows left out are 100 found, all correct):

    emitter             set        snr_db  found  link   BT
    packet 1 ms         tuned         -15    100    99    1
    dwell 4 ms          tuned         -15    100    92    8
    dwell 2.5 ms        tuned         -15    100    91    9
    dwell 2.5 ms        tuned         -10    100    96    4
    500 kbaud           tuned           0     99    99    0
    300 kbaud, 3 ms     held out      -15    100    98    2
    dwell 5 ms          held out      -15    100    91    9
    400 kbaud, 1.25 ms  held out      -15    100    49   51
    400 kbaud, 1.25 ms  held out      -10    100    34   66
    400 kbaud, 1.25 ms  held out        0    100    11   89
    400 kbaud, 1.25 ms  held out       20    100    14   86
    Bluetooth           tuned         -15     99    10   89
    Bluetooth           tuned         -10     99     3   96
    Bluetooth           tuned           0     24     0   24
    Bluetooth           tuned          20     71     0   71
    BT 60 % slots       held out      -15     94     6   88
    BT 60 % slots       held out      -10     98     1   97
    BT 60 % slots       held out        0     33     3   30
    BT 60 % slots       held out       20     67     0   67
    BT 30 % slots       held out      -15     79     8   71
    BT 30 % slots       held out      -10     71     2   69
    BT 30 % slots       held out        0     15     0   15
    BT 30 % slots       held out       20     46     1   45
    noise only                                 4     3    1

Held out with no misreads at any SNR: 200 kbaud with a 1.5 ms dwell and
0.3 ms packet, and the link on a 2 MHz grid. 300 kbaud with a 3 ms dwell
misreads 2 at -15 dB and none above.

What it shows:

* Every link other than the 400 kbaud one is called a link in 91 % or
  more of detected captures at -15 dB and 96 % or more from -10 dB up,
  held out or not. The -15 dB misreads are where one feature has to
  carry it: dwell 4 ms and 5 ms give two starts in 10 ms, so core
  fraction decides alone and is noisy that close to the floor (for the
  link its 5th percentile at -15 dB was 0.82 on 2026-12-10, under the
  0.85 cut); dwell 2.5 ms locks
  to the grid, so core fraction is again all that stands between it
  and Bluetooth.
* Bluetooth is called Bluetooth in about 90 % of detected captures at
  -15 dB and 97 % or more from -10 dB, including 30 % slot use, where
  more captures have under three starts. The -15 dB misreads fit core
  fraction's spread there (Bluetooth 95th percentile 0.88 on 2026-12-10,
  over the cut). The 0 and 20 dB rows are small
  because the width limit turns Bluetooth down there (2026-12-09); every
  one that gets through is classified right but four.
* The 400 kbaud, 1.25 ms link is called Bluetooth in half to nearly all
  captures, as expected: it is as wide as Bluetooth and starts on the
  slot grid, so both features say Bluetooth. With these two features,
  nothing tells such a link apart from Bluetooth. What still differs is
  the channel set (1 MHz Bluetooth channels at 2402 + k MHz against the
  link's own grid), the packet length (366 us at most for a one-slot
  Bluetooth packet) and the modulation index, so a channel-offset or
  packet-length feature is the next thing to try on this case.
* Noise-only false detections (4 of 100) go to both classes; the
  classifier has no "nothing" answer of its own and relies on the
  detector for that.

The cuts were not refit on anything here.

## 2026-12-13

Third feature, `slot_misfit` in src/rfdrone/features.py, aimed at the
400 kbaud, 1.25 ms link that both features called Bluetooth yesterday.
Channel offset from the 2402 + k MHz grid was the other candidate, but
the simulated link sits on a 1 MHz grid around the capture centre, so
with the capture tuned to 2441 MHz its channels are Bluetooth channels
and the offset would be zero for it too. Packet length alone has the
same problem the other way: real Bluetooth also sends DH3 and DH5
packets (1622 and 2870 us, sharetechnote "Bluetooth Frame Structure";
slot counts in the Core Specification, Vol 2 Part B, 6.5.4), so "longer
than 366 us" says nothing on its own. What holds for every basic rate
packet type is the pairing of length and spacing: a piconet sends one
packet at a time, and a packet longer than one slot allows takes three
or five slots before the next start. The link's 0.5 ms packets every
1.25 ms fit none of them.

Each burst is measured on the per-frame power of its strongest tile
column, smoothed over a few frames, not on the tile mean: a 39 frame
tile on a 366 us packet reads the tile's 499 us. With 4 frames of
smoothing the bursts at -15 dB came out in pieces (a 0.5 ms packet read
as 10 to 25 frames instead of 39, single noisy frames dipping under the
half level), and the 400 kbaud link's median misfit at -15 dB was 0.12.
With 8 frames, trial on seed 1, 300 noise captures for the thresholds,
40 captures per row, share of detected captures with misfit >= 0.5:

    emitter     snr_db  found  median  95th pct  >= 0.5
    Bluetooth      -15     40    0.00      0.34    0.00
    Bluetooth      -10     40    0.00      0.33    0.00
    BT 30 %        -15     24    0.00      0.00    0.04
    400 kbaud      -15     40    0.57      0.72    0.70
    400 kbaud      -10     40    0.93      1.00    1.00
    400 kbaud        0     40    1.00      1.00    1.00
    link           -15     40    0.00      0.00    0.00

(0 and 20 dB Bluetooth rows all 0.00; link all 0.00.) So
`classify_emitter` now turns a Bluetooth answer into a link when the
misfit is 0.5 or more over at least two pairs. It can only move
captures towards "link". The cut was set on this seed 1 trial.

`python experiments/classify_links.py`, seed 0, same settings and the
same captures as 2026-12-12 (classifying draws nothing from the random
stream). Rows that changed:

    emitter             set        snr_db  found  link   BT
    400 kbaud, 1.25 ms  held out      -15    100    93    7
    400 kbaud, 1.25 ms  held out      -10    100   100    0
    400 kbaud, 1.25 ms  held out        0    100   100    0
    400 kbaud, 1.25 ms  held out       20    100   100    0
    Bluetooth           tuned         -15     99    13   86
    Bluetooth           tuned         -10     99     4   95
    BT 60 % slots       held out      -15     94     7   87
    BT 60 % slots       held out      -10     98     2   96
    BT 60 % slots       held out        0     33     4   29

Every other row is as on 2026-12-12, noise-only included (4 found, 3
link, 1 Bluetooth). The 400 kbaud link goes from 49/34/11/14 right to
93/100/100/100. Bluetooth loses 1 to 3 captures in five cells, 7 in
all.

Why Bluetooth gets flagged, from the first five flagged captures of a
seed 1 trial at -15 dB (300 captures): burst edges read a few frames off
on packets one slot apart, so a 625 us gap measures under a slot even
with the 4 frame allowance (starts read at 249 and 291 for packets at
244 and 293); a packet broken into two pieces; one burst counted twice
by two patches with the same start; and bursts on noise where no packet
was sent. Merging bursts that overlap in time would remove the
duplicates, since neither Bluetooth nor the link sends two packets at
once. The 400 kbaud row was the reason for the feature, so
it is no longer a clean held-out test; a fresh held-out variant that
breaks core fraction and slot lock in a different way would be.

## 2026-12-14

`slot_misfit` now joins bursts that overlap in time before pairing them,
for the duplicate bursts seen on 2026-12-13 (one packet found by two
patches, read as a pair with a gap of zero). On its own captures it
changed nothing: seed 1, 300 noise captures for the thresholds, 100
captures per row, every detected capture run through the old and the new
function:

    emitter     snr_db  found  flagged before  flagged after  changed
    Bluetooth      -15    100               3              3        0
    Bluetooth      -10     99               4              4        0
    400 kbaud      -15    100              63             63        0
    400 kbaud      -10    100             100            100        0

So duplicates are rare at this setting and the Bluetooth flags come from
the other causes in yesterday's list (edges a few frames off at one-slot
spacing, split packets, noise bursts). The join stays, as the case it
covers is real and has a test.

`experiments/classify_links.py` gets a fresh held-out link, since the
400 kbaud, 1.25 ms row set the misfit cut. It now sits with the tuned
rows. The new one, picked before the run without trying it: 450 kbaud
(deviation 90 kHz, as wide as Bluetooth), 2.5 ms dwell (4 slots, so on
the grid) and 2 ms packets. 2 ms is longer than a 3-slot packet may be
(1622 us), so each takes 5 slots, and the next starts after 4: every
pair should be a misfit. Seed 0, 100 captures per row, 16 min:

    emitter             set        snr_db  found  link   BT
    450 kbaud, 2.5 ms   held out      -15    100    43   57
    450 kbaud, 2.5 ms   held out      -10    100    66   34
    450 kbaud, 2.5 ms   held out        0    100    97    3
    450 kbaud, 2.5 ms   held out       20    100    96    4
    400 kbaud, 1.25 ms  tuned         -15    100    87   13
    dwell 5 ms          held out      -15    100    88   12
    Bluetooth           tuned         -15     99    15   84
    BT 60 % slots       held out      -15     87    16   71
    noise only                                 5     2    3

The tuned link rows draw first and are the same captures as on
2026-12-13, and every one of them is as it was. Moving the 400 kbaud row
changes the order of the random draws for every row after it, so those
are new captures, not a before and after; their spread is about what the
earlier runs gave. `python experiments/classify_links.py` repeats the
whole table.

Why the 450 kbaud link fails at low SNR, from 12 captures at -15 dB on
seed 1: core fraction 0.73 to 0.85 and slot lock 0.70 to 1.00, so both
say Bluetooth as intended, and the misfit has to catch it. bank_detect
picks a 156 frame tile only 1 or 2 bins wide on this 4 bin wide emitter,
and the burst is measured on that one column. There the 2 ms packet
(156 frames) reads as 18 to 143 frames: with a quarter or half of the
power in the column, the 8 frame smoothing does not hold the level over
half the tile's excess and the packet falls apart. A 35 frame piece
(448 us) with the next start 160 frames (2 ms) later fits a 3-slot
packet, so the pairs pass. At 0 dB the same packets read 150 to 158
frames and the misfit is 0.5 to 1.0 in every capture. The misfit only
works on long packets once each frame of the column is well above the
noise. Measuring the burst over the whole width of the patch instead of
one tile column would put more of the packet's power into each frame.

## 2026-12-16

`slot_misfit` now measures each burst on the excess power summed over
every bin its patch covers, not on the mean of the strongest tile column,
for the 450 kbaud failure found on 2026-12-14. Seed 1, 300 noise captures
for the thresholds, 60 captures per row, every detected capture run
through the old and the new function (counted: misfit >= 0.5 over at
least 2 pairs, the cut that turns a Bluetooth call into a link):

    emitter     snr_db  found  misfit before  misfit after
    450 kbaud      -15     60              8             8
    450 kbaud      -10     60             42            60
    400 kbaud      -15     60             39            51
    400 kbaud      -10     60             60            60
    Bluetooth      -15     60              3             4
    Bluetooth      -10     60              0             0

So -10 dB is fixed for the 450 kbaud link and the 400 kbaud link gains
at -15 dB, while Bluetooth stays where it was. At -15 dB the 450 kbaud
link is still caught in only 8 of 60. The patches there are 2 to 4 bins
wide, so the sum holds most of the packet, but the 156 frame packets
still read as 60 to 100 frame pieces: with 8 frame smoothing, noise dips
in the summed excess cross the half level. In four captures on seed 5,
16 frame smoothing read 11 of 13 packets as 149 to 161 frames (the other
two as 65 and 74), where 8 frames gave none over 113.

Tried after that commit, not kept: 16 frame smoothing. Same seed 1
captures, 60 a row, misfit >= 0.5 over 2 pairs:

    emitter     snr_db  smooth 8  smooth 16
    450 kbaud      -15         8         55
    400 kbaud      -15        51         59
    Bluetooth      -15         4          5
    Bluetooth      -10         0          2

It catches the long packets, but it fails
`test_tile_longer_than_the_packet_does_not_stretch_it`: 366 us packets
every slot read as too long for one slot, so every pair is a misfit.
The level is half the mean excess over the 39 frame tile, and with
packets taking about 60 % of each slot that mean sits near 0.6 of the
packet level, so the level is about 0.3 of it. The 16 frame ramp of the
smoothing crosses 0.3 about 3 frames outside each edge, more than the 4
frame allowance can take on both ends together. Taking half the smoothed
peak as the level instead fixes the edges but costs at -15 dB (450 kbaud
5 of 60, 400 kbaud 46), as the noise lifts the peak. The level needs to
come from the burst's own plateau, not from the tile or the peak.

`python experiments/classify_links.py` run again with the patch-wide
burst (seed 0, 100 captures a row, the same captures as on 2026-12-14,
as the classifier draws nothing from the generator). Rows that changed,
right before and after, out of the captures found:

    emitter             snr_db  found  before  after
    450 kbaud, 2.5 ms      -15    100      43     51
    450 kbaud, 2.5 ms      -10    100      66     99
    450 kbaud, 2.5 ms        0    100      97    100
    450 kbaud, 2.5 ms       20    100      96    100
    400 kbaud, 1.25 ms     -15    100      87     97
    Bluetooth              -15     99      84     86
    BT 60 % slots          -15     87      71     74
    BT 30 % slots          -10     71      68     69

The before column is read off the 2026-12-14 table and README. The
other rows agree with that README table, which gives only ranges for
most of them, and noise only is as before (5 found, 2 link,
3 Bluetooth). Bluetooth gains a few captures too: fewer of its packets
break into pieces whose spacing reads as a misfit.

## 2026-12-17

`slot_misfit` now takes the burst level from the burst itself. The first
stretch is found as before (half the excess mean over the strongest tile),
then the level is set again to half the median of the smoothed sum along
that stretch and the edges are found again. Same trial as on 2026-12-16
(seed 1, 300 noise captures for the thresholds, 60 captures a row, every
capture found, counted at misfit >= 0.5 over at least 2 pairs). Columns
are smoothing frames, then tile level (h) or plateau level (p), then the
edge allowance in frames:

    emitter     snr_db  8h/4  8p/4  12p/4  16h/4  16p/4  16p/6  24p/4
    450 kbaud      -15     8    13     38     55     55     55     60
    450 kbaud      -10    60    60     60     60     60     60     60
    400 kbaud      -15    51    54     58     59     59     59     59
    400 kbaud      -10    60    60     60     60     60     60     60
    Bluetooth      -15     4     4      7      5      8      4     15
    Bluetooth      -10     0     0      2      2      2      1     15

The 8h/4 and 16h/4 columns repeat the 2026-12-16 numbers exactly, so the
trial is the same. The plateau level alone helps little at 8 frames; the
smoothing is what joins the long packets. What it does is keep the edges
of short packets where they are: 366 us packets every slot read with a
39 frame tile gave a misfit of 1.0 at 16h/4 and 0 at 16p/4, so
`test_tile_longer_than_the_packet_does_not_stretch_it` passes again.
16p/4 lifts the Bluetooth flags at -15 dB from 4 to 8 of 60. With a
6 frame allowance they are back to 4 and the links lose nothing, so the
new defaults are 16 frames and 6. 24 frames joins Bluetooth packets in
the same channel and flags a quarter of it. All of this was picked on
seed 1; the classifier table below is seed 0.

With the allowance at 6 the old tile level passes the 39 frame test as
well, so a new test pins the plateau: 340 us packets two slots apart read
with a 98 frame tile, where the tile's mean is about a quarter of the
packet's level. Five seeds give a misfit of 1.0 on all 7 pairs with the
tile level and 0 with the plateau level.

`python experiments/classify_links.py` run with the new level (seed 0,
100 captures a row, the same captures as on 2026-12-16), next to the
2026-12-16 code run again on the same captures. Rows that changed, right
out of the captures found:

    emitter             snr_db  found  before  after
    400 kbaud, 1.25 ms     -15    100      97     99
    450 kbaud, 2.5 ms      -15    100      51     95
    450 kbaud, 2.5 ms      -10    100      99    100
    Bluetooth              -15     99      86     87
    BT 60 % slots          -15     87      74     75
    BT 30 % slots          -15     72      67     66

Every other row is the same count for count, noise only too (5 found,
2 link, 3 Bluetooth). The before column matches the README table of
2026-12-16. Bluetooth moves by one capture in each row at -15 dB, two up
and one down, so at this size the new defaults cost it nothing seen. The
held-out 450 kbaud row has now been looked at for two changes, so it is
no longer a clean test of the misfit: a fresh held-out link should be
picked before the misfit changes again.

## 2026-12-18

Start of the bearing part. `src/rfdrone/array.py` puts one emitter on a
uniform linear array (narrowband plane wave, element 0 as reference,
independent noise per element), and `phase_bearing` reads the bearing
from the phase step between neighbouring elements, summed over every
pair and every sample.

Summing over the pairs does better than averaging three independent
interferometers. Element 1's noise enters the 0-1 pair and the 1-2 pair
with opposite phase error, so it cancels to first order, and only the end
elements' noise is left: at high SNR four elements read like an
interferometer three spacings long. 5000 trials at 20 dB, 200 samples:
phase step error 0.0070 rad for two elements and 0.0024 rad for four,
ratio 2.9 (worked out beforehand as 0.0071 and 0.0024). At low SNR the
noise times noise terms win and do not cancel, so the gain drops to
about sqrt(3).

`python experiments/bearing_error.py` (seed 0, 200 captures a row, the
detection tables' link at 2441 MHz, half wavelength spacing, bearing
uniform in +/-60 deg, SNR per element in 20 MHz). RMS error in degrees,
whole 10 ms capture and packet samples only (picked from the
generator's hop list, so an upper bound on gating):

    elements  snr_db  whole  packets
           2     -25  49.10    38.13
           2     -20  25.74    10.41
           2     -15   4.84     2.37
           2     -10   1.68     0.89
           2       0   0.17     0.12
           4     -25  42.47    31.76
           4     -20  15.44     4.26
           4     -15   2.76     1.38
           4     -10   0.96     0.45
           4       0   0.09     0.05
           4      10   0.01     0.01

Four elements beat two by about 1.75 from -15 to -5 dB, the sqrt(3) of
the noise times noise regime, and by more above. Keeping only the packet
samples halves the error at low SNR: the link is on a quarter of the
time, and in this regime the error goes with the square root of the
noise-only samples summed. The estimate breaks down between -25 and
-20 dB, where a few captures land far off (four elements at -20 dB:
RMS 15.4 deg, 90th percentile 14.9). That is right at the detection
floor (tile at -20 dB, `README.md`), so a link the detector finds may
not get a usable bearing.

The packet sits in 2 to 3 of the 256 bins, about 1 % of the band, and
every sample here carries the noise of all 20 MHz. Filtering each
element to the detected tile's bins and frames before the phase step
should move the breakdown down by most of that 20 dB. That is the next
step, then MUSIC on the same filtered snapshots.

## 2026-12-19

`cell_snapshots` (`src/rfdrone/array.py`) runs every element through the
same STFT and keeps the cells where the power, summed over the elements
and averaged over 16 frames in the same bin, is 3 dB above its median.
`phase_bearing` then runs on those cells only. The phase step holds in
each cell because every element is cut into the same frames with the
same window, so the cells carry the steering phase like the raw samples
do, without the noise of the bins and frames the packet does not use.

Averaging along time turned out to be needed. A first try kept single cells 10 dB above the
median, and on a seed 1 trial (60 captures a row) it was worse than the
whole capture at -20 dB (4 elements, 25.9 deg RMS against 19.2): a
packet at -20 dB wideband is only a few dB above the noise in any one
cell, so almost none clear 10 dB and the few that do are mostly noise.
Same trial with the level set on the average along time:

    smooth frames, level   4 el. -20 dB  4 el. -15 dB  2 el. -20 dB
    1, 10 dB                      25.94          2.30         33.82
    8, 3 dB                        1.06          0.36          3.13
    16, 3 dB                       0.98          0.33          2.35
    32, 2 dB                       0.88          0.37          1.99

16 frames, 3 dB was kept: 16 frames (205 us) is shorter than a
Bluetooth one-slot packet, and on noise alone it keeps about 1e-5 of
the cells for 2 elements (9e-6 over 1e6 noise cells) and none of 1e6
for 4. 32
frames at 2 dB is a little better at -20 dB on two elements but longer
than the shortest packets I want this to work on.

`python experiments/bearing_error.py` (seed 0, 200 captures a row, same
captures as 12-18: the whole and packet columns are unchanged). RMS
error in degrees:

    elements  snr_db  whole  packets  cells
           2     -25  49.10    38.13  47.66
           2     -20  25.74    10.41   2.16
           2     -15   4.84     2.37   0.90
           2     -10   1.68     0.89   0.50
           2       0   0.17     0.12   0.15
           2      10   0.04     0.04   0.05
           4     -25  42.47    31.76  43.60
           4     -20  15.44     4.26   0.93
           4     -15   2.76     1.38   0.34
           4     -10   0.96     0.45   0.18
           4       0   0.09     0.05   0.05
           4      10   0.01     0.01   0.02

At -20 dB four elements go from 15.4 deg to 0.93 (90th percentile 14.9
to 1.6), and from -20 to -5 dB the cells beat even the oracle packet
gating, by 4.6 to 4.8 times at -20 dB and 1.2 to 1.6 at -5 dB. The
breakdown is still between -25 and -20 dB: at -25 dB the 16 frame
average no longer lifts the packet over the level, which matches where
the tile detector stops finding it. So a link the detector finds now
gets a usable bearing.

At 5 and 10 dB the cells are a little worse than the whole capture
(4 elements at 10 dB: 0.02 against 0.01, two elements 0.05 against
0.04). At high SNR the error comes from signal times noise, and only
the noise in the packet's own bins enters that, so leaving out the
other bins gains nothing. What is lost is the window: Hann frames with
no overlap keep 0.375 of the signal energy. A seed 1 check with frames
64 samples apart (75 % overlap, 64 frame average) gave 0.009 deg at
10 dB against 0.012 whole and 0.017 for no overlap, and 0.12 at -10 dB
against 0.16. Overlapping frames is the next change; the noise-only
keep rate has to be measured again with it, since overlapped cells are
no longer independent.

## 2026-12-20

`cell_snapshots` now cuts frames 64 samples apart (75 % overlap) and
averages over 64 frames, the same 205 us as 16 frames end to end. Hann
frames laid end to end weight the middle of each frame and nearly drop
its edges; a quarter frame apart the windows add up to a constant.

Seed 1 trial first, 60 captures a row, three settings on the same
captures (hop in samples, average in frames). RMS error in degrees:

    elements  snr_db  256/16   128/32   64/64
           2     -20   2.18     1.48     1.39
           2     -15   0.89     0.58     0.58
           2     -10   0.52     0.32     0.30
           2       0   0.16     0.099    0.093
           2      10   0.052    0.031    0.029
           4     -20   1.00     0.77     0.71
           4     -15   0.30     0.21     0.22
           4     -10   0.17     0.11     0.11
           4       0   0.050    0.033    0.032
           4      10   0.016    0.011    0.010

Most of the gain comes with half overlap; a quarter frame is a little
better again and was kept.

Overlapped cells are not independent, so the noise-only keep rate was
measured again: 6 noise captures of 10 ms per row, cells over the median
by more than the level, with no fallback cell counted.

    hop/avg  elements  cells    1.5 dB   2 dB     2.5 dB   3 dB
    256/16          2  1.2e6    2.0e-2   2.5e-3   1.8e-4   3.3e-6
    256/16          4  1.2e6    2.1e-3   4.1e-5   0        0
    64/64           2  4.8e6    1.7e-3   4.7e-5   6.3e-7   0
    64/64           4  4.8e6    9.6e-6   0        0        0

The overlapped average is steadier, which fits the window no longer
throwing away the frame edges: the same 205 us averages more of the
noise. So 3 dB is further into the tail than before, and 2 dB
would now keep about what 3 dB kept on end to end frames for 2
elements. Lowering the level could help at -20 dB; not tried yet, one
change at a time.

`python experiments/bearing_error.py` (seed 0, 200 captures a row, same
captures as 12-18 and 12-19; whole and packet columns unchanged). Strong
cells column, RMS degrees, before and after:

    elements  snr_db  12-19   12-20
           2     -20   2.16    1.51
           2     -15   0.90    0.64
           2     -10   0.50    0.36
           2       0   0.15    0.10
           2      10   0.05    0.04
           4     -20   0.93    0.62
           4     -15   0.34    0.25
           4     -10   0.18    0.12
           4       0   0.05    0.03
           4      10   0.02    0.01

The cells are now at or below the whole capture at every SNR (at 10 dB
both are 0.04 for two elements and 0.01 for four), so the high SNR loss
noted on 12-19 is gone. Breakdown is unchanged between -25 and -20 dB.
The table takes about 8 minutes now against 3, from four times the
frames.

## 2026-12-21

MUSIC on the strong cells. `music_spectrum` takes the covariance of the
kept cells across the elements, splits off the noise subspace (every
eigenvector past the number of sources) and scans 1 over the steering
vector's projection on it; `music_bearings` scans every 0.5 deg and
narrows the peak three times by 20. With one source it is run on exactly
the cells the interferometer column uses, so the two columns differ only
in the estimator.

Seed 1 trial first, 60 captures a row:

    elements  snr_db  cells   music
           2     -20   1.82    1.82
           2     -15   0.55    0.55
           2       0   0.12    0.12
           4     -20   0.57    0.41
           4     -15   0.34    0.27
           4     -10   0.12    0.12
           4       0   0.04    0.03

The two element rows are the same to every digit. That is expected once
written out: with two elements the noise eigenvector is at right angles
to the principal one, and the principal one's phase step is the angle of
the cross term, which is what `phase_bearing` takes. Now a test
(`test_two_element_music_is_the_interferometer`).

With four elements MUSIC is better at low SNR and about level at high.
At high SNR the interferometer reads like the two end elements, a phase
slope from 2 of 4 points; a fit over all four would have sqrt(5 / 4.5),
about 5 %, less error, below what 200 captures can show. At low SNR the
interferometer's noise x noise terms come in (2026-12-18) and the
eigenvector of the covariance holds up better.

`python experiments/bearing_error.py` (seed 0, 200 captures a row, same
captures as 12-18 to 12-20; the other three columns repeat 12-20). RMS
degrees, four elements:

    snr_db   cells   music
       -25   40.95   40.51
       -20    0.62    0.47
       -15    0.25    0.20
       -10    0.12    0.12
        -5    0.06    0.06
         0    0.03    0.03
        10    0.01    0.01

Breakdown is unchanged between -25 and -20 dB: MUSIC cannot help when
the cells it is given are noise. For one emitter MUSIC is a small gain
at -20 to -15 dB. Where it should matter is two emitters at once, where
the interferometer reads a weighted mix (unit test with two emitters 25
deg apart: MUSIC within 0.5 deg of both, the phase step between them).
That case is not in the table yet.

## 2026-12-22

Two emitters at once, four elements: the drone link plus either a second
link or Bluetooth in every slot, at a known separation. The estimators
get all the strong cells of the capture, both emitters' together.
An emitter counts as found when a bearing lands within 2 deg of it.
`python experiments/two_emitters.py --jobs 4` (seed 0, 100 captures a
row, new captures). Share of captures with both found by MUSIC told
there are two sources:

    second     link_db  2nd_db   5 deg  10 deg  20 deg  40 deg
    link           -15     -15    0.05    0.67    1.00    1.00
    link           -10     -10    0.20    0.96    1.00    1.00
    link             0       0    0.90    1.00    1.00    1.00
    link           -10       0    0.36    0.99    1.00    1.00
    bluetooth      -15     -15    0.01    0.39    0.92    1.00
    bluetooth      -10     -10    0.06    0.82    0.99    1.00
    bluetooth        0       0    0.90    1.00    1.00    1.00
    bluetooth      -10       0    0.32    0.94    1.00    1.00

The interferometer never finds the drone link when the other emitter is
a link, equal or 10 dB stronger, at any separation. With Bluetooth 5 deg
away it does in 0.62 to 0.94 of captures at equal power. Bluetooth has
only about a quarter of its packets inside the 20 MHz, so the mix leans
to the link, and at 5 deg a small lean is inside the 2 deg limit; at
20 deg it is 0.02 or less.

MUSIC with the wrong number of sources:

* Told one with two there, it is about as bad as the interferometer, and
  nothing in the answer says so. It does find the link in 0.78 to 0.94
  of captures with Bluetooth 40 deg away at equal power.
* Told three with two there, it finds both a little less often from 10
  deg up (0.78 instead of 0.96 for two links 10 deg apart at -10 dB) and
  returns one or more bearings that belong to nothing. At 5 deg and low
  SNR it finds both more often than when told two (0.37 against 0.20 for
  two links at -10 dB), maybe only because a third bearing is one more
  chance to land within 2 deg.
* Told two with only the link there, it finds the link every time and
  adds one bearing that belongs to nothing, every time.

So a count that is too high costs a false bearing and a count that is
too low loses the emitter. The number of sources has to come from the
data. In the seed 1 trial (60 captures a row) the covariance eigenvalues
looked usable for that. Relative to the smallest one, in dB:

    link alone, -10 dB               14.0   0.5   0.3
    two links, -10 dB, 5 deg         13.8   1.5   0.2
    two links, -10 dB, 10 deg        13.5   4.2   0.2
    two links, -10 dB, 20 deg        12.6   8.3   0.2

In these rows the second eigenvalue stands out where MUSIC can separate
the two, and is close to the noise where it cannot.

## 2026-12-23

The number of emitters now comes from the data: `count_sources` in
`array.py`, the minimum description length criterion of Wax and Kailath
(1985) on the covariance eigenvalues of the strong cells.

The first idea was simpler: count the eigenvalues more than some dB
above the smallest. Seed 1 trial, 100 captures a row, share counted
right:

    capture                     0.75 dB   1 dB  1.5 dB   2 dB    MDL
    link alone, -20 dB             0.21   0.50    0.95   1.00   1.00
    link alone, -10 dB             0.95   1.00    1.00   1.00   1.00
    two links, -15 dB, 10 deg      1.00   1.00    0.93   0.73   1.00
    two links, -10 dB, 5 deg       1.00   0.90    0.61   0.11   0.96
    link + Bluetooth, -15, 10 deg  0.97   0.91    0.73   0.43   0.85

No fixed ratio does for all of them. A link at -20 dB leaves about 600
cells and at 0 dB about 5400, so the noise eigenvalues spread by up to
1.7 dB in one and 0.8 in the other. MDL has the number of snapshots in
it and needs no level picked by hand.

It does need the right number of snapshots. The cells come from frames a
quarter frame apart, so they are not independent. With every cell
counted, MDL saw a second emitter beside a lone link in 1 to 8 of 100
captures at each SNR from -20 to 20 dB. With the count divided by 4 (nfft
/ hop) it did so in none of the 600. The factor is the frame overlap, not
a fitted number; 8 and 16 also gave none, but lost close pairs (0.84 and
0.60 for two links 5 deg apart at -10 dB).

`python experiments/two_emitters.py --jobs 4` (seed 0, 100 captures a
row, same captures as 12-22 and the old columns repeat exactly). The new
columns run MUSIC with the counted number. The count is right in every
capture of 30 of the 35 rows, including all three with the link alone,
where the false bearing of "told two" is gone. The other five, with both
found by MUSIC told two beside it:

    second     link_db  2nd_db  sep   n ok   both   both, told 2
    link           -15     -15    5   0.21   0.03           0.05
    link           -10     -10    5   0.94   0.20           0.20
    bluetooth      -15     -15    5   0.01   0.00           0.01
    bluetooth      -15     -15   10   0.83   0.39           0.39
    bluetooth      -10     -10    5   0.67   0.05           0.06

Where the count fails, MUSIC told the right number mostly could not
separate the pair either, so counting costs at most 2 captures in 100.
The count goes further down than the bearings do: two links 5 deg apart
at -10 dB are counted as two in 0.94 but both placed within 2 deg in
only 0.20.

When a close pair is counted as one, a single bearing comes back, for
two links from somewhere between them, and nothing in the answer marks
it as a mix.

## 2026-12-25

`experiments/detection_curves.py` takes `--jobs`. The captures are still
drawn in turn from one generator and only the detectors run in the pool,
so the old numbers stay comparable. On a small run (120 noise captures, 4
per row) the old script and the new one with 1 and 4 jobs printed the
same bytes. The other way, a generator per row as in `two_emitters.py`,
would have changed every table.

Both full runs again, seed 0, on 4 cores: centred 19 min, `--wifi-fc-mhz
15 --wifi-db -10 -6 0` 14 min. Every README number these two runs give
came out as printed there, and the figure file is byte for byte the same.
The 5 and 10 MHz off-centre runs and `tile_bank.py` were not rerun.

The second run also draws new carrier and Bluetooth captures, since the
generator is further along by then, and that shows what 200 captures are
worth. Bank column, same conditions, centred run against the other:

    carrier   -27 dB     0.225   0.250
    carrier   -25 dB     0.065   0.035
    Bluetooth -15 dB     0.985   0.975
    Bluetooth -10 dB     1.000   0.985
    Bluetooth   0 dB     0.330   0.310
    Bluetooth  20 dB     0.650   0.660

The README quoted the Bluetooth ranges from the centred run alone, "0.985
or more" at -15 and -10 dB. It now gives the range over both.

## 2026-12-26

`tile_bank.py` takes `--jobs` too, done the same way as yesterday: a small
run printed the same bytes from the old script and from the new one with 1
and 4 jobs. The full run, seed 0, took 7 min with 4 jobs. Its fixed and
bank numbers match those listed on 12-03, and the carrier table is the one
of 12-04 number for number.

`detection_curves.py` with the Wi-Fi 5 and 10 MHz off centre (`--jobs 4
--wifi-fc-mhz 5 --wifi-db -10 -6 0`, 12 min each), the runs left out since
the 12-08 mask. Link at -20 dB, then Wi-Fi alone, worst level:

                    masked           bank
    Wi-Fi dB      5 MHz  10 MHz    5 MHz  10 MHz
    -10           0.995  1.000     0.955  0.965
     -6           0.990  0.990     0.940  0.945
      0           0.995  0.995     0.955  0.970
    Wi-Fi alone   0.015  0.030     0.025  0.015

From -15 dB link SNR up the bank is 1.000 in every cell and masked 0.990 or
more. At 5 MHz with -6 dB Wi-Fi the bank is 5 points under the masked tile;
the README said 4 at most. The two new draws of the Bluetooth table widen
its ranges again: 0.96 to 0.99 at -15 and -10 dB for both detectors here,
and 0.28 to 0.705 for the bank at 0 to 20 dB.

The bank's gain was overstated. "1 to 2 dB" on 12-03 was read off a 3 dB
grid. In 1 dB steps (`tile_bank.py --snr-db -28 ... -15`, seed 0, 200
captures a cell), SNR where each detector reaches 0.5 and 0.9, straight
line between steps:

                 fixed            bank            gain
    packet      0.5     0.9     0.5     0.9     0.5   0.9
    0.125 ms   -16.8   -15.5   -17.8   -16.6    1.0   1.1
    0.25 ms    -19.7   -18.4   -19.9   -18.8    0.2   0.4
    0.5 ms     -22.4   -21.1   -22.1   -21.0   -0.3  -0.2
    1 ms       -23.5   -22.3   -23.9   -22.8    0.3   0.5
    2 ms       -24.5   -23.2   -25.7   -24.4    1.2   1.2

So about 1 dB at 4 times the length either way and 0.5 dB or less at 2
times. The quiet test turned down one link the bank had found, a 2 ms
packet at -19 dB, the first in any run of this script. This script leaves out the side check. With it, as `bank_detect`
runs, a trial on the 0.5 ms packet (seed 1, 400 captures a step from -24 to
-20 dB) puts the bank 0.4 dB behind the masked tile at 0.5 and 0.6 dB at
0.9. The README had 0.7, from the 2 to 3 dB steps of the detection table.

## 2026-12-27

Each bearing now has a label. Two ways were tried on seed 1, 25 captures a
case, link with Bluetooth or a second link at 10, 20 and 40 deg.

The first took the tile `bank_detect` finds on element 0 and the phase step
of that tile's cells over the elements. It names one emitter per capture.
With a second link on the air, label and bearing were right in 0.68 to 1.00
of captures, as the tile holds one packet and some of whatever else shares
its cells. The link alone at -20 dB was right in 0.64, against 1.00 for the
other way, since one 0.5 ms tile is a fifth of the packets in the capture.

The second finds the bearings from all strong cells as before, and splits
the capture with the pseudo-inverse of the steering matrix. The detector
and classifier run on each output. It labels both emitters, and both were
right in 1.00 for two links at 20 deg or more, so this is the one kept
(`split_emitters`, `label_emitters`).

`experiments/labelled_bearings.py --jobs 4`, seed 0, 100 captures a row,
9 min. Share with the right label within 2 deg, first the drone link, then
the second emitter:

    link / 2nd dB    10 deg       20 deg       40 deg
    second link
    -15 / -15        0.77 0.76    1.00 1.00    1.00 1.00
    -10 / -10        1.00 0.99    1.00 1.00    1.00 1.00
      0 /   0        1.00 1.00    1.00 1.00    1.00 1.00
    -10 /   0        0.99 1.00    1.00 1.00    1.00 1.00
    Bluetooth
    -15 / -15        0.84 0.24    0.99 0.90    1.00 1.00
    -10 / -10        0.99 0.76    1.00 0.98    1.00 0.93
      0 /   0        1.00 0.38    1.00 0.02    1.00 0.26
    -10 /   0        0.97 0.35    1.00 0.08    1.00 0.13
    Wi-Fi (right means a bearing and no label)
      0 /   0        1.00 0.98    1.00 0.98    1.00 0.99
    -10 /   0        0.82 0.88    1.00 0.96    1.00 0.97

The link alone is 1.00 from -20 to 0 dB. Wi-Fi at -10 and -15 dB is too
weak for the strong cells and gets no bearing in most captures (at most
0.06 do), and the link beside it is 1.00 in all six rows. At 0 dB from 20
deg up, 0.02 of the Wi-Fi bearings at most were labelled anyway.

Strong Bluetooth gets its bearing but no label. On 25 captures of Bluetooth
alone at 0 dB (seed 5) the side and quiet checks passed every one and the
width check 0.32 on one element and 0.16 in the beam, with a median of 13
bins against the limit of 12. The beam makes it worse, probably because 6 dB
less noise uncovers more of the skirts. The limit was set on 11-22 against the
control link and Wi-Fi, before there was Bluetooth. Next: how far it can go
up before Wi-Fi passes.

## 2026-12-28

The width limit goes from 12 to 16 bins. Trial on seed 1, 200 captures a
row, bank thresholds from 1000 noise captures: the width of every capture
that the bank, the side check and the quiet check passed.

                      min  median  max    pass at 12   14     15     16
    link, any SNR       2   3 to 6   8      0.985 to 1.000 at all four
    500 kbaud link      2   3 to 9  12      no change from 12 up
    Bluetooth  0 dB     6    13     16        0.260  0.895  0.965  0.990
    Bluetooth 10 dB    10    13     14        0.465  0.990  0.990  0.990
    Bluetooth 20 dB    11    12     14        0.635  0.990  0.990  0.990

In a beam on a 4 element array, with a link 20 deg away, 100 captures at
0 dB: 0.11 at 12 and 0.99 at 16. The missing one is
probably a capture without a packet in the band (1.2 % have none, 12-09).

Wi-Fi did not set an upper bound where I expected it. Centred, 5, 10 and 15
MHz off, from -10 to 20 dB, the widest capture that got as far as the width
check was 5 bins, so those are noise and any limit gives the same rate. The mask
has taken the rest. The limit does its work when only a strip of the
channel is inside the capture, too narrow for the mask. Share of
captures that pass, Wi-Fi alone at 0 dB (200 captures at 17.5 and 17 MHz,
60 at the other two, with thresholds from 300 noise captures):

    offset     inside     12     16     no limit
    17.5 MHz   0.8 MHz   0.865  0.865  0.865
    17.2 MHz   1.1 MHz   0.25   0.83   0.83
    17 MHz     1.3 MHz   0.025  0.73   0.82
    16.8 MHz   1.5 MHz   0.02   0.08   0.57

So 12 bins already let a strip under about 0.9 MHz through, which was not
written down anywhere, and 16 moves that to about 1.3 MHz. With the capture
on 2441 MHz the narrowest cut channel is channel 10, 2.3 MHz of it inside,
and with a channel 16 MHz off 4 of 60 captures passed at 0 dB and 3 of 60 at
10 dB, all 1 to 4 bins wide, so the limit has no part in it. On 2440 MHz it
is 1.3 MHz of channel 10. I took 16 for Bluetooth and list the strip as a
limit. A check that the emitter does not touch the band edge would deal with
both widths; not tried.

Full runs, seed 0. detection_curves.py centred and 15 MHz off are the
README's commands. For 5 and 10 MHz off only the Wi-Fi alone and Bluetooth
tables were worked out again, on the same captures: a higher limit can only
add detections, so the link rows cannot have dropped. The link, carrier
and mixed tables did not change in any row the README quotes, and Wi-Fi
alone stays at 0.030 or less for masked and 0.025 or less for the bank. The
figure is the same file. Bluetooth alone, lowest of the four runs:

    snr_db    masked   bank    bank with 12 bins (12-26)
      0       0.940    0.980   0.28 to 0.71 over
     10       0.975    0.975   0 to 20 dB
     20       0.995    0.995

classify_links.py: every link row and the -15 and -10 dB Bluetooth rows as
before. Bluetooth at 0 and 20 dB is now found in nearly every capture with a
packet, and called Bluetooth in 97 of 100 and 97 of 97 (every slot), 94 of
95 and 95 of 96 (60 %), 62 of 62 twice (30 %). At 0 dB with every slot in
use it was 0.91 before, on few captures.

`labelled_bearings.py --jobs 4`, seed 0, same captures as 12-27. The second
link and Wi-Fi rows and the link alone repeat exactly. Bluetooth, share with
the right label within 2 deg, drone link then Bluetooth, with the Bluetooth
share of 12-27 in brackets:

    link / BT dB     10 deg              20 deg              40 deg
    -15 / -15        0.85 0.24 (0.24)    0.99 0.90 (0.90)    1.00 1.00 (1.00)
    -10 / -10        0.99 0.76 (0.76)    1.00 1.00 (0.98)    1.00 1.00 (0.93)
      0 /   0        1.00 1.00 (0.38)    1.00 0.99 (0.02)    1.00 1.00 (0.26)
    -10 /   0        0.97 0.99 (0.35)    1.00 1.00 (0.08)    1.00 1.00 (0.13)

So the missing label was the width limit and nothing else. What is left at 10
deg and -15 dB is the bearings, as before.

`tile_bank.py` gives the same numbers as listed on 12-03 and 12-04.

## 2026-12-30

The strip of Wi-Fi at the band edge is turned down now. `edge_level` takes
the tile's frames and looks for a gap between the tile and each edge: the
lowest mean of 4 adjacent bins, over the tile's level. A cut channel fills
every bin up to the edge.

Trial on seed 1, 60 captures a row, thresholds from 1000 noise captures,
Wi-Fi alone at -5, 0 and 10 dB with the channel 16.8 to 17.5 MHz off. Of
what the bank passed, the 5th percentile of the level was 0.24 or more in
every row. Links and Bluetooth with channels up to 9 MHz gave 0.13 at most.
Blocks of 2 bins read down to the noise on some strips, probably in a dip
between two subcarriers, which are 4 bins apart. Blocks of 8 give 1 to some
Bluetooth packets at 9.5 MHz. I took 4 bins and a cut of 0.2.

The levels cannot come from the masked spectrogram, which the other checks
use. At 10 dB the mask takes part of the strip and leaves a gap. Share of
Wi-Fi captures still passed at 10 dB, levels from the masked and from the
plain spectrogram: 0.55 and 0 at 17 MHz, 0.72 and 0 at 16.8 MHz. So the
tile comes from the masked one and the levels from the plain one.

How close to the edge a real packet may sit, 100 captures a row, share the
check keeps of what the bank found:

    channel at         9.4     9.5     9.6     9.7 MHz
    link, -20 dB       1.00    1.00    0.96    0.39
    link, 0 dB         1.00    1.00    1.00    0.53
    Bluetooth, -15 dB          0.95
    Bluetooth, 0 dB            1.00

`detection_curves.py --jobs 4 --wifi-fc-mhz 17 --wifi-db 0`, seed 0, 1.3 MHz
of the channel inside, 12 min. Bank column without the check and with it:

    snr_db   Wi-Fi alone       link + 0 dB Wi-Fi
     -20     0.005  0.005      0.820  0.200
     -15     0.010  0.010      1.000  1.000
     -10     0.055  0.025      1.000  1.000
      -5     0.650  0.045      1.000  1.000
       0     0.710  0.000      1.000  1.000
      10     0.780  0.000      1.000  1.000

The drop from 0.820 to 0.200 costs no links. In the trial with that mix, 81
of 100 captures were detected without the check, and in 63 of them the
winning tile was the Wi-Fi strip. All but one of the 63 are turned down now,
and the 18 on the link stay. Finding the link there would take a second
look, at the next strongest tile once the strip is out of the way.

The README's two detection commands again at seed 0. Centred, every rate it
quotes repeats and the figure is the same file. 15 MHz off, Wi-Fi alone at
-10 dB goes from 0.025 to 0.020 for the bank, and the other quoted rates
repeat. 5 and 10 MHz off were not run in full. In the trial mix (seed 1,
link at -20 and -15 dB, 0 dB Wi-Fi) the check turned down no link at either.

`labelled_bearings.py` and `classify_links.py` repeat every row of 12-28.

An array gets the link back when the two are far enough apart. Trial on seed 1, the link and the 0 dB
strip (17 MHz off) at different bearings, four elements, 100 captures a row.
Share with the link's bearing within 2 deg and labelled link, share with any
label on the strip, and detections by one element alone:

    link      apart     link right   strip labelled   one element
    -20 dB    10 deg    0.08         0.23             0.10
    -20 dB    20 deg    0.64         0.00             0.18
    -20 dB    40 deg    0.96         0.00             0.16
    -15 dB    10 deg    0.90         0.04             1.00
    -15 dB    20 deg    1.00         0.00             1.00
    -15 dB    40 deg    1.00         0.01             1.00

At 10 deg and -20 dB the strip still picks up a label in 0.23. I have not
looked into why.

A file can be scanned now: `python -m rfdrone.scan`. Until today the
detectors only ran inside the experiment scripts. The command needs the
bank thresholds without drawing 2000 noise captures first, so they are
stored, from the draws `detection_curves.py` makes at seed 0.

Two things a file has that the simulator's captures do not. The first is
the spike at the centre frequency of a direct conversion receiver. With a
constant 3 dB over the noise power added, the bank found the link in 0 of
100 captures at -22, -20 and -15 dB: the spike is the strongest tile, the
quiet check turns it down and the link is never looked at. Taking the mean
off each block brings back every one. The second is few bits. Share found
and labelled link, 100 captures a row on seed 1, captures rounded to 8 bit
integers with the noise at the given rms (counts, I and Q together):

    snr_db   no rounding   rms 12   rms 4   rms 2
     -22        0.48        0.44     0.43    0.39
     -20        0.94        0.94     0.94    0.88
     -15        1.00        1.00     1.00    1.00

So 8 bits are plenty as long as the gain puts the noise over a few counts.
Strong signals clipping were not tried.

One second of 8 bit file, half noise and half link at -15 dB: 50 lines in
the 50 blocks with the link, none in the others, in 8 s on one core.

## 2026-12-31

Every table so far has level noise across the 20 MHz, and a receiver's
filter does not leave it level. `hackrf_transfer` even sets it to 0.75 of
the sample rate or less unless told otherwise (its help text for `-b`), so
15 MHz of a 20 MS/s file. `experiments/receiver_filter.py`, seed 0, 200
blocks a row, Butterworth power response 3 dB down at 7.5 MHz. With a link,
the share labelled link; without, the share with any detection:

    order  link_db  wifi_db   as is  levelled
     none        -        -   0.010     0.010
     none      -20        -   0.905     0.890
     none        0        -   1.000     1.000
     none        -        0   0.005     0.045
     none      -15        0   0.940     0.935
        3        -        -   0.000     0.015
        3      -20        -   0.200     0.955
        3        0        -   1.000     1.000
        3        -        0   0.010     0.015
        3      -15        0   0.505     0.970
        8        -        -   0.000     0.015
        8      -20        -   0.090     0.930
        8        0        -   0.590     1.000
        8        -        0   0.025     0.015
        8      -15        0   0.505     0.935
       20        -        -   0.000     0.000
       20      -20        -   0.135     0.945
       20        0        -   0.410     1.000
       20        -        0   0.005     0.025
       20      -15        0   0.580     0.910

So the scan command as it stood on 12-30 would have missed most weak links
in a file from such a receiver, and even a 0 dB link in about half the
blocks behind the steeper filters. The mask is what breaks. Its rises were
set on level noise, and in a sub-band on the filter's slope the lower
quartile falls on the few lowest bins, which spread far more.

The command now measures the noise per bin over the file and filters it
level. The first version filtered each block by itself with an FFT, which
wraps the end of a block onto its start. The jump there is a click, and
the filter raises the stopband part of it by as much as it raises the
noise, so blocks now carry 1024 samples of their neighbours each side. In
the trials this made little difference to the false alarms.

What levelling costs: with Wi-Fi and no filter, false alarms go from 1 to
9 in 200. In a trial with a filter that falls 40 dB in about 1.5 MHz the
false alarm rate was 0.057 (300 blocks of noise). The bins at 7.9 MHz, on
the slope, come out 0.4 dB high there, and in a run with shorter files
about a third of the false alarms sat near them. Neither is fixed.

The classifier has only ever seen one Bluetooth network at a time. Trial on
seed 1: two of them added up, each 10 dB over the noise, the second one's
slots shifted, 100 captures a row through `scan_block`:

    slots used   shift     link   bluetooth   nothing
    60 %         one only  0.01     0.89       0.10
    60 %         0 us      0.01     0.99       0.00
    60 %         100 us    0.06     0.93       0.01
    60 %         200 us    0.59     0.38       0.03
    60 %         312 us    0.78     0.21       0.01
    100 %        one only  0.00     1.00       0.00
    100 %        0 us      0.00     0.98       0.02
    100 %        100 us    0.06     0.92       0.02
    100 %        200 us    0.77     0.22       0.01
    100 %        312 us    0.90     0.08       0.02

Both slot measurements take every burst in the capture to be on one clock.
Two clocks half a slot apart cancel in the slot lock. An idea to try: look
for the second grid in the starts that miss the first. Bluetooth Low Energy
(40 channels 2 MHz apart, bluetooth.com, "Bluetooth Technology Overview")
has no generator here yet.

## 2027-01-01

Took up the idea from yesterday: look for a second slot grid. Trial first, on
seed 1, 100 captures a row, the starts and burst lengths stored so that
rules could be compared on the same captures. The starts are sorted by phase
on the slot and split into two runs round the circle, two starts or more in
each, for the largest sum of the two vector lengths over n. Share called a
link at 0 dB, every slot used, clocks 312 us apart:

    no check              0.93
    lock 0.90, 4 starts   0.13
    lock 0.95, 4 starts   0.20
    lock 0.95, 5 starts   0.24
    lock 0.97, 5 starts   0.32
    lock 0.95, 6 starts   0.31

Four starts are too few. A 500 kbaud link with a 2.2 ms dwell gives four, and
they pair up at 0.95 in most captures: it fell from 1.00 to 0.14. With five
required it stays at 1.00. At 0.90 the wide links lose up to 4 points at
-15 dB, at 0.95 up to 3. Took 0.95 and 5.

That still gave away one link completely. A dwell of 1.5625 ms is 2.5 slots, so
every other hop falls on the same grid and the two grids are half a slot apart,
exactly what two networks look like: 1.00 down to 0.02 at 0 dB. What differs
is the spacing. The link's gaps are all one period, or a whole number of them
where a start was missed. Two networks half a slot apart also keep to
multiples, but of half a slot, so the shortest gap has to be 1.25 slots or
more for the rule to count. With a tolerance of 3 frames the link came back to
0.48 to 0.74, with 6 to 0.93 to 0.99, with 8 to 1.00, and the two
networks did not move by more than 0.01 even at 12. Took 8.

`experiments/two_networks.py`, seed 0, which the cuts were not picked on. Share
of the detected captures called a link, without the check and with it:

    on the air                            -15 dB       -10 dB         0 dB        10 dB
    one network, every slot            0.16 0.16    0.01 0.01    0.00 0.00    0.00 0.00
    one network, 60 % of slots         0.16 0.16    0.01 0.01    0.01 0.01    0.00 0.00
    two, every slot, 0 us apart        0.20 0.18    0.02 0.02    0.01 0.01    0.01 0.01
    two, every slot, 100 us apart      0.24 0.20    0.08 0.08    0.04 0.04    0.06 0.06
    two, every slot, 200 us apart      0.84 0.53    0.82 0.22    0.80 0.11    0.83 0.10
    two, every slot, 312 us apart      0.96 0.59    0.88 0.23    0.91 0.24    0.93 0.19
    two, 60 %, 0 us apart              0.17 0.16    0.01 0.01    0.04 0.04    0.00 0.00
    two, 60 %, 100 us apart            0.30 0.27    0.06 0.06    0.09 0.09    0.04 0.04
    two, 60 %, 200 us apart            0.67 0.52    0.62 0.32    0.64 0.36    0.55 0.29
    two, 60 %, 312 us apart            0.81 0.69    0.80 0.52    0.72 0.35    0.83 0.47
    500 kbaud, 2 ms dwell              1.00 1.00    1.00 1.00    1.00 1.00    1.00 1.00
    400 kbaud, 1.25 ms dwell           1.00 1.00    1.00 1.00    1.00 1.00    1.00 1.00
    500 kbaud, 1.5625 ms dwell         1.00 0.96    1.00 0.99    1.00 1.00    1.00 1.00
    500 kbaud, 1 ms dwell              1.00 1.00    1.00 1.00    1.00 1.00    1.00 1.00
    500 kbaud, 4 ms dwell              0.34 0.34    0.18 0.18    0.17 0.17    0.14 0.14
    500 kbaud, 2 ms + Bluetooth        0.99 0.99    0.99 0.99    0.99 0.99    0.99 0.99
    250 kbaud, 2 ms + Bluetooth        1.00 1.00    1.00 1.00    1.00 1.00    1.00 1.00

Two networks on one clock (0 us) do not need the check: 0.04 or less from
-10 dB up either way. The 60 % rows gain least, as those captures often hold
fewer than five starts. The check never fires with a 500 kbaud link and a
network in the same capture, at equal power.

The 4 ms dwell row is not about the check. That link is wide and starts only two
or three packets in 10 ms, so the core fraction decides alone and says
Bluetooth. The classifier table had a 4 ms dwell only at 250 kbaud and a wide
link only with shorter dwells, so this did not show. Written into the limits.

Reran the older tables that go through the classifier, all at seed 0.
`labelled_bearings.py`: every quoted figure repeats. `classify_links.py`: one
Bluetooth capture at -15 dB with every slot used moved from link to
Bluetooth (11 link, 88 Bluetooth), and the link totals are as they were.
`receiver_filter.py`: with no filter the -20 dB link is
labelled link in 0.895 of blocks as received and 0.880 levelled, where it was
0.905 and 0.890, and behind the 3rd order filter as received 0.195, where it
was 0.200. Nothing else moved. So the check costs the plain link 2 blocks in
200 that close to the floor. I have not looked at those blocks; the likely
way is a core fraction pulled under 0.85 by noise, with noise starts that
happen to pair up.

## 2027-01-02

The 500 kbaud link with a 4 ms dwell, called Bluetooth most of the time on
01-01: the classifier sees two or three starts in 10 ms, and a recording
has more. Trial on seed 1, 25 captures a row at -15 and 0 dB: emitter found
in 10 ms as before, slot lock, misfit and the two network check measured
over 10, 30 or 50 ms around it. The 4 ms dwell was labelled link in 0.24
and 0.32 of captures with 10 ms and in all of them with 30 or 50. So 30,
one block either side.

Two Bluetooth networks (every slot, 312 us apart) got better at 0 dB, 0.24
to 0.08 called link, and worse at -15 dB, 0.68 to 0.88. Over 30 ms there are
about 22 starts there, and with that many noisy ones the pooled lock rarely
gets to 0.95. Running the check on the 10 ms block too, and taking either
yes, gave 0.58 at -15 dB where 30 ms alone gave 0.78 and 10 ms alone 0.66
(seed 2, 60 captures). It costs the link with the 2.5 slot dwell 0.05
there, 0.98 to 0.93. Kept it: I expect two networks in range far more often
than that one dwell.

`experiments/two_networks.py`, seed 0, now cuts its 10 ms from the middle of
30, so the captures are new ones. Share called a link, over 10 ms and over 30:

    on the air                         -15 dB     -10 dB       0 dB      10 dB
    one network, every slot         0.17 0.13  0.00 0.00  0.01 0.01  0.00 0.00
    one network, 60 % of slots      0.18 0.12  0.00 0.00  0.02 0.02  0.00 0.00
    two, every slot, 0 us apart     0.16 0.14  0.01 0.00  0.02 0.01  0.01 0.01
    two, every slot, 100 us apart   0.11 0.09  0.07 0.02  0.11 0.04  0.04 0.01
    two, every slot, 200 us apart   0.51 0.58  0.25 0.10  0.26 0.05  0.13 0.03
    two, every slot, 312 us apart   0.61 0.60  0.23 0.10  0.28 0.08  0.26 0.08
    two, 60 %, 0 us apart           0.16 0.18  0.03 0.02  0.02 0.02  0.00 0.00
    two, 60 %, 100 us apart         0.20 0.15  0.12 0.04  0.07 0.02  0.10 0.00
    two, 60 %, 200 us apart         0.63 0.60  0.35 0.07  0.35 0.01  0.34 0.00
    two, 60 %, 312 us apart         0.57 0.63  0.39 0.16  0.40 0.05  0.46 0.04
    500 kbaud, 2 ms dwell           1.00 1.00  1.00 1.00  1.00 1.00  1.00 1.00
    400 kbaud, 1.25 ms dwell        0.99 0.99  1.00 1.00  1.00 1.00  1.00 1.00
    500 kbaud, 1.5625 ms dwell      0.95 0.94  1.00 0.95  1.00 1.00  1.00 1.00
    500 kbaud, 1 ms dwell           1.00 1.00  1.00 1.00  1.00 1.00  1.00 1.00
    500 kbaud, 4 ms dwell           0.34 1.00  0.22 1.00  0.23 1.00  0.20 1.00
    500 kbaud, 8 ms dwell           0.10 0.92  0.00 0.95  0.00 0.99  0.00 0.99
    500 kbaud, 16 ms dwell          0.10 0.12  0.06 0.06  0.00 0.00  0.01 0.01
    500 kbaud, 2 ms + Bluetooth     0.97 0.99  0.98 1.00  1.00 0.99  0.97 0.99
    250 kbaud, 2 ms + Bluetooth     1.00 1.00  0.99 1.00  0.99 1.00  1.00 1.00

The 8 ms dwell was not in the trial and comes out at 0.92 or more. With
16 ms there are about two starts in 30 ms, and the core fraction decides
alone again. The bank finds that link in only 68 of 100 captures, as some
10 ms stretches hold no packet.

`receiver_filter.py` at seed 0 goes through the same scan code. The false
alarm rows repeat, as the detector has not changed, and the link rows gain
more than I expected from a 250 kbaud link:

    order  link_db  wifi_db   levelled before   now
     none      -20        -             0.880   0.955
     none      -15        0             0.935   0.995
        3      -20        -             0.955   1.000
        3      -15        0             0.970   1.000
        8      -20        -             0.930   0.995
        8      -15        0             0.935   0.995
       20      -20        -             0.945   0.985
       20      -15        0             0.910   1.000

So most of what was missing there was found and then labelled Bluetooth.
Noise can pull the core fraction of a weak link under 0.85, and the slot
lock over 30 ms then puts it right.
