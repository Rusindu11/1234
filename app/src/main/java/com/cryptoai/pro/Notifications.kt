package com.cryptoai.pro

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat

/**
 * Notification helpers. Two channels:
 *  - cryptoai_bot     : low-importance ongoing notification for the bot foreground service
 *  - cryptoai_signals : default-importance alerts (signals, price alerts, bot events)
 */
object Notifications {
    const val CHANNEL_BOT = "cryptoai_bot"
    const val CHANNEL_SIGNALS = "cryptoai_signals"

    fun ensureChannels(ctx: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val bot = NotificationChannel(
            CHANNEL_BOT,
            "Trading bot",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Ongoing notification shown while the CryptoAI trading bot is running"
            setShowBadge(false)
        }
        val signals = NotificationChannel(
            CHANNEL_SIGNALS,
            "Signals & alerts",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "Trade signals, price alerts and bot events"
            enableVibration(true)
        }
        nm.createNotificationChannel(bot)
        nm.createNotificationChannel(signals)
    }

    private fun canPost(ctx: Context): Boolean =
        Build.VERSION.SDK_INT < 33 ||
            ctx.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED

    /** Post a tappable signal/alert notification. Silently no-ops without permission. */
    fun notifySignal(ctx: Context, title: String, text: String) {
        ensureChannels(ctx)
        if (!canPost(ctx)) return
        val tap = PendingIntent.getActivity(
            ctx,
            1001,
            Intent(ctx, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_IMMUTABLE
        )
        val n = NotificationCompat.Builder(ctx, CHANNEL_SIGNALS)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(tap)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .build()
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify((System.currentTimeMillis() % 100000).toInt(), n)
    }
}
