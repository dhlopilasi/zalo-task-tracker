from abc import ABC, abstractmethod

class BaseCollector(ABC):
    @abstractmethod
    def collect(self, **kwargs):
        raise NotImplementedError
