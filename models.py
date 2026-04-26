from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone


@dataclass(slots=True)
class SensorReading:
    device_id: str
    temperature_c: float | None
    humidity_pct: float | None
    battery_pct: int | None
    rssi: int
    timestamp: str

    @classmethod
    def now(
        cls,
        *,
        device_id: str,
        temperature_c: float | None,
        humidity_pct: float | None,
        battery_pct: int | None,
        rssi: int,
    ) -> "SensorReading":
        return cls(
            device_id=device_id,
            temperature_c=temperature_c,
            humidity_pct=humidity_pct,
            battery_pct=battery_pct,
            rssi=rssi,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
