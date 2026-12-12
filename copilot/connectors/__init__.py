"""Base interfaces and registry for read-only context connectors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Protocol

from ..material import Source

KEYCHAIN_SERVICE = "murmury-connectors"
_keychain_cache: dict[tuple[str, str], str | None] = {}


@dataclass(frozen=True)
class ConfigField:
    """A value a connector needs before it can fetch context."""

    key: str
    label: str
    secret: bool = False
    required: bool = True


class Connector(Protocol):
    """The interface implemented by each context connector."""

    id: str
    name: str
    config_fields: tuple[ConfigField, ...]

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        """Fetch read-only context and return it as material sources."""
        ...


_registry: dict[str, Connector] = {}


def register(connector: Connector) -> None:
    """Register a connector implementation by its stable ID."""
    if not connector.id or not connector.name:
        raise ValueError("A connector must have an ID and a name")
    if connector.id in _registry:
        raise ValueError(f"Connector already registered: {connector.id}")
    _registry[connector.id] = connector


def unregister(connector_id: str) -> None:
    """Remove a connector from the registry."""
    _registry.pop(connector_id, None)


def registered() -> tuple[Connector, ...]:
    """Return registered connectors in registration order."""
    return tuple(_registry.values())


def get_secret(connector_id: str, key: str) -> str | None:
    """Read a connector secret from the system credential store."""
    account = f"{connector_id}:{key}"
    cache_key = (connector_id, key)
    if cache_key not in _keychain_cache:
        try:
            import keyring

            _keychain_cache[cache_key] = keyring.get_password(KEYCHAIN_SERVICE, account)
        except Exception:
            _keychain_cache[cache_key] = None
    return _keychain_cache[cache_key]


def save_secret(connector_id: str, key: str, value: str | None) -> None:
    """Save or delete a connector secret in the system credential store."""
    import keyring

    account = f"{connector_id}:{key}"
    if value:
        keyring.set_password(KEYCHAIN_SERVICE, account, value)
        _keychain_cache[(connector_id, key)] = value
    else:
        try:
            keyring.delete_password(KEYCHAIN_SERVICE, account)
        except Exception:
            pass
        _keychain_cache[(connector_id, key)] = None


def load_all(
    configs: Mapping[str, Mapping[str, str]] | None = None,
    connectors: tuple[Connector, ...] | None = None,
) -> list[Source]:
    """Fetch each connector once; isolate failures as warning sources.

    Explicit config values override keychain values. Connector content remains
    in memory and is never written to disk by this package.
    """
    sources: list[Source] = []
    supplied = configs or {}

    for connector in connectors if connectors is not None else registered():
        config = dict(supplied.get(connector.id, {}))
        missing: list[str] = []

        for field in connector.config_fields:
            value = config.get(field.key)
            if field.secret and not value:
                value = get_secret(connector.id, field.key)
            if value:
                config[field.key] = value
            elif field.required:
                missing.append(field.label)

        if missing:
            sources.append(
                Source(
                    name=connector.name,
                    kind="connector",
                    text="",
                    warning=f"missing required configuration: {', '.join(missing)}",
                )
            )
            continue

        try:
            fetched = connector.fetch(config)
            if not isinstance(fetched, list) or not all(
                isinstance(source, Source) for source in fetched
            ):
                raise TypeError("connector must return a list of material.Source objects")
            sources.extend(fetched)
        except Exception as error:
            sources.append(
                Source(
                    name=connector.name,
                    kind="connector",
                    text="",
                    warning=f"could not load context ({type(error).__name__})",
                )
            )

    return sources
