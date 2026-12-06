package com.cryptoai.pro

import android.content.Context
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * HTTP client + on-device request signing for Binance and Bybit.
 *
 * The WebView (or anyone in the page's JS context) never sees API secrets:
 * signed requests are assembled, signed and sent entirely here in Kotlin.
 *
 * Return contract for the JS bridge:
 *  - On any transport/parse failure: {"error":true,"msg":"..."}
 *  - Otherwise the raw exchange/API response body is returned verbatim so the
 *    page can apply its own error semantics.
 */
object ExchangeApi {

    const val BINANCE_MAIN = "https://api.binance.com"
    const val BINANCE_TEST = "https://testnet.binance.vision"
    const val BYBIT_MAIN = "https://api.bybit.com"
    const val BYBIT_TEST = "https://api-testnet.bybit.com"

    fun baseFor(exchange: String, testnet: Boolean): String =
        when (exchange) {
            "binance" -> if (testnet) BINANCE_TEST else BINANCE_MAIN
            "bybit" -> if (testnet) BYBIT_TEST else BYBIT_MAIN
            else -> if (testnet) BINANCE_TEST else BINANCE_MAIN
        }

    private const val TIMEOUT_MS = 20_000

    /* ---------------------------------------------- clock sync (signing) */
    // Exchanges reject requests whose timestamp drifts too far from server
    // time. Fetch the server clock once per minute and offset local time.

    private val timeOffsets = java.util.concurrent.ConcurrentHashMap<String, Pair<Long, Long>>()
    private const val OFFSET_TTL_MS = 60_000L

    private fun adjustedNowMs(base: String, exchange: String): Long {
        val now = System.currentTimeMillis()
        val cached = timeOffsets[exchange]
        if (cached != null && now - cached.second < OFFSET_TTL_MS) return now + cached.first
        return try {
            val url = if (exchange == "bybit") "$base/v5/market/time" else "$base/api/v3/time"
            val result = execute("GET", url, null, null, emptyMap())
            val server = parseServerTimeMs(result.body, exchange)
            if (server != null && server > 0) {
                timeOffsets[exchange] = (server - now) to now
                server
            } else now
        } catch (_: Exception) {
            now
        }
    }

    private fun parseServerTimeMs(body: String, exchange: String): Long? = try {
        val j = JSONObject(body)
        if (exchange == "bybit") {
            val res = j.optJSONObject("result")
            val nano = res?.optString("timeNano")?.trim('"')?.toLongOrNull()
            val second = res?.optString("timeSecond")?.trim('"')?.toLongOrNull()
                ?: j.optString("timeSecond").toLongOrNull()
            nano?.div(1_000_000L) ?: second?.times(1000L)
        } else {
            j.optLong("serverTime").takeIf { it > 0 }
        }
    } catch (_: Exception) {
        null
    }

    /* ----------------------------------------------------------- public API */

    fun httpGet(url: String, headersJson: String?): String =
        perform("GET", url, null, null, headersJson)

    fun httpPost(url: String, body: String?, headersJson: String?): String =
        perform(
            "POST",
            url,
            body?.toByteArray(StandardCharsets.UTF_8),
            "application/json; charset=utf-8",
            headersJson
        )

    /**
     * Signed request to `path` on the given exchange.
     * @param method     GET, POST or DELETE
     * @param paramsJson flat JSON object with string/number/boolean values
     */
    fun signed(ctx: Context, exchange: String, method: String, path: String, paramsJson: String?): String {
        return try {
            val entry = SecureKeyStore.get(ctx, exchange)
                ?: return errorJson("no API keys saved for $exchange")
            val methodU = method.trim().uppercase()
            val base = baseFor(exchange, entry.testnet)
            val params = toOrderedMap(paramsJson)
            when (exchange) {
                "binance" -> signedBinance(base, entry.key, entry.secret, methodU, path, params)
                "bybit" -> signedBybit(base, entry.key, entry.secret, methodU, path, params, paramsJson)
                else -> errorJson("unknown exchange: $exchange")
            }
        } catch (e: Exception) {
            errorJson(e.message ?: "signing failed")
        }
    }

    /* ------------------------------------------------------------- signing */

    private fun signedBinance(
        base: String,
        key: String,
        secret: String,
        method: String,
        path: String,
        params: LinkedHashMap<String, String>
    ): String {
        val signed = LinkedHashMap(params)
        if (!signed.containsKey("timestamp")) {
            signed["timestamp"] = System.currentTimeMillis().toString()
        }
        if (!signed.containsKey("recvWindow")) {
            signed["recvWindow"] = "5000"
        }
        val query = encodeQuery(signed)
        val signature = hmacSha256Hex(secret, query)
        val headers = mapOf("X-MBX-APIKEY" to key)
        return when (method) {
            "GET", "DELETE" -> {
                val url = "$base$path?$query&signature=$signature"
                performRaw(method, url, null, null, headers)
            }
            "POST" -> {
                val body = "$query&signature=$signature".toByteArray(StandardCharsets.UTF_8)
                performRaw("POST", "$base$path", body, "application/x-www-form-urlencoded", headers)
            }
            else -> errorJson("unsupported method for binance: $method")
        }
    }

    private fun signedBybit(
        base: String,
        key: String,
        secret: String,
        method: String,
        path: String,
        params: LinkedHashMap<String, String>,
        paramsJson: String?
    ): String {
        val timestamp = adjustedNowMs(base, "bybit").toString()
        val recvWindow = "5000"
        val headers = linkedMapOf(
            "X-BAPI-API-KEY" to key,
            "X-BAPI-TIMESTAMP" to timestamp,
            "X-BAPI-RECV-WINDOW" to recvWindow,
            "X-BAPI-SIGN-TYPE" to "2"
        )
        return when (method) {
            "GET", "DELETE" -> {
                // Bybit v5 signs the raw query string.
                val query = encodeQuery(params)
                val payload = timestamp + key + recvWindow + query
                headers["X-BAPI-SIGN"] = hmacSha256Hex(secret, payload)
                val url = if (query.isEmpty()) "$base$path" else "$base$path?$query"
                performRaw(method, url, null, null, headers)
            }
            "POST" -> {
                // Bybit v5 signs the exact raw body string.
                val bodyString = paramsJson?.let { JSONObject(it).toString() } ?: "{}"
                val payload = timestamp + key + recvWindow + bodyString
                headers["X-BAPI-SIGN"] = hmacSha256Hex(secret, payload)
                performRaw(
                    "POST",
                    "$base$path",
                    bodyString.toByteArray(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8",
                    headers
                )
            }
            else -> errorJson("unsupported method for bybit: $method")
        }
    }

    /* ------------------------------------------------------------ internals */

    @Suppress("UNCHECKED_CAST")
    private fun toOrderedMap(paramsJson: String?): LinkedHashMap<String, String> {
        val out = LinkedHashMap<String, String>()
        if (paramsJson.isNullOrBlank()) return out
        val obj = JSONObject(paramsJson)
        val keys = obj.keys()
        while (keys.hasNext()) {
            val k = keys.next()
            when (val v = obj.get(k)) {
                JSONObject.NULL -> Unit
                is JSONObject, is org.json.JSONArray -> out[k] = v.toString()
                else -> out[k] = v.toString()
            }
        }
        return out
    }

    private fun encodeQuery(params: Map<String, String>): String =
        params.entries.joinToString("&") { (k, v) ->
            urlEncode(k) + "=" + urlEncode(v)
        }

    private fun urlEncode(s: String): String =
        URLEncoder.encode(s, StandardCharsets.UTF_8.name()).replace("+", "%20")

    private fun hmacSha256Hex(secret: String, data: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret.toByteArray(StandardCharsets.UTF_8), "HmacSHA256"))
        val bytes = mac.doFinal(data.toByteArray(StandardCharsets.UTF_8))
        return bytes.joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }

    private fun errorJson(msg: String): String =
        JSONObject().put("error", true).put("msg", msg).toString()

    private data class HttpResult(val code: Int, val body: String)

    private fun perform(
        method: String,
        url: String,
        body: ByteArray?,
        defaultContentType: String?,
        headersJson: String?
    ): String {
        val headers = parseHeaders(headersJson)
        val ct = if (body != null) (headers["Content-Type"] ?: defaultContentType) else headers["Content-Type"]
        return performRaw(method, url, body, ct, headers)
    }

    private fun parseHeaders(headersJson: String?): LinkedHashMap<String, String> {
        val out = LinkedHashMap<String, String>()
        if (headersJson.isNullOrBlank()) return out
        try {
            val obj = JSONObject(headersJson)
            val keys = obj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val v = obj.optString(k, "")
                if (k.isNotBlank() && v.isNotBlank()) out[k] = v
            }
        } catch (_: Exception) {
            /* ignore malformed headers; proceed without them */
        }
        return out
    }

    private fun performRaw(
        method: String,
        url: String,
        body: ByteArray?,
        contentType: String?,
        headers: Map<String, String>
    ): String {
        return try {
            val result = execute(method, url, body, contentType, headers)
            // Always return the server payload so the page can apply its own
            // error semantics (exchange error JSON, AI error bodies, etc.).
            if (result.body.isNotBlank()) result.body else errorJson("HTTP ${result.code}")
        } catch (e: Exception) {
            errorJson(e.message ?: "network error")
        }
    }

    private fun execute(
        method: String,
        urlString: String,
        body: ByteArray?,
        contentType: String?,
        headers: Map<String, String>
    ): HttpResult {
        val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = TIMEOUT_MS
            readTimeout = TIMEOUT_MS
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "CryptoAI-PRO/1.0")
            setRequestProperty("Accept", "application/json")
            if (contentType != null) setRequestProperty("Content-Type", contentType)
            headers.forEach { (k, v) -> setRequestProperty(k, v) }
        }
        try {
            if (body != null) {
                conn.doOutput = true
                val out: OutputStream = conn.outputStream
                out.write(body)
                out.flush()
                out.close()
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) {
                conn.inputStream
            } else {
                conn.errorStream ?: conn.inputStream
            }
            val buffer = ByteArrayOutputStream()
            stream?.use { input ->
                val buf = ByteArray(8192)
                while (true) {
                    val read = input.read(buf)
                    if (read == -1) break
                    buffer.write(buf, 0, read)
                }
            }
            return HttpResult(code, buffer.toString("UTF-8"))
        } finally {
            conn.disconnect()
        }
    }
}
