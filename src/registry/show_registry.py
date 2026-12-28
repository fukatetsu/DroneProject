from __future__ import annotations

from typing import Any, Callable, Dict, Type

from ..shows.base.show import Show


ShowFactory = Callable[..., Show]


class ShowRegistry:
    def __init__(self) -> None:
        """Execute __init__.

        Returns:
            Result returned by __init__.
        """
        self._registry: Dict[str, ShowFactory] = {}

    def register(self, name: str, factory: ShowFactory) -> None:
        """Execute register.

        Args:
            name: Value passed to register.
            factory: Value passed to register.

        Returns:
            Result returned by register.
        """
        if name in self._registry:
            raise ValueError(f"Show '{name}' is already registered")
        self._registry[name] = factory

    def create(self, name: str, *args: Any, **kwargs: Any) -> Show:
        """Execute create.

        Args:
            name: Value passed to create.
            args: Value passed to create.
            kwargs: Value passed to create.

        Returns:
            Result returned by create.
        """
        if name not in self._registry:
            raise KeyError(f"Unknown show '{name}'")
        return self._registry[name](*args, **kwargs)


registry = ShowRegistry()
