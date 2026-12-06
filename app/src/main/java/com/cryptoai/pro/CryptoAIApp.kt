package com.cryptoai.pro

import android.app.Application

/** App-wide container: creates notification channels once. */
class CryptoAIApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Notifications.ensureChannels(this)
    }
}
