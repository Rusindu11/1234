package com.aitrader.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aitrader.app.BuildConfig
import com.aitrader.app.R
import com.aitrader.app.data.DashboardSnapshotDto
import com.aitrader.app.data.PendingApprovalDto
import com.aitrader.app.data.TraderBackendApi
import com.aitrader.app.i18n.LocaleManager
import com.aitrader.app.security.SecurityGuard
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
import com.aitrader.app.update.ApkUpdater
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Instant

@Composable
fun LoginScreen(
    onLogin: (username: String, password: String, totp: String) -> Unit,
    errorText: String?
) {
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var totp by remember { mutableStateOf("") }

    Box(
        modifier = Modifier.fillMaxSize().background(ObsidianBg).padding(24.dp),
        contentAlignment = Alignment.Center
    ) {
        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(24.dp),
            colors = CardDefaults.cardColors(containerColor = CardSlate),
            border = BorderStroke(1.dp, CardBorder)
        ) {
            Column(
                modifier = Modifier.padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                Text(stringResource(R.string.login_title), style = MaterialTheme.typography.headlineSmall)
                OutlinedTextField(
                    value = username,
                    onValueChange = { username = it },
                    label = { Text(stringResource(R.string.login_username)) },
                    shape = RoundedCornerShape(14.dp),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text(stringResource(R.string.login_password)) },
                    visualTransformation = PasswordVisualTransformation(),
                    shape = RoundedCornerShape(14.dp),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = totp,
                    onValueChange = { totp = it },
                    label = { Text(stringResource(R.string.login_totp)) },
                    shape = RoundedCornerShape(14.dp),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                if (!errorText.isNullOrBlank()) {
                    Text(errorText, color = RoseAccent, style = MaterialTheme.typography.bodySmall)
                }
                Button(
                    onClick = { onLogin(username, password, totp) },
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth().height(52.dp)
                ) {
                    Text(stringResource(R.string.login_submit), fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
fun DashboardScreen(
    snapshot: DashboardSnapshotDto,
    wsConnected: Boolean,
    onToggleAutoTrading: (Boolean) -> Unit = {}
) {
    val ctx = LocalContext.current
    val isProfit = snapshot.account.dailyPnlUsdt >= 0.0
    val isAutoOn = snapshot.autoTrading.running || snapshot.account.executionMode == "AUTO"

    LazyColumn(
        modifier = Modifier.fillMaxSize().background(ObsidianBg).padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // Status Pill Row
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = Color(0x2638BDF8),
                        border = BorderStroke(1.dp, Color(0x4D38BDF8))
                    ) {
                        Text(
                            text = snapshot.account.mode,
                            color = SkyAccent,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                        )
                    }
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = if (isAutoOn) EmeraldSoft else CardSlate,
                        border = BorderStroke(1.dp, if (isAutoOn) EmeraldAccent else CardBorder)
                    ) {
                        Text(
                            text = if (isAutoOn) "AUTO ON" else "READY",
                            color = if (isAutoOn) EmeraldAccent else MutedSlate,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                        )
                    }
                }
                Text(
                    text = if (wsConnected) stringResource(R.string.dash_ws_connected) else stringResource(R.string.dash_ws_reconnecting),
                    style = MaterialTheme.typography.labelSmall,
                    color = if (wsConnected) EmeraldAccent else RoseAccent
                )
            }
            if (!SecurityGuard.isLiveModePermitted()) {
                Text(
                    text = stringResource(R.string.security_rooted_blocked),
                    color = RoseAccent,
                    style = MaterialTheme.typography.labelSmall,
                    modifier = Modifier.padding(top = 6.dp)
                )
            }
        }

        // Hero Balance Gradient Card
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                border = BorderStroke(1.dp, CardBorder),
                colors = CardDefaults.cardColors(containerColor = Color.Transparent)
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.linearGradient(
                                colors = listOf(Color(0xFF0F2027), CardSlate, Color(0xFF0B1528))
                            )
                        )
                        .padding(20.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(stringResource(R.string.dash_equity), color = MutedSlate, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                        Text(
                            text = LocaleManager.formatUsdt(ctx, snapshot.account.equityUsdt),
                            style = MaterialTheme.typography.headlineMedium,
                            color = Color.White
                        )
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Surface(
                                shape = RoundedCornerShape(999.dp),
                                color = if (isProfit) EmeraldSoft else RoseSoft
                            ) {
                                Text(
                                    text = "${stringResource(R.string.dash_daily_pnl)}: ${LocaleManager.formatUsdt(ctx, snapshot.account.dailyPnlUsdt)}",
                                    color = if (isProfit) EmeraldAccent else RoseAccent,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                )
                            }
                            if (snapshot.killSwitch.active) {
                                Text(stringResource(R.string.dash_kill_switch_on), color = RoseAccent, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }
        }

        // 1-Tap Auto Trading Hero Card
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = CardSlate),
                border = BorderStroke(1.dp, if (isAutoOn) Color(0x4D10B981) else CardBorder)
            ) {
                Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text(
                        text = if (isAutoOn) stringResource(R.string.dash_auto_running) else stringResource(R.string.dash_auto_paused),
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (isAutoOn) EmeraldAccent else MutedSlate,
                        fontWeight = FontWeight.SemiBold
                    )
                    Button(
                        onClick = { onToggleAutoTrading(!isAutoOn) },
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.fillMaxWidth().height(52.dp),
                        colors = if (isAutoOn) {
                            ButtonDefaults.buttonColors(containerColor = AmberAccent, contentColor = Color(0xFF1F1300))
                        } else {
                            ButtonDefaults.buttonColors(containerColor = EmeraldAccent, contentColor = Color(0xFF022C22))
                        }
                    ) {
                        Text(
                            text = if (isAutoOn) stringResource(R.string.dash_auto_stop) else stringResource(R.string.dash_auto_start),
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 15.sp
                        )
                    }
                }
            }
        }

        // Active Open Positions
        item {
            Text(
                text = stringResource(R.string.dash_open_positions),
                style = MaterialTheme.typography.titleMedium,
                color = Color.White,
                modifier = Modifier.padding(top = 4.dp)
            )
        }
        if (snapshot.positions.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.cardColors(containerColor = CardSlate),
                    border = BorderStroke(1.dp, CardBorder)
                ) {
                    Text(
                        text = stringResource(R.string.dash_no_positions),
                        color = MutedSlate,
                        modifier = Modifier.padding(20.dp)
                    )
                }
            }
        } else {
            items(snapshot.positions) { p ->
                val up = p.unrealizedPnl >= 0.0
                val isLong = p.side == "LONG"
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
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(36.dp)
                                        .clip(CircleShape)
                                        .background(if (p.symbol.startsWith("BTC")) Color(0x33F59E0B) else Color(0x336366F1)),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        text = p.symbol.take(1),
                                        color = if (p.symbol.startsWith("BTC")) AmberAccent else Color(0xFFA5B4FC),
                                        fontWeight = FontWeight.ExtraBold
                                    )
                                }
                                Column {
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                        Text(p.symbol, fontWeight = FontWeight.Bold, color = Color.White)
                                        Surface(
                                            shape = RoundedCornerShape(6.dp),
                                            color = if (isLong) EmeraldSoft else RoseSoft
                                        ) {
                                            Text(
                                                text = p.side,
                                                color = if (isLong) EmeraldAccent else RoseAccent,
                                                fontSize = 10.sp,
                                                fontWeight = FontWeight.ExtraBold,
                                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                            )
                                        }
                                    }
                                    Text("Qty: ${p.quantity}", fontSize = 12.sp, color = MutedSlate)
                                }
                            }
                            Text(
                                text = LocaleManager.formatUsdt(ctx, p.unrealizedPnl),
                                color = if (up) EmeraldAccent else RoseAccent,
                                fontWeight = FontWeight.ExtraBold,
                                fontSize = 16.sp
                            )
                        }
                        Text(
                            text = stringResource(
                                R.string.dash_entry_sl_tp,
                                p.entryPrice.toString(),
                                p.stopLoss.toString(),
                                p.takeProfit.toString()
                            ),
                            color = MutedSlate,
                            fontSize = 12.sp
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun ApprovalsScreen(
    pending: List<PendingApprovalDto>,
    onApprove: (String) -> Unit,
    onReject: (String) -> Unit
) {
    val ctx = LocalContext.current
    var nowSec by remember { mutableLongStateOf(Instant.now().epochSecond) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000L)
            nowSec = Instant.now().epochSecond
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item { Text(stringResource(R.string.approvals_title), style = MaterialTheme.typography.headlineSmall) }
        if (pending.isEmpty()) {
            item { Text(stringResource(R.string.approvals_empty)) }
        } else {
            items(pending, key = { it.approvalId }) { item ->
                val expSec = runCatching { Instant.parse(item.expiresAt).epochSecond }.getOrDefault(nowSec)
                val remaining = (expSec - nowSec).coerceAtLeast(0)
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("${item.signal.symbol} • ${item.signal.direction}", style = MaterialTheme.typography.titleMedium)
                        Text(stringResource(R.string.approvals_countdown, remaining), color = MaterialTheme.colorScheme.secondary)
                        Text(
                            stringResource(
                                R.string.dash_entry_sl_tp,
                                item.signal.entryPrice.toString(),
                                item.signal.stopLoss.toString(),
                                item.signal.takeProfit.toString()
                            )
                        )
                        Text(
                            stringResource(
                                R.string.approvals_risk_label,
                                item.riskUsdt.toString(),
                                LocaleManager.formatPercent(ctx, item.signal.confidence)
                            )
                        )
                        item.signal.agentVotes.forEach { v ->
                            Text("• ${v.agentName}: ${v.direction} — ${v.reason}", style = MaterialTheme.typography.bodySmall)
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Button(onClick = { onApprove(item.approvalId) }, modifier = Modifier.weight(1f)) {
                                Text(stringResource(R.string.approvals_approve))
                            }
                            OutlinedButton(
                                onClick = { onReject(item.approvalId) },
                                colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text(stringResource(R.string.approvals_reject))
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun GenericDataScreen(
    titleRes: Int,
    actionLabelRes: Int? = null,
    loader: suspend () -> String,
    action: (suspend () -> String)? = null
) {
    val scope = rememberCoroutineScope()
    var bodyText by remember { mutableStateOf("") }
    LaunchedEffect(titleRes) {
        bodyText = runCatching { loader() }.getOrElse { it.message ?: "" }
    }
    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item { Text(stringResource(titleRes), style = MaterialTheme.typography.headlineSmall) }
        if (actionLabelRes != null && action != null) {
            item {
                Button(onClick = {
                    scope.launch { bodyText = runCatching { action() }.getOrElse { it.message ?: "" } }
                }) {
                    Text(stringResource(actionLabelRes))
                }
            }
        }
        item {
            Card(modifier = Modifier.fillMaxWidth()) {
                Text(text = bodyText, modifier = Modifier.padding(14.dp), style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
fun SettingsScreen(
    snapshot: DashboardSnapshotDto,
    api: TraderBackendApi,
    advancedMode: Boolean,
    onToggleAdvanced: (Boolean) -> Unit,
    onRequestLiveMode: (totpCode: String, onDone: (String) -> Unit) -> Unit,
    onSwitchMode: (tradingMode: String?, execMode: String?, totpCode: String?, onDone: (String) -> Unit) -> Unit,
    onLogout: () -> Unit
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var updateStatus by remember { mutableStateOf("") }
    var modeStatus by remember { mutableStateOf("") }
    var totpCode by remember { mutableStateOf("") }
    val updater = remember { ApkUpdater(ctx, api) }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item { Text(stringResource(R.string.settings_title), style = MaterialTheme.typography.headlineSmall) }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.settings_mode_switch_title), style = MaterialTheme.typography.titleMedium)
                    OutlinedTextField(
                        value = totpCode,
                        onValueChange = { totpCode = it },
                        label = { Text(stringResource(R.string.login_totp)) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = { onSwitchMode("PAPER", null, null) { modeStatus = it } },
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_mode_paper)) }
                        OutlinedButton(
                            onClick = { onSwitchMode("TESTNET", null, null) { modeStatus = it } },
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_mode_testnet)) }
                    }
                    Button(
                        onClick = {
                            if (!SecurityGuard.isLiveModePermitted()) {
                                modeStatus = ctx.getString(R.string.security_rooted_blocked)
                            } else {
                                onRequestLiveMode(totpCode) { modeStatus = it }
                            }
                        },
                        enabled = snapshot.goLiveGate.unlocked && SecurityGuard.isLiveModePermitted(),
                        modifier = Modifier.fillMaxWidth()
                    ) { Text(stringResource(R.string.settings_mode_live)) }

                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = { onSwitchMode(null, "MANUAL_APPROVAL", null) { modeStatus = it } },
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_exec_manual)) }
                        OutlinedButton(
                            onClick = { onSwitchMode(null, "AUTO", totpCode) { modeStatus = it } },
                            enabled = snapshot.goLiveGate.unlocked,
                            modifier = Modifier.weight(1f)
                        ) { Text(stringResource(R.string.settings_exec_auto)) }
                    }
                    if (modeStatus.isNotBlank()) {
                        Text(modeStatus, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }

        item {
            Text(stringResource(R.string.settings_language), style = MaterialTheme.typography.titleMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton(onClick = { LocaleManager.applyLanguage(ctx, "en") }) {
                    Text(stringResource(R.string.settings_lang_en))
                }
                OutlinedButton(onClick = { LocaleManager.applyLanguage(ctx, "si") }) {
                    Text(stringResource(R.string.settings_lang_si))
                }
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                        Text(stringResource(R.string.settings_advanced_toggle), style = MaterialTheme.typography.titleMedium)
                        Text(stringResource(R.string.settings_advanced_hint), style = MaterialTheme.typography.bodySmall)
                    }
                    Switch(checked = advancedMode, onCheckedChange = onToggleAdvanced)
                }
            }
        }

        if (advancedMode) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(stringResource(R.string.settings_golive_title), style = MaterialTheme.typography.titleMedium)
                        Text(
                            text = if (snapshot.goLiveGate.unlocked) {
                                stringResource(R.string.settings_golive_unlocked)
                            } else {
                                stringResource(R.string.settings_golive_locked)
                            },
                            color = if (snapshot.goLiveGate.unlocked) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
                        )
                    }
                }
            }

            item {
                Button(
                    onClick = {
                        scope.launch {
                            when (val res = updater.checkAndDownload()) {
                                is ApkUpdater.UpdateResult.UpToDate -> {
                                    updateStatus = ctx.getString(R.string.settings_update_none, BuildConfig.VERSION_NAME)
                                }
                                is ApkUpdater.UpdateResult.ReadyToInstall -> {
                                    updateStatus = ctx.getString(R.string.settings_update_ready, res.version)
                                    updater.launchInstallIntent(res.apkFile)
                                }
                                is ApkUpdater.UpdateResult.Failed -> {
                                    updateStatus = res.reason
                                }
                            }
                        }
                    },
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(stringResource(R.string.settings_update_check))
                }
                if (updateStatus.isNotBlank()) {
                    Text(updateStatus, style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        item {
            Spacer(modifier = Modifier.height(12.dp))
            OutlinedButton(onClick = onLogout, modifier = Modifier.fillMaxWidth()) {
                Text(stringResource(R.string.settings_logout))
            }
        }
    }
}
