package com.aitrader.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.aitrader.app.BuildConfig
import com.aitrader.app.R
import com.aitrader.app.data.DashboardSnapshotDto
import com.aitrader.app.data.PendingApprovalDto
import com.aitrader.app.data.TraderBackendApi
import com.aitrader.app.i18n.LocaleManager
import com.aitrader.app.security.SecurityGuard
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

    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text(stringResource(R.string.login_title), style = MaterialTheme.typography.headlineSmall)
        OutlinedTextField(
            value = username,
            onValueChange = { username = it },
            label = { Text(stringResource(R.string.login_username)) },
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = password,
            onValueChange = { password = it },
            label = { Text(stringResource(R.string.login_password)) },
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = totp,
            onValueChange = { totp = it },
            label = { Text(stringResource(R.string.login_totp)) },
            modifier = Modifier.fillMaxWidth()
        )
        if (!errorText.isNullOrBlank()) {
            Text(errorText, color = MaterialTheme.colorScheme.error)
        }
        Button(
            onClick = { onLogin(username, password, totp) },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text(stringResource(R.string.login_submit))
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
    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AssistChip(onClick = {}, label = { Text("${stringResource(R.string.dash_mode)}: ${snapshot.account.mode}") })
                AssistChip(onClick = {}, label = { Text(snapshot.account.executionMode) })
            }
            Text(
                text = if (wsConnected) stringResource(R.string.dash_ws_connected) else stringResource(R.string.dash_ws_reconnecting),
                style = MaterialTheme.typography.labelMedium,
                color = if (wsConnected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
            )
            if (!SecurityGuard.isLiveModePermitted()) {
                Text(
                    text = stringResource(R.string.security_rooted_blocked),
                    color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.labelSmall
                )
            }
        }
        item {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(stringResource(R.string.dash_equity), style = MaterialTheme.typography.labelMedium)
                    Text(LocaleManager.formatUsdt(ctx, snapshot.account.equityUsdt), style = MaterialTheme.typography.headlineSmall)
                    Text("${stringResource(R.string.dash_daily_pnl)}: ${LocaleManager.formatUsdt(ctx, snapshot.account.dailyPnlUsdt)}")
                    Text(
                        text = if (snapshot.killSwitch.active) stringResource(R.string.dash_kill_switch_on) else stringResource(R.string.dash_kill_switch_off),
                        color = if (snapshot.killSwitch.active) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                    )
                }
            }
        }
        item {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    val isAutoOn = snapshot.autoTrading.running || snapshot.account.executionMode == "AUTO"
                    Text(
                        text = if (isAutoOn) stringResource(R.string.dash_auto_running) else stringResource(R.string.dash_auto_paused),
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (isAutoOn) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                    )
                    Button(
                        onClick = { onToggleAutoTrading(!isAutoOn) },
                        modifier = Modifier.fillMaxWidth(),
                        colors = if (isAutoOn) {
                            ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                        } else {
                            ButtonDefaults.buttonColors()
                        }
                    ) {
                        Text(if (isAutoOn) stringResource(R.string.dash_auto_stop) else stringResource(R.string.dash_auto_start))
                    }
                }
            }
        }
        item { Text(stringResource(R.string.dash_open_positions), style = MaterialTheme.typography.titleMedium) }
        if (snapshot.positions.isEmpty()) {
            item { Text(stringResource(R.string.dash_no_positions)) }
        } else {
            items(snapshot.positions) { p ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("${p.symbol} (${p.side})  Qty: ${p.quantity}", style = MaterialTheme.typography.titleMedium)
                        Text(
                            stringResource(
                                R.string.dash_entry_sl_tp,
                                p.entryPrice.toString(),
                                p.stopLoss.toString(),
                                p.takeProfit.toString()
                            )
                        )
                        Text(LocaleManager.formatUsdt(ctx, p.unrealizedPnl))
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
