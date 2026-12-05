package com.aitrader.app.data

import android.content.Context
import com.aitrader.app.BuildConfig
import com.aitrader.app.security.SecurityGuard
import com.google.gson.Gson
import com.google.gson.JsonObject
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import kotlin.math.min

/**
 * Real-time backend WebSocket client:
 * - Receives initial snapshot + sequenced deltas/events
 * - Responds to 15s heartbeats with pong
 * - Automatically requests full resync on sequence gap or reconnect
 */
class WebSocketManager(
    private val context: Context,
    private val scope: CoroutineScope
) {
    private val gson = Gson()
    private val client = ApiClient.buildOkHttpClient(context)
    private var webSocket: WebSocket? = null
    private var running = false
    private var lastSeq: Long = -1
    private var reconnectAttempt = 0

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected

    private val _snapshot = MutableStateFlow(DashboardSnapshotDto())
    val snapshot: StateFlow<DashboardSnapshotDto> = _snapshot

    fun start() {
        if (running) return
        running = true
        connect()
    }

    fun stop() {
        running = false
        webSocket?.close(1000, "User disconnect")
        webSocket = null
        _connected.value = false
    }

    fun requestResync() {
        webSocket?.send("""{"type":"resync"}""")
    }

    private fun connect() {
        val token = SecurityGuard.getAccessToken(context) ?: return
        val url = "${BuildConfig.WS_BASE_URL}/ws/stream?token=$token"
        val req = Request.Builder().url(url).build()

        webSocket = client.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                reconnectAttempt = 0
                _connected.value = true
            }

            override fun onMessage(ws: WebSocket, text: String) {
                try {
                    val obj = gson.fromJson(text, JsonObject::class.java)
                    val type = obj.get("type")?.asString ?: return
                    val seq = obj.get("seq")?.asLong ?: -1

                    when (type) {
                        "heartbeat" -> ws.send("""{"type":"pong"}""")
                        "snapshot" -> {
                            lastSeq = seq
                            val data = gson.fromJson(obj.get("data"), DashboardSnapshotDto::class.java)
                            _snapshot.value = data
                        }
                        else -> {
                            // Detect missed sequence -> trigger automatic resync
                            if (lastSeq >= 0 && seq > lastSeq + 1) {
                                ws.send("""{"type":"resync"}""")
                            } else {
                                lastSeq = seq
                                ws.send("""{"type":"resync"}""")
                            }
                        }
                    }
                } catch (_: Exception) {
                    // Request clean snapshot on parse error
                    ws.send("""{"type":"resync"}""")
                }
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                _connected.value = false
                scheduleReconnect()
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                _connected.value = false
                if (running) scheduleReconnect()
            }
        })
    }

    private fun scheduleReconnect() {
        if (!running) return
        val backoffSec = min(30L, 1L shl min(5, reconnectAttempt))
        reconnectAttempt++
        scope.launch {
            delay(backoffSec * 1000L)
            if (running) connect()
        }
    }
}
