from .base import Collector
from .system import SystemCollector
from .gold import GoldCollector
from .weather import WeatherCollector
from .port import PortCollector

COLLECTOR_REGISTRY: dict[str, type[Collector]] = {
    "system": SystemCollector,
    "gold": GoldCollector,
    "weather": WeatherCollector,
    "port": PortCollector,
}

__all__ = [
    "Collector",
    "COLLECTOR_REGISTRY",
    "SystemCollector",
    "GoldCollector",
    "WeatherCollector",
    "PortCollector",
]
