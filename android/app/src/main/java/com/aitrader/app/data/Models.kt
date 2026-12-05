package com.aitrader.app.data

import com.google.gson.annotations.SerializedName

data class LoginRequest(
    val username: String,
    val password: String,
    @SerializedName("totp_code") val totpCode: String
)

data class TokenResponse(
    @SerializedName("access_token") val accessToken: String,
    @SerializedName("refresh_token") val refreshToken: String,
    @SerializedName("token_type") val tokenType: String
)

data class AccountDto(
    @SerializedName("equity_usdt") val equityUsdt: Double = 0.0,
    @SerializedName("available_balance_usdt") val availableBalanceUsdt: Double = 0.0,
    @SerializedName("daily_pnl_usdt") val dailyPnlUsdt: Double = 0.0,
    val mode: String = "PAPER",
    @SerializedName("execution_mode") val executionMode: String = "MANUAL_APPROVAL"
)

data class KillSwitchDto(
    val active: Boolean = false,
    val reason: String? = null,
    @SerializedName("requires_manual_rearm") val requiresManualRearm: Boolean = false
)

data class PositionDto(
    @SerializedName("position_id") val positionId: String = "",
    val symbol: String = "",
    val side: String = "",
    val quantity: String = "0",
    @SerializedName("entry_price") val entryPrice: Double = 0.0,
    @SerializedName("mark_price") val markPrice: Double = 0.0,
    @SerializedName("stop_loss") val stopLoss: Double = 0.0,
    @SerializedName("take_profit") val takeProfit: Double = 0.0,
    @SerializedName("unrealized_pnl") val unrealizedPnl: Double = 0.0
)

data class AgentVoteDto(
    @SerializedName("agent_name") val agentName: String = "",
    val direction: String = "NEUTRAL",
    @SerializedName("calibrated_confidence") val calibratedConfidence: Double = 0.0,
    val reason: String = ""
)

data class SignalDto(
    @SerializedName("signal_id") val signalId: String = "",
    val symbol: String = "",
    val direction: String = "",
    @SerializedName("entry_price") val entryPrice: Double = 0.0,
    @SerializedName("stop_loss") val stopLoss: Double = 0.0,
    @SerializedName("take_profit") val takeProfit: Double = 0.0,
    val confidence: Double = 0.0,
    val regime: String = "",
    @SerializedName("agent_votes") val agentVotes: List<AgentVoteDto> = emptyList()
)

data class PendingApprovalDto(
    @SerializedName("approval_id") val approvalId: String = "",
    val signal: SignalDto = SignalDto(),
    @SerializedName("proposed_qty") val proposedQty: String = "0",
    @SerializedName("risk_usdt") val riskUsdt: Double = 0.0,
    @SerializedName("expires_at") val expiresAt: String = "",
    val status: String = "PENDING"
)

data class GoLiveDto(
    val unlocked: Boolean = false,
    @SerializedName("failed_checks") val failedChecks: List<String> = emptyList(),
    @SerializedName("ramp_cap_active") val rampCapActive: Boolean = false,
    @SerializedName("effective_live_capital_cap_usdt") val effectiveLiveCapitalCapUsdt: Double = 0.0
)

data class AutoTradingDto(
    val running: Boolean = false,
    @SerializedName("ml_ready") val mlReady: Boolean = false,
    @SerializedName("ticks_processed") val ticksProcessed: Int = 0,
    @SerializedName("trades_opened_auto") val tradesOpenedAuto: Int = 0,
    @SerializedName("last_action") val lastAction: String = ""
)

data class DashboardSnapshotDto(
    val account: AccountDto = AccountDto(),
    @SerializedName("kill_switch") val killSwitch: KillSwitchDto = KillSwitchDto(),
    val positions: List<PositionDto> = emptyList(),
    @SerializedName("pending_approvals") val pendingApprovals: List<PendingApprovalDto> = emptyList(),
    @SerializedName("golive_gate") val goLiveGate: GoLiveDto = GoLiveDto(),
    @SerializedName("auto_trading") val autoTrading: AutoTradingDto = AutoTradingDto(),
    @SerializedName("config_version") val configVersion: Int = 1
)

data class EmergencyActionRequest(
    val symbol: String? = null,
    val reason: String = "Emergency action from Android APK",
    @SerializedName("totp_code") val totpCode: String
)

data class ApkManifestDto(
    val available: Boolean = false,
    val version: String = "1.0.0",
    val filename: String? = null,
    val sha256: String? = null,
    @SerializedName("signing_cert_sha256") val signingCertSha256: String? = null,
    @SerializedName("download_path") val downloadPath: String? = null
)
