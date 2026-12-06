from dataclasses import dataclass


AZIMUTH_MIN_DEG = 0
AZIMUTH_MAX_DEG = 270
FORWARD_AZIMUTH_DEG = 135
PROTECTED_AZIMUTH_MIN_DEG = 133
PROTECTED_AZIMUTH_MAX_DEG = 137


def angle_is_protected(angle):
    return PROTECTED_AZIMUTH_MIN_DEG <= int(angle) <= PROTECTED_AZIMUTH_MAX_DEG


def snap_selectable_angle(angle):
    angle = max(AZIMUTH_MIN_DEG, min(AZIMUTH_MAX_DEG, round(float(angle))))
    if angle_is_protected(angle):
        midpoint = (PROTECTED_AZIMUTH_MIN_DEG + PROTECTED_AZIMUTH_MAX_DEG) / 2.0
        return (
            PROTECTED_AZIMUTH_MIN_DEG - 1
            if angle <= midpoint
            else PROTECTED_AZIMUTH_MAX_DEG + 1
        )
    return angle


@dataclass(frozen=True)
class AngularZoneSelection:
    start: int = 0
    end: int = 0
    via_rear: bool = False

    @property
    def enabled(self):
        return self.start != self.end

    def normalized(self):
        start = snap_selectable_angle(self.start)
        end = snap_selectable_angle(self.end)
        low, high = sorted((start, end))
        crosses_forward = (
            start != end
            and low <= PROTECTED_AZIMUTH_MAX_DEG
            and high >= PROTECTED_AZIMUTH_MIN_DEG
        )
        return AngularZoneSelection(start, end, bool(self.via_rear or crosses_forward))

    def intervals(self):
        selection = self.normalized()
        if not selection.enabled:
            return []
        low, high = sorted((selection.start, selection.end))
        if selection.via_rear:
            intervals = []
            if low > AZIMUTH_MIN_DEG:
                intervals.append((AZIMUTH_MIN_DEG, low))
            if high < AZIMUTH_MAX_DEG:
                intervals.append((high, AZIMUTH_MAX_DEG))
            return intervals
        return [(low, high)]


def zone_definitions_for_selection(selection, zone_type, zone_definition_type):
    if isinstance(selection, dict):
        selection = AngularZoneSelection(**selection)
    intervals = selection.intervals()
    if len(intervals) > 4:
        raise ValueError("Bir yasak alan seçimi dört protokol slotuna sığmalı.")
    definitions = []
    for index in range(4):
        if index < len(intervals):
            az_min, az_max = intervals[index]
            definitions.append(
                zone_definition_type(
                    zone_type,
                    index,
                    True,
                    az_min * 100,
                    az_max * 100,
                    0,
                    9000,
                )
            )
        else:
            definitions.append(
                zone_definition_type(zone_type, index, False, 0, 0, 0, 9000)
            )
    return definitions
