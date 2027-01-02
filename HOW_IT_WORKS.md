# How it works

## The problem

A small drone is flown over a radio link, and that link can be heard
before the drone is seen. In the 2.4 GHz band it is a weak, short, hopping
signal among Wi-Fi and Bluetooth. Given 10 ms of a 20 MHz wide SDR
capture, the code answers three questions: is a hopping link there, is it
Bluetooth instead, and, with a small antenna array, which direction does
it come from.

## The chain

```
capture, 200 000 complex samples (10 ms at 20 MHz)
  -> spectrogram, 781 frames x 256 bins             spectro.spectrogram
  -> scale down cells that a wideband burst raised  detect.wideband_cells
  -> strongest tile of 15 sizes, over threshold?    detect.bank_detect
     then side, width, quiet and band edge checks
  -> link or Bluetooth                              classify.classify_emitter

the same capture on every array element
  -> cells where some emitter stands out            array.cell_snapshots
  -> how many emitters                              array.count_sources
  -> a bearing for each                             array.music_bearings
  -> one capture per bearing, the others nulled     array.split_emitters
  -> the detector and classifier above on each      receiver.label_emitters
```

The first half needs only one antenna and answers for the strongest tile.
The bearing half takes every strong cell in the capture, whatever sent it.
The last two steps join them, so each bearing comes out with a label.

A spectrogram cell is 256 samples with a Hann window: 12.8 us by
78.1 kHz. SNR everywhere is packet power over the noise power in the
whole 20 MHz, so a "-20 dB" packet has a hundredth of the power of the
noise around it.

## Finding a link

**A tile the size of a packet.** Summed over the whole band, a packet
2 to 3 bins wide competes with the noise of all 256. About three quarters
of the simulated packet's power falls in two bins, so there its SNR per
cell is higher by

$$10 \log_{10}\left(\frac{256 \times 0.78}{2}\right) = 20\ \mathrm{dB},$$

and a -20 dB packet is level with the noise in its own cells. One cell at
0 dB says little, since the power of a noise cell is exponentially
distributed. The mean of 39 frames x 2 bins, one 0.5 ms packet, spreads
far less. The statistic is the highest such mean over the median cell. The
median of an exponential is $\ln 2$ times its mean, so an average noise
tile reads 1.6 dB and a tile holding a -20 dB packet about
$10 \log_{10}(2 / \ln 2) = 4.6$ dB. The threshold that 1 % of noise-only
captures pass is 4.27 dB, which puts the detection floor near -20 dB. The
wideband energy detector, kept as the baseline, needs -6 dB.

**A bank of sizes.** The 39 x 2 tile was tuned to the simulated packet,
which a receiver would not know. The bank has 15 tiles, 0.13 to 2 ms by 1
to 4 bins. Each has its own threshold, all at the same quantile of their
own noise-only values, set so that 1 % of noise captures pass any of them.
Comparing raw values would not work: a small tile has a higher noise peak
than a large one. More tiles mean more chances for noise, so each
threshold sits higher than it would alone, and the bank loses about 0.5 dB
on the 0.5 ms packet. It gains about 1 dB on packets 4 times shorter or
longer, and 0.5 dB or less on packets 2 times shorter or longer.

**The Wi-Fi mask.** A Wi-Fi burst raises whole stretches of the band at
once and a control packet raises 2 to 3 bins. The band is cut into
sub-bands of 32, 64, 128 and 256 bins, and each one's lower quartile bin,
averaged over 32 frames, is compared with its own quiet level, the 10th
percentile over the capture. The lower quartile hardly moves for a narrow
packet. The reference is a low percentile because the median turned out
to be a Wi-Fi frame whenever bursts filled more than half the capture, and
the mask then often flagged nothing. Flagged cells are divided by the level of
the cells around them rather than blanked: blanking also removed packets
that stood 4 dB over the Wi-Fi they were sent under.

**Four checks on the winning tile.** Each was added for a false alarm
or a miss that the tables showed:

* Side: if the bins on either side of the tile are clearly above the
  noise floor, the tile is measured against them instead. This removes
  Wi-Fi too weak for the mask.
* Width: at most 16 bins (1.25 MHz) may be occupied within 1.25 MHz of
  the tile. A strong Bluetooth packet reaches 16 and a control packet 12.
  Wi-Fi inside the band seldom gets this far, as the mask has already
  taken it out. What the check removes is a Wi-Fi channel mostly outside
  the capture, with a strip at the edge too narrow for the mask.
* Quiet: the tile's bins must fall back to the noise somewhere else in
  the capture. A hopping link leaves its channel and a carrier does not.
* Band edge: from the tile out to each edge of the capture, the lowest
  mean of 4 neighbouring bins must fall to 0.2 of the tile's level or
  less, over the noise. A Wi-Fi channel cut by the edge fills every bin up
  to it. A packet whose whole channel is inside leaves a gap. This gets
  the strips of 1.3 MHz or less that the width check lets through. It
  reads the spectrogram from before the mask, because the mask often takes
  the part of a strong strip nearest the edge and leaves a gap of its own.

## Link or Bluetooth

Bluetooth hops too, so the detector finds it, and should. Three
measurements on the winning tile tell it from a control link:

* Core fraction, the share of power within one bin of the peak: 0.93 for
  the 250 kbaud link, about 0.7 for Bluetooth at 1 Msym/s. It measures
  the symbol rate, so a 500 kbaud link looks like Bluetooth.
* Slot lock: every burst start $t_i$ becomes a phase on Bluetooth's
  625 us slot, and the lock is $|\frac{1}{n}\sum_i e^{2\pi j t_i / T}|$.
  It is near 1 when all starts sit on the grid. A 2 ms dwell is 3.2 slots,
  which gives 0.25 over four starts. A link that hops every 4 slots locks
  as well as Bluetooth does.
* Slot misfit, the share of burst pairs no Bluetooth packet type allows,
  such as a 0.5 ms packet with the next start two slots later. A packet
  longer than 366 us has to take three or five slots.

The answer is Bluetooth only when the first two agree and the third does
not object, with one exception. Two Bluetooth networks run on separate
slot clocks, and both slot measurements take every burst to be on one. So
when a wide emitter fails them, its starts are sorted by phase and split
into two runs $A$ and $B$ round the circle, the split that makes

$$\frac{1}{n}\left(\left|\sum_{i \in A} e^{2\pi j t_i / T}\right| +
\left|\sum_{i \in B} e^{2\pi j t_i / T}\right|\right)$$

largest. At 0.95 or more, over five starts or more, and with the misfit
inside each run under its cut, it is two networks. One thing can still pass
for that: a link that hops every 2.5 slots, whose starts fall on two grids
half a slot apart. Its hops are evenly spaced and the packets of two
networks are not, so evenly spaced starts stay a link.

Ten milliseconds can hold as few as two packets, and two starts say almost
nothing about a grid. `rfdrone.scan` therefore gives the classifier 30 ms,
the block and its neighbours, for the two slot measurements. The core
fraction still comes from the block alone. The check for two networks runs
on both stretches and either can say Bluetooth: near the floor 15 noisy
starts seldom reach a lock of 0.95, and five do more often.

The cuts are fixed, read off tables of the features on links with
different symbol rates, dwells and packet lengths, and tested on variants
that had no part in setting them.

## Bearing

Elements sit half a wavelength apart at 2441 MHz, 61 mm. A wave from
bearing $\theta$ off broadside reaches each element with a phase step of

$$\Delta\phi = \frac{2 \pi d}{\lambda} \sin\theta = \pi \sin\theta$$

over its neighbour. At half a wavelength the step stays within
$\pm\pi$ and every bearing has its own; wider spacing would give smaller
errors, but two bearings could share a step.

**The interferometer** reads the angle of
$\sum x_{k+1} x_k^*$ over all neighbouring pairs. It is the baseline: one
line, no scan, and close to as good as anything for one strong emitter.

**Strong cells first.** The raw samples carry the noise of the whole
20 MHz while the packet fills about 1 % of the band and a quarter of the
time. A steering phase survives an STFT, so each element goes through the
same STFT and only cells 3 dB over the median are kept, with the power
summed over elements and averaged over 205 us. This one step takes four
elements at -20 dB from 15.4 to 0.62 deg RMS. The choice of estimator
after it matters far less.

**MUSIC** (Schmidt 1986) is there for two emitters at once, where the
interferometer reads one mixed step. With $K$ emitters on $M$ elements,
the $M - K$ smallest eigenvectors $E_n$ of the covariance of the cells are
at right angles to every emitter's steering vector $a(\theta)$, so

$$P(\theta) = \frac{1}{\| E_n^H a(\theta) \|^2}$$

peaks at each bearing. It needs $K$, and a wrong $K$ either loses an
emitter or invents one.

**Counting emitters.** Noise alone gives equal eigenvalues, so the
question is how many of the smallest are equal to within chance. The
minimum description length rule (Wax and Kailath 1985) picks the $k$ that
minimises

$$n (M - k) \ln\frac{\mathrm{arithmetic\ mean}}{\mathrm{geometric\ mean}}
+ \frac{k (2M - k)}{2} \ln n$$

with the means over the $M - k$ smallest eigenvalues. A fixed ratio
between eigenvalues was tried first, and no ratio suited both a weak link
and a close pair. $n$ has to be the number of independent snapshots:
frames overlap by three quarters, so the cells count for a quarter each.

**A label for each bearing.** With the steering vectors of the bearings
found as the columns of $A$, the array receives $x = A s + n$, and

$$\hat{s} = A^{+} x$$

is the least squares estimate of what each emitter sent. Each row of the
pseudo-inverse $A^{+}$ is a beam on one emitter with a null on every other.
The detector and classifier then run on each row as if it came from one
antenna. Their thresholds still hold because they compare with the median
cell of the same capture, and the beam only changes the noise level.

The other way was to keep the tile found on one antenna and take the
bearing of its cells. That names the strongest emitter only, and in a trial
the label and bearing were right in 0.64 to 1.00 of captures with the link
alone or beside a second link (`NOTES.md` 2026-12-27).

A lone emitter gains 6 dB on the noise with four elements. For a close pair
the null falls next to the beam's own peak and costs noise: 10 deg apart
near broadside the output noise is 0.77 of one element's, at 5 deg 2.8
times.

## What is simulated

Everything: the project is simulation based, and `links.py`, `noise.py`
and `array.py` make every capture. What they assume, and where that
flatters the results:

* The control link is binary CPFSK, 250 kbaud with 50 kHz deviation, one
  0.5 ms packet per 2 ms dwell on 17 channels 1 MHz apart. These numbers
  are my assumptions for a radio of this kind, not a protocol. The packet
  has no Gaussian shaping, so its skirts are wider than a GFSK radio's.
* The link never uses a channel twice running. The quiet check relies on
  that.
* Wi-Fi is one channel of OFDM bursts with 802.11a numbers (Keysight
  89600B help, "802.11 OFDM Overview"), 2 ms long with a 5 ms mean gap:
  light traffic. Several networks, short frames and a crowded band are
  untested.
* Bluetooth is basic rate with one-slot packets and random hops. Channel
  plan from bluetooth.com, "Bluetooth Technology Overview"; modulation,
  slots and packet lengths from sharetechnote, "Bluetooth Frame
  Structure". Its hop sequence is not the specified one, and it does not
  hop around Wi-Fi as adaptive hopping would.
* The channel is a constant gain plus white noise. There is no
  multipath, fading, frequency offset, receiver spur or ADC clipping.
* The array is ideal, and this flatters the bearings. With two elements, a
  phase error $\delta$ between the channels moves the bearing by
  $\delta / (\pi \cos\theta)$, so 10 deg of uncalibrated phase is 3.2 deg
  of bearing at broadside. That is twice the 1.51 deg the table gives two
  elements at -20 dB. Reflections would add errors of their own, and
  MUSIC cannot separate a reflection from the signal it copies.

## Results

The README has the full tables and says how many captures each rate comes
from. The main figures, all seed 0:

* Detection at 1 % false alarms per capture, link alone at -20 dB: 0.99
  for the bank and 1.000 for the fixed tile, 200 captures. The energy
  detector has 0.010 there.
* The same with 0 dB Wi-Fi on the capture centre: 0.935 for the bank.
  Wi-Fi alone sets the bank off in 0.025 of captures or fewer.
* Bearing with four elements at -20 dB: 0.47 deg RMS with MUSIC on the
  strong cells, 200 captures. At -25 dB it breaks down, about where the
  detector does.
* Two links 10 deg apart at -10 dB each: both placed within 2 deg in 0.96
  of 100 captures. At 5 deg apart, 0.20.
* The drone link beside Bluetooth, a second link or Wi-Fi, 20 deg or more
  apart and from -15 to 0 dB: its bearing within 2 deg and labelled a link
  in 0.99 or more of 100 captures a case.

The classifier's confusion matrix over every emitter in its table, 100
captures sent per emitter and SNR, counting those the bank detected:

| sent | SNR | detected | called link | called Bluetooth |
|---|---|---|---|---|
| 8 tuned links | -15 dB | 800 | 781 | 19 |
| 5 held-out links | -15 dB | 500 | 475 | 25 |
| 3 Bluetooth loads | -15 dB | 258 | 29 | 229 |
| 8 tuned links | -10 dB | 800 | 796 | 4 |
| 5 held-out links | -10 dB | 500 | 500 | 0 |
| 3 Bluetooth loads | -10 dB | 261 | 3 | 258 |

One of the five held-out links, at 450 kbaud, was looked at while the slot
misfit was reworked, so it is no longer unseen data. Of 100 noise-only
captures the bank detected 5, and the classifier called 2 of them links
and 3 Bluetooth: it has no "nothing" answer.

## Repeating the numbers

Each command prints its table with the same numbers every time, as the
default seed is 0, for any `--jobs`. Times with `--jobs 4` are on 4 cores.
Install with `pip install -e .[dev,plot]` first.

| README | command | time |
|---|---|---|
| detection table, centred rows, and its figure | `python experiments/detection_curves.py --jobs 4 --plot figures/detection_vs_snr.png` | 20 min |
| detection, 15 MHz off centre | `python experiments/detection_curves.py --jobs 4 --wifi-fc-mhz 15 --wifi-db -10 -6 0` | 15 min |
| other packet lengths | `python experiments/tile_bank.py --jobs 4` | 7 min |
| spread of core fraction and slot lock | `python experiments/link_features.py` | 13 min |
| link or Bluetooth | `python experiments/classify_links.py` | 17 min |
| two Bluetooth networks | `python experiments/two_networks.py --jobs 4` | 16 min |
| bearing table and its figure | `python experiments/bearing_error.py --plot figures/bearing_error_vs_snr.png` | 10 min |
| two emitters, source count | `python experiments/two_emitters.py --jobs 4` | 5 min |
| bearings with labels | `python experiments/labelled_bearings.py --jobs 4` | 9 min |
| links behind a receiver's filter | `python experiments/receiver_filter.py --jobs 4` | 9 min |

The 5 and 10 MHz off-centre runs are the second command with another
`--wifi-fc-mhz`. The trial runs that set thresholds and cuts used other
seeds and are written up in `NOTES.md` under their dates.

## Limits and what would come next

* The detector gives one answer per capture, for its strongest tile. When
  that tile is a strip of Wi-Fi at the band edge, the capture is turned
  down, and a weaker link in it goes with it: 0.200 found at -20 dB beside
  a 0 dB strip 1.3 MHz wide. Going on to the next strongest tile is not
  done.
* The simulated passband is flat up to the edge everywhere but in
  `experiments/receiver_filter.py`. Behind a filter, a Wi-Fi strip that
  fades out before the edge would look more like a packet to the band edge
  check. That case has not been run.
* `rfdrone.scan` takes files at 20 MS/s only, since the tile sizes and
  thresholds are set for that rate and 10 ms blocks. It subtracts each
  block's mean, which removes the spike a direct conversion receiver
  leaves at its centre frequency, and divides out the noise level of each
  bin, measured over the whole file, which undoes the receiver's filter.
  `label_emitters` does neither. Other spurs stay in, and one stronger
  than the link hides it.
* On a single antenna the classifier gives one answer per capture, for the
  strongest tile. `label_emitters` needs the array.
* The nulls assume an ideal array. Phase errors between the channels would
  fill them in, and a strong emitter would then leak into the others'
  beams.
* Only a narrowband hopping link is looked for. A drone's OFDM video
  downlink is wideband, so the mask treats it as Wi-Fi.
* Two emitters 10 deg apart or less can be counted as one at low SNR,
  and the single bearing that comes back has nothing to mark it as a mix.
* A link as wide as Bluetooth, on its slot grid and with packets that fit
  its slots would be called Bluetooth.
* Two Bluetooth networks with clocks 200 to 312 us apart are still called
  a link in 0.13 to 0.28 of 10 ms captures from -10 dB up when they use
  every slot, and in 0.34 to 0.46 at 60 % of slots, where there are often
  fewer than the five starts the check needs. With the timing measured
  over 30 ms, as `rfdrone.scan` does, both are 0.16 or less. At -15 dB it
  is 0.51 to 0.63 either way. Three networks have not been tried.
  Bluetooth Low Energy, which has no 625 us slots, is not simulated at
  all. In a place with several Bluetooth devices, a "link" label needs a
  second look.
* A link as wide as Bluetooth that hops every 4 ms starts two or three
  packets in 10 ms, and is called Bluetooth in 0.66 to 0.80 of captures.
  `rfdrone.scan` measures the timing over 30 ms, which is enough for 4 and
  8 ms dwells but not for 16 ms: that one is called Bluetooth in 0.88 or
  more of captures. `label_emitters` still has only its 10 ms capture.
* In a scan the burst timing comes from the strongest bursts of the block
  and its neighbours. If a stronger emitter is on the air only in a
  neighbouring block, its timing is what the block's own emitter is judged
  on. That case has not been run.
* The simulated link hops to an exact period, and the check for even
  spacing allows 8 frames (0.1 ms). A 2.5 slot dwell with more jitter than
  that could pass for two networks. Jitter has not been tried.
* A 10 ms capture holds five dwells and about four Bluetooth packets, so
  the slot measurements rest on few starts. The scan uses 30.
  More than that has only had a small trial, at 50 ms (`NOTES.md`
  2027-01-02).

## Sources

* R. O. Schmidt, "Multiple emitter location and signal parameter
  estimation", IEEE Trans. Antennas and Propagation, vol. 34, no. 3,
  pp. 276-280, 1986.
* M. Wax and T. Kailath, "Detection of signals by information theoretic
  criteria", IEEE Trans. Acoustics, Speech, and Signal Processing,
  vol. 33, no. 2, pp. 387-392, 1985.
