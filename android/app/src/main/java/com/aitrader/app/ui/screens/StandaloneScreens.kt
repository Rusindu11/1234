package com.aitrader.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aitrader.app.R
import com.aitrader.app.data.LocalCoinMarket
import com.aitrader.app.data.LocalPosition
import com.aitrader.app.data.StandaloneAppState
import com.aitrader.app.i18n.LocaleManager
import com.aitrader.app.ui.theme.AmberAccent
import com.aitrader.app.ui.theme.CardBorder
import com.aitrader.app.ui.theme.CardSlate
import com.aitrader.app.ui.theme.EmeraldAccent
import com.aitrader.app.ui.theme.EmeraldSoft
import com.aitrader.app.ui.theme.MutedSlate
import com.aitrader.app.ui.theme.ObsidianBg
import com.aitrader.app.ui.theme.RoseAccent
import com.aitrader.app.ui.theme.RoseSoft
import com.aitrader.app.ui.theme.SkyAccent
import kotlin.math.max

@Composable
fun SmoothAreaChart(
    values: List<Double>,
    lineColor: Color,
    modifier: Modifier = Modifier
) {
    val pts = if (values.size >= 2) values else listOf(1.0, 1.0)
    Canvas(modifier = modifier) {
        val w = size.width
        val h = size.height
        val minV = pts.min() - (pts.max() - pts.min()) * 0.12 - 1e-6
        val maxV = pts.max() + (pts.max() - pts.min()) * 0.12 + 1e-6
        val span = max(1e-6, maxV - minV)

        val linePath = Path()
        val fillPath = Path()
        pts.forEachIndexed { idx, v ->
            val x = (idx.toFloat() / (pts.size - 1).coerceAtLeast(1)) * w
            val y = h - (((v - minV) / span).toFloat() * (h * 0.84f)) - h * 0.08f
            if (idx == 0) {
                linePath.moveTo(x, y)
                fillPath.moveTo(x, h)
                fillPath.lineTo(x, y)
            } else {
                linePath.lineTo(x, y)
                fillPath.lineTo(x, y)
            }
        }
        fillPath.lineTo(w, h)
        fillPath.close()

        drawPath(
            path = fillPath,
            brush = Brush.verticalGradient(
                colors = listOf(lineColor.copy(alpha = 0.30f), Color.Transparent),
                startY = 0f,
                endY = h
            )
        )
        drawPath(
            path = linePath,
            color = lineColor,
            style = Stroke(width = 5f, cap = StrokeCap.Round)
        )

        val lastY = h - (((pts.last() - minV) / span).toFloat() * (h * 0.84f)) - h * 0.08f
        drawCircle(color = lineColor.copy(alpha = 0.25f), radius = 14f, center = Offset(w, lastY))
        drawCircle(color = lineColor, radius = 6f, center = Offset(w, lastY))
    }
}

@Composable
private fun CoinAvatar(symbol: String) {
    val (bg, fg) = when {
        symbol.startsWith("BTC") -> Color(0x33F59E0B) to AmberAccent
        symbol.startsWith("ETH") -> Color(0x336366F1) to Color(0xFFA5B4FC)
        symbol.startsWith("SOL") -> Color(0x3314B8A6) to Color(0xFF5EEAD4)
        else -> Color(0x33EAB308) to Color(0xFFFDE047)
    }
    Box(
        modifier = Modifier.size(38.dp).clip(CircleShape).background(bg),
        contentAlignment = Alignment.Center
    ) {
        Text(symbol.take(1), color = fg, fontWeight = FontWeight.ExtraBold, fontSize = 15.sp)
    }
}

@Composable
fun StandaloneHomeScreen(
    state: StandaloneAppState,
    onToggleAuto: (Boolean) -> Unit,
    onSelectCoin: (String) -> Unit,
    onClosePosition: (String) -> Unit
) {
    val ctx = LocalContext.current
    val isProfit = state.dailyPnlUsdt >= 0.0

    LazyColumn(
        modifier = Modifier.fillMaxSize().background(ObsidianBg),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // 1. Hero Portfolio Balance Card + Live Equity Chart
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(24.dp),
                border = BorderStroke(1.dp, CardBorder),
                colors = CardDefaults.cardColors(containerColor = Color.Transparent)
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.linearGradient(
                                listOf(Color(0xFF0D2129), CardSlate, Color(0xFF0B1326))
                            )
                        )
                        .padding(20.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(stringResource(R.string.dash_equity), color = MutedSlate, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Surface(
                                    shape = RoundedCornerShape(999.dp),
                                    color = Color(0x2638BDF8),
                                    border = BorderStroke(1.dp, Color(0x4D38BDF8))
                                ) {
                                    Text(
                                        text = stringResource(R.string.standalone_badge),
                                        color = SkyAccent,
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Bold,
                                        modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp)
                                    )
                                }
                                Surface(
                                    shape = RoundedCornerShape(999.dp),
                                    color = if (state.autoTradingOn) EmeraldSoft else Color(0xFF1E293B),
                                    border = BorderStroke(1.dp, if (state.autoTradingOn) EmeraldAccent else CardBorder)
                                ) {
                                    Text(
                                        text = if (state.autoTradingOn) "AUTO ON" else "READY",
                                        color = if (state.autoTradingOn) EmeraldAccent else MutedSlate,
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Bold,
                                        modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp)
                                    )
                                }
                            }
                        }

                        Text(
                            text = LocaleManager.formatUsdt(ctx, state.equityUsdt),
                            style = MaterialTheme.typography.headlineMedium,
                            color = Color.White
                        )

                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Surface(
                                shape = RoundedCornerShape(999.dp),
                                color = if (isProfit) EmeraldSoft else RoseSoft
                            ) {
                                Text(
                                    text = "${if (isProfit) "+" else ""}${String.format("%.2f", state.dailyPnlUsdt)} USDT (${if (state.totalPnlPct >= 0) "+" else ""}${String.format("%.2f", state.totalPnlPct)}%)",
                                    color = if (isProfit) EmeraldAccent else RoseAccent,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                )
                            }
                        }

                        SmoothAreaChart(
                            values = state.equityCurve,
                            lineColor = if (isProfit) EmeraldAccent else RoseAccent,
                            modifier = Modifier.fillMaxWidth().height(76.dp).padding(top = 4.dp)
                        )
                    }
                }
            }
        }

        // 2. 1-Tap Auto Trading Card + 3 Live Stats
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, if (state.autoTradingOn) Color(0x5510B981) else CardBorder)
            ) {
                Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text(
                        text = if (state.autoTradingOn) stringResource(R.string.dash_auto_running) else stringResource(R.string.dash_auto_paused),
                        color = if (state.autoTradingOn) EmeraldAccent else MutedSlate,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                    Button(
                        onClick = { onToggleAuto(!state.autoTradingOn) },
                        shape = RoundedCornerShape(15.dp),
                        modifier = Modifier.fillMaxWidth().height(54.dp),
                        colors = if (state.autoTradingOn) {
                            ButtonDefaults.buttonColors(containerColor = AmberAccent, contentColor = Color(0xFF1F1200))
                        } else {
                            ButtonDefaults.buttonColors(containerColor = EmeraldAccent, contentColor = Color(0xFF022C22))
                        }
                    ) {
                        Text(
                            text = if (state.autoTradingOn) stringResource(R.string.dash_auto_stop) else stringResource(R.string.dash_auto_start),
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 15.sp
                        )
                    }
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MiniStatTile(stringResource(R.string.stat_scans), "${state.aiScans}", Modifier.weight(1f))
                        MiniStatTile(stringResource(R.string.stat_trades), "${state.autoTradesOpened}", Modifier.weight(1f))
                        MiniStatTile(stringResource(R.string.stat_winrate), "${String.format("%.0f", state.winRatePct)}%", Modifier.weight(1f))
                    }
                }
            }
        }

        // 3. Live Market Strip (Horizontal Scrollable Coin Cards)
        item {
            Text(stringResource(R.string.ai_signal_title), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
        }
        item {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                items(state.markets) { m ->
                    val up = m.changePct >= 0.0
                    val sigColor = when (m.aiSignal) {
                        "BUY" -> EmeraldAccent
                        "SELL" -> RoseAccent
                        else -> MutedSlate
                    }
                    Card(
                        modifier = Modifier.width(148.dp).clickable { onSelectCoin(m.symbol) },
                        shape = RoundedCornerShape(18.dp),
                        colors = CardDefaults.cardColors(containerColor = CardSlate),
                        border = BorderStroke(1.dp, if (state.selectedSymbol == m.symbol) SkyAccent else CardBorder)
                    ) {
                        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(m.symbol.replace("USDT", ""), color = Color.White, fontWeight = FontWeight.ExtraBold, fontSize = 14.sp)
                                Text(m.aiSignal, color = sigColor, fontWeight = FontWeight.ExtraBold, fontSize = 11.sp)
                            }
                            Text("$${String.format("%,.2f", m.price)}", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                            Text(
                                "${if (up) "+" else ""}${String.format("%.2f", m.changePct)}%",
                                color = if (up) EmeraldAccent else RoseAccent,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                    }
                }
            }
        }

        // 4. Open Positions with 1-Tap Close
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(stringResource(R.string.dash_open_positions), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                Text("${state.positions.size}", color = SkyAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }
        }
        if (state.positions.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.cardColors(containerColor = CardSlate),
                    border = BorderStroke(1.dp, CardBorder)
                ) {
                    Text(stringResource(R.string.dash_no_positions), color = MutedSlate, modifier = Modifier.padding(20.dp))
                }
            }
        } else {
            items(state.positions, key = { it.id }) { pos ->
                PositionCard(pos = pos, onClose = { onClosePosition(pos.id) })
            }
        }
    }
}

@Composable
private fun MiniStatTile(label: String, value: String, modifier: Modifier) {
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(12.dp),
        color = Color(0x80060913),
        border = BorderStroke(1.dp, CardBorder)
    ) {
        Column(modifier = Modifier.padding(vertical = 10.dp, horizontal = 6.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(label, color = MutedSlate, fontSize = 11.sp, maxLines = 1)
            Text(value, color = Color.White, fontWeight = FontWeight.ExtraBold, fontSize = 15.sp)
        }
    }
}

@Composable
private fun PositionCard(pos: LocalPosition, onClose: () -> Unit) {
    val up = pos.unrealizedPnl >= 0.0
    val isLong = pos.side == "LONG"
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = CardSlate),
        border = BorderStroke(1.dp, CardBorder)
    ) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    CoinAvatar(pos.symbol)
                    Column {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(pos.symbol, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                            Surface(
                                shape = RoundedCornerShape(6.dp),
                                color = if (isLong) EmeraldSoft else RoseSoft
                            ) {
                                Text(
                                    "${pos.side} ${pos.leverage}x",
                                    color = if (isLong) EmeraldAccent else RoseAccent,
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                )
                            }
                        }
                        Text("${pos.openedBy} • Entry $${String.format("%,.2f", pos.entryPrice)}", color = MutedSlate, fontSize = 12.sp)
                    }
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        "${if (up) "+" else ""}${String.format("%.2f", pos.unrealizedPnl)} USDT",
                        color = if (up) EmeraldAccent else RoseAccent,
                        fontWeight = FontWeight.ExtraBold,
                        fontSize = 15.sp
                    )
                    Text(
                        "${if (pos.unrealizedPct >= 0) "+" else ""}${String.format("%.2f", pos.unrealizedPct)}%",
                        color = if (up) EmeraldAccent else RoseAccent,
                        fontSize = 11.sp
                    )
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    "SL $${String.format("%,.2f", pos.stopLoss)}   •   TP $${String.format("%,.2f", pos.takeProfit)}",
                    color = MutedSlate,
                    fontSize = 11.sp
                )
                OutlinedButton(
                    onClick = onClose,
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
                ) {
                    Text(stringResource(R.string.close_trade), fontSize = 12.sp, color = Color.White)
                }
            }
        }
    }
}

@Composable
fun StandaloneMarketsScreen(
    state: StandaloneAppState,
    onSelectCoin: (String) -> Unit,
    onManualTrade: (symbol: String, side: String) -> Unit
) {
    val active: LocalCoinMarket = state.markets.firstOrNull { it.symbol == state.selectedSymbol }
        ?: state.markets.firstOrNull()
        ?: return

    val up = active.changePct >= 0.0

    LazyColumn(
        modifier = Modifier.fillMaxSize().background(ObsidianBg),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // Coin Selector Pills
        item {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(state.markets) { m ->
                    val sel = m.symbol == active.symbol
                    Surface(
                        modifier = Modifier.clickable { onSelectCoin(m.symbol) },
                        shape = RoundedCornerShape(12.dp),
                        color = if (sel) SkyAccent.copy(alpha = 0.2f) else CardSlate,
                        border = BorderStroke(1.dp, if (sel) SkyAccent else CardBorder)
                    ) {
                        Text(
                            text = m.symbol.replace("USDT", ""),
                            color = if (sel) Color.White else MutedSlate,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp)
                        )
                    }
                }
            }
        }

        // Live Interactive Price Chart Card
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, CardBorder)
            ) {
                Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            CoinAvatar(active.symbol)
                            Column {
                                Text(active.name, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 17.sp)
                                Text(active.symbol, color = MutedSlate, fontSize = 12.sp)
                            }
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            Text("$${String.format("%,.2f", active.price)}", color = Color.White, fontWeight = FontWeight.ExtraBold, fontSize = 20.sp)
                            Text(
                                "${if (up) "+" else ""}${String.format("%.2f", active.changePct)}%",
                                color = if (up) EmeraldAccent else RoseAccent,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp
                            )
                        }
                    }

                    SmoothAreaChart(
                        values = active.history,
                        lineColor = if (up) EmeraldAccent else RoseAccent,
                        modifier = Modifier.fillMaxWidth().height(150.dp).padding(vertical = 8.dp)
                    )

                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("RSI(14): ${String.format("%.1f", active.rsi)}", color = MutedSlate, fontSize = 12.sp)
                        Text(
                            "AI: ${active.aiSignal} (${active.aiConfidence}%)",
                            color = when (active.aiSignal) {
                                "BUY" -> EmeraldAccent
                                "SELL" -> RoseAccent
                                else -> SkyAccent
                            },
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 12.sp
                        )
                    }
                    LinearProgressIndicator(
                        progress = { (active.aiConfidence / 100f).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                        color = if (active.aiSignal == "SELL") RoseAccent else EmeraldAccent,
                        trackColor = Color(0xFF1E293B)
                    )
                }
            }
        }

        // Quick Manual Paper Trade Buttons
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = { onManualTrade(active.symbol, "LONG") },
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.weight(1f).height(52.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = EmeraldAccent, contentColor = Color(0xFF022C22))
                ) {
                    Text(stringResource(R.string.quick_buy_long), fontWeight = FontWeight.ExtraBold)
                }
                Button(
                    onClick = { onManualTrade(active.symbol, "SHORT") },
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.weight(1f).height(52.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = RoseAccent, contentColor = Color.White)
                ) {
                    Text(stringResource(R.string.quick_sell_short), fontWeight = FontWeight.ExtraBold)
                }
            }
        }
    }
}

@Composable
fun StandaloneHistoryScreen(state: StandaloneAppState) {
    LazyColumn(
        modifier = Modifier.fillMaxSize().background(ObsidianBg),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                MiniStatTile(stringResource(R.string.stat_winrate), "${String.format("%.1f", state.winRatePct)}%", Modifier.weight(1f))
                MiniStatTile(stringResource(R.string.stat_trades), "${state.closedTrades.size}", Modifier.weight(1f))
                MiniStatTile("Net PnL", "${if (state.dailyPnlUsdt >= 0) "+" else ""}${String.format("%.2f", state.dailyPnlUsdt)}", Modifier.weight(1f))
            }
        }
        if (state.closedTrades.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.cardColors(containerColor = CardSlate),
                    border = BorderStroke(1.dp, CardBorder)
                ) {
                    Text(stringResource(R.string.history_empty), color = MutedSlate, modifier = Modifier.padding(20.dp))
                }
            }
        } else {
            items(state.closedTrades, key = { it.id + it.timestampLabel }) { t ->
                val win = t.netPnl >= 0.0
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = CardSlate),
                    border = BorderStroke(1.dp, CardBorder)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            CoinAvatar(t.symbol)
                            Column {
                                Text("${t.symbol} • ${t.side}", color = Color.White, fontWeight = FontWeight.Bold)
                                Text(t.reason, color = MutedSlate, fontSize = 12.sp)
                            }
                        }
                        Text(
                            text = "${if (win) "+" else ""}${String.format("%.2f", t.netPnl)} USDT",
                            color = if (win) EmeraldAccent else RoseAccent,
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 15.sp
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun StandaloneSettingsScreen(
    state: StandaloneAppState,
    onEmergencyStop: () -> Unit,
    onRearm: () -> Unit,
    onResetPaper: () -> Unit
) {
    val ctx = LocalContext.current
    LazyColumn(
        modifier = Modifier.fillMaxSize().background(ObsidianBg),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, Color(0x4D38BDF8))
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(stringResource(R.string.standalone_badge), color = SkyAccent, fontWeight = FontWeight.ExtraBold, fontSize = 13.sp)
                    Text(stringResource(R.string.standalone_mode_note), color = MutedSlate, fontSize = 13.sp)
                }
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, CardBorder)
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(stringResource(R.string.settings_language), color = Color.White, fontWeight = FontWeight.Bold)
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        OutlinedButton(
                            onClick = { LocaleManager.applyLanguage(ctx, "en") },
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_lang_en)) }
                        OutlinedButton(
                            onClick = { LocaleManager.applyLanguage(ctx, "si") },
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_lang_si)) }
                    }
                }
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, RoseAccent.copy(alpha = 0.45f))
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(stringResource(R.string.emergency_title), color = RoseAccent, fontWeight = FontWeight.Bold)
                    if (state.killSwitchActive) {
                        Button(
                            onClick = onRearm,
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.fillMaxWidth().height(48.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = EmeraldAccent, contentColor = Color(0xFF022C22))
                        ) { Text(stringResource(R.string.emergency_rearm), fontWeight = FontWeight.Bold) }
                    } else {
                        Button(
                            onClick = onEmergencyStop,
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.fillMaxWidth().height(48.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = RoseAccent, contentColor = Color.White)
                        ) { Text(stringResource(R.string.emergency_flatten_all), fontWeight = FontWeight.Bold) }
                    }
                    OutlinedButton(
                        onClick = onResetPaper,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth().height(46.dp)
                    ) { Text(stringResource(R.string.reset_paper), color = Color.White) }
                }
            }
        }
    }
}
