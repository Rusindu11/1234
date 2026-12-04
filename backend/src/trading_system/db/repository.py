"""Async SQLAlchemy 2.0 Persistence Repository for restart-safe trades, config history, and hash-chained audit logs."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from trading_system.config import ConfigManager, ConfigRevision, RiskAndTradingConfig
from trading_system.db.models import AuditLogORM, ClosedTradeORM, ConfigRevisionORM
from trading_system.db.session import create_engine_and_session, init_db
from trading_system.domain.enums import Regime, SignalDirection, TradingMode
from trading_system.domain.models import ClosedTrade
from trading_system.logging_setup import get_logger
from trading_system.security.audit import AuditEntry, AuditLog

logger = get_logger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class PersistenceRepository:
    """Works identically on SQLite (aiosqlite) in dev/tests and PostgreSQL (asyncpg) in production."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine: AsyncEngine | None = None
        self.session_factory: async_sessionmaker[AsyncSession] | None = None

    async def init(self) -> None:
        if self.engine is not None:
            return
        self.engine, self.session_factory = create_engine_and_session(self.database_url)
        await init_db(self.engine)
        logger.info("db_persistence_initialized", url=self.database_url.split("@")[-1])

    async def close(self) -> None:
        if self.engine is not None:
            await self.engine.dispose()
            self.engine = None
            self.session_factory = None

    # --- Closed Trades ---

    async def save_closed_trade(self, trade: ClosedTrade, review_json: str | None = None) -> None:
        if self.session_factory is None:
            return
        async with self.session_factory() as session:
            existing = await session.scalar(
                select(ClosedTradeORM).where(ClosedTradeORM.trade_id == trade.trade_id)
            )
            if existing is not None:
                return
            session.add(
                ClosedTradeORM(
                    trade_id=trade.trade_id,
                    symbol=trade.symbol,
                    side=trade.side.value,
                    entry_price=trade.entry_price,
                    exit_price=trade.exit_price,
                    quantity=trade.quantity,
                    gross_pnl_usdt=trade.gross_pnl_usdt,
                    fees_usdt=trade.fees_usdt,
                    funding_usdt=trade.funding_usdt,
                    net_pnl_usdt=trade.net_pnl_usdt,
                    r_multiple=trade.r_multiple,
                    mae_usdt=trade.mae_usdt,
                    mfe_usdt=trade.mfe_usdt,
                    slippage_bps=trade.slippage_bps,
                    regime_at_entry=trade.regime_at_entry.value,
                    exit_reason=trade.exit_reason,
                    mode=trade.mode.value,
                    review_json=review_json,
                    opened_at=_ensure_utc(trade.opened_at),
                    closed_at=_ensure_utc(trade.closed_at),
                )
            )
            await session.commit()

    async def load_closed_trades(self) -> list[ClosedTrade]:
        if self.session_factory is None:
            return []
        async with self.session_factory() as session:
            rows = (await session.scalars(select(ClosedTradeORM).order_by(ClosedTradeORM.closed_at.asc()))).all()
            return [
                ClosedTrade(
                    trade_id=r.trade_id,
                    symbol=r.symbol,
                    side=SignalDirection(r.side),
                    entry_price=r.entry_price,
                    exit_price=r.exit_price,
                    quantity=r.quantity,
                    gross_pnl_usdt=r.gross_pnl_usdt,
                    fees_usdt=r.fees_usdt,
                    funding_usdt=r.funding_usdt,
                    net_pnl_usdt=r.net_pnl_usdt,
                    r_multiple=r.r_multiple,
                    mae_usdt=r.mae_usdt,
                    mfe_usdt=r.mfe_usdt,
                    slippage_bps=r.slippage_bps,
                    regime_at_entry=Regime(r.regime_at_entry),
                    opened_at=_ensure_utc(r.opened_at),
                    closed_at=_ensure_utc(r.closed_at),
                    exit_reason=r.exit_reason,
                    mode=TradingMode(r.mode),
                )
                for r in rows
            ]

    # --- Hash-Chained Audit Log ---

    async def save_audit_entry(self, entry: AuditEntry) -> None:
        if self.session_factory is None:
            return
        async with self.session_factory() as session:
            existing = await session.scalar(
                select(AuditLogORM).where(
                    (AuditLogORM.entry_hash == entry.entry_hash) | (AuditLogORM.seq == entry.seq)
                )
            )
            if existing is not None:
                return
            session.add(
                AuditLogORM(
                    seq=entry.seq,
                    timestamp=_ensure_utc(entry.timestamp),
                    actor=entry.actor,
                    action=entry.action,
                    resource=entry.resource,
                    payload_json=json.dumps(entry.payload, sort_keys=True, default=str),
                    prev_hash=entry.prev_hash,
                    entry_hash=entry.entry_hash,
                )
            )
            await session.commit()

    async def load_audit_entries(self) -> list[AuditEntry]:
        if self.session_factory is None:
            return []
        async with self.session_factory() as session:
            rows = (await session.scalars(select(AuditLogORM).order_by(AuditLogORM.seq.asc()))).all()
            return [
                AuditEntry(
                    seq=r.seq,
                    timestamp=_ensure_utc(r.timestamp),
                    actor=r.actor,
                    action=r.action,
                    resource=r.resource,
                    payload=json.loads(r.payload_json),
                    prev_hash=r.prev_hash,
                    entry_hash=r.entry_hash,
                )
                for r in rows
            ]

    # --- Audited Config Revisions ---

    async def save_config_revision(self, rev: ConfigRevision) -> None:
        if self.session_factory is None:
            return
        async with self.session_factory() as session:
            existing = await session.scalar(
                select(ConfigRevisionORM).where(ConfigRevisionORM.version == rev.version)
            )
            if existing is not None:
                return
            session.add(
                ConfigRevisionORM(
                    version=rev.version,
                    changed_at=_ensure_utc(rev.changed_at),
                    changed_by=rev.changed_by,
                    reason=rev.reason,
                    config_json=rev.config.model_dump_json(),
                    is_major_change=rev.is_major_change,
                )
            )
            await session.commit()

    async def load_config_revisions(self) -> list[ConfigRevision]:
        if self.session_factory is None:
            return []
        async with self.session_factory() as session:
            rows = (await session.scalars(select(ConfigRevisionORM).order_by(ConfigRevisionORM.version.asc()))).all()
            return [
                ConfigRevision(
                    version=r.version,
                    changed_at=_ensure_utc(r.changed_at),
                    changed_by=r.changed_by,
                    reason=r.reason,
                    config=RiskAndTradingConfig.model_validate_json(r.config_json),
                    is_major_change=r.is_major_change,
                )
                for r in rows
            ]

    # --- Bulk Sync Helpers (Boot restore & Graceful shutdown flush) ---

    async def restore_runtime_state(
        self,
        *,
        config_manager: ConfigManager,
        audit_log: AuditLog,
        closed_trades: list[ClosedTrade],
    ) -> dict[str, int]:
        revs = await self.load_config_revisions()
        if revs:
            config_manager._history = revs

        audits = await self.load_audit_entries()
        if audits:
            audit_log._entries = audits

        trades = await self.load_closed_trades()
        if trades:
            existing_ids = {t.trade_id for t in closed_trades}
            for t in trades:
                if t.trade_id not in existing_ids:
                    closed_trades.append(t)

        return {"config_revisions": len(revs), "audit_entries": len(audits), "closed_trades": len(trades)}

    async def flush_runtime_state(
        self,
        *,
        config_manager: ConfigManager,
        audit_log: AuditLog,
        closed_trades: list[ClosedTrade],
    ) -> None:
        for rev in config_manager.history:
            await self.save_config_revision(rev)
        for entry in audit_log.entries():
            await self.save_audit_entry(entry)
        for trade in closed_trades:
            await self.save_closed_trade(trade)
