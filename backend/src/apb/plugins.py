"""Extension points: one :class:`Environment` holds every registry; plugins add to it.

Everything the engine looks up by name is a registry that can be extended without editing engine code:

==========================  ========================================================
properties                  PropertyRegistry (definitions, units, rules, limits)
rules                       RuleRegistry (blending rules; index rules become LP-linear)
correlations                CorrelationRegistry (estimators for missing properties)
profiles                    ProfileRegistry (completeness requirements per material type)
vocabularies                product types, refinery sections, chemical families
catalog                     Catalog (materials; data packs)
reactions                   reaction library (LibraryReaction)
==========================  ========================================================

Discovery (all optional, in this order):

1. Python entry points in the group ``apb.plugins`` (``pip install my-apb-plugin``); each points to a
   callable ``register(api: PluginAPI)``.
2. ``APB_PLUGINS``: comma-separated module names, each exposing ``register(api)``.
3. ``APB_CATALOG_PATH``: directories of JSON catalog packs (see :mod:`apb.catalog.registry`).

A plugin that fails to load is reported (``Environment.plugin_issues``) and skipped; it never prevents the
application from starting.
"""

from __future__ import annotations

import importlib
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from apb.blending.engine import BlendEngine
from apb.blending.rules import BlendRule, RuleRegistry
from apb.catalog.completeness import Profile, ProfileRegistry
from apb.catalog.entry import CatalogEntry
from apb.catalog.registry import Catalog, PackInfo
from apb.catalog.taxonomy import Term
from apb.core.errors import Issue, warning
from apb.correlations.registry import CorrelationRegistry, Estimator, default_correlations
from apb.properties import default_registry
from apb.properties.registry import PropertyDefinition, PropertyRegistry
from apb.reactions.library import LIBRARY, LibraryReaction

log = logging.getLogger("apb.plugins")
ENTRY_POINT_GROUP = "apb.plugins"


@dataclass
class Environment:
    properties: PropertyRegistry
    rules: RuleRegistry
    engine: BlendEngine
    correlations: CorrelationRegistry
    profiles: ProfileRegistry
    catalog: Catalog
    reactions: list[LibraryReaction]
    plugins: list[dict[str, Any]] = field(default_factory=list)
    plugin_issues: list[Issue] = field(default_factory=list)

    def reaction(self, reaction_id: str) -> LibraryReaction:
        for r in self.reactions:
            if r.id == reaction_id:
                return r
        raise KeyError(reaction_id)


class PluginAPI:
    """What a plugin's ``register(api)`` receives."""

    def __init__(self, env: Environment, plugin: str) -> None:
        self._env = env
        self.plugin = plugin
        self.properties = env.properties
        self.rules = env.rules
        self.correlations = env.correlations
        self.profiles = env.profiles
        self.catalog = env.catalog
        self.vocabularies = env.catalog.vocabularies

    def add_property(self, definition: PropertyDefinition, *, replace: bool = False) -> None:
        self._env.properties.register(definition, replace=replace)

    def add_rule(self, rule: BlendRule, *, replace: bool = False) -> None:
        self._env.rules.register(rule, replace=replace)

    def add_estimator(self, estimator: Estimator, *, replace: bool = False) -> None:
        self._env.correlations.register(estimator, replace=replace)

    def add_profile(self, profile: Profile, product_types: tuple[str, ...] = (), *, replace: bool = False) -> None:
        self._env.profiles.register(profile, product_types, replace=replace)

    def add_term(self, vocabulary: str, term: Term) -> None:
        self._env.catalog.vocabularies[vocabulary].register(term)

    def add_catalog_pack(self, doc_or_path: dict[str, Any] | str | Path) -> PackInfo:
        if isinstance(doc_or_path, dict):
            return self._env.catalog.load_pack(doc_or_path, origin="plugin", source=f"plugin:{self.plugin}")
        return self._env.catalog.load_file(doc_or_path, origin="plugin")

    def add_material(self, entry: dict[str, Any] | CatalogEntry) -> CatalogEntry:
        e = entry if isinstance(entry, CatalogEntry) else CatalogEntry.from_dict(
            entry, self._env.properties, origin="plugin", pack=f"plugin:{self.plugin}")
        self._env.catalog.add(e)
        if e.material.composition:
            self._env.catalog.compute_from_composition(e)
        return e

    def add_reaction(self, reaction: LibraryReaction) -> None:
        if any(r.id == reaction.id for r in self._env.reactions):
            raise ValueError(f"reaction '{reaction.id}' already in the library")
        self._env.reactions.append(reaction)


def build_environment(*, env: dict[str, str] | None = None, load_plugins: bool = True,
                      include_samples: bool = True) -> Environment:
    """Registries with the built-in content, then plugins and extra catalog packs."""
    environ = env if env is not None else dict(os.environ)
    props = default_registry()
    rules = RuleRegistry()
    engine = BlendEngine(props, rules)
    catalog = Catalog(props, engine)
    catalog.load_builtin(include_samples=include_samples)
    environment = Environment(props, rules, engine, default_correlations(), ProfileRegistry(), catalog, list(LIBRARY))
    if load_plugins:
        discover_plugins(environment, environ)
    catalog.load_env_paths(environ)
    return environment


Register = Callable[[PluginAPI], Any]


def _entry_point_plugins() -> list[tuple[str, Callable[[], Register]]]:
    out: list[tuple[str, Callable[[], Register]]] = []
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        out.append((f"{ep.name} ({ep.value})", ep.load))
    return out  # loaded lazily below so one broken plugin cannot stop discovery


def _module_loader(mod: str) -> Callable[[], Register]:
    def load() -> Register:
        return importlib.import_module(mod).register
    return load


def discover_plugins(environment: Environment, env: dict[str, str]) -> list[dict[str, Any]]:
    candidates = _entry_point_plugins()
    for mod in (m.strip() for m in env.get("APB_PLUGINS", "").split(",") if m.strip()):
        candidates.append((mod, _module_loader(mod)))
    for name, loader in candidates:
        record: dict[str, Any] = {"name": name, "loaded": False}
        try:
            register = loader()
            before = (len(environment.properties), len(environment.catalog), len(environment.correlations.all()),
                      len(environment.reactions))
            register(PluginAPI(environment, name))
            after = (len(environment.properties), len(environment.catalog), len(environment.correlations.all()),
                     len(environment.reactions))
            record.update(loaded=True, added={"properties": after[0] - before[0], "materials": after[1] - before[1],
                                              "estimators": after[2] - before[2], "reactions": after[3] - before[3]})
            log.info("plugin loaded", extra={"plugin": name})
        except Exception as exc:  # a broken plugin is reported, never fatal
            record["error"] = f"{type(exc).__name__}: {exc}"
            environment.plugin_issues.append(warning("PLUGIN.FAILED", f"plugin '{name}' not loaded: {exc}",
                                                     plugin=name))
            log.warning("plugin failed", extra={"plugin": name, "error": str(exc)})
        environment.plugins.append(record)
    return environment.plugins
