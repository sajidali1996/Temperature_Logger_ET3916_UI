from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import List

from openpyxl import Workbook, load_workbook


def make_excel_filename(channel_count: int) -> str:
    d = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return f"ET3916_Readings_{d}_CH{channel_count}.xlsx"


def ensure_workbook(filepath: str, headers: List[str]) -> None:
    if not os.path.exists(filepath):
        wb = Workbook()
        ws = wb.active
        ws.title = "Readings"
        ws.append(headers)
        wb.save(filepath)
        try:
            wb.close()
        except Exception:
            pass
        return

    wb = load_workbook(filepath)
    ws = wb.active
    first_row = [cell.value for cell in ws[1]]
    try:
        wb.close()
    except Exception:
        pass

    if first_row != headers:
        raise RuntimeError("Excel file headers do not match current channel naming.")


def _flush_rows_to_excel(filepath: str, rows: List[List]) -> None:
    wb = load_workbook(filepath)
    ws = wb.active
    for r in rows:
        ws.append(r)
    wb.save(filepath)
    try:
        wb.close()
    except Exception:
        pass


@dataclass
class ExcelBufferedWriter:
    filepath: str
    flush_interval_s: float = 120.0

    def __post_init__(self) -> None:
        self._buffer: List[List] = []
        self._last_flush = time.time()

    def add_row(self, timestamp: datetime, temps: List[float]) -> None:
        self._buffer.append([timestamp.strftime("%Y-%m-%d %H:%M:%S")] + list(temps))

    def maybe_flush(self) -> bool:
        now = time.time()
        if self._buffer and (now - self._last_flush >= self.flush_interval_s):
            _flush_rows_to_excel(self.filepath, self._buffer)
            self._buffer.clear()
            self._last_flush = now
            return True
        return False

    def flush_final(self) -> bool:
        if self._buffer:
            _flush_rows_to_excel(self.filepath, self._buffer)
            self._buffer.clear()
            return True
        return False
