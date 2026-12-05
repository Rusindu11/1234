package com.aitrader.app.security

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Auto-logout after 15 minutes of user inactivity. */
class SessionTimeoutManager(
    private val scope: CoroutineScope,
    private val timeoutMs: Long = 15 * 60 * 1000L,
    private val onTimeout: () -> Unit
) {
    private var timerJob: Job? = null

    fun recordInteraction() {
        timerJob?.cancel()
        timerJob = scope.launch {
            delay(timeoutMs)
            onTimeout()
        }
    }

    fun cancel() {
        timerJob?.cancel()
        timerJob = null
    }
}
