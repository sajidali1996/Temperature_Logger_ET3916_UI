from __future__ import annotations

from typing import List, Optional

from .protocol import build_read_cmd, crc16_modbus, parse_readings
from .transport import SerialTransport


class ET3916Client:
    def __init__(self, transport: SerialTransport) -> None:
        self.transport = transport

    def read_temperatures(self, channel_count: int) -> Optional[List[float]]:
        cmd = build_read_cmd(channel_count)
        self.transport.reset_input_buffer()
        self.transport.write(cmd)

        frame = self.transport.read_frame()
        if not frame:
            return None

        # Validate CRC here (transport doesn't do it)
        length_bytes = frame[1:3]
        msg = frame[3:-2]
        recv_crc = int.from_bytes(frame[-2:], "little")
        calc_crc = crc16_modbus(length_bytes + msg)
        if recv_crc != calc_crc:
            return None

        temps = parse_readings(frame)
        if not temps:
            return None
        return temps[:channel_count]
