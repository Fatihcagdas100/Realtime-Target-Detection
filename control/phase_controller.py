import math
import time
from collections import deque
from dataclasses import dataclass, replace
from typing import Iterable, Optional

from vision.types import Detection

from .association import (
    MAX_ASSOCIATION_CANDIDATES_PER_KIND,
    associate_balloons_to_targets,
    balloon_target_score,
)
from .point_filter import MovingMedianTrack
from .types import BalloonAssignment, ControlIntent, IntentState, PhaseDecision


@dataclass
class _AssociationLatch:
    balloon_key: int
    owner_key: int
    balloon: Detection
    owner: Detection
    balloon_seen_at: float
    owner_seen_at: float


@dataclass
class _RecentAttempt:
    target_keys: frozenset
    class_id: int
    center: tuple
    cooldown_until: float


@dataclass
class _RescanBlock:
    target_keys: frozenset
    missing_since: Optional[float] = None
    ready_for_return: bool = False


class PhaseController:
    """Donanımdan bağımsız hedef seçimi ve kontrol niyeti üretir."""

    TRACKING_PHASE = 2
    STAGE_2_PHASE = 3
    STAGE_3_PHASE = 4
    ABILITY_6_PHASE = 5

    def __init__(
        self,
        lock_radius=5,
        lock_release_radius=10,
        engagement_timeout=15.0,
        reacquire_radius=96,
        search_pan_rate=0.15,
        fire_dwell_seconds=0.50,
        fire_dwell_min_ratio=0.80,
        fire_zone_fraction=0.25,
        fire_zone_min_px=7,
        fire_zone_max_px=12,
        track_loss_hold_seconds=1.00,
        hanger_average_frames=5,
        hanger_size_tolerance=0.30,
        fire_duration_seconds=1.50,
        require_laser_feedback=False,
        laser_feedback_timeout_seconds=0.35,
        post_fire_cooldown_seconds=0.50,
        attempts_per_target=2,
        rescan_absence_seconds=0.35,
        engagement_aim_up_fraction=0.0,
        engagement_reacquire_size_factor=1.5,
        max_lock_sample_gap=0.25,
        precision_radius=10,
        precision_release_radius=16,
        association_latch_seconds=0.20,
        acquire_required_hits=2,
        acquire_max_samples=3,
        acquire_window_seconds=0.12,
        slow_reacquire_seconds=0.55,
        time_source=None,
        reticle_normalized=(0.5, 0.5),
    ):
        self.lock_radius = lock_radius
        self.lock_release_radius = lock_release_radius
        self.engagement_timeout = engagement_timeout
        self.reacquire_radius = reacquire_radius
        self.search_pan_rate = search_pan_rate
        self.fire_dwell_seconds = max(0.0, float(fire_dwell_seconds))
        self.fire_dwell_min_ratio = min(1.0, max(0.0, float(fire_dwell_min_ratio)))
        self.fire_zone_fraction = max(0.0, float(fire_zone_fraction))
        self.fire_zone_min_px = max(0.0, float(fire_zone_min_px))
        self.fire_zone_max_px = max(self.fire_zone_min_px, float(fire_zone_max_px))
        self.track_loss_hold_seconds = max(0.0, float(track_loss_hold_seconds))
        self._hanger_settings = dict(
            window=int(hanger_average_frames),
            size_tolerance=float(hanger_size_tolerance),
        )
        self.fire_duration_seconds = fire_duration_seconds
        self.require_laser_feedback = bool(require_laser_feedback)
        self.laser_feedback_timeout_seconds = max(
            0.0, float(laser_feedback_timeout_seconds)
        )
        self.post_fire_cooldown_seconds = max(
            0.0, float(post_fire_cooldown_seconds)
        )
        self.attempts_per_target = max(1, int(attempts_per_target))
        self.rescan_absence_seconds = max(0.0, float(rescan_absence_seconds))
        # Aşama-2/3 nişan noktası balon merkezinin bu kadar (bbox yüksekliği
        # oranı) üstüdür; YTNK5 takibi etkilenmez.
        self.engagement_aim_up_fraction = min(
            0.5, max(0.0, float(engagement_aim_up_fraction))
        )
        self.engagement_reacquire_size_factor = max(
            0.5, float(engagement_reacquire_size_factor)
        )
        self.max_lock_sample_gap = max_lock_sample_gap
        self.precision_radius = precision_radius
        self.precision_release_radius = precision_release_radius
        self.association_latch_seconds = max(
            0.0, float(association_latch_seconds)
        )
        self.acquire_required_hits = max(1, int(acquire_required_hits))
        self.acquire_max_samples = max(
            self.acquire_required_hits, int(acquire_max_samples)
        )
        self.acquire_window_seconds = max(0.0, float(acquire_window_seconds))
        self.slow_reacquire_seconds = max(
            0.0, float(slow_reacquire_seconds)
        )
        self.time_source = time_source or time.monotonic
        self.set_reticle_normalized(reticle_normalized)
        self.phase = 0
        self.active_target_key = None
        self.active_target_aliases = set()
        self.active_started_at = None
        self.last_seen_at = None
        self.last_state = IntentState.IDLE
        self.last_reported_target = None
        self.last_search_slow = False
        self.last_active_center = None
        self.last_active_class_id = None
        self.control_target_key = None
        self.control_target_id = None
        self.target_locked = False
        self.precision_tracking = False
        self.fire_started_at = None
        self.fire_laser_started_at = None
        self.fire_command_target_id = None
        self.fire_laser_confirmed = False
        # Aşama-2/3 askı referansı: balonun üstündeki hedefin son karelerdeki
        # üst-orta noktasının medyanı (hız tahmini yok). Lazer parlaması askının
        # alt kenarını büyüttüğü için dikey referans üst kenardır. Balonun
        # kendisi YTNK5'teki gibi ham bbox merkeziyle takip edilir.
        self._owner_filter = MovingMedianTrack(**self._hanger_settings)
        self._owner_key = None
        self._owner_source = ""
        self._owner_detection = None
        self.last_active_size = None
        self._lock_announced_target = None
        # Ateş anında dondurulan balon - askı ofseti; lazer açıkken nişan =
        # askının ortalama merkezi + ofset.
        self._fire_offset = None
        self._aim = None
        self._aim_initial_fresh = False
        self._aim_fresh_samples = 0
        self._aim_total_samples = 0
        self._dwell = deque()
        self._dwell_since = None
        self._dwell_last_at = None
        self._loss_announced = False
        # Hedef (balon/askı kimliği) başına yapılan atış sayısı; hakkı biten
        # hedef tarama dönüşüne kadar bloklanır, blok kalkınca sayaç sıfırlanır.
        self._attempt_counts = {}
        # Atıştan sonra namlu kısa süre yerinde bekler (aynı balon soğumada).
        self._post_fire_hold_until = 0.0

        self._association_latches = {}
        self._acquire_key = None
        self._acquire_class_id = None
        self._acquire_last_center = None
        self._acquire_first_at = None
        self._acquire_hits = 0
        self._acquire_samples = 0
        self._slow_search_until = 0.0
        self._fire_authorized = True
        self._recent_attempt = None
        self._rescan_blocks = []

    def start(self, phase):
        self.phase = phase
        self.active_target_key = None
        self.active_target_aliases.clear()
        self.active_started_at = None
        self.last_seen_at = None
        self.last_state = IntentState.IDLE
        self.last_reported_target = None
        self.last_search_slow = False
        self.last_active_center = None
        self.last_active_class_id = None
        self.control_target_key = None
        self.control_target_id = None
        self.target_locked = False
        self.precision_tracking = False
        self._association_latches.clear()
        self._reset_acquisition()
        self._slow_search_until = 0.0
        self._recent_attempt = None
        self._rescan_blocks.clear()
        self._attempt_counts.clear()
        self._post_fire_hold_until = 0.0
        self._reset_firing()
        self._reset_fire_confirmation()

    def stop(self):
        self.start(0)

    def set_fire_authorized(self, authorized):
        """Global FIRE yetkisini hedef FSM'ine de uygular.

        Arbiter lazer bitini ayrıca filtreler. Buradaki kapı, yetkisiz bir
        1,5 saniyelik pencerenin hedefi tamamlanmış saymasını ve yetki yeniden
        açıldığında eski kilit süresinden ateş başlanmasını engeller.
        """

        authorized = bool(authorized)
        if self._fire_authorized and not authorized:
            self._reset_firing()
            self._reset_fire_confirmation()
        self._fire_authorized = authorized

    def set_laser_feedback(self, laser_on, observed_at=None):
        """MCU telemetrisindeki gerçek LASER_ON kabulünü aktif pencereye bağlar."""

        if not laser_on or self.fire_started_at is None:
            return
        observed_at = self.time_source() if observed_at is None else observed_at
        if observed_at < self.fire_started_at:
            return
        if not self.fire_laser_confirmed:
            self.fire_laser_started_at = observed_at
        self.fire_laser_confirmed = True

    def invalidate_measurement(self):
        """Kamera/çıkarım kesintisinde eski bir ölçümün komuta dönüşmesini engeller."""
        self.control_target_key = None
        self.control_target_id = None
        self.target_locked = False
        self.precision_tracking = False
        self._association_latches.clear()
        self._reset_acquisition()
        self._slow_search_until = 0.0
        self._post_fire_hold_until = 0.0
        self._reset_firing()
        self._reset_fire_confirmation()
        self._reset_filters()
        self.last_state = IntentState.IDLE
        self.last_reported_target = None
        self.last_search_slow = False

    def update(
        self,
        detections: Iterable[Detection],
        frame_shape,
        measurement_time=None,
    ):
        detections = list(detections)
        self._fire_started_this_update = False
        self._fire_completed_this_update = False
        now = self.time_source()
        measurement_time = now if measurement_time is None else measurement_time
        return self._update_phase(detections, frame_shape, now, measurement_time)

    def _update_phase(self, detections, frame_shape, now, measurement_time):
        self._expire_recent_attempt(now)
        if self.phase in (self.STAGE_2_PHASE, self.STAGE_3_PHASE):
            self._update_rescan_blocks(detections, now)
        if self.phase == self.STAGE_2_PHASE:
            balloons = [item for item in detections if item.is_balloon]
            targets = [item for item in detections if not item.is_balloon]
            if (
                len(balloons) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
                or len(targets) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
            ):
                balloons = []
            assignments = self._stable_assignments(detections, now)
            return self._update_engagement(
                balloons,
                detections,
                frame_shape,
                assignments,
                now,
                measurement_time,
            )

        if self.phase == self.STAGE_3_PHASE:
            assignments = self._stable_assignments(detections, now)
            hostile_balloons = [
                assignment.balloon
                for assignment in assignments
                if not assignment.is_friendly
            ]
            return self._update_engagement(
                hostile_balloons,
                detections,
                frame_shape,
                assignments,
                now,
                measurement_time,
            )

        if self.phase == self.TRACKING_PHASE:
            targets = [item for item in detections if not item.is_balloon]
            return self._update_single_target_tracking(
                targets, frame_shape, now, measurement_time
            )

        if self.phase == self.ABILITY_6_PHASE:
            # YTNK6 yalnız sınıflandırma/eşleştirme üretir. Namlunun hareketi
            # joystick MANUAL_RATE yolundadır; TRACK/SEARCH/FIRE üretilmez.
            return PhaseDecision(
                intent=ControlIntent(state=IntentState.IDLE),
                assignments=self._stable_assignments(detections, now),
            )

        return PhaseDecision()

    def _update_engagement(
        self,
        candidates,
        detections,
        frame_shape,
        assignments,
        now,
        measurement_time,
    ):
        """Aşama-2/3 imha akışı.

        ARAMA -> EDİNİM (3 ölçümün 2'si) -> TAKİP (YTNK5 gibi ham bbox; nişan
        balon merkezinin biraz üstü) -> ATEŞ (nişan merkez alanında 0,5 sn;
        lazer açıkken askının ortalama konumu) -> kısa bekleme -> sıradaki hedef.
        Atışın fiziksel sonucu bu katmanda yorumlanmaz. Görünmeye devam eden
        hedef soğuma bitince yeniden seçilebilir (Aşama-2'de bir karşılaşmada
        en fazla attempts_per_target atış; Aşama-3'te sınır yok). Takip sırasında kısa kayıp SEARCH üretmez;
        YTNK5 gibi yerinde beklenir.
        """

        cycle_event = None
        if self.fire_started_at is not None:
            if now < self._fire_deadline():
                aim, fresh = self._update_aim(detections, measurement_time)
                intent = self._aim_intent(aim, frame_shape, fresh, fire_requested=True)
                return self._finalize(intent, None, assignments, None)
            cycle_event = self._finish_fire_attempt(now)

        candidates = [
            item
            for item in candidates
            if not self._candidate_in_attempt_cooldown(item, now, frame_shape)
            and not self._candidate_blocked_for_rescan(item, assignments)
        ]

        if self.active_target_key is not None:
            active = self._find_active(candidates)
            if active is None:
                # Kimlik koptuğunda yalnız balonun kendi boyutu mertebesindeki
                # yakınlık kabul edilir; komşu balona atlanmaz.
                active = self._try_reacquire(
                    candidates, frame_shape,
                    radius=self._engagement_reacquire_radius(frame_shape),
                )
            if active is None:
                return self._handle_active_loss(
                    frame_shape, assignments, now, cycle_event
                )

            self.last_seen_at = now
            self._loss_announced = False
            self._remember_active(active)
            if now - self.active_started_at >= self.engagement_timeout:
                self._remember_attempt_cooldown(now)
                self._clear_active()
                return self._finalize(
                    self._search_intent(),
                    None,
                    assignments,
                    "15 saniyelik takip zaman aşımı; yeniden aramaya geçildi.",
                )
        else:
            active, acquisition_event = self._update_acquisition(
                candidates, frame_shape, now
            )
            if active is None:
                if now < self._post_fire_hold_until:
                    intent = self._hold_intent()
                else:
                    intent = self._search_intent(slow=now < self._slow_search_until)
                return self._finalize(
                    intent, None, assignments, cycle_event or acquisition_event
                )
            self.active_target_key = self._target_key(active)
            self.active_target_aliases = {self.active_target_key}
            self.active_started_at = now
            self.last_seen_at = now
            self._loss_announced = False
            self._reset_filters()
            self._remember_active(active)

        self._update_hanger_reference(active, assignments, detections, measurement_time)
        intent = self._engagement_track_intent(
            active, frame_shape, now, measurement_time
        )
        if intent.fire_requested:
            attempt = self._attempt_number()
            self._begin_firing(active, now, measurement_time)
            aim, fresh = self._update_aim(detections, measurement_time)
            intent = self._aim_intent(aim, frame_shape, fresh, fire_requested=True)
            attempt_label = (
                str(attempt) if self.phase == self.STAGE_3_PHASE
                else f"{attempt}/{self.attempts_per_target}"
            )
            cycle_event = (
                f"Otonom atış {attempt_label} başladı: lazer "
                f"{self.fire_duration_seconds:.1f} sn; {self._hanger_description()}"
            )
        return self._finalize(intent, active, assignments, cycle_event)

    def _finish_fire_attempt(self, now):
        """Lazer penceresi bitti: denemeyi say, soğumaya al, yerinde kısa bekle."""
        self._fire_completed_this_update = True

        unlimited = self.phase == self.STAGE_3_PHASE
        limit = self.attempts_per_target
        confirmed = not self.require_laser_feedback or self.fire_laser_confirmed
        attempt = self._record_attempt()
        blocked = not unlimited and attempt >= limit
        if blocked:
            self._block_failed_target()
        self._remember_attempt_cooldown(now)
        attempt_label = str(attempt) if unlimited else f"{attempt}/{limit}"
        if confirmed:
            text = (
                f"Atış {attempt_label} tamamlandı; lazer kapandı (askı ölçümü "
                f"{self._aim_fresh_samples}/{self._aim_total_samples} taze)."
            )
        else:
            text = (
                "MCU LASER_ON geri bildirimi zamanında alınmadı "
                f"({attempt_label})."
            )
        if blocked:
            text += (
                f" Bu balona {limit} atış yapıldı; görüşten çıkıp yeniden "
                "görülene kadar seçilmeyecek."
            )
        else:
            text += " Balon sağlam kalırsa yeniden hedef alınacak."
        self._clear_active()
        self._post_fire_hold_until = now + self.post_fire_cooldown_seconds
        self._slow_search_until = max(
            self._slow_search_until,
            self._post_fire_hold_until + self.slow_reacquire_seconds,
        )
        return text

    def _hold_intent(self):
        """Atış sonrası kısa bekleme: namlu yerinde durur (arbiter HOLD)."""

        self._reset_fire_confirmation()
        return ControlIntent(state=IntentState.WAIT)

    def _attempt_keys(self):
        keys = set(self._active_session_keys())
        if self._owner_key is not None:
            keys.add(self._owner_key)
        return keys

    def _attempt_number(self):
        """Aktif hedefe yapılacak atışın sırası (1'den başlar)."""

        return 1 + max(
            (self._attempt_counts.get(key, 0) for key in self._attempt_keys()),
            default=0,
        )

    def _record_attempt(self):
        count = self._attempt_number()
        for key in self._attempt_keys():
            self._attempt_counts[key] = count
        return count

    def _handle_active_loss(self, frame_shape, assignments, now, cycle_event):
        """Takip edilen balon görünmüyor: önce bekle, sonra yavaş, sonra hızlı ara."""

        self._reset_fire_confirmation()
        lost_for = (
            now - self.last_seen_at if self.last_seen_at is not None else math.inf
        )
        if lost_for <= self.track_loss_hold_seconds:
            # YTNK5 ile aynı: WAIT. Arbiter son TRACK ölçümünü 0,12 sn korur,
            # ardından HOLD ile namlu olduğu yerde durur ve aynı balonu bekler.
            # Bayat TRACK ile kaymaya devam etmek ya da aramaya geçmek, tespit
            # titrediğinde namluyu merkezden uzaklaştırıyordu.
            intent = ControlIntent(
                state=IntentState.WAIT,
                target_track_id=self._public_track_id(self.control_target_key),
            )
            event = cycle_event
            if not self._loss_announced:
                self._loss_announced = True
                event = event or (
                    "Takip edilen balon görünmüyor; namlu yerinde bekliyor "
                    "(YTNK5 gibi)."
                )
            return self._finalize(intent, None, assignments, event)

        if lost_for <= self.track_loss_hold_seconds + self.slow_reacquire_seconds:
            self._slow_search_until = max(
                self._slow_search_until,
                now + self.slow_reacquire_seconds,
            )
            return self._finalize(
                self._search_intent(slow=True), None, assignments, cycle_event
            )

        self._clear_active()
        return self._finalize(
            self._search_intent(),
            None,
            assignments,
            cycle_event or "Hedef yeniden edinilemedi; hızlı taramaya dönüldü.",
        )

    def _update_hanger_reference(self, balloon, assignments, detections, timestamp):
        """Balonun üstündeki hedefin (askı) ortalama konumunu takip boyunca izler."""

        owner, source = self._select_hanger_owner(balloon, assignments, detections)
        self._owner_detection = owner
        if owner is None:
            return
        key = self._target_key(owner)
        if key != self._owner_key:
            self._owner_filter.reset()
            self._owner_key = key
            self._owner_source = source
        self._owner_filter.update(owner, timestamp, point=self._hanger_point(owner))

    def _select_hanger_owner(self, balloon, assignments, detections):
        assignment = self._assignment_for_balloon(assignments, balloon)
        if assignment is not None:
            owner = self._find_owner(detections, self._target_key(assignment.owner))
            if owner is not None:
                return owner, "eşleşme"
        if self._owner_key is not None:
            current = self._find_owner(detections, self._owner_key)
            if current is not None and self._hanger_plausible(current, balloon):
                return current, self._owner_source
        fallback = self._fallback_hanger_owner(balloon, detections)
        if fallback is not None:
            return fallback, "yakın hedef"
        return None, ""

    def _engagement_track_intent(self, balloon, frame_shape, now, measurement_time):
        """YTNK5 ile aynı takip (ham bbox merkezi) + merkez alanı bekleme kapısı."""

        intent = self._tracking_intent(
            balloon, frame_shape, allow_fire=False, now=now,
            measurement_time=measurement_time,
            point=self._engagement_aim_point(balloon),
        )
        fire_requested = self._dwell_fire_ready(
            (intent.error_x, intent.error_y), balloon, frame_shape, measurement_time
        )
        return replace(intent, fire_requested=fire_requested)

    def _engagement_aim_point(self, balloon):
        """Aşama-2/3 nişan noktası: bbox merkezinin biraz üstü (YTNK5: merkez)."""

        return (
            balloon.center[0],
            balloon.center[1] - self.engagement_aim_up_fraction * balloon.height,
        )

    def fire_zone_radius(self, width, height, frame_shape):
        """Ateş için merkez alanı yarıçapı (640 ölçeğinde piksel)."""

        frame_height, frame_width = frame_shape[:2]
        scale = 640.0 / max(frame_width, frame_height)
        radius = self.fire_zone_fraction * min(width, height) * scale
        return min(self.fire_zone_max_px, max(self.fire_zone_min_px, radius))

    def _dwell_fire_ready(self, measured_error, balloon, frame_shape, measurement_time):
        """Bbox merkezi fire_dwell_seconds boyunca merkez alanında mı.

        Pencere içindeki ölçümlerin en az fire_dwell_min_ratio kadarı alan
        içinde olmalı ve son ölçüm alan içinde bulunmalıdır; tek karelik
        sapma bekleme süresini sıfırlamaz. max_lock_sample_gap'ten uzun ölçüm
        boşluğu ya da yetki kapalıyken bekleme baştan başlar.
        """

        if not self._fire_authorized:
            self._reset_fire_confirmation()
            return False
        timestamp = measurement_time
        if self._dwell_last_at is not None and timestamp <= self._dwell_last_at:
            return False
        if (
            self._dwell_last_at is None
            or timestamp - self._dwell_last_at > self.max_lock_sample_gap
        ):
            self._dwell.clear()
            self._dwell_since = timestamp
        self._dwell_last_at = timestamp
        in_zone = math.hypot(*measured_error) <= self.fire_zone_radius(
            balloon.width, balloon.height, frame_shape
        )
        self._dwell.append((timestamp, in_zone))
        while self._dwell and self._dwell[0][0] < timestamp - self.fire_dwell_seconds:
            self._dwell.popleft()
        # 1 µs tolerans: kayan nokta toplamı (ör. 0.95-0.45) süreyi kaçırmasın.
        if not in_zone or timestamp - self._dwell_since < self.fire_dwell_seconds - 1e-6:
            return False
        inside = sum(1 for _, flag in self._dwell if flag)
        return inside / len(self._dwell) >= self.fire_dwell_min_ratio

    def _hanger_description(self):
        if self._owner_key is None or self._fire_offset is None:
            return "askı hedefi yok, namlu bu konumda tutulacak."
        label = f"#{self._owner_key}" if self._owner_key >= 0 else "(kimliksiz)"
        return (
            f"askı: hedef {label} ({self._owner_source}), ortalama merkezi "
            "izleniyor."
        )

    def _update_single_target_tracking(
        self, targets, frame_shape, now, measurement_time
    ):
        if self.active_target_key is None:
            with_ids = [item for item in targets if item.track_id is not None]
            if with_ids:
                active = min(with_ids, key=lambda item: item.track_id)
            elif targets:
                active = min(targets, key=self._target_key)
            else:
                return self._finalize(self._search_intent(), None, [])
            self.active_target_key = self._target_key(active)
        else:
            active = self._find_active(targets)
            if active is None:
                active = self._try_reacquire(targets, frame_shape)
            if active is None:
                self._reset_fire_confirmation()
                return self._finalize(
                    ControlIntent(
                        state=IntentState.WAIT,
                        target_track_id=self._public_track_id(self.active_target_key),
                    ),
                    None,
                    [],
                    "Seçilen takip hedefi görüntü dışında; aynı ID bekleniyor.",
                )
        self._remember_active(active)

        intent = self._tracking_intent(
            active, frame_shape, allow_fire=False,
            now=now, measurement_time=measurement_time,
        )
        return self._finalize(intent, active, [])

    def _tracking_intent(
        self, target, frame_shape, allow_fire, now, measurement_time, point=None
    ):
        """YTNK5 takip niyeti: ham bbox merkezi (ya da verilen nişan noktası)."""

        measured_error = self._control_error_from_point(
            target.center if point is None else point, frame_shape
        )
        target_key = self._target_key(target)
        if self.control_target_key is None:
            self.control_target_key = target_key
            self.control_target_id = target.track_id
            self.target_locked = False
            self.precision_tracking = False
        elif self.control_target_id is None and target.track_id is not None:
            # Tracker o karede iz üretmeyince Ultralytics kutuyu ID'siz döndürür
            # (düşük güvenli yeni hedef). TRACK kimlik ister; kimlik sonradan
            # gelince devralınır, aksi hâlde arbiter HOLD'da kalıyordu.
            self.control_target_id = target.track_id
        locked = self._update_lock_state(math.hypot(*measured_error))
        aim_point = self._frame_point_from_error(measured_error, frame_shape)
        return ControlIntent(
            state=IntentState.LOCKED if locked else IntentState.TRACK,
            error_x=round(measured_error[0]),
            error_y=round(measured_error[1]),
            fire_requested=False,
            # Tracker ayni fiziksel hedefe yakin konumda yeni ID verse bile MCU
            # kontrol oturumu sabit kalir. Bbox etiketi gercek tracker ID'sini
            # gostermeye devam eder; yalniz motor denetimi gereksiz sifirlanmaz.
            target_track_id=self.control_target_id,
            target_center=target.center,
            aim_point=aim_point,
            precision_tracking=self.precision_tracking,
        )

    def _update_lock_state(self, distance):
        """LOCKED (5/10 px) ve hassas profil (10/16 px) histerezisi."""

        if self.target_locked:
            self.target_locked = distance <= self.lock_release_radius
        else:
            self.target_locked = distance <= self.lock_radius
        # Bbox'ın kenarından içeri girmek hassas profil için yeterli değildir;
        # merkeze göre histerezis kullanılır.
        if self.precision_tracking:
            self.precision_tracking = distance <= self.precision_release_radius
        else:
            self.precision_tracking = distance <= self.precision_radius
        return self.target_locked

    def set_reticle_normalized(self, value):
        reticle_x, reticle_y = value
        if not 0.0 <= reticle_x <= 1.0 or not 0.0 <= reticle_y <= 1.0:
            raise ValueError("Nişangah koordinatı 0..1 aralığında olmalı.")
        self.reticle_x_normalized = float(reticle_x)
        self.reticle_y_normalized = float(reticle_y)

    def _search_intent(self, slow=False):
        self._reset_fire_confirmation()
        return ControlIntent(
            state=IntentState.SEARCH,
            pan_rate=self.search_pan_rate,
            fire_requested=False,
            search_slow=bool(slow),
        )

    def _control_error(self, target, frame_shape):
        return self._control_error_from_point(target.center, frame_shape)

    def _control_error_from_point(self, point, frame_shape):
        height, width = frame_shape[:2]
        reticle_x = width * self.reticle_x_normalized
        reticle_y = height * self.reticle_y_normalized
        scale = 640.0 / max(width, height)
        error_x = round((point[0] - reticle_x) * scale)
        error_y = round((reticle_y - point[1]) * scale)
        return error_x, error_y

    def _frame_point_from_error(self, error, frame_shape):
        height, width = frame_shape[:2]
        reticle_x = width * self.reticle_x_normalized
        reticle_y = height * self.reticle_y_normalized
        scale = 640.0 / max(width, height)
        return (
            round(reticle_x + error[0] / scale),
            round(reticle_y - error[1] / scale),
        )

    def _nearest_to_crosshair(self, candidates, frame_shape):
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda item: math.hypot(*self._control_error(item, frame_shape)),
        )

    def _find_active(self, candidates) -> Optional[Detection]:
        return next(
            (
                item
                for item in candidates
                if self._target_key(item) == self.active_target_key
            ),
            None,
        )

    def _clear_active(self):
        self.active_target_key = None
        self.active_target_aliases.clear()
        self.active_started_at = None
        self.last_seen_at = None
        self.last_active_center = None
        self.last_active_class_id = None
        self.control_target_key = None
        self.control_target_id = None
        self.target_locked = False
        self.precision_tracking = False
        self._loss_announced = False
        self._reset_acquisition()
        self._reset_firing()
        self._reset_fire_confirmation()
        self._reset_filters()

    def _reset_filters(self):
        self._owner_filter.reset()
        self._owner_key = None
        self._owner_source = ""

    def _begin_firing(self, balloon, now, measurement_time):
        self._fire_started_this_update = True
        self.fire_started_at = now
        self.fire_laser_started_at = None
        self.fire_command_target_id = (
            self.control_target_id
            if self.control_target_id is not None
            else balloon.track_id
        )
        self.fire_laser_confirmed = False
        # Nişan, son TRACK komutunun hedeflediği noktayla (balon merkezinin
        # biraz üstü) başlar; komut sürekliliği korunur (MCU D teriminde
        # sıçrama olmaz). Askı ofseti de bu noktaya göre dondurulur.
        self._aim = self._engagement_aim_point(balloon)
        self._aim_initial_fresh = True
        self._aim_fresh_samples = 0
        self._aim_total_samples = 0
        owner_recent = (
            self._owner_key is not None
            and self._owner_filter.last_update_time is not None
            and measurement_time - self._owner_filter.last_update_time
            <= self.track_loss_hold_seconds
        )
        if owner_recent:
            owner_x, owner_y = self._owner_filter.position
            self._fire_offset = (self._aim[0] - owner_x, self._aim[1] - owner_y)
        else:
            self._fire_offset = None

    @staticmethod
    def _hanger_point(owner):
        return (owner.center[0], owner.box[1])

    @staticmethod
    def _hanger_limits(owner, balloon):
        return (
            max(owner.width, 2.0 * balloon.width, 40.0),
            max(8.0 * owner.height, 3.0 * balloon.height, 120.0),
        )

    @classmethod
    def _hanger_plausible(cls, owner, balloon):
        if owner.is_balloon or owner.center[1] >= balloon.center[1]:
            return False
        horizontal_limit, vertical_limit = cls._hanger_limits(owner, balloon)
        return (
            abs(owner.center[0] - balloon.center[0]) <= horizontal_limit
            and max(0, balloon.box[1] - owner.box[3]) <= vertical_limit
        )

    @classmethod
    def _fallback_hanger_owner(cls, balloon, detections):
        """Eşleşme yoksa balonun üstündeki en makul hedefi askı olarak seçer."""

        best = None
        best_score = None
        for item in detections:
            if not cls._hanger_plausible(item, balloon):
                continue
            horizontal_limit, vertical_limit = cls._hanger_limits(item, balloon)
            score = (
                abs(item.center[0] - balloon.center[0]) / horizontal_limit
                + max(0, balloon.box[1] - item.box[3]) / vertical_limit
            )
            if best_score is None or score < best_score:
                best, best_score = item, score
        return best

    def _find_owner(self, detections, owner_key):
        if owner_key is None:
            return None
        return next(
            (
                item for item in detections
                if not item.is_balloon and self._target_key(item) == owner_key
            ),
            None,
        )

    def _update_aim(self, detections, measurement_time):
        """Atış/doğrulamada nişan: (nokta, ölçüm taze mi).

        Nişan = askı hedefinin ortalama merkezi + ateş anındaki ofset. Askı
        görünmüyorsa veya filtre ölçümü güvenilmez bulduysa (kutu boyutu ani
        değişti, fiziksel olmayan sıçrama) son nişan korunur ve ölçüm bayat
        işaretlenir; MCU son hızını kısa süre korur, sonra yumuşak durur.
        Askı başka bir kimliğe devredilmez.
        """

        self._aim_total_samples += 1
        if self._aim_initial_fresh:
            self._aim_initial_fresh = False
            self._aim_fresh_samples += 1
            return self._aim, True
        owner = self._find_owner(detections, self._owner_key)
        if owner is None or not self._owner_filter.update(
            owner, measurement_time, point=self._hanger_point(owner)
        ):
            return self._aim, False
        owner_x, owner_y = self._owner_filter.position
        if self._fire_offset is None:
            # Askı ateşten sonra ilk kez görüldü: bu an sıfır deplasmandır.
            self._fire_offset = (self._aim[0] - owner_x, self._aim[1] - owner_y)
        self._aim = (owner_x + self._fire_offset[0], owner_y + self._fire_offset[1])
        self._aim_fresh_samples += 1
        return self._aim, True

    def _stable_assignments(self, detections, now):
        """Global 1:1 eşleşmeyi kısa owner kaçağında kimlik bazlı korur."""

        balloons = [item for item in detections if item.is_balloon]
        targets = [item for item in detections if not item.is_balloon]
        if (
            len(balloons) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
            or len(targets) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
        ):
            self._association_latches.clear()
            return []
        balloons_by_key = {}
        targets_by_key = {}
        for balloon in sorted(balloons, key=self._target_key):
            balloons_by_key.setdefault(self._target_key(balloon), balloon)
        for target in sorted(targets, key=self._target_key):
            targets_by_key.setdefault(self._target_key(target), target)

        assignments = []
        used_balloon_keys = set()
        used_owner_keys = set()
        for balloon_key, latch in sorted(self._association_latches.items()):
            balloon = balloons_by_key.get(balloon_key)
            owner = targets_by_key.get(latch.owner_key)

            if balloon is None:
                if owner is not None:
                    latch.owner = owner
                    latch.owner_seen_at = now
                if now - latch.balloon_seen_at > self.association_latch_seconds:
                    self._association_latches.pop(balloon_key, None)
                else:
                    # Kısa balon kaçağında owner'ı başka balona vermeyerek
                    # bire-bir temporal kimliği iki yönde de koru.
                    used_owner_keys.add(latch.owner_key)
                continue

            latch.balloon = balloon
            latch.balloon_seen_at = now
            if owner is not None:
                # Aynı tracker kimliğine, bbox jitteri için yalnız küçük bir
                # gevşetilmiş geometrik kapı tanınır; sınıfça yakın başka hedefe
                # otomatik atlama yapılmaz.
                score = balloon_target_score(
                    balloon,
                    owner,
                    max_horizontal_factor=1.8,
                    max_vertical_factor=6.0,
                    max_assignment_score=2.1,
                )
                if score is None:
                    self._association_latches.pop(balloon_key, None)
                    continue
                latch.owner = owner
                latch.owner_seen_at = now
            elif now - latch.owner_seen_at > self.association_latch_seconds:
                self._association_latches.pop(balloon_key, None)
                continue

            if (
                balloon_key in used_balloon_keys
                or latch.owner_key in used_owner_keys
            ):
                continue
            assignments.append(
                BalloonAssignment(balloon=balloon, owner=latch.owner)
            )
            used_balloon_keys.add(balloon_key)
            used_owner_keys.add(latch.owner_key)

        remaining = [
            item
            for item in detections
            if (
                item.is_balloon
                and self._target_key(item) not in used_balloon_keys
            )
            or (
                not item.is_balloon
                and self._target_key(item) not in used_owner_keys
            )
        ]
        for assignment in associate_balloons_to_targets(remaining):
            balloon_key = self._target_key(assignment.balloon)
            owner_key = self._target_key(assignment.owner)
            if (
                balloon_key in used_balloon_keys
                or owner_key in used_owner_keys
            ):
                continue
            assignments.append(assignment)
            used_balloon_keys.add(balloon_key)
            used_owner_keys.add(owner_key)
            self._association_latches[balloon_key] = _AssociationLatch(
                balloon_key=balloon_key,
                owner_key=owner_key,
                balloon=assignment.balloon,
                owner=assignment.owner,
                balloon_seen_at=now,
                owner_seen_at=now,
            )

        return sorted(
            assignments,
            key=lambda item: (
                self._target_key(item.balloon),
                self._target_key(item.owner),
            ),
        )

    def _update_acquisition(self, candidates, frame_shape, now):
        """İlk gözlemde yavaş tara; 3 örneğin 2'si doğrulanınca TRACK'e geç."""

        candidates = list(candidates)
        if (
            self._acquire_first_at is not None
            and now - self._acquire_first_at > self.acquire_window_seconds
        ):
            self._reset_acquisition()

        if self._acquire_key is None:
            candidate = self._nearest_to_crosshair(candidates, frame_shape)
            if candidate is None:
                return None, None
            self._begin_acquisition(candidate, now)
            if self.acquire_required_hits == 1:
                self._reset_acquisition()
                return candidate, None
            return (
                None,
                "Aday hedef görüldü; yavaş taramada 2/3 doğrulama bekleniyor.",
            )

        self._acquire_samples += 1
        candidate = self._find_acquisition_candidate(candidates, frame_shape)
        if candidate is not None:
            self._acquire_hits += 1
            self._acquire_key = self._target_key(candidate)
            self._acquire_class_id = candidate.class_id
            self._acquire_last_center = candidate.center
            self._slow_search_until = max(
                self._slow_search_until,
                now + self.slow_reacquire_seconds,
            )
            if self._acquire_hits >= self.acquire_required_hits:
                self._reset_acquisition()
                return candidate, None

        if self._acquire_samples >= self.acquire_max_samples:
            self._reset_acquisition()
            replacement = self._nearest_to_crosshair(candidates, frame_shape)
            if replacement is not None:
                self._begin_acquisition(replacement, now)
                if self.acquire_required_hits == 1:
                    self._reset_acquisition()
                    return replacement, None
        return None, None

    def _begin_acquisition(self, candidate, now):
        self._acquire_key = self._target_key(candidate)
        self._acquire_class_id = candidate.class_id
        self._acquire_last_center = candidate.center
        self._acquire_first_at = now
        self._acquire_hits = 1
        self._acquire_samples = 1
        self._slow_search_until = max(
            self._slow_search_until,
            now + self.slow_reacquire_seconds,
        )

    def _find_acquisition_candidate(self, candidates, frame_shape):
        exact = next(
            (
                item for item in candidates
                if self._target_key(item) == self._acquire_key
            ),
            None,
        )
        if exact is not None:
            return exact
        if self._acquire_last_center is None:
            return None
        compatible = [
            item for item in candidates
            if item.class_id == self._acquire_class_id
        ]
        if not compatible:
            return None
        candidate = min(
            compatible,
            key=lambda item: math.hypot(
                item.center[0] - self._acquire_last_center[0],
                item.center[1] - self._acquire_last_center[1],
            ),
        )
        height, width = frame_shape[:2]
        scale = 640.0 / max(width, height)
        distance = math.hypot(
            candidate.center[0] - self._acquire_last_center[0],
            candidate.center[1] - self._acquire_last_center[1],
        ) * scale
        return candidate if distance <= self.reacquire_radius else None

    def _reset_acquisition(self):
        self._acquire_key = None
        self._acquire_class_id = None
        self._acquire_last_center = None
        self._acquire_first_at = None
        self._acquire_hits = 0
        self._acquire_samples = 0

    def _aim_intent(
        self, aim_center, frame_shape, measurement_fresh, fire_requested,
        target_id=None,
    ):
        """Verilen nişan noktasına TRACK niyeti (atış, doğrulama, kısa kayıp).

        TRACK protokolü kararlı bir hedef kimliği ister. Kimlik varsa ölçüm
        bayat olsa bile komut türü TRACK kalır; TRACK<->MANUAL zıplaması ve
        her geçişteki ani fren olmaz. Kimlik hiç yoksa sıfır-hızlı FIRE.
        """

        if target_id is None:
            target_id = self.fire_command_target_id
        track_motion = target_id is not None
        height, width = frame_shape[:2]
        aim = (
            max(0, min(width - 1, round(aim_center[0]))),
            max(0, min(height - 1, round(aim_center[1]))),
        )
        measured_error = self._control_error_from_point(aim, frame_shape)
        measured_distance = math.hypot(*measured_error)
        if track_motion:
            state = (
                IntentState.LOCKED
                if measured_distance <= self.lock_release_radius
                else IntentState.TRACK
            )
            error_x, error_y = map(round, measured_error)
        else:
            state = IntentState.LOCKED
            error_x, error_y = 0, 0
        return ControlIntent(
            state=state,
            error_x=error_x,
            error_y=error_y,
            fire_requested=bool(fire_requested),
            target_track_id=target_id,
            target_center=aim,
            aim_point=aim,
            precision_tracking=(
                track_motion
                and measured_distance <= self.precision_release_radius
            ),
            fire_motion_tracking=bool(track_motion),
            measurement_fresh=bool(measurement_fresh) or not track_motion,
        )

    def _reset_firing(self):
        self.fire_started_at = None
        self.fire_laser_started_at = None
        self.fire_command_target_id = None
        self.fire_laser_confirmed = False
        self._fire_offset = None
        self._aim_initial_fresh = False

    def _active_session_keys(self):
        keys = set(self.active_target_aliases)
        for key in (
            self.active_target_key,
            self.control_target_key,
            self.fire_command_target_id,
        ):
            if key is not None:
                keys.add(key)
        return keys

    def _remember_attempt_cooldown(self, now):
        keys = self._active_session_keys()
        center = self._aim or self.last_active_center
        if center is None or self.last_active_class_id is None:
            return
        self._recent_attempt = _RecentAttempt(
            target_keys=frozenset(keys),
            class_id=self.last_active_class_id,
            center=center,
            cooldown_until=now + self.post_fire_cooldown_seconds,
        )

    def _block_failed_target(self):
        """Hakkı biten hedefi gerçek bir tarama dönüşüne kadar bırakır."""

        keys = self._attempt_keys()
        if keys and not any(
            block.target_keys.intersection(keys) for block in self._rescan_blocks
        ):
            self._rescan_blocks.append(_RescanBlock(target_keys=frozenset(keys)))

    def _update_rescan_blocks(self, detections, now):
        keys_in_frame = {self._target_key(item) for item in detections}
        retained = []
        for block in self._rescan_blocks:
            visible = bool(block.target_keys.intersection(keys_in_frame))
            if visible and block.ready_for_return:
                # Gerçek tarama dönüşü: hedef yeniden seçilebilir, hakkı yenilenir.
                for key in block.target_keys:
                    self._attempt_counts.pop(key, None)
                continue
            if visible:
                block.missing_since = None
            elif block.missing_since is None:
                block.missing_since = now
            elif now - block.missing_since >= self.rescan_absence_seconds:
                block.ready_for_return = True
            retained.append(block)
        self._rescan_blocks = retained

    def _candidate_blocked_for_rescan(self, candidate, assignments):
        if not self._rescan_blocks:
            return False
        keys = {self._target_key(candidate)}
        owner_key = self._assigned_owner_key(candidate, assignments)
        if owner_key is not None:
            keys.add(owner_key)
        return any(block.target_keys.intersection(keys) for block in self._rescan_blocks)

    def _assigned_owner_key(self, balloon, assignments):
        assignment = self._assignment_for_balloon(assignments, balloon)
        return None if assignment is None else self._target_key(assignment.owner)

    def _expire_recent_attempt(self, now):
        if (
            self._recent_attempt is not None
            and now >= self._recent_attempt.cooldown_until
        ):
            self._recent_attempt = None

    def _candidate_in_attempt_cooldown(self, candidate, now, frame_shape):
        attempt = self._recent_attempt
        if attempt is None or now >= attempt.cooldown_until:
            return False
        if self._target_key(candidate) in attempt.target_keys:
            return True
        if candidate.class_id != attempt.class_id:
            return False
        height, width = frame_shape[:2]
        scale = 640.0 / max(width, height)
        return math.hypot(
            candidate.center[0] - attempt.center[0],
            candidate.center[1] - attempt.center[1],
        ) * scale <= self.reacquire_radius

    def _assignment_for_balloon(self, assignments, balloon):
        balloon_key = self._target_key(balloon)
        return next(
            (
                assignment for assignment in assignments
                if self._target_key(assignment.balloon) == balloon_key
            ),
            None,
        )

    def fire_window_active(self, now=None):
        """Kontrol timer'inin inference beklemeden FIRE süresini sınırlaması için."""
        if self.fire_started_at is None:
            return False
        now = self.time_source() if now is None else now
        return now < self._fire_deadline()

    def _fire_deadline(self):
        if self.fire_started_at is None:
            return 0.0
        if self.require_laser_feedback:
            if self.fire_laser_started_at is None:
                return self.fire_started_at + self.laser_feedback_timeout_seconds
            return self.fire_laser_started_at + self.fire_duration_seconds
        return self.fire_started_at + self.fire_duration_seconds

    def fire_window_limits(self):
        """Kontrol katmanının aynı sınır karşılaştırmalarını yapacağı zamanları verir."""
        if self.fire_started_at is None:
            return 0.0, None
        duration_deadline = self._fire_deadline()
        return duration_deadline, None

    def _reset_fire_confirmation(self):
        self._dwell.clear()
        self._dwell_since = None
        self._dwell_last_at = None

    def _remember_active(self, target):
        self.active_target_aliases.add(self._target_key(target))
        self.last_active_center = target.center
        self.last_active_size = (target.width, target.height)
        self.last_active_class_id = target.class_id

    def _engagement_reacquire_radius(self, frame_shape):
        """Aşama-2/3: kopan kimlik için balon boyutuna bağlı yakınlık (640 ölçeği)."""

        if self.last_active_size is None:
            return self.reacquire_radius
        height, width = frame_shape[:2]
        scale = 640.0 / max(width, height)
        size = max(self.last_active_size) * scale
        return min(
            self.reacquire_radius,
            max(12.0, self.engagement_reacquire_size_factor * size),
        )

    def _try_reacquire(self, candidates, frame_shape, radius=None):
        if self.last_active_center is None:
            return None
        radius = self.reacquire_radius if radius is None else radius
        reference = self.last_active_center
        compatible = [
            item for item in candidates
            if item.class_id == self.last_active_class_id
        ]
        if not compatible:
            return None
        candidate = min(
            compatible,
            key=lambda item: math.hypot(
                item.center[0] - reference[0],
                item.center[1] - reference[1],
            ),
        )
        height, width = frame_shape[:2]
        scale = 640.0 / max(width, height)
        distance = math.hypot(
            candidate.center[0] - reference[0],
            candidate.center[1] - reference[1],
        ) * scale
        if distance > radius:
            return None
        if self.active_target_key is not None:
            self.active_target_aliases.add(self.active_target_key)
        self.active_target_key = self._target_key(candidate)
        self.active_target_aliases.add(self.active_target_key)
        self.last_seen_at = self.time_source()
        self._remember_active(candidate)
        return candidate

    @staticmethod
    def _target_key(target):
        if target.track_id is not None:
            return target.track_id
        x_bucket = round(target.center[0] / 40)
        y_bucket = round(target.center[1] / 40)
        return -((target.class_id + 1) * 1_000_000 + x_bucket * 1_000 + y_bucket + 1)

    @staticmethod
    def _public_track_id(target_key):
        return target_key if target_key is not None and target_key >= 0 else None

    def _finalize(self, intent, selected, assignments, forced_event=None):
        reported_target = intent.target_track_id
        state_changed = intent.state != self.last_state
        target_changed = reported_target != self.last_reported_target
        search_profile_changed = (
            intent.state == IntentState.SEARCH
            and intent.search_slow != self.last_search_slow
        )
        event = forced_event
        lock_flip = (
            not target_changed
            and {self.last_state, intent.state}
            == {IntentState.TRACK, IntentState.LOCKED}
        )

        if event is None and lock_flip:
            # Aynı hedefte kilit alanına giriş/çıkış: "hedef seçildi" tekrar
            # yazılmaz; kilit mesajı hedef başına bir kez yazılır.
            if (
                intent.state == IntentState.LOCKED
                and self._lock_announced_target != reported_target
            ):
                event = "Hedef merkezi kilit alanında; kararlı kilit doğrulanıyor."
                self._lock_announced_target = reported_target
        elif event is None and (
            state_changed or target_changed or search_profile_changed
        ):
            search_message = (
                "Aday/hedef kısa süreli kayıp; yavaş yeniden edinim taraması sürüyor."
                if intent.search_slow
                else "Hedef yok; hızlı yatay tarama isteği üretildi."
            )
            messages = {
                IntentState.SEARCH: search_message,
                IntentState.WAIT: "Aktif hedef kısa süreli kayıp; aynı ID bekleniyor.",
                IntentState.TRACK: "Hedef seçildi ve merkez takibi başladı.",
                IntentState.LOCKED: "Hedef merkezi kilit alanında; kararlı kilit doğrulanıyor.",
                IntentState.IDLE: None,
            }
            event = messages[intent.state]
            if intent.state == IntentState.LOCKED:
                self._lock_announced_target = reported_target
            elif target_changed:
                self._lock_announced_target = None

        self.last_state = intent.state
        self.last_reported_target = reported_target
        self.last_search_slow = intent.search_slow
        return PhaseDecision(
            intent=intent,
            selected=selected,
            assignments=list(assignments),
            event=event,
            fire_started=self._fire_started_this_update,
            fire_completed=self._fire_completed_this_update,
        )
