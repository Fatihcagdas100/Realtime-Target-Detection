"""Aşama 3 için kalibre edilmiş açı ve ilk balon zamanı temelli mesafe tahmini."""


class Stage3DistanceEstimator:
    """Yan kollarda açı oranı, orta kolda 15,625 m / 0,4 m/sn zaman oranı.

    Sonuçlar gerçek telemetrik mesafe değil, SAHA ölçülerine dayalı tahmindir.
    """

    SIDE_NEAR_M = 2.5
    SIDE_FAR_M = 15.5
    MIDDLE_FAR_M = 15.0
    MIDDLE_PATH_M = 15.625
    MIDDLE_SPEED_M_S = 0.4
    TARGET_LOSS_GRACE_SECONDS = 0.5

    def __init__(self, middle_near_m=1.0):
        self.middle_near_m = float(middle_near_m)
        self.reset()

    def reset(self):
        self.first_balloon_at = None
        self.engagement_active = False
        self.shot_started = False
        self.last_hostile_at = None

    def observe_engagement(self, now, tracking, firing, hostile_visible, searching):
        """Takip/atış boyunca ve hedef canlı kaldığı sürece mesafeyi göster."""
        if tracking:
            self.engagement_active = True
            self.last_hostile_at = float(now)
        if firing:
            self.engagement_active = True
            self.shot_started = True
        if self.shot_started and hostile_visible:
            self.last_hostile_at = float(now)
        if not self.engagement_active:
            return False
        if not tracking and not firing:
            target_lost = (
                self.last_hostile_at is None
                or now - self.last_hostile_at > self.TARGET_LOSS_GRACE_SECONDS
            )
            if target_lost or (searching and not self.shot_started):
                self.engagement_active = False
                self.shot_started = False
        return self.engagement_active

    def note_balloon(self, now):
        if self.first_balloon_at is None:
            self.first_balloon_at = float(now)

    def estimate(self, field, azimuth, now):
        """(metre, kaynak) döndürür; ilk balondan önce veya saha dışında ölçmez."""
        if self.first_balloon_at is None or azimuth is None:
            return None
        left_end, left_start, right_start, right_end = field
        if not left_end <= azimuth <= right_end:
            return None
        if azimuth <= left_start:
            fraction = (azimuth - left_end) / (left_start - left_end)
            return self.SIDE_NEAR_M + fraction * (self.SIDE_FAR_M - self.SIDE_NEAR_M), "açı"
        if azimuth >= right_start:
            fraction = (azimuth - right_start) / (right_end - right_start)
            return self.SIDE_FAR_M - fraction * (self.SIDE_FAR_M - self.SIDE_NEAR_M), "açı"
        travel_seconds = self.MIDDLE_PATH_M / self.MIDDLE_SPEED_M_S
        fraction = min(1.0, max(0.0, (now - self.first_balloon_at) / travel_seconds))
        distance = self.MIDDLE_FAR_M - fraction * (self.MIDDLE_FAR_M - self.middle_near_m)
        return distance, "zaman"
