"""Yatay eksen takip döngüsü simülasyonu (donanım gerektirmez).

hedef açısı -> kamera karesi (gürültü) -> inference gecikmesi -> ham bbox
merkezi (dashboard Aşama-2/3/YTNK5 ile aynı) -> MCU takip denetleyicisi
(HAVTEK-HSS motion.cpp takipHizi kopyası) -> ivme/fren rampası -> sürücü
gecikmesi -> namlu.

Amaç, firmware takip kazançlarını sahaya çıkmadan kıyaslamaktır. Model
yaklaşıktır. UYARI: 23.09.2026'da bu araçla seçilen yüksek kazançlar
(KP 0.30/KI 0.80) sahada dikeyde salınım yaptı ve geri alındı. O sürümde
sürücü gecikmesi ve adım (ilk kilitlenme) senaryosu yoktu. Kazanç
değiştirmeden önce özellikle "ilk kilitlenme" aşımına ve --actuator-tau
0.08..0.15 sonuçlarına bakın; son söz saha testinindir. Firmware sabitleri
değişirse bu dosyadaki varsayılanlar da güncellenmelidir.

KALİBRASYON (23.09, xx.mp4): Gerçek kamera ölçeği 640 ölçeğinde ~0,05°/px.
Eski varsayılan 0,15 döngü kazancını ~3 kat düşük gösteriyordu. Bu yüzden
KP .30/KI .80 burada sorunsuz görünüp sahada salındı. 0,05 ile video izi
(sabit balon, 47 px dikey ilk kilit, ~4 sn periyotlu salınım) RMS ~5 px ile
yeniden üretiliyor ve o kazançların salınımı da öngörülüyor.

Örnek:
    python tools/tracking_loop_sim.py
    python tools/tracking_loop_sim.py --kp 0.30 --ki 0.80      # denenmiş, salınımlı
    python tools/tracking_loop_sim.py --latency 0.15 --actuator-tau 0.15
"""

import argparse
import math
from pathlib import Path
import random
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# HAVTEK-HSS config.h (yatay eksen) ile aynı tutulmalı.
DEFAULTS = dict(
    kp=0.13,          # TRACK_AZ_KP_DEG_S_PER_PX
    ki=0.08,          # TRACK_AZ_KI_DEG_S2_PER_PX
    kd=0.014,         # TRACK_AZ_KD_DEG_PER_PX
    imax=5.0,         # TRACK_AZ_INTEGRAL_MAX_DEG_S
    vmax=7.0,         # TRACK_AZ_MAX_DEG_S
    accel=60.0,       # TRACK_AZ_ACCEL_DEG_S2
    decel=110.0,      # TRACK_AZ_DECEL_DEG_S2
)
DEADBAND_ENTER_PX, DEADBAND_EXIT_PX = 3, 5
DERIVATIVE_TAU, DERIVATIVE_MAX, DERIVATIVE_RESET = 0.085, 300.0, 0.25
ZONE_PX = 10  # 40 px balonda ateş merkez alanı (640 ölçeği)

SCENARIOS = (
    ("ilk kilitlenme 40px", None, 0.0, 4.0),
    ("sabit", 0.0, 0.0, 4.0),
    ("2 deg/s", 2.0, 0.0, 4.0),
    ("yalpa ±3°/4sn", 0.0, 3.0, 4.0),
    ("2 deg/s + yalpa", 2.0, 3.0, 4.0),
    ("6 deg/s", 6.0, 0.0, 4.0),
)


class McuTracker:
    """motion.cpp takipHizi (yatay eksen) sadeleştirilmiş kopyası."""

    def __init__(self, gains):
        self.g = gains
        self.integral = self.derivative = 0.0
        self.previous = 0
        self.previous_time = None
        self.centered = False
        self.target_rate = 0.0

    def measure(self, error, measured_at):
        dt = 0.0
        gap = None if self.previous_time is None else measured_at - self.previous_time
        if gap is None or gap <= 0 or gap > DERIVATIVE_RESET:
            self.derivative = 0.0
            if gap is not None:
                self.integral = 0.0
        else:
            dt = gap
            raw = max(-DERIVATIVE_MAX, min(DERIVATIVE_MAX, (error - self.previous) / dt))
            self.derivative += dt / (DERIVATIVE_TAU + dt) * (raw - self.derivative)
        self.previous, self.previous_time = error, measured_at
        self.centered = (
            abs(error) < DEADBAND_EXIT_PX if self.centered else abs(error) <= DEADBAND_ENTER_PX
        )
        effective = 0.0 if self.centered else math.copysign(
            max(0, abs(error) - DEADBAND_ENTER_PX), error
        )
        if abs(error) >= 5 and self.integral * error < 0:
            self.integral = 0.0
        pd = 0.0 if self.centered else self.g["kp"] * effective + self.g["kd"] * self.derivative
        saturated = abs(pd + self.integral) >= self.g["vmax"] and (pd + self.integral) * effective > 0
        limit = min(self.g["imax"], self.g["vmax"])
        if dt > 0 and not saturated:
            self.integral = max(-limit, min(limit, self.integral + self.g["ki"] * effective * dt))
        rate = pd + self.integral
        if not self.centered and rate * error < 0:
            rate = 0.0
        self.target_rate = max(-self.g["vmax"], min(self.g["vmax"], rate))


def simulate(gains, speed, yaw_amp, yaw_period, args, seed):
    random.seed(seed)
    mcu = McuTracker(gains)
    turret = rate = actual_rate = 0.0
    step_scenario = speed is None
    dt, t, next_capture = 0.001, 0.0, 0.0
    pending, errors = [], []
    while t < args.seconds:
        if step_scenario:
            target = 40 * args.deg_per_px
        else:
            target = speed * t + yaw_amp * math.sin(2 * math.pi * t / yaw_period)
        if t >= next_capture:
            next_capture += 1.0 / args.fps
            error = (target - turret) / args.deg_per_px
            size = 40 * (1 + random.uniform(-args.size_jitter, args.size_jitter))
            center = 320 + error + random.gauss(0, args.noise)
            pending.append((t + args.latency, t, center, size))
        while pending and pending[0][0] <= t:
            _, captured_at, center, size = pending.pop(0)
            mcu.measure(round(center - 320), captured_at)
            errors.append((t, (target - turret) / args.deg_per_px))
        slowing = rate * mcu.target_rate < 0 or abs(mcu.target_rate) < abs(rate)
        step = (gains["decel"] if slowing else gains["accel"]) * dt
        rate = min(rate + step, mcu.target_rate) if rate < mcu.target_rate else max(rate - step, mcu.target_rate)
        if args.actuator_tau > 0:
            actual_rate += (rate - actual_rate) * dt / args.actuator_tau
        else:
            actual_rate = rate
        turret += actual_rate * dt
        t += dt
    if step_scenario:
        values = [error for _at, error in errors]
        overshoot = max(0.0, -min(values))
        crossings = sum(1 for a, b in zip(values, values[1:]) if a * b < 0)
        settle = next((at for at, error in reversed(errors) if abs(error) > ZONE_PX / 2), 0.0)
        return overshoot, crossings, settle
    steady = [abs(error) for at, error in errors if at > 2.0]
    return (
        sum(steady) / len(steady),
        max(steady),
        sum(1 for error in steady if error <= ZONE_PX) / len(steady),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key, value in DEFAULTS.items():
        parser.add_argument(f"--{key}", type=float, default=value)
    parser.add_argument("--deg-per-px", type=float, default=0.05,
                        help="640 ölçeğinde (23.09 video ölçümü ~0.044-0.05)")
    parser.add_argument("--latency", type=float, default=0.08, help="kamera+inference sn")
    parser.add_argument("--noise", type=float, default=2.0, help="merkez gürültüsü px")
    parser.add_argument("--size-jitter", type=float, default=0.15)
    parser.add_argument("--fps", type=float, default=17.0)
    parser.add_argument("--actuator-tau", type=float, default=0.08,
                        help="sürücü/mekanik hız gecikmesi sn (SERVO42C dikeyde daha büyük)")
    parser.add_argument("--seconds", type=float, default=8.0)
    args = parser.parse_args()
    gains = {key: getattr(args, key) for key in DEFAULTS}
    print(f"kazançlar: {gains}")
    for name, speed, amp, period in SCENARIOS:
        runs = [simulate(gains, speed, amp, period, args, seed) for seed in (1, 2, 3)]
        if speed is None:
            print(f"{name:20s} aşım {max(r[0] for r in runs):5.1f} px, hedefin üzerinden "
                  f"{max(r[1] for r in runs)} geçiş, {ZONE_PX // 2}px içine yerleşme "
                  f"{max(r[2] for r in runs):4.2f} sn")
            print(f"{'senaryo':20s} ort.hata px  maks px  {ZONE_PX}px alanda")
            continue
        mean = sum(run[0] for run in runs) / len(runs)
        peak = max(run[1] for run in runs)
        ratio = sum(run[2] for run in runs) / len(runs)
        print(f"{name:20s} {mean:10.1f} {peak:8.1f} {ratio:10.0%}")


if __name__ == "__main__":
    main()
