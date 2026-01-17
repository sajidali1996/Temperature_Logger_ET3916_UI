from __future__ import annotations

import struct
from typing import List, Optional


def crc16_modbus(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/Modbus (reflected poly 0xA001)."""
    crc = init
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def build_read_cmd(channels: int) -> bytes:
    if not (1 <= channels <= 64):
        raise ValueError("Channel count must be 1..64")
    msg = bytes([0x60, channels])
    length = len(msg).to_bytes(2, "big")   # big-endian length
    crc_input = length + msg               # CRC excludes 0xFE header
    crc = crc16_modbus(crc_input)
    crc_le = crc.to_bytes(2, "little")     # CRC sent LSB first
    return bytes([0xFE]) + length + msg + crc_le


def parse_readings(frame: bytes) -> Optional[List[float]]:
    """
    frame: FE | LEN(2) | MSG... | CRC(2)
    MSG: 0x60, ch_num, then ch_num floats (little-endian)
    """
    if not frame or len(frame) < 1 + 2 + 2 + 2:
        return None
    msg = frame[3:-2]
    if len(msg) < 2 or msg[0] != 0x60:
        return None

    ch_num = msg[1]
    data = msg[2:]
    if len(data) < ch_num * 4:
        return None

    temps: List[float] = []
    for i in range(ch_num):
        raw = data[i * 4:(i + 1) * 4]
        temps.append(struct.unpack("<f", raw)[0])
    return temps
