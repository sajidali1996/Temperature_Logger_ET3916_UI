from __future__ import annotations

import serial


class SerialTransport:
    def __init__(self, port: str, baudrate: int = 115200, timeout: float = 1.0) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.ser: serial.Serial | None = None

    def open(self) -> None:
        if self.ser and self.ser.is_open:
            return
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout,
        )

    def close(self) -> None:
        if self.ser:
            try:
                self.ser.close()
            finally:
                self.ser = None

    def __enter__(self) -> "SerialTransport":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def write(self, data: bytes) -> None:
        assert self.ser is not None
        self.ser.write(data)

    def reset_input_buffer(self) -> None:
        assert self.ser is not None
        self.ser.reset_input_buffer()

    def read_exact(self, n: int) -> bytes:
        assert self.ser is not None
        buf = b""
        while len(buf) < n:
            chunk = self.ser.read(n - len(buf))
            if not chunk:
                break
            buf += chunk
        return buf

    def read_frame(self) -> bytes | None:
        """
        Finds 0xFE header, reads length (2), msg, crc (2). Validates CRC in client.
        """
        assert self.ser is not None

        # Find header 0xFE
        while True:
            b = self.ser.read(1)
            if not b:
                return None
            if b[0] == 0xFE:
                break

        length_bytes = self.read_exact(2)
        if len(length_bytes) != 2:
            return None

        msg_len = int.from_bytes(length_bytes, "big")
        msg = self.read_exact(msg_len)
        if len(msg) != msg_len:
            return None

        crc_bytes = self.read_exact(2)
        if len(crc_bytes) != 2:
            return None

        return bytes([0xFE]) + length_bytes + msg + crc_bytes
