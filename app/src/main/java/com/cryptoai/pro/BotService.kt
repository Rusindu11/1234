package com.cryptoai.pro

import android.app.Service
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat

/**
 * Foreground service that keeps the WebView process alive while the trading
 * bot is running, and surfaces its state as an ongoing notification.
 *
 * Started/updated via [start]; torn down via [stop]. Re-calling [start] while
 * running just updates the notification text.
 */
class BotService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        val text = intent?.getStringExtra(EXTRA_TEXT)?.takeIf { it.isNotBlank() }
            ?: "CryptoAI bot running"
        enterForeground(text)
        return START_STICKY
    }

    private fun enterForeground(text: String) {
        Notifications.ensureChannels(this)
        val tap = PendingIntent.getActivity(
            this,
            1002,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_IMMUTABLE
        )
        val n = NotificationCompat.Builder(this, Notifications.CHANNEL_BOT)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle("CryptoAI PRO — Bot")
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(tap)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()

        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            @Suppress("Deprecation")
            startForeground(NOTIFICATION_ID, n)
        }
    }

    companion object {
        private const val NOTIFICATION_ID = 4242
        const val ACTION_STOP = "com.cryptoai.pro.action.STOP_BOT"
        const val EXTRA_TEXT = "text"

        fun start(ctx: Context, text: String) {
            val i = Intent(ctx, BotService::class.java).putExtra(EXTRA_TEXT, text)
            // Official helper keeps notification visible within the 5s window on all APIs.
            ContextCompat.startForegroundService(ctx, i)
        }

        fun stop(ctx: Context) {
            // Route through ACTION_STOP so the notification is removed cleanly.
            val i = Intent(ctx, BotService::class.java).setAction(ACTION_STOP)
            try {
                ctx.startService(i)
            } catch (_: IllegalStateException) {
                // Background-start restrictions (API 26+): just kill the service directly.
                ctx.stopService(Intent(ctx, BotService::class.java))
            }
        }
    }
}
