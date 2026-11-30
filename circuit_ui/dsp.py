"""Ventanas, filtro FIR, espectro y métricas SNR / ENOB (numpy, sin Qt).
Reproduce el método de los scripts de modulador sigma-delta (ventana + FFT + corrección de
ganancia coherente + potencia de señal en ±lóbulo y ruido dentro de la banda)."""
import math
from dataclasses import dataclass

import numpy as np


def _cosine_sum(length: int, coeffs: tuple) -> np.ndarray:
    if length < 2:
        return np.ones(length)
    n = np.arange(length)
    arg = 2 * np.pi * n / (length - 1)
    return sum(((-1) ** k) * a * np.cos(k * arg) for k, a in enumerate(coeffs))


# clave -> (etiqueta, función(L), semianchura del lóbulo principal en bins que se cuenta como señal)
WINDOWS = {
    "blackman": ("Blackman (por defecto)", np.blackman, 2),
    "hann": ("Hann", np.hanning, 2),
    "hamming": ("Hamming", np.hamming, 2),
    "blackman_harris": ("Blackman-Harris", lambda L: _cosine_sum(L, (0.35875, 0.48829, 0.14128, 0.01168)), 3),
    "flattop": ("Flat top", lambda L: _cosine_sum(L, (0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368)), 4),
    "rect": ("Rectangular", np.ones, 1),
}
DEFAULT_WINDOW = "blackman"


def get_window(name: str, length: int) -> np.ndarray:
    return np.asarray(WINDOWS[name][1](length), dtype=float)


def fir_lowpass(numtaps: int, cutoff: float, fs: float, window: str) -> np.ndarray:
    """Pasa-bajos FIR por ventaneo (ganancia unitaria en continua)."""
    if window not in WINDOWS:
        window = "hamming"
    n = np.arange(numtaps) - (numtaps - 1) / 2
    fc = cutoff / fs
    h = 2 * fc * np.sinc(2 * fc * n) * get_window(window, numtaps)
    return h / np.sum(h)


@dataclass
class Spectrum:
    freq: np.ndarray
    mag: np.ndarray
    db: np.ndarray


def compute_spectrum(y: np.ndarray, fs: float, window: str) -> Spectrum:
    length = len(y)
    w = get_window(window, length)
    mag = np.abs(np.fft.fft(w * y)) / length
    mag = mag / (np.sum(w) / length)                       # corrección de ganancia coherente
    db = 20 * np.log10(np.maximum(mag, 1e-12))             # piso para evitar log10(0)
    freq = np.arange(length) * fs / length                 # el bin k está en k·Fs/L
    return Spectrum(freq, mag, db)


@dataclass
class BandMetrics:
    snr: float
    enob: float
    fin_used: float
    sbin: int
    osr: float


def band_metrics(mag: np.ndarray, fs: float, bw: float, fin: float, window: str):
    """SNR/ENOB dentro de la banda [0, BW]. fin <= 0 => se detecta el pico de la banda.
    Devuelve BandMetrics o un texto con el motivo si no se pudo calcular."""
    length = len(mag)
    bin_width = fs / length
    half = length // 2
    nup = min(int(math.floor(bw / bin_width)), half - 1)
    if nup < 4:
        return "El ancho de banda es demasiado pequeño para esta resolución espectral (aumenta las muestras o BW)."
    power = mag ** 2
    sbin = int(round(fin / bin_width)) if fin > 0 else 1 + int(np.argmax(power[1:nup + 1]))
    lobe = WINDOWS[window][2]
    lo, hi = max(sbin - lobe, 1), min(sbin + lobe, half - 1)
    signal = float(np.sum(power[lo:hi + 1]))
    noise = float(np.sum(power[1:min(lo, nup + 1)]) + np.sum(power[hi + 1:nup + 1]))
    snr = 10 * math.log10(max(signal, 1e-30) / max(noise, 1e-30))
    return BandMetrics(snr, (snr - 1.76) / 6.02, sbin * bin_width, sbin, fs / (2 * bw))


def theoretical_snr(order: int, osr: float) -> float:
    """SNR ideal de un modulador de 1 bit de orden L: 1.5·(2L+1)/π^(2L)·OSR^(2L+1)."""
    return 10 * math.log10(1.5 * (2 * order + 1) / math.pi ** (2 * order) * osr ** (2 * order + 1))
