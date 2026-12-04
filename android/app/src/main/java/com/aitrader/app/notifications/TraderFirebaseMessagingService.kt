package com.aitrader.app.notifications

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import androidx.core.app.NotificationCompat
import com.aitrader.app.R
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/** Deduplicated FCM push handler for INFO / WARN / CRITICAL trading alerts and manual approvals. */
class TraderFirebaseMessagingService : FirebaseMessagingService() {

    override fun onMessageReceived(message: RemoteMessage) {
        val severity = message.data["severity"] ?: "INFO"
        val alertId = message.data["alert_id"] ?: System.currentTimeMillis().toString()
        val title = message.notification?.title ?: getString(R.string.app_name)
        val body = message.notification?.body ?: ""

        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        ensureChannels(nm)

        val channelId = when (severity.uppercase()) {
            "CRITICAL" -> CHANNEL_CRITICAL
            "WARN" -> CHANNEL_WARN
            else -> CHANNEL_INFO
        }

        val notif = NotificationCompat.Builder(this, channelId)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(
                if (severity.equals("CRITICAL", ignoreCase = true)) {
                    NotificationCompat.PRIORITY_MAX
                } else {
                    NotificationCompat.PRIORITY_HIGH
                }
            )
            .setAutoCancel(true)
            .build()

        // Deduplicate by stable alertId hash
        nm.notify(alertId.hashCode(), notif)
    }

    private fun ensureChannels(nm: NotificationManager) {
        val channels = listOf(
            NotificationChannel(CHANNEL_INFO, getString(R.string.notif_channel_info), NotificationManager.IMPORTANCE_DEFAULT),
            NotificationChannel(CHANNEL_WARN, getString(R.string.notif_channel_warn), NotificationManager.IMPORTANCE_HIGH),
            NotificationChannel(CHANNEL_CRITICAL, getString(R.string.notif_channel_critical), NotificationManager.IMPORTANCE_HIGH)
        )
        channels.forEach { nm.createNotificationChannel(it) }
    }

    companion object {
        const val CHANNEL_INFO = "trader_info"
        const val CHANNEL_WARN = "trader_warn"
        const val CHANNEL_CRITICAL = "trader_critical"
    }
}
