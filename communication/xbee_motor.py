import serial


class XBeeMotorLink:
    """Ayri motor Arduino'suna XBee S2C (transparent/AT mod) uzerinden tek
    baytlik ac/kapa komutu yazar. Mevcut CommunicationManager/SerialTransport
    protokolunden bagimsiz, kendi COM portunu kullanan basit bir baglanti."""

    def __init__(self, port, baud=9600):
        self.port = port
        self.baud = baud
        self._serial = None

    @property
    def connected(self):
        return self._serial is not None and self._serial.is_open

    def connect(self):
        if self.connected:
            return True, None
        try:
            self._serial = serial.Serial(
                self.port, self.baud, timeout=0, write_timeout=0
            )
            return True, None
        except serial.SerialException as exc:
            self._serial = None
            return False, str(exc)

    def send(self, command: str):
        if not self.connected:
            ok, err = self.connect()
            if not ok:
                return False, err
        try:
            self._serial.write(command.encode("ascii"))
            return True, None
        except (serial.SerialException, serial.SerialTimeoutException, OSError) as exc:
            self._serial = None
            return False, str(exc)

    def close(self):
        if self._serial is not None:
            try:
                self._serial.close()
            except serial.SerialException:
                pass
        self._serial = None
