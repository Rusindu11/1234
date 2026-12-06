package com.cryptoai.pro

import android.content.Context
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.webkit.JavascriptInterface

/**
 * Bridge exposed to the WebView page as `window.AndroidBridge`.
 *
 * Every method is synchronous and safe to call from the WebView's background
 * thread. Network calls block (that is what the page's `bc()` expects). UI
 * interactions are dispatched to the main thread.
 *
 * JS contract (see assets/index.html): methods return String (or Unit) and
 * throw nothing across the boundary — failures are reported via the
 * {"error":true,...} envelope or null.
 */
class AndroidBridge(private val activity: MainActivity, appContext: Context) {

    private val app = appContext.applicationContext

    init {
        // Warm up TTS so the first notify() with speech is not delayed by engine startup.
        Speaker.init(app)
    }

    /* --------------------------------------------------------------- misc */

    @JavascriptInterface
    fun version(): String =
        "CryptoAI PRO ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE}) · Android ${Build.VERSION.RELEASE}"

    @JavascriptInterface
    fun haptic(ms: Int) {
        val msClamped = ms.coerceIn(1, 1000)
        try {
            val vibrator = if (Build.VERSION.SDK_INT >= 31) {
                val vm = app.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager
                vm?.defaultVibrator
            } else {
                @Suppress("DEPRECATION")
                app.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            }
            vibrator ?: return
            if (Build.VERSION.SDK_INT >= 26) {
                vibrator.vibrate(VibrationEffect.createOneShot(msClamped.toLong(), VibrationEffect.DEFAULT_AMPLITUDE))
            } else {
                @Suppress("DEPRECATION")
                vibrator.vibrate(msClamped.toLong())
            }
        } catch (_: Exception) {
            /* vibration not available */
        }
    }

    @JavascriptInterface
    fun notifySignal(title: String?, text: String?) {
        Notifications.notifySignal(app, title ?: "CryptoAI PRO", text ?: "")
    }

    @JavascriptInterface
    fun speak(text: String?) {
        Speaker.speak(text ?: "")
    }

    @JavascriptInterface
    fun setKeepScreenOn(enabled: Boolean) {
        activity.runOnUiThread {
            activity.window?.let { w ->
                if (enabled) {
                    w.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                } else {
                    w.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                }
            }
        }
    }

    /** Stored for observability; the foreground service is driven by start/stopBgService. */
    @JavascriptInterface
    fun setAutoOn(enabled: Boolean) {
        BotFlags.setAutoOn(app, enabled)
    }

    /** Stored for observability; JS drives start/stop of the service itself. */
    @JavascriptInterface
    fun setTradingActive(active: Boolean) {
        BotFlags.setTradingActive(app, active)
    }

    /* ------------------------------------------------------ foreground svc */

    @JavascriptInterface
    fun startBgService(text: String?) {
        try {
            BotService.start(app, text ?: "CryptoAI bot running")
        } catch (e: Exception) {
            android.util.Log.e("CryptoAIBridge", "startBgService failed", e)
        }
    }

    @JavascriptInterface
    fun stopBgService() {
        try {
            BotService.stop(app)
        } catch (e: Exception) {
            android.util.Log.e("CryptoAIBridge", "stopBgService failed", e)
        }
    }

    /* ------------------------------------------------------------ network */

    @JavascriptInterface
    fun httpGet(url: String?, headersJson: String?): String {
        if (url.isNullOrBlank()) return """{"error":true,"msg":"empty url"}"""
        return ExchangeApi.httpGet(url, headersJson)
    }

    @JavascriptInterface
    fun httpPost(url: String?, body: String?, headersJson: String?): String {
        if (url.isNullOrBlank()) return """{"error":true,"msg":"empty url"}"""
        return ExchangeApi.httpPost(url, body, headersJson)
    }

    /* ------------------------------------------------------ signed calls */

    @JavascriptInterface
    fun binanceSigned(method: String?, path: String?, paramsJson: String?): String {
        if (path.isNullOrBlank()) return """{"error":true,"msg":"empty path"}"""
        return ExchangeApi.signed(app, "binance", method ?: "GET", path, paramsJson)
    }

    @JavascriptInterface
    fun bybitSigned(method: String?, path: String?, paramsJson: String?): String {
        if (path.isNullOrBlank()) return """{"error":true,"msg":"empty path"}"""
        return ExchangeApi.signed(app, "bybit", method ?: "GET", path, paramsJson)
    }

    /* ------------------------------------------------------------ key mgt */

    @JavascriptInterface
    fun binanceStatus(): String = SecureKeyStore.status(app, "binance")

    @JavascriptInterface
    fun bybitStatus(): String = SecureKeyStore.status(app, "bybit")

    @JavascriptInterface
    fun binanceSaveKeys(key: String?, secret: String?, testnet: Boolean): String? =
        saveKeys("binance", key, secret, testnet)

    @JavascriptInterface
    fun bybitSaveKeys(key: String?, secret: String?, testnet: Boolean): String? =
        saveKeys("bybit", key, secret, testnet)

    private fun saveKeys(exchange: String, key: String?, secret: String?, testnet: Boolean): String? {
        val k = key?.trim().orEmpty()
        val s = secret?.trim().orEmpty()
        if (k.isEmpty() || s.isEmpty()) return null
        return if (SecureKeyStore.save(app, exchange, k, s, testnet)) """{"ok":true}""" else null
    }

    @JavascriptInterface
    fun binanceClearKeys() {
        SecureKeyStore.clear(app, "binance")
    }

    @JavascriptInterface
    fun bybitClearKeys() {
        SecureKeyStore.clear(app, "bybit")
    }
}

/** Tiny persisted flags for bot state (observability/diagnostics only). */
object BotFlags {
    private const val PREFS = "cryptoai_bot_flags"

    fun setAutoOn(ctx: Context, on: Boolean) =
        ctx.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean("autoOn", on).apply()

    fun setTradingActive(ctx: Context, active: Boolean) =
        ctx.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean("tradingActive", active).apply()
}
