from dataclasses import dataclass, field
import time
from typing import List

import serial
from serial.tools import list_ports

from .protocol import Frame
from .stream import FrameStreamParser


ARDUINO_VID = 0x2341


@dataclass
class TransportPoll:
    frames: List[Frame] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)
    connected_changed: bool = False


class SerialTransport:
    """USB CDC seri portunu bloklamadan bulur, okur ve yazar."""

    def __init__(self, baud=115200, retry_seconds=1.0, enabled=True):
        self.baud = baud
        self.retry_seconds = retry_seconds
        self.enabled = enabled
        self.serial_port = None
        self.port_name = None
        self.connected_at = None
        self.next_probe_at = 0.0
        self.parser = FrameStreamParser()

    @property
    def connected(self):
        return self.serial_port is not None and self.serial_port.is_open

    def _find_port(self):
        for port in list_ports.comports():
            description = " ".join(
                filter(None, (port.description, port.manufacturer, port.product))
            ).lower()
            if port.vid == ARDUINO_VID or "uno r4" in description:
                return port.device
        return None

    def _connect(self, now):
        port_name = self._find_port()
        if port_name is None:
            self.next_probe_at = now + self.retry_seconds
            return None
        try:
            self.serial_port = serial.Serial(
                port_name,
                self.baud,
                timeout=0,
                write_timeout=0,
            )
        except serial.SerialException as exc:
            self.serial_port = None
            self.port_name = None
            self.next_probe_at = now + self.retry_seconds
            return f"Arduino portu açılamadı ({port_name}): {exc}"

        self.port_name = port_name
        self.connected_at = now
        self.parser.reset()
        return f"Arduino bağlandı: {port_name}, {self.baud} 8N1"

    def _disconnect(self, reason, now):
        port_name = self.port_name
        try:
            if self.serial_port is not None:
                self.serial_port.close()
        except serial.SerialException:
            pass
        self.serial_port = None
        self.port_name = None
        self.connected_at = None
        self.parser.reset()
        self.next_probe_at = now + self.retry_seconds
        suffix = f" ({port_name})" if port_name else ""
        return f"Arduino bağlantısı kesildi{suffix}: {reason}"

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        result = TransportPoll()
        if not self.enabled:
            return result

        if not self.connected:
            if now >= self.next_probe_at:
                message = self._connect(now)
                if self.connected:
                    result.connected_changed = True
                if message:
                    result.messages.append(message)
            return result

        try:
            waiting = self.serial_port.in_waiting
            if waiting:
                result.frames.extend(self.parser.feed(self.serial_port.read(waiting)))
        except (serial.SerialException, OSError) as exc:
            result.messages.append(self._disconnect(str(exc), now))
            result.connected_changed = True
        return result

    def write(self, raw: bytes, now=None):
        now = time.monotonic() if now is None else now
        if not self.connected:
            return False, None
        try:
            written = self.serial_port.write(raw)
            if written != len(raw):
                return False, f"Eksik seri yazma: {written}/{len(raw)} bayt"
            return True, None
        except (serial.SerialException, serial.SerialTimeoutException, OSError) as exc:
            return False, self._disconnect(str(exc), now)

    def close(self):
        if self.serial_port is not None:
            try:
                self.serial_port.close()
            except serial.SerialException:
                pass
        self.serial_port = None
        self.port_name = None
        self.connected_at = None
