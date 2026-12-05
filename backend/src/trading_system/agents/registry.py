"""Model Registry with versioning, rollback, and Champion-Challenger shadow mode."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ModelVersion:
    model_id: str
    agent_name: str
    version: str
    artifact_sha256: str
    metrics: dict[str, float]
    registered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    role: str = "ARCHIVE"  # CHAMPION | CHALLENGER | ARCHIVE


@dataclass
class ShadowPrediction:
    timestamp: datetime
    symbol: str
    champion_dir: str
    challenger_dir: str
    actual_return: float | None = None


class ModelRegistry:
    """Tracks champion & challenger models per agent, supports rollback and shadow comparison."""

    def __init__(self) -> None:
        self._versions: dict[str, list[ModelVersion]] = {}
        self._champions: dict[str, ModelVersion] = {}
        self._challengers: dict[str, ModelVersion] = {}
        self._shadow_log: list[ShadowPrediction] = []
        self.model_changed_since_gate: bool = False

    def register(
        self,
        agent_name: str,
        version: str,
        artifact_sha256: str,
        metrics: dict[str, float],
        *,
        promote_champion: bool = False,
        set_challenger: bool = False,
    ) -> ModelVersion:
        mv = ModelVersion(
            model_id=f"{agent_name}:{version}",
            agent_name=agent_name,
            version=version,
            artifact_sha256=artifact_sha256,
            metrics=dict(metrics),
            role="ARCHIVE",
        )
        self._versions.setdefault(agent_name, []).append(mv)
        if promote_champion:
            self.promote(agent_name, version)
        elif set_challenger:
            self.set_challenger(agent_name, version)
        return mv

    def promote(self, agent_name: str, version: str) -> ModelVersion:
        versions = self._versions.get(agent_name, [])
        target = next((v for v in versions if v.version == version), None)
        if target is None:
            raise ValueError(f"Model {agent_name}:{version} not found")
        if agent_name in self._champions:
            self._champions[agent_name].role = "ARCHIVE"
        target.role = "CHAMPION"
        self._champions[agent_name] = target
        self.model_changed_since_gate = True
        return target

    def set_challenger(self, agent_name: str, version: str) -> ModelVersion:
        versions = self._versions.get(agent_name, [])
        target = next((v for v in versions if v.version == version), None)
        if target is None:
            raise ValueError(f"Model {agent_name}:{version} not found")
        if agent_name in self._challengers and self._challengers[agent_name].role == "CHALLENGER":
            self._challengers[agent_name].role = "ARCHIVE"
        target.role = "CHALLENGER"
        self._challengers[agent_name] = target
        return target

    def rollback(self, agent_name: str, target_version: str) -> ModelVersion:
        return self.promote(agent_name, target_version)

    def get_champion(self, agent_name: str) -> ModelVersion | None:
        return self._champions.get(agent_name)

    def get_challenger(self, agent_name: str) -> ModelVersion | None:
        return self._challengers.get(agent_name)

    def record_shadow_comparison(
        self,
        symbol: str,
        champion_dir: str,
        challenger_dir: str,
        actual_return: float | None = None,
    ) -> None:
        self._shadow_log.append(
            ShadowPrediction(
                timestamp=datetime.now(timezone.utc),
                symbol=symbol.upper(),
                champion_dir=champion_dir,
                challenger_dir=challenger_dir,
                actual_return=actual_return,
            )
        )

    def shadow_summary(self) -> dict[str, Any]:
        total = len(self._shadow_log)
        if total == 0:
            return {"samples": 0, "agreement_rate": 0.0}
        agree = sum(1 for s in self._shadow_log if s.champion_dir == s.challenger_dir)
        return {
            "samples": total,
            "agreement_rate": round(agree / total, 4),
            "champions": {k: v.version for k, v in self._champions.items()},
            "challengers": {k: v.version for k, v in self._challengers.items()},
        }
