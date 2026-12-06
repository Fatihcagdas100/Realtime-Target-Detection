"""Aşama 2 ve 3 için SAHA turu ve atış sonrası yön kararı."""


class Stage2Sweep:
    def __init__(self):
        self._token = 0
        self.reset()

    def reset(self):
        self.field = (105.0, 120.0, 150.0, 165.0)
        self.fast_speed = 13.0
        self.rearm_after_target_loss = False
        self.direction_token = 0
        self.target_seen = False
        self.target_absent_since = None
        self.returning = False
        self.waiting_at_reference = False
        self.leg = 0
        self.first_edge = +1
        self.peak = None
        self.trough = None
        self.shot_side = 0
        self.shot_laser_seen = False
        self.shot_finished_at = None
        self.absent_since = None

    def begin(self, field, fast_speed, rearm_after_target_loss=False):
        self.reset()
        self.field = tuple(field)
        self.fast_speed = float(fast_speed)
        self.rearm_after_target_loss = bool(rearm_after_target_loss)
        self._request_direction(+1)

    def _request_direction(self, direction):
        self._token = self._token % 32767 + 1
        self.direction_token = self._token if direction > 0 else -self._token

    def observe_balloon(self, visible, now):
        """Görüntü kaybı sürekli 0,5 sn sürerse atış bölgesine göre dön."""
        if visible:
            self.target_seen = True
            self.target_absent_since = None
            self.returning = False
            self.waiting_at_reference = False
            if self.shot_finished_at is not None:
                self.absent_since = None
                self.shot_finished_at = None
                self.shot_side = 0
            return None
        if self.rearm_after_target_loss and self.target_seen:
            if self.target_absent_since is None:
                self.target_absent_since = now
            elif now - self.target_absent_since >= 0.5:
                self.target_seen = False
                self.leg = 0
                self.first_edge = 0  # Hedef kaybından sonra ilk uç sağ veya sol olabilir.
                self.peak = None
                self.trough = None
        if self.shot_finished_at is None or self.shot_side == 0:
            return None
        if self.absent_since is None:
            self.absent_since = now
        if now - self.absent_since < 0.5:
            return None
        direction = -self.shot_side
        self._request_direction(direction)
        self.shot_side = 0
        self.shot_finished_at = None
        self.absent_since = None
        return direction

    def start_shot(self, azimuth):
        self.shot_side = (
            -1 if azimuth < self.field[1]
            else +1 if azimuth > self.field[2]
            else 0
        )
        self.shot_laser_seen = False
        self.shot_finished_at = None
        self.absent_since = None

    def mark_laser_on(self):
        self.shot_laser_seen = True

    def finish_shot(self, now):
        if self.shot_side != 0 and self.shot_laser_seen:
            self.shot_finished_at = now
            self.absent_since = None
        else:
            self.shot_side = 0
            self.shot_finished_at = None

    def observe_search_azimuth(self, azimuth):
        """İki karşıt uçtaki gerçek dönüşleri gözleyerek boş turu bitir."""
        if self.target_seen or self.returning or self.waiting_at_reference:
            return False
        left, _, _, right = self.field
        brake = self.fast_speed * self.fast_speed / (2.0 * 80.0) + 0.2
        self.peak = azimuth if self.peak is None else max(self.peak, azimuth)
        self.trough = azimuth if self.trough is None else min(self.trough, azimuth)
        right_turn = self.peak >= right - brake - 0.5 and azimuth <= self.peak - 0.25
        left_turn = self.trough <= left + brake + 0.5 and azimuth >= self.trough + 0.25
        if self.leg == 0:
            if self.first_edge in (0, +1) and right_turn:
                self.first_edge = +1
                self.leg = 1
                self.trough = azimuth
            elif self.first_edge in (0, -1) and left_turn:
                self.first_edge = -1
                self.leg = 1
                self.peak = azimuth
        elif self.leg == 1:
            if (self.first_edge == +1 and left_turn) or (
                self.first_edge == -1 and right_turn
            ):
                self.leg = 2
                self.returning = True
                self.direction_token = 0
                return True
        return False

    def reached_reference(self):
        self.returning = False
        self.waiting_at_reference = True
        self.direction_token = 0

    def abort_return(self):
        self.returning = False
        self.waiting_at_reference = True
        self.direction_token = 0
