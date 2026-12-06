"""Gerçek UNO R4 ile güvenli config/HOME/PARK el sıkışma testi."""

import argparse
from pathlib import Path
import sys
import time

# Dosya dogrudan `python tools/hardware_smoke_test.py` ile calistirildiginda da
# proje paketleri bulunabilsin.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from communication import CommunicationManager, DesiredControl, ZoneDefinition, ZoneType


def empty_zones():
    return [
        ZoneDefinition(zone_type, index, False, 0, 0, 0, 9000)
        for zone_type in (ZoneType.MOVEMENT_FORBIDDEN, ZoneType.FIRE_FORBIDDEN)
        for index in range(4)
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", action="store_true", help="config sonrası fiziksel homing/park yap")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args()

    manager = CommunicationManager()
    manager.configure(empty_zones(), home_after=args.home)
    deadline = time.monotonic() + args.timeout
    try:
        while time.monotonic() < deadline:
            for event in manager.tick(DesiredControl()):
                if event.kind in {"link", "link_changed", "ack", "telemetry", "ready", "tx"}:
                    print(event.message, flush=True)
            if args.home and manager.can_start_operation:
                telemetry = manager.telemetry
                print(
                    f"BAŞARILI: READY/PARKED, açı={telemetry.azimuth_cdeg / 100:.1f}°/"
                    f"{telemetry.elevation_cdeg / 100:.1f}°",
                    flush=True,
                )
                return 0
            if not args.home and manager.session_state == "active":
                print("BAŞARILI: config commit tamamlandı; HOME gönderilmedi.", flush=True)
                return 0
            time.sleep(0.05)
        print(f"BAŞARISIZ: süre doldu, durum={manager.session_state}, telemetri={manager.telemetry}")
        return 1
    finally:
        manager.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
