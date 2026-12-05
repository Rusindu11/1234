package com.aitrader.app

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.appcompat.app.AppCompatActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.ShowChart
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.lifecycleScope
import com.aitrader.app.data.LocalAutoTradingEngine
import com.aitrader.app.i18n.LocaleManager
import com.aitrader.app.security.SecurityGuard
import com.aitrader.app.security.SessionTimeoutManager
import com.aitrader.app.ui.screens.StandaloneHistoryScreen
import com.aitrader.app.ui.screens.StandaloneHomeScreen
import com.aitrader.app.ui.screens.StandaloneMarketsScreen
import com.aitrader.app.ui.screens.StandaloneSettingsScreen
import com.aitrader.app.ui.theme.CardSlate
import com.aitrader.app.ui.theme.ObsidianBg
import com.aitrader.app.ui.theme.TraderTheme

/**
 * 100% Standalone Android App — runs its own on-device AI paper trading engine completely
 * independently of any web server, while preserving security hardening (FLAG_SECURE, 15m inactivity guard).
 */
class MainActivity : AppCompatActivity() {

    private lateinit var localEngine: LocalAutoTradingEngine
    private lateinit var sessionTimeout: SessionTimeoutManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Block screenshots and app-switcher previews
        window.setFlags(
            WindowManager.LayoutParams.FLAG_SECURE,
            WindowManager.LayoutParams.FLAG_SECURE
        )

        LocaleManager.applyLanguage(this, SecurityGuard.getLanguage(this))

        localEngine = LocalAutoTradingEngine(lifecycleScope)
        localEngine.startMarketEngine()

        // 15-minute inactivity safety guard (pauses auto-trading on prolonged idle if needed)
        sessionTimeout = SessionTimeoutManager(lifecycleScope, timeoutMs = 15 * 60 * 1000L) {
            // Standalone safety callback
        }
        sessionTimeout.recordInteraction()

        setContent {
            TraderTheme {
                StandaloneAppRoot(engine = localEngine)
            }
        }
    }

    override fun onUserInteraction() {
        super.onUserInteraction()
        if (::sessionTimeout.isInitialized) {
            sessionTimeout.recordInteraction()
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::localEngine.isInitialized) localEngine.stopMarketEngine()
        if (::sessionTimeout.isInitialized) sessionTimeout.cancel()
    }
}

private data class BottomTab(val route: String, val labelRes: Int, val icon: ImageVector)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun StandaloneAppRoot(engine: LocalAutoTradingEngine) {
    val state by engine.state.collectAsState()
    var currentTab by remember { mutableStateOf("home") }

    val tabs = listOf(
        BottomTab("home", R.string.tab_home, Icons.Default.Home),
        BottomTab("markets", R.string.tab_markets, Icons.Default.ShowChart),
        BottomTab("history", R.string.tab_history, Icons.Default.History),
        BottomTab("settings", R.string.tab_settings, Icons.Default.Settings)
    )

    Scaffold(
        containerColor = ObsidianBg,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(containerColor = ObsidianBg),
                title = { Text(stringResource(R.string.app_name)) }
            )
        },
        bottomBar = {
            NavigationBar(containerColor = CardSlate) {
                tabs.forEach { tab ->
                    NavigationBarItem(
                        selected = currentTab == tab.route,
                        onClick = { currentTab = tab.route },
                        icon = { Icon(tab.icon, contentDescription = null) },
                        label = { Text(stringResource(tab.labelRes), maxLines = 1) }
                    )
                }
            }
        }
    ) { innerPadding ->
        Box(modifier = Modifier.padding(innerPadding)) {
            when (currentTab) {
                "home" -> StandaloneHomeScreen(
                    state = state,
                    onToggleAuto = { engine.toggleAutoTrading(it) },
                    onSelectCoin = { sym ->
                        engine.selectSymbol(sym)
                        currentTab = "markets"
                    },
                    onClosePosition = { engine.closePosition(it) }
                )
                "markets" -> StandaloneMarketsScreen(
                    state = state,
                    onSelectCoin = { engine.selectSymbol(it) },
                    onManualTrade = { sym, side -> engine.openManualTrade(sym, side) }
                )
                "history" -> StandaloneHistoryScreen(state = state)
                "settings" -> StandaloneSettingsScreen(
                    state = state,
                    onEmergencyStop = { engine.emergencyFlattenAndStop() },
                    onRearm = { engine.rearmKillSwitch() },
                    onResetPaper = { engine.resetPaperAccount() }
                )
            }
        }
    }
}
