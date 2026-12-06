from dataclasses import dataclass, field
import os
import time
from typing import List

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame


def axis_direction(value, deadzone=0.20):
    """Deadzone disinda analog buyuklugunden bagimsiz sabit yon uretir."""
    value = max(-1.0, min(1.0, float(value)))
    if abs(value) <= deadzone:
        return 0
    return 1 if value > 0 else -1


def latched_axis_direction(value, previous, engage_deadzone=0.20, release_deadzone=0.12):
    """Merkez cevresindeki jitter'in sabit hiz komutunu darbeli yapmasini engeller."""
    value = max(-1.0, min(1.0, float(value)))
    previous = int(previous)
    if previous == 0:
        return axis_direction(value, engage_deadzone)
    if abs(value) <= release_deadzone:
        return 0
    direction = 1 if value > 0 else -1
    if direction != previous and abs(value) > engage_deadzone:
        return direction
    return previous


def normalize_trigger(value):
    """Hem -1..1 hem de 0..1 SDL tetik eksenlerini 0..1'e çevirir."""
    value = max(-1.0, min(1.0, float(value)))
    if value < -0.5:
        return (value + 1.0) / 2.0
    return max(0.0, value)


@dataclass(frozen=True)
class GamepadState:
    connected: bool = False
    pan: float = 0.0
    tilt: float = 0.0
    laser_on_pressed: bool = False
    laser_off_pressed: bool = False
    precision: bool = False
    zoom_in_pressed: bool = False
    zoom_out_pressed: bool = False
    test_motor_pressed: bool = False
    square_pressed: bool = False
    events: List[str] = field(default_factory=list)


class DualSenseController:
    AXIS_PAN = 2
    AXIS_TILT = 1
    AXIS_L2 = 4
    BUTTON_LASER_OFF = 0  # X / Cross
    BUTTON_TEST_MOTOR = 1  # Daire / Circle
    BUTTON_SQUARE = 2       # Kare / Square
    BUTTON_LASER_ON = 3   # Üçgen
    BUTTON_ZOOM_OUT = 9   # L1
    BUTTON_ZOOM_IN = 10   # R1

    # Tek esik, L2 degeri sinirda gezinirken normal/hassas hiz arasinda anlik
    # gecis uretiyordu. Ayrik acma-kapama esikleri bu hiz sicrama yolunu kapatir.
    PRECISION_ON_THRESHOLD = 0.60
    PRECISION_OFF_THRESHOLD = 0.35
    # L2 analog hassasiyet çarpanı değildir. Stick deadzone dışına çıktığında
    # yönü koruyup sabit, düşük bir rate üretir; küçük analog oynamalar yüzünden
    # MCU'ya tek-tük mikro-adım gitmesini engeller.

    def __init__(self, retry_seconds=1.0):
        self.retry_seconds = retry_seconds
        self.joystick = None
        self.next_scan_at = 0.0
        self.previous_buttons = {}
        self.precision_active = False
        self.pan_direction = 0
        self.tilt_direction = 0
        self.initialized = False

    @property
    def connected(self):
        return self.joystick is not None and self.joystick.get_init()

    def initialize(self):
        if self.initialized:
            return
        pygame.init()
        pygame.joystick.init()
        self.initialized = True

    def _connect(self, now):
        self.initialize()
        pygame.joystick.quit()
        pygame.joystick.init()
        selected = None
        for index in range(pygame.joystick.get_count()):
            candidate = pygame.joystick.Joystick(index)
            candidate.init()
            if "dualsense" in candidate.get_name().lower():
                selected = candidate
                break
            if selected is None:
                selected = candidate
        self.joystick = selected
        self.next_scan_at = now + self.retry_seconds
        self.previous_buttons.clear()
        self.precision_active = False
        self.pan_direction = 0
        self.tilt_direction = 0
        if selected is None:
            return None
        # Bağlantı kurulurken basılı duran bir tuş yeni basılmış sayılmaz.
        # Özellikle yeniden bağlanmada basılı Üçgen'in lazeri kurmasını engeller.
        for button in (
            self.BUTTON_LASER_OFF,
            self.BUTTON_TEST_MOTOR,
            self.BUTTON_SQUARE,
            self.BUTTON_LASER_ON,
            self.BUTTON_ZOOM_OUT,
            self.BUTTON_ZOOM_IN,
        ):
            self.previous_buttons[button] = self._button(button)
        return (
            f"PS5 kolu hazır: {selected.get_name()} "
            f"({selected.get_numaxes()} eksen, {selected.get_numbuttons()} tuş)"
        )

    def _axis(self, index):
        if self.joystick is None or index >= self.joystick.get_numaxes():
            return 0.0
        return self.joystick.get_axis(index)

    def _button(self, index):
        return bool(
            self.joystick
            and index < self.joystick.get_numbuttons()
            and self.joystick.get_button(index)
        )

    def _button_edge(self, index):
        current = self._button(index)
        previous = self.previous_buttons.get(index, False)
        self.previous_buttons[index] = current
        return current and not previous

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        events = []
        if not self.connected:
            if now >= self.next_scan_at:
                try:
                    message = self._connect(now)
                    if message:
                        events.append(message)
                except pygame.error as exc:
                    self.joystick = None
                    self.next_scan_at = now + self.retry_seconds
                    events.append(f"PS5 kolu açılamadı: {exc}")
            if not self.connected:
                return GamepadState(events=events)

        try:
            pygame.event.pump()
            self.pan_direction = latched_axis_direction(
                self._axis(self.AXIS_PAN), self.pan_direction
            )
            # Gömülü test göndericisiyle aynı sözleşme: sol Y ham yönü korunur.
            self.tilt_direction = latched_axis_direction(
                self._axis(self.AXIS_TILT), self.tilt_direction
            )
            trigger = normalize_trigger(self._axis(self.AXIS_L2))
            if self.precision_active:
                self.precision_active = trigger > self.PRECISION_OFF_THRESHOLD
            else:
                self.precision_active = trigger >= self.PRECISION_ON_THRESHOLD

            return GamepadState(
                connected=True,
                pan=self.pan_direction,
                tilt=self.tilt_direction,
                laser_on_pressed=self._button_edge(self.BUTTON_LASER_ON),
                laser_off_pressed=self._button_edge(self.BUTTON_LASER_OFF),
                precision=self.precision_active,
                zoom_in_pressed=self._button_edge(self.BUTTON_ZOOM_IN),
                zoom_out_pressed=self._button_edge(self.BUTTON_ZOOM_OUT),
                test_motor_pressed=self._button_edge(self.BUTTON_TEST_MOTOR),
                square_pressed=self._button_edge(self.BUTTON_SQUARE),
                events=events,
            )
        except pygame.error as exc:
            self.joystick = None
            self.precision_active = False
            self.pan_direction = 0
            self.tilt_direction = 0
            self.next_scan_at = now + self.retry_seconds
            events.append(f"PS5 bağlantısı kesildi: {exc}")
            return GamepadState(events=events)

    def close(self):
        if self.joystick is not None:
            self.joystick.quit()
        self.joystick = None
        self.precision_active = False
        self.pan_direction = 0
        self.tilt_direction = 0
        if self.initialized:
            pygame.joystick.quit()
            pygame.quit()
        self.initialized = False
