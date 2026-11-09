from abc import ABC, abstractmethod
from models import CheckResult

class BaseAdapter(ABC):
    @abstractmethod
    async def check(
        self,
        lat: float,
        lon: float,
        product_query: str,
        product_id: str = None
    ) -> CheckResult:
        """Check product availability at a given location."""
        ...
    
    async def close(self):
        """Clean up resources."""
        pass
