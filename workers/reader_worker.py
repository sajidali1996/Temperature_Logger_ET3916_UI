from __future__ import annotations

import queue
import threading
import time
from datetime import datetime

from temperature_logger.et3916.client import ET3916Client
from temperature_logger.et3916.transport import SerialTransport
from temperature_logger.logging.excel_writer import ExcelBufferedWriter


def reader_worker(
    stop_evt: threading.Event,
    out_q: queue.Queue,
    com_port: str,
    channel_count: int,
    interval_s: float,
    excel_path: str,
    flush_interval_s: float = 120.0,
) -> None:
    """
    Background thread:
    - Reads temperatures continuously
    - Sends events to UI via queue
    - Buffers Excel writes and flushes periodically
    """
    try:
        writer = ExcelBufferedWriter(excel_path, flush_interval_s=flush_interval_s)

        with SerialTransport(com_port, baudrate=115200, timeout=1.0) as transport:
            client = ET3916Client(transport)

            while not stop_evt.is_set():
                ts = datetime.now()

                temps = client.read_temperatures(channel_count)
                if temps is not None:
                    writer.add_row(ts, temps)
                    out_q.put(("data", ts, temps))
                else:
                    out_q.put(("status", ts, "No valid response"))

                if writer.maybe_flush():
                    out_q.put(("status", datetime.now(), f"Flushed to Excel ({int(flush_interval_s)}s)"))

                # Responsive sleep
                remaining = max(0.0, interval_s)
                step = 0.1
                while remaining > 0 and not stop_evt.is_set():
                    time.sleep(min(step, remaining))
                    remaining -= step

            if writer.flush_final():
                out_q.put(("status", datetime.now(), "Final flush to Excel"))

    except Exception as e:
        out_q.put(("error", datetime.now(), str(e)))
