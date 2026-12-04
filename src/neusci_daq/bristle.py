"""The Bristle simulator: a touch bristle worked as a lever by a linear actuator, and
the sensory neuron under it, which the simulated backend records like any input (see
the Bristle simulator page, and backends.SimulatedBackend).

- Actuator: its rod extends in proportion to the stimulator's voltage, `um_per_v` µm
  for each volt, and pushes the tip of the bristle. At 0 V the rod just touches the
  bristle; a negative voltage draws it back off the bristle, which then rests (a rod
  pushes, it doesn't pull). The rod takes ACTUATOR_MS to reach a new position.
- Lever: the stiff shaft turns about its socket. A push of D µm at the tip, `length_um`
  from the pivot, moves the short arm (`arm_um` long) x = D * arm / length against the
  tip of the neuron's dendrite: movement is divided, and force multiplied, by
  length / arm. The push stops at MAX_PUSH of the shaft's length.
- Channels: x strains the springs that hold the dendrite's channels shut. The fraction
  open is 1 / (1 + exp(-Z (x - xa - X_HALF) / KT)), a gating spring. The set point xa
  slides ADAPT of the way to x with time constant ADAPT_MS (adaptation), so a held
  push gives a burst, then slower steady firing or none.
- Neuron: the open channels pass current from the lymph around the dendrite (E_LYMPH)
  into a leaky membrane, I = G_MAX * open * (V - E_LYMPH), which fires at THRESHOLD_MV.
  The input records its membrane potential times `gain`, action potentials drawn as
  the Neural network simulator's are.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields

import numpy as np

from . import simulation as sim

KT = 4.1               # pN·nm, at room temperature
Z = 0.18               # pN: the gating force on one channel, per nm at the dendrite tip
X_HALF = 60.0          # nm: the movement that opens half the channels, before adaptation
ADAPT = 0.7            # how far the set point follows a held push
ADAPT_MS = 30.0
G_MAX = 3.0            # nS, with every channel open
E_LYMPH = 40.0         # mV: what drives the current through the channels
G_LEAK = 5.0           # nS
E_LEAK = -65.0         # mV
C_M = 50.0             # pF
THRESHOLD_MV = -50.0
RESET_MV = -68.0
REFRACTORY_MS = 2.0
NOISE_MV = 0.3         # membrane potential fluctuation (SD)
ACTUATOR_MS = 1.0
MAX_PUSH = 0.3         # of the shaft's length: where the push stops


@dataclass
class Bristle:
    input: str = ""             # the input that records the neuron ("" = not recorded)
    um_per_v: float = 10.0      # actuator: rod travel for each volt from the stimulator
    length_um: float = 300.0    # shaft: pivot to tip, where the rod pushes
    arm_um: float = 2.0         # short arm: pivot to the dendrite's tip
    gain: float = 10.0          # trace V per V of membrane potential
    noise_v: float = 0.005      # recording noise on the trace (RMS)


def validate(b: Bristle) -> None:
    if not b.length_um > 0 or not b.arm_um > 0:
        raise ValueError("The bristle's shaft and short arm need a length above 0")
    if b.arm_um >= b.length_um:
        raise ValueError("The short arm must be shorter than the shaft")
    if not b.um_per_v > 0:
        raise ValueError("The actuator's travel per volt must be above 0")
    if not b.gain > 0 or b.noise_v < 0:
        raise ValueError("The recording needs a gain above 0 and a noise of 0 or more")


def push_um(b: Bristle, volts: float) -> float:
    """How far the rod has pushed the bristle's tip, settled, at `volts`."""
    return min(max(volts * b.um_per_v, 0.0), MAX_PUSH * b.length_um)


def moved_nm(b: Bristle, push: float) -> float:
    """How far the short arm moves against the dendrite's tip for a push (µm) at the bristle's tip."""
    return push * b.arm_um / b.length_um * 1e3


def open_fraction(x_nm: float, xa_nm: float = 0.0) -> float:
    a = Z * (x_nm - xa_nm - X_HALF) / KT
    return 0.0 if a < -50 else 1.0 / (1.0 + math.exp(-a))


def settled_mv(open_: float) -> float:
    """Where the membrane potential settles with that fraction of the channels open (were it not to fire)."""
    g = G_MAX * open_
    return (G_LEAK * E_LEAK + g * E_LYMPH) / (G_LEAK + g)


REST_OPEN = open_fraction(0.0)
REST_MV = settled_mv(REST_OPEN)


class BristleState:
    """The bristle and its neuron, stepped a chunk at a time. `rod_um`, `push_um`,
    `moved_nm`, `open` and `n_spikes` say where it has got to, for the page's picture."""

    def __init__(self, cfg: Bristle, dt: float, rng: np.random.Generator | None = None):
        self.dt = dt
        self.rng = rng if rng is not None else np.random.default_rng(1)
        self.rod_um = 0.0          # the rod's tip: below 0 it has drawn back off the bristle
        self.push_um = 0.0
        self.moved_nm = 0.0
        self.open = REST_OPEN
        self.n_spikes = 0
        self._xa = 0.0
        self._v = REST_MV
        self._refractory = 0       # samples left
        self._tail = None          # an action potential running past the last chunk
        self.configure(cfg)

    def configure(self, cfg: Bristle) -> None:
        validate(cfg)
        self.cfg = cfg
        self._shape = sim.intracellular_ap(sim.Cell(threshold_mv=THRESHOLD_MV, reset_mv=RESET_MV), 1.0 / self.dt)

    def run(self, stim: np.ndarray) -> np.ndarray:
        """Advance by len(stim) samples of the stimulator's output (V); returns the
        neuron's trace for them (V at the input, before recording noise)."""
        cfg, n, dt_ms = self.cfg, len(stim), self.dt * 1e3
        k_rod = 1.0 - math.exp(-dt_ms / ACTUATOR_MS)
        k_adapt = 1.0 - math.exp(-dt_ms / ADAPT_MS)
        lever = cfg.arm_um / cfg.length_um * 1e3          # nm at the dendrite per µm at the tip
        stop = MAX_PUSH * cfg.length_um
        n_refr = max(1, int(round(REFRACTORY_MS / dt_ms)))
        noise = (NOISE_MV * math.sqrt(2 * dt_ms * G_LEAK / C_M) * self.rng.standard_normal(n)).tolist()
        rod, xa, v, refr = self.rod_um, self._xa, self._v, self._refractory
        x, po = self.moved_nm, self.open
        exp, zk = math.exp, Z / KT
        out = np.empty(n)
        spikes = []
        for i, target in enumerate((np.asarray(stim, float) * cfg.um_per_v).tolist()):
            rod += k_rod * (target - rod)
            x = lever * (stop if rod > stop else rod if rod > 0.0 else 0.0)
            xa += k_adapt * (ADAPT * x - xa)
            a = zk * (x - xa - X_HALF)
            po = 0.0 if a < -50.0 else 1.0 / (1.0 + exp(-a))
            if refr > 0:
                refr -= 1
                v = RESET_MV
            else:
                g = G_MAX * po
                gt = G_LEAK + g
                settle = (G_LEAK * E_LEAK + g * E_LYMPH) / gt
                v = settle + (v - settle) * exp(-dt_ms * gt / C_M) + noise[i]
                if v >= THRESHOLD_MV:
                    spikes.append(i)
                    v = RESET_MV
                    refr = n_refr
            out[i] = v
        self.rod_um, self._xa, self._v, self._refractory = rod, xa, v, refr
        self.push_um, self.moved_nm, self.open = min(max(rod, 0.0), stop), x, po
        self.n_spikes += len(spikes)
        # action potentials, drawn over the membrane potential from each spike on
        tail, self._tail = self._tail, None
        if tail is not None:
            m = min(n, len(tail))
            out[:m] = tail[:m]
            if len(tail) > n:
                self._tail = tail[n:]
        shape = self._shape
        for i in spikes:
            end = i + len(shape)
            out[i:min(end, n)] = shape[:min(end, n) - i]
            if end > n:
                self._tail = shape[n - i:]
        return cfg.gain * out / 1000.0


def to_toml_lines(b: Bristle) -> list[str]:
    return ["", "[simulated.bristle]", f'input = "{b.input}"', f"um_per_v = {b.um_per_v:g}",
            f"length_um = {b.length_um:g}", f"arm_um = {b.arm_um:g}", f"gain = {b.gain:g}", f"noise_v = {b.noise_v:g}"]


def from_toml(sim_section: dict) -> Bristle:
    raw = sim_section.get("bristle")
    if raw is None:
        return Bristle()
    d = Bristle()
    b = Bristle(str(raw.get("input", "")).lower(), float(raw.get("um_per_v", d.um_per_v)),
                float(raw.get("length_um", d.length_um)), float(raw.get("arm_um", d.arm_um)),
                float(raw.get("gain", d.gain)), float(raw.get("noise_v", d.noise_v)))
    validate(b)
    return b


def bristle_from_dict(d: dict) -> Bristle:
    """A bristle from asdict(bristle), as saved in a .newt file."""
    known = {f.name for f in fields(Bristle)}
    return Bristle(**{k: v for k, v in d.items() if k in known})


def copy_bristle(b: Bristle) -> Bristle:
    return bristle_from_dict(asdict(b))
