package com.aitrader.app

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.appcompat.app.AppCompatActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.rememberDrawerState
import com.aitrader.app.ui.theme.CardSlate
import com.aitrader.app.ui.theme.ObsidianBg
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.lifecycleScope
import com.aitrader.app.data.ApiClient
import com.aitrader.app.data.EmergencyActionRequest
import com.aitrader.app.data.LoginRequest
import com.aitrader.app.data.WebSocketManager
import com.aitrader.app.i18n.LocaleManager
import com.aitrader.app.security.SecurityGuard
import com.aitrader.app.security.SessionTimeoutManager
import com.aitrader.app.ui.screens.ApprovalsScreen
import com.aitrader.app.ui.screens.DashboardScreen
import com.aitrader.app.ui.screens.EmergencyScreen
import com.aitrader.app.ui.screens.GenericDataScreen
import com.aitrader.app.ui.screens.LoginScreen
import com.aitrader.app.ui.screens.SettingsScreen
import com.aitrader.app.ui.theme.TraderTheme
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {

    private lateinit var wsManager: WebSocketManager
    private lateinit var sessionTimeout: SessionTimeoutManager
    private var loggedInState = mutableStateOf(false)
    private var sessionErrorState = mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Block screenshots and app-switcher previews
        window.setFlags(
            WindowManager.LayoutParams.FLAG_SECURE,
            WindowManager.LayoutParams.FLAG_SECURE
        )

        LocaleManager.applyLanguage(this, SecurityGuard.getLanguage(this))

        val api = ApiClient.create(this)
        wsManager = WebSocketManager(this, lifecycleScope)
        loggedInState.value = !SecurityGuard.getAccessToken(this).isNullOrBlank()
        if (loggedInState.value) wsManager.start()

        sessionTimeout = SessionTimeoutManager(lifecycleScope, timeoutMs = 15 * 60 * 1000L) {
            SecurityGuard.clearTokens(this)
            wsManager.stop()
            loggedInState.value = false
            sessionErrorState.value = getString(R.string.session_expired)
        }
        sessionTimeout.recordInteraction()

        setContent {
            TraderTheme {
                TraderAppRoot(
                    activity = this,
                    api = api,
                    wsManager = wsManager,
                    isLoggedIn = loggedInState.value,
                    loginError = sessionErrorState.value,
                    onLoginSuccess = {
                        sessionErrorState.value = null
                        loggedInState.value = true
                        wsManager.start()
                        sessionTimeout.recordInteraction()
                    },
                    onLoginError = { msg -> sessionErrorState.value = msg },
                    onLogout = {
                        SecurityGuard.clearTokens(this)
                        wsManager.stop()
                        loggedInState.value = false
                    }
                )
            }
        }
    }

    override fun onUserInteraction() {
        super.onUserInteraction()
        if (::sessionTimeout.isInitialized && loggedInState.value) {
            sessionTimeout.recordInteraction()
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::wsManager.isInitialized) wsManager.stop()
        if (::sessionTimeout.isInitialized) sessionTimeout.cancel()
    }
}

private data class NavDest(val route: String, val labelRes: Int)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TraderAppRoot(
    activity: AppCompatActivity,
    api: com.aitrader.app.data.TraderBackendApi,
    wsManager: WebSocketManager,
    isLoggedIn: Boolean,
    loginError: String?,
    onLoginSuccess: () -> Unit,
    onLoginError: (String) -> Unit,
    onLogout: () -> Unit
) {
    val scope = rememberCoroutineScope()
    val snapshot by wsManager.snapshot.collectAsState()
    val wsConnected by wsManager.connected.collectAsState()

    if (!isLoggedIn) {
        LoginScreen(
            errorText = loginError,
            onLogin = { user, pass, totp ->
                scope.launch {
                    val resp = runCatching { api.login(LoginRequest(user, pass, totp)) }.getOrNull()
                    if (resp != null && resp.isSuccessful && resp.body() != null) {
                        val t = resp.body()!!
                        SecurityGuard.saveTokens(activity, t.accessToken, t.refreshToken)
                        onLoginSuccess()
                    } else {
                        onLoginError("HTTP ${resp?.code() ?: "network"}")
                    }
                }
            }
        )
        return
    }

    var advancedMode by remember { mutableStateOf(false) }
    val simpleDestinations = listOf(
        NavDest("dashboard", R.string.nav_dashboard),
        NavDest("approvals", R.string.nav_approvals),
        NavDest("emergency", R.string.nav_emergency),
        NavDest("settings", R.string.nav_settings)
    )
    val advancedDestinations = listOf(
        NavDest("trades", R.string.nav_trades),
        NavDest("reviews", R.string.nav_reviews),
        NavDest("agents", R.string.nav_agents),
        NavDest("ml_models", R.string.nav_ml_models),
        NavDest("news_shield", R.string.nav_news_shield),
        NavDest("market", R.string.nav_market),
        NavDest("risk", R.string.nav_risk),
        NavDest("backtest", R.string.nav_backtest),
        NavDest("logs", R.string.nav_logs)
    )
    val destinations = if (advancedMode) simpleDestinations + advancedDestinations else simpleDestinations
    var currentRoute by remember { mutableStateOf("dashboard") }
    val drawerState = rememberDrawerState(DrawerValue.Closed)

    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = {
            ModalDrawerSheet {
                destinations.forEach { d ->
                    NavigationDrawerItem(
                        label = { Text(stringResource(d.labelRes)) },
                        selected = currentRoute == d.route,
                        onClick = {
                            currentRoute = d.route
                            scope.launch { drawerState.close() }
                        }
                    )
                }
            }
        }
    ) {
        Scaffold(
            containerColor = ObsidianBg,
            topBar = {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(containerColor = ObsidianBg),
                    title = { Text(stringResource(R.string.app_name)) },
                    navigationIcon = {
                        if (advancedMode) {
                            IconButton(onClick = { scope.launch { drawerState.open() } }) {
                                Icon(Icons.Default.Menu, contentDescription = null)
                            }
                        }
                    }
                )
            },
            bottomBar = {
                NavigationBar(containerColor = CardSlate) {
                    val navIcons = mapOf(
                        "dashboard" to Icons.Default.Home,
                        "approvals" to Icons.Default.CheckCircle,
                        "emergency" to Icons.Default.Warning,
                        "settings" to Icons.Default.Settings
                    )
                    simpleDestinations.forEach { dest ->
                        NavigationBarItem(
                            selected = currentRoute == dest.route,
                            onClick = { currentRoute = dest.route },
                            icon = { Icon(navIcons[dest.route] ?: Icons.Default.Home, contentDescription = null) },
                            label = { Text(stringResource(dest.labelRes), maxLines = 1) }
                        )
                    }
                }
            }
        ) { innerPadding ->
            Box(modifier = Modifier.padding(innerPadding)) {
                when (currentRoute) {
                    "dashboard" -> DashboardScreen(
                        snapshot = snapshot,
                        wsConnected = wsConnected,
                        onToggleAutoTrading = { enable ->
                            scope.launch {
                                if (enable) api.startAutoTrading() else api.stopAutoTrading()
                                wsManager.requestResync()
                            }
                        }
                    )
                    "approvals" -> ApprovalsScreen(
                        pending = snapshot.pendingApprovals,
                        onApprove = { id -> scope.launch { api.approveSignal(id); wsManager.requestResync() } },
                        onReject = { id -> scope.launch { api.rejectSignal(id, mapOf("note" to "Rejected in app")); wsManager.requestResync() } }
                    )
                    "trades" -> GenericDataScreen(
                        titleRes = R.string.trades_title,
                        actionLabelRes = R.string.trades_export_csv,
                        loader = { api.trades().body().toString() },
                        action = { api.exportTrades("csv").body().toString() }
                    )
                    "reviews" -> GenericDataScreen(
                        titleRes = R.string.reviews_title,
                        loader = { api.weeklyReport(7).body().toString() }
                    )
                    "agents" -> GenericDataScreen(
                        titleRes = R.string.agents_title,
                        loader = { api.agents().body().toString() }
                    )
                    "ml_models" -> GenericDataScreen(
                        titleRes = R.string.ml_title,
                        actionLabelRes = R.string.ml_train_paper,
                        loader = { api.mlStatus().body().toString() },
                        action = {
                            api.trainMl(
                                mapOf(
                                    "symbol" to "ETHUSDT",
                                    "version" to "app_${System.currentTimeMillis() / 1000}",
                                    "use_paper_synthetic_if_empty" to true,
                                    "promote_if_passed" to true
                                )
                            ).body().toString()
                        }
                    )
                    "news_shield" -> GenericDataScreen(
                        titleRes = R.string.news_title,
                        actionLabelRes = R.string.news_poll_now,
                        loader = { api.newsOverview().body().toString() },
                        action = { api.pollNews().body().toString() }
                    )
                    "market" -> GenericDataScreen(
                        titleRes = R.string.market_title,
                        loader = { api.market().body().toString() }
                    )
                    "risk" -> GenericDataScreen(
                        titleRes = R.string.risk_title,
                        loader = { api.config().body().toString() }
                    )
                    "backtest" -> GenericDataScreen(
                        titleRes = R.string.backtest_title,
                        actionLabelRes = R.string.backtest_run,
                        loader = { "" },
                        action = { api.runBacktest(mapOf("symbol" to "ETHUSDT", "bars" to 150)).body().toString() }
                    )
                    "logs" -> GenericDataScreen(
                        titleRes = R.string.logs_title,
                        loader = { api.logs().body().toString() }
                    )
                    "emergency" -> EmergencyScreen(
                        onConfirmedAction = { action, totpCode ->
                            SecurityGuard.requireBiometricOrPin(
                                activity = activity,
                                onSuccess = {
                                    scope.launch {
                                        val req = EmergencyActionRequest(totpCode = totpCode)
                                        when (action) {
                                            "CANCEL_ALL" -> api.emergencyCancelAll(req)
                                            "FLATTEN_ALL" -> api.emergencyFlattenAll(req)
                                            "KILL_SWITCH" -> api.emergencyKillSwitch(req)
                                            "REARM" -> api.emergencyRearm(req)
                                        }
                                        wsManager.requestResync()
                                    }
                                },
                                onError = {}
                            )
                        }
                    )
                    "settings" -> SettingsScreen(
                        snapshot = snapshot,
                        api = api,
                        advancedMode = advancedMode,
                        onToggleAdvanced = { enabled ->
                            advancedMode = enabled
                            if (!enabled && currentRoute !in setOf("dashboard", "approvals", "emergency", "settings")) {
                                currentRoute = "dashboard"
                            }
                        },
                        onRequestLiveMode = { totpCode, onDone ->
                            SecurityGuard.requireBiometricOrPin(
                                activity = activity,
                                onSuccess = {
                                    scope.launch {
                                        val resp = api.switchMode(
                                            mapOf("trading_mode" to "LIVE", "totp_code" to totpCode)
                                        )
                                        wsManager.requestResync()
                                        onDone(if (resp.isSuccessful) "LIVE" else "HTTP ${resp.code()}")
                                    }
                                },
                                onError = { onDone(it) }
                            )
                        },
                        onSwitchMode = { tMode, eMode, totpCode, onDone ->
                            scope.launch {
                                val payload = mutableMapOf<String, Any?>()
                                if (tMode != null) payload["trading_mode"] = tMode
                                if (eMode != null) payload["execution_mode"] = eMode
                                if (!totpCode.isNullOrBlank()) payload["totp_code"] = totpCode
                                val resp = api.switchMode(payload)
                                wsManager.requestResync()
                                onDone(if (resp.isSuccessful) (tMode ?: eMode ?: "OK") else "HTTP ${resp.code()}")
                            }
                        },
                        onLogout = onLogout
                    )
                }
            }
        }
    }
}
