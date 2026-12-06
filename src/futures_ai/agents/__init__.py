"""The seven-agent desk.

``build_desk`` constructs the standard book.  Agents are stateless except for
the ML model handle and the last regime assessment, so a single desk instance
can be shared across symbols.
"""

from __future__ import annotations

from .anomaly import AnomalyDetectorAgent
from .base import Agent, AgentContext
from .mean_reversion import MeanReversionAgent
from .ml_quant import MLQuantAgent
from .news_sentiment import NewsSentimentAgent, score_headline, score_news
from .regime import RegimeClassifierAgent, classify
from .scalping import ScalpingAgent
from .trend import TrendAgent

__all__ = [
    "Agent",
    "AgentContext",
    "TrendAgent",
    "MLQuantAgent",
    "ScalpingAgent",
    "MeanReversionAgent",
    "NewsSentimentAgent",
    "RegimeClassifierAgent",
    "AnomalyDetectorAgent",
    "build_desk",
    "classify",
    "score_headline",
    "score_news",
]

VOTING_ORDER = ("trend", "ml_quant", "scalping", "mean_reversion", "news_sentiment", "regime_classifier")


def build_desk(ml_model_path=None) -> dict[str, Agent]:
    agents: dict[str, Agent] = {
        "trend": TrendAgent(),
        "ml_quant": MLQuantAgent(model_path=ml_model_path),
        "scalping": ScalpingAgent(),
        "mean_reversion": MeanReversionAgent(),
        "news_sentiment": NewsSentimentAgent(),
        "regime_classifier": RegimeClassifierAgent(),
        "anomaly_detector": AnomalyDetectorAgent(),
    }
    return agents
