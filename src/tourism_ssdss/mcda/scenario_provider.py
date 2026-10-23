from abc import ABC, abstractmethod
from typing import List, Optional
from tourism_ssdss.mcda.contracts import ScenarioSpec

class ScenarioProvider(ABC):
    @abstractmethod
    def load_scenario(self, scenario_id: str) -> ScenarioSpec:
        pass
    
    @abstractmethod
    def list_scenarios(self) -> List[str]:
        pass
