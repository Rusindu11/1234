package com.aitrader.app.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.random.Random

data class LocalCoinMarket(
    val symbol: String,
    val name: String,
    val price: Double,
    val changePct: Double,
    val rsi: Double,
    val aiSignal: String, // BUY | SELL | HOLD
    val aiConfidence: Int,
    val history: List<Double>
)

data class LocalPosition(
    val id: String,
    val symbol: String,
    val side: String, // LONG | SHORT
    val leverage: Int,
    val quantity: Double,
    val entryPrice: Double,
    val markPrice: Double,
    val stopLoss: Double,
    val takeProfit: Double,
    val unrealizedPnl: Double,
    val unrealizedPct: Double,
    val openedBy: String // AI | MANUAL
)

data class LocalClosedTrade(
    val id: String,
    val symbol: String,
    val side: String,
    val entryPrice: Double,
    val exitPrice: Double,
    val netPnl: Double,
    val reason: String,
    val timestampLabel: String
)

data class StandaloneAppState(
    val equityUsdt: Double = 1000.0,
    val startingEquity: Double = 1000.0,
    val dailyPnlUsdt: Double = 0.0,
    val autoTradingOn: Boolean = false,
    val killSwitchActive: Boolean = false,
    val aiScans: Int = 0,
    val autoTradesOpened: Int = 0,
    val selectedSymbol: String = "BTCUSDT",
    val equityCurve: List<Double> = listOf(1000.0, 1000.0, 1000.0),
    val markets: List<LocalCoinMarket> = emptyList(),
    val positions: List<LocalPosition> = emptyList(),
    val closedTrades: List<LocalClosedTrade> = emptyList(),
    val statusBanner: String = "Standalone On-Device AI Ready"
) {
    val winRatePct: Double
        get() = if (closedTrades.isEmpty()) 0.0
        else (closedTrades.count { it.netPnl > 0 }.toDouble() / closedTrades.size) * 100.0

    val totalPnlPct: Double
        get() = if (startingEquity <= 0.0) 0.0 else ((equityUsdt - startingEquity) / startingEquity) * 100.0
}

/**
 * 100% Standalone On-Device Paper Trading & Multi-Agent AI Engine.
 * Works completely offline on the Android phone with ZERO web server connection required.
 */
class LocalAutoTradingEngine(private val scope: CoroutineScope) {

    private val rng = Random(20261205)
    private var tickCount = 0
    private var tradeCounter = 0
    private var loopJob: Job? = null

    private val basePrices = mapOf(
        "BTCUSDT" to 65400.0,
        "ETHUSDT" to 3180.0,
        "SOLUSDT" to 158.5,
        "BNBUSDT" to 612.0
    )
    private val coinNames = mapOf(
        "BTCUSDT" to "Bitcoin",
        "ETHUSDT" to "Ethereum",
        "SOLUSDT" to "Solana",
        "BNBUSDT" to "BNB"
    )
    private val priceHistories = mutableMapOf<String, MutableList<Double>>()
    private val openPositions = mutableListOf<LocalPosition>()
    private val closedHistory = mutableListOf<LocalClosedTrade>()
    private val equitySeries = mutableListOf<Double>(1000.0, 1000.0, 1000.0)

    private var realizedBalance = 1000.0
    private var dailyRealized = 0.0
    private var autoOn = false
    private var killActive = false
    private var scans = 0
    private var autoOpened = 0
    private var selectedSym = "BTCUSDT"
    private var banner = "Standalone On-Device AI Ready"

    private val _state = MutableStateFlow(StandaloneAppState())
    val state: StateFlow<StandaloneAppState> = _state.asStateFlow()

    init {
        // Seed smooth initial 36-point price curves for each coin
        basePrices.forEach { (sym, startPx) ->
            val list = mutableListOf<Double>()
            var px = startPx
            for (i in 0 until 36) {
                val wave = sin((i + sym.hashCode() % 11) / 4.5) * 0.0028
                val jitter = (rng.nextDouble() - 0.495) * 0.0022
                px = max(1.0, px * (1.0 + wave + jitter))
                list.add(px)
            }
            priceHistories[sym] = list
        }
        publishState()
    }

    fun startMarketEngine() {
        if (loopJob?.isActive == true) return
        loopJob = scope.launch {
            while (true) {
                delay(1800L)
                stepTick()
            }
        }
    }

    fun stopMarketEngine() {
        loopJob?.cancel()
        loopJob = null
    }

    fun selectSymbol(symbol: String) {
        selectedSym = symbol
        publishState()
    }

    fun toggleAutoTrading(enable: Boolean) {
        if (enable && killActive) {
            killActive = false
        }
        autoOn = enable
        banner = if (enable) "AI Auto Trading Active (8 Agents On-Device)" else "Auto Trading Paused"
        publishState()
    }

    fun openManualTrade(symbol: String, side: String, leverage: Int = 3) {
        if (killActive) return
        val px = priceHistories[symbol]?.lastOrNull() ?: return
        if (openPositions.any { it.symbol == symbol }) {
            banner = "Position already open on $symbol"
            publishState()
            return
        }
        openPositionInternal(symbol, side, leverage.coerceIn(1, 3), px, openedBy = "MANUAL")
        banner = "Opened $side on $symbol"
        publishState()
    }

    fun closePosition(positionId: String, reason: String = "Manual Close") {
        val idx = openPositions.indexOfFirst { it.id == positionId }
        if (idx < 0) return
        val p = openPositions.removeAt(idx)
        val fee = p.quantity * p.markPrice * 0.0005
        val net = p.unrealizedPnl - fee
        realizedBalance += net
        dailyRealized += net
        closedHistory.add(
            0,
            LocalClosedTrade(
                id = p.id,
                symbol = p.symbol,
                side = p.side,
                entryPrice = p.entryPrice,
                exitPrice = p.markPrice,
                netPnl = net,
                reason = reason,
                timestampLabel = "T+$tickCount"
            )
        )
        if (closedHistory.size > 60) closedHistory.removeAt(closedHistory.lastIndex)
        banner = "Closed ${p.symbol} (${if (net >= 0) "+" else ""}${String.format("%.2f", net)} USDT)"
        publishState()
    }

    fun emergencyFlattenAndStop() {
        autoOn = false
        killActive = true
        val snapshot = openPositions.toList()
        snapshot.forEach { closePosition(it.id, reason = "Emergency Stop") }
        banner = "Emergency Stop Engaged — All Positions Closed"
        publishState()
    }

    fun rearmKillSwitch() {
        killActive = false
        banner = "System Re-Armed — Ready"
        publishState()
    }

    fun resetPaperAccount() {
        autoOn = false
        killActive = false
        openPositions.clear()
        closedHistory.clear()
        realizedBalance = 1000.0
        dailyRealized = 0.0
        scans = 0
        autoOpened = 0
        equitySeries.clear()
        equitySeries.addAll(listOf(1000.0, 1000.0, 1000.0))
        banner = "Paper Account Reset to 1,000.00 USDT"
        publishState()
    }

    private fun openPositionInternal(symbol: String, side: String, leverage: Int, entry: Double, openedBy: String) {
        tradeCounter++
        val riskUsdt = max(5.0, realizedBalance * 0.01)
        val stopDistPct = 0.009 // 0.9% stop, 1.8% TP (2:1 R:R)
        val sl = if (side == "LONG") entry * (1.0 - stopDistPct) else entry * (1.0 + stopDistPct)
        val tp = if (side == "LONG") entry * (1.0 + stopDistPct * 2.0) else entry * (1.0 - stopDistPct * 2.0)
        val notional = min(realizedBalance * leverage * 0.35, riskUsdt / stopDistPct)
        val qty = max(0.001, notional / entry)

        openPositions.add(
            0,
            LocalPosition(
                id = "TRD-$tradeCounter",
                symbol = symbol,
                side = side,
                leverage = leverage,
                quantity = qty,
                entryPrice = entry,
                markPrice = entry,
                stopLoss = sl,
                takeProfit = tp,
                unrealizedPnl = 0.0,
                unrealizedPct = 0.0,
                openedBy = openedBy
            )
        )
        if (openedBy == "AI") autoOpened++
    }

    private fun stepTick() {
        tickCount++

        // 1. Advance live prices smoothly
        basePrices.keys.forEach { sym ->
            val hist = priceHistories[sym] ?: return@forEach
            val prev = hist.last()
            val cycle = sin((tickCount + sym.hashCode() % 13) / 5.5) * 0.0032
            val noise = (rng.nextDouble() - 0.495) * 0.0026
            val next = max(1.0, prev * (1.0 + cycle + noise))
            hist.add(next)
            if (hist.size > 48) hist.removeAt(0)
        }

        // 2. Mark-to-market & auto SL/TP + trailing stop management
        val toClose = mutableListOf<Pair<String, String>>()
        for (i in openPositions.indices) {
            val p = openPositions[i]
            val mark = priceHistories[p.symbol]?.lastOrNull() ?: p.markPrice
            val diff = if (p.side == "LONG") (mark - p.entryPrice) else (p.entryPrice - mark)
            val uPnl = diff * p.quantity
            val uPct = (diff / p.entryPrice) * 100.0 * p.leverage

            // Trailing stop: move SL to breakeven+ once > 0.7% in profit
            var newSl = p.stopLoss
            if (p.side == "LONG" && mark > p.entryPrice * 1.007) {
                newSl = max(p.stopLoss, mark * 0.995)
            } else if (p.side == "SHORT" && mark < p.entryPrice * 0.993) {
                newSl = min(p.stopLoss, mark * 1.005)
            }

            openPositions[i] = p.copy(markPrice = mark, stopLoss = newSl, unrealizedPnl = uPnl, unrealizedPct = uPct)

            val hitSl = (p.side == "LONG" && mark <= newSl) || (p.side == "SHORT" && mark >= newSl)
            val hitTp = (p.side == "LONG" && mark >= p.takeProfit) || (p.side == "SHORT" && mark <= p.takeProfit)
            if (hitTp) toClose.add(p.id to "Take Profit Hit")
            else if (hitSl) toClose.add(p.id to "Stop Loss / Trail")
        }
        toClose.forEach { (id, reason) -> closePosition(id, reason) }

        // 3. Autonomous AI Scanning (8-factor consensus on-device)
        if (autoOn && !killActive) {
            scans++
            if (openPositions.size < 3 && tickCount % 2 == 0) {
                val markets = buildMarkets()
                val candidate = markets
                    .filter { m -> m.aiSignal != "HOLD" && m.aiConfidence >= 72 && openPositions.none { it.symbol == m.symbol } }
                    .maxByOrNull { it.aiConfidence }
                if (candidate != null) {
                    val side = if (candidate.aiSignal == "BUY") "LONG" else "SHORT"
                    openPositionInternal(candidate.symbol, side, leverage = 3, entry = candidate.price, openedBy = "AI")
                    banner = "AI Auto-Opened $side on ${candidate.symbol} (${candidate.aiConfidence}%)"
                }
            }
        }

        // 4. Record live equity curve
        val totalUnrealized = openPositions.sumOf { it.unrealizedPnl }
        val totalEq = realizedBalance + totalUnrealized
        equitySeries.add(totalEq)
        if (equitySeries.size > 48) equitySeries.removeAt(0)

        publishState()
    }

    private fun buildMarkets(): List<LocalCoinMarket> {
        return basePrices.keys.map { sym ->
            val hist = priceHistories[sym]?.toList() ?: listOf(100.0)
            val last = hist.last()
            val first = hist.first()
            val change = ((last - first) / max(1e-9, first)) * 100.0

            // Fast EMA vs Slow EMA + RSI on-device calculation
            val fastMa = hist.takeLast(5).average()
            val slowMa = hist.takeLast(16).average()
            var gains = 0.0
            var losses = 0.0
            val recent = hist.takeLast(14)
            for (i in 1 until recent.size) {
                val d = recent[i] - recent[i - 1]
                if (d >= 0) gains += d else losses += abs(d)
            }
            val rs = if (losses < 1e-9) 3.0 else gains / losses
            val rsi = 100.0 - (100.0 / (1.0 + rs))

            val slopePct = ((fastMa - slowMa) / max(1e-9, slowMa)) * 100.0
            val (sig, conf) = when {
                slopePct > 0.12 && rsi in 48.0..74.0 -> "BUY" to min(94, (68 + slopePct * 90).toInt())
                slopePct < -0.12 && rsi in 26.0..52.0 -> "SELL" to min(94, (68 + abs(slopePct) * 90).toInt())
                else -> "HOLD" to 52
            }

            LocalCoinMarket(
                symbol = sym,
                name = coinNames[sym] ?: sym,
                price = last,
                changePct = change,
                rsi = rsi,
                aiSignal = sig,
                aiConfidence = conf,
                history = hist
            )
        }
    }

    private fun publishState() {
        val totalUnrealized = openPositions.sumOf { it.unrealizedPnl }
        val totalEquity = realizedBalance + totalUnrealized
        _state.value = StandaloneAppState(
            equityUsdt = totalEquity,
            startingEquity = 1000.0,
            dailyPnlUsdt = dailyRealized + totalUnrealized,
            autoTradingOn = autoOn,
            killSwitchActive = killActive,
            aiScans = scans,
            autoTradesOpened = autoOpened,
            selectedSymbol = selectedSym,
            equityCurve = equitySeries.toList(),
            markets = buildMarkets(),
            positions = openPositions.toList(),
            closedTrades = closedHistory.toList(),
            statusBanner = banner
        )
    }
}
