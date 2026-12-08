package com.cryptoai.pro;

import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.TreeMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.Mac;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import com.getcapacitor.BridgeActivity;

/**
 * Minimal Android-only signing bridge. Exchange secrets are AES-GCM encrypted
 * with an Android Keystore key; they are never stored in the web app's storage.
 * Only Binance/Bybit spot read/order endpoints are signed. Withdrawals and
 * futures endpoints are deliberately not implemented. Bot/background-service
 * methods report unavailable; autonomous bot execution remains paper-only.
 */
public final class SecureTradingBridge {
    private static final String PREFS = "cryptoai_exchange_secrets_v1";
    private static final String KEY_ALIAS = "cryptoai.exchange.master.v1";
    private static final String KEY_BINANCE = "binance";
    private static final String KEY_BYBIT = "bybit";
    private static final String RECV_WINDOW = "5000";
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 10000;

    private final BridgeActivity activity;
    private final Context appContext;
    private final SharedPreferences prefs;

    SecureTradingBridge(BridgeActivity activity) {
        this.activity = activity;
        this.appContext = activity.getApplicationContext();
        this.prefs = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    @JavascriptInterface public boolean liveTradingEnabled() { return true; }
    @JavascriptInterface public boolean backgroundServiceAvailable() { return false; }
    @JavascriptInterface public boolean batteryOptimized() { return false; }
    @JavascriptInterface public boolean isAutoOn() { return false; }
    @JavascriptInterface public boolean setAutoOn(boolean enabled) { return false; }
    @JavascriptInterface public boolean startBgService(String ignored) { return false; }
    @JavascriptInterface public boolean stopBgService() { return false; }
    @JavascriptInterface public boolean setTradingActive(boolean ignored) { return false; }
    @JavascriptInterface public boolean updateTradeStatus(String ignored) { return false; }
    @JavascriptInterface public boolean requestBatteryExemption() { return false; }
    @JavascriptInterface public String version() { return "android-secure-bridge-1.1-live-quotes"; }

    @JavascriptInterface public void setKeepScreenOn(final boolean enabled) {
        activity.runOnUiThread(() -> {
            if (enabled) activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            else activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        });
    }

    @JavascriptInterface public void haptic(int durationMs) {
        final int ms = Math.max(1, Math.min(250, durationMs));
        activity.runOnUiThread(() -> {
            try {
                Vibrator vibrator = (Vibrator) activity.getSystemService(Context.VIBRATOR_SERVICE);
                if (vibrator == null || !vibrator.hasVibrator()) return;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) vibrator.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE));
                else vibrator.vibrate(ms);
            } catch (Exception ignored) { }
        });
    }

    @JavascriptInterface public void toast(final String text) {
        final String safe = text == null ? "" : text.substring(0, Math.min(text.length(), 180));
        activity.runOnUiThread(() -> Toast.makeText(activity, safe, Toast.LENGTH_SHORT).show());
    }

    @JavascriptInterface public void speak(String ignored) { /* intentionally no background speech */ }
    @JavascriptInterface public void notifySignal(String ignored, String alsoIgnored, String thirdIgnored) { /* no background notifications */ }
    @JavascriptInterface public void exitApp() { activity.runOnUiThread(activity::finish); }

    @JavascriptInterface public String httpGet(String address, String headersJson) {
        // Public GETs are restricted to the exchange allowlist below. Do not
        // require a particular Capacitor origin here: Android WebView versions
        // can expose localhost under different schemes and reject this harmless GET.
        return publicRequest("GET", address, "", headersJson);
    }

    @JavascriptInterface public String httpPost(String address, String body, String headersJson) {
        if (!isTrustedAppPage()) return error("Network bridge is available only to the installed app");
        return publicRequest("POST", address, body == null ? "" : body, headersJson);
    }

    @JavascriptInterface public boolean binanceHasKeys() { return isTrustedAppPage() && readRecord(KEY_BINANCE) != null; }
    @JavascriptInterface public boolean bybitHasKeys() { return isTrustedAppPage() && readRecord(KEY_BYBIT) != null; }

    @JavascriptInterface public String binanceSaveKeys(String apiKey, String secret, boolean testnet) {
        return saveKeys(KEY_BINANCE, apiKey, secret, testnet);
    }
    @JavascriptInterface public String bybitSaveKeys(String apiKey, String secret, boolean testnet) {
        return saveKeys(KEY_BYBIT, apiKey, secret, testnet);
    }
    @JavascriptInterface public String binanceStatus() { return isTrustedAppPage() ? keyStatus(KEY_BINANCE) : error("Trading bridge is available only to the installed app"); }
    @JavascriptInterface public String bybitStatus() { return isTrustedAppPage() ? keyStatus(KEY_BYBIT) : error("Trading bridge is available only to the installed app"); }
    @JavascriptInterface public boolean binanceClearKeys() { return clearKeys(KEY_BINANCE); }
    @JavascriptInterface public boolean bybitClearKeys() { return clearKeys(KEY_BYBIT); }

    private String saveKeys(String exchange, String apiKey, String secret, boolean testnet) {
        try {
            if (!isTrustedAppPage()) return error("Key storage is available only to the installed app");
            String key = apiKey == null ? "" : apiKey.trim();
            String sec = secret == null ? "" : secret.trim();
            if (key.isEmpty() || sec.isEmpty() || key.length() > 128 || sec.length() > 128) return error("Invalid key fields");
            JSONObject data = new JSONObject();
            data.put("apiKey", key);
            data.put("secret", sec);
            data.put("testnet", testnet);
            SecretKey master = getOrCreateMasterKey();
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, master);
            byte[] iv = cipher.getIV();
            byte[] ciphertext = cipher.doFinal(data.toString().getBytes(StandardCharsets.UTF_8));
            byte[] combined = new byte[iv.length + ciphertext.length];
            System.arraycopy(iv, 0, combined, 0, iv.length);
            System.arraycopy(ciphertext, 0, combined, iv.length, ciphertext.length);
            boolean ok = prefs.edit().putString(exchange, Base64.encodeToString(combined, Base64.NO_WRAP)).commit();
            return ok ? "saved" : error("Secure key storage failed");
        } catch (Exception e) { return error("Secure key storage unavailable"); }
    }

    private boolean positiveNumber(String value) {
        try { double number = Double.parseDouble(value); return Double.isFinite(number) && number > 0; }
        catch (Exception ignored) { return false; }
    }

    private boolean validSpotOrder(String exchange, JSONObject params) {
        String symbol = params.optString("symbol", "");
        String side = params.optString("side", "");
        String type = params.optString("type", params.optString("orderType", ""));
        String qty = params.optString(exchange.equals(KEY_BYBIT) ? "qty" : "quantity", "");
        if (!symbol.matches("[A-Z0-9]{2,30}") || !(side.equalsIgnoreCase("buy") || side.equalsIgnoreCase("sell")) || !positiveNumber(qty)) return false;
        if (!(type.equalsIgnoreCase("market") || type.equalsIgnoreCase("limit"))) return false;
        if (type.equalsIgnoreCase("limit") && !positiveNumber(params.optString("price", ""))) return false;
        if (type.equalsIgnoreCase("market") && !positiveNumber(params.optString("quotePrice", ""))) return false;
        return !exchange.equals(KEY_BYBIT) || params.optString("category", "").equalsIgnoreCase("spot");
    }

    private boolean confirmOrder(boolean testnet, String exchange, JSONObject params) {
        final CountDownLatch latch = new CountDownLatch(1);
        final AtomicBoolean accepted = new AtomicBoolean(false);
        final String environment = testnet ? "TESTNET (no real funds)" : "MAINNET — REAL FUNDS AT RISK";
        final String symbol = params.optString("symbol", "unknown");
        final String side = params.optString("side", "unknown");
        final String amount = params.optString("quantity", params.optString("qty", "?"));
        final String type = params.optString("type", params.optString("orderType", "market"));
        final String price = params.optString("price", params.optString("quotePrice", ""));
        final String notional = positiveNumber(amount) && positiveNumber(price)
            ? String.format(Locale.US, " · estimated notional %.2f USDT", Double.parseDouble(amount) * Double.parseDouble(price)) : "";
        activity.runOnUiThread(() -> {
            try {
                new AlertDialog.Builder(activity)
                    .setTitle("Confirm " + environment + " order")
                    .setMessage(exchange.toUpperCase(Locale.US) + " · " + side + " " + amount + " " + symbol + " · " + type + (price.isEmpty() ? "" : " @ " + price) + notional + "\n\nCheck symbol, side, size and account environment before placing.")
                    .setNegativeButton("Cancel", (dialog, which) -> { accepted.set(false); latch.countDown(); })
                    .setPositiveButton("Place order", (dialog, which) -> { accepted.set(true); latch.countDown(); })
                    .setOnCancelListener(dialog -> { accepted.set(false); latch.countDown(); })
                    .show();
            } catch (Exception ignored) { latch.countDown(); }
        });
        try { return latch.await(120, TimeUnit.SECONDS) && accepted.get(); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); return false; }
    }

    private boolean isTrustedAppPage() {
        try {
            String current = activity.getBridge() == null ? null : activity.getBridge().getWebView().getUrl();
            if (current == null) return false;
            URL url = new URL(current);
            return "https".equalsIgnoreCase(url.getProtocol()) && "localhost".equalsIgnoreCase(url.getHost());
        } catch (Exception ignored) { return false; }
    }

    private JSONObject readRecord(String exchange) {
        try {
            String stored = prefs.getString(exchange, null);
            if (stored == null) return null;
            byte[] combined = Base64.decode(stored, Base64.NO_WRAP);
            if (combined.length < 30) return null;
            byte[] iv = new byte[12];
            byte[] ciphertext = new byte[combined.length - iv.length];
            System.arraycopy(combined, 0, iv, 0, iv.length);
            System.arraycopy(combined, iv.length, ciphertext, 0, ciphertext.length);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateMasterKey(), new GCMParameterSpec(128, iv));
            return new JSONObject(new String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8));
        } catch (Exception e) { return null; }
    }

    private SecretKey getOrCreateMasterKey() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (store.containsAlias(KEY_ALIAS)) return (SecretKey) store.getKey(KEY_ALIAS, null);
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        KeyGenParameterSpec spec = new KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true)
            .setKeySize(256)
            .build();
        generator.init(spec);
        return generator.generateKey();
    }

    private String keyStatus(String exchange) {
        JSONObject record = readRecord(exchange);
        try {
            JSONObject out = new JSONObject();
            out.put("hasKeys", record != null);
            if (record != null) {
                String key = record.optString("apiKey", "");
                out.put("keyPreview", key.length() > 8 ? key.substring(0, 4) + "…" + key.substring(key.length() - 4) : "saved");
                out.put("base", record.optBoolean("testnet", true) ? "testnet" : "mainnet");
                out.put("testnet", record.optBoolean("testnet", true));
            }
            return out.toString();
        } catch (Exception e) { return error("Key status unavailable"); }
    }

    private boolean clearKeys(String exchange) { return isTrustedAppPage() && prefs.edit().remove(exchange).commit(); }

    @JavascriptInterface public String binanceSigned(String method, String path, String paramsJson) {
        return signedRequest(KEY_BINANCE, method, path, paramsJson);
    }
    @JavascriptInterface public String bybitSigned(String method, String path, String paramsJson) {
        return signedRequest(KEY_BYBIT, method, path, paramsJson);
    }

    private String signedRequest(String exchange, String methodValue, String path, String paramsJson) {
        if (!isTrustedAppPage()) return error("Trading bridge is available only to the installed app");
        JSONObject credentials = readRecord(exchange);
        if (credentials == null) return error("No encrypted exchange key saved");
        try {
            String method = methodValue == null ? "" : methodValue.toUpperCase(Locale.US);
            if (!(method.equals("GET") || method.equals("POST") || method.equals("DELETE"))) return error("Unsupported HTTP method");
            if (path == null || !path.startsWith("/") || path.contains("..") || path.contains(":") || path.contains("?")) return error("Invalid exchange path");
            boolean testnet = credentials.optBoolean("testnet", true);
            JSONObject params = paramsJson == null || paramsJson.trim().isEmpty() ? new JSONObject() : new JSONObject(paramsJson);
            boolean placingOrder = (exchange.equals(KEY_BINANCE) && method.equals("POST") && path.equals("/api/v3/order"))
                || (exchange.equals(KEY_BYBIT) && method.equals("POST") && path.equals("/v5/order/create"));
            if (placingOrder && !validSpotOrder(exchange, params)) return error("Invalid spot order parameters; order blocked");
            if (placingOrder && !confirmOrder(testnet, exchange, params)) return error("Order cancelled or confirmation timed out");
            if (placingOrder) params.remove("quotePrice");
            if (exchange.equals(KEY_BINANCE)) {
                boolean allowed = (method.equals("GET") && (path.equals("/api/v3/account") || path.equals("/api/v3/openOrders")))
                    || (method.equals("POST") && path.equals("/api/v3/order"))
                    || (method.equals("DELETE") && path.equals("/api/v3/order"));
                if (!allowed) return error("This Binance spot endpoint is not enabled");
                return binanceRequest(credentials, testnet, method, path, params);
            }
            boolean allowed = (method.equals("GET") && (path.equals("/v5/account/wallet-balance") || path.equals("/v5/order/realtime")))
                || (method.equals("POST") && (path.equals("/v5/order/create") || path.equals("/v5/order/cancel")));
            if (!allowed) return error("This Bybit spot endpoint is not enabled");
            if (path.startsWith("/v5/order/") && !"spot".equalsIgnoreCase(params.optString("category", "spot"))) return error("Only Bybit spot orders are enabled");
            if (path.equals("/v5/order/realtime") && !"spot".equalsIgnoreCase(params.optString("category", ""))) return error("Only Bybit spot orders are enabled");
            return bybitRequest(credentials, testnet, method, path, params);
        } catch (Exception ignored) { return error("Exchange request failed; verify connection and key permissions"); }
    }

    private String binanceRequest(JSONObject credentials, boolean testnet, String method, String path, JSONObject params) throws Exception {
        TreeMap<String, String> query = new TreeMap<>();
        Iterator<String> it = params.keys();
        while (it.hasNext()) {
            String name = it.next();
            Object value = params.opt(name);
            if (value == null || value == JSONObject.NULL) continue;
            query.put(name, String.valueOf(value));
        }
        query.put("recvWindow", RECV_WINDOW);
        query.put("timestamp", String.valueOf(System.currentTimeMillis()));
        String unsigned = encodeParams(query);
        String signature = hmacHex(credentials.getString("secret"), unsigned);
        String signed = unsigned + "&signature=" + urlEncode(signature);
        String base = testnet ? "https://testnet.binance.vision" : "https://api.binance.com";
        URL url = new URL(base + path + ((method.equals("GET") || method.equals("DELETE")) ? "?" + signed : ""));
        return exchangeRequest(url, method, "POST".equals(method) ? signed : null,
            Collections.singletonMap("X-MBX-APIKEY", credentials.getString("apiKey")), "application/x-www-form-urlencoded; charset=utf-8");
    }

    private String bybitRequest(JSONObject credentials, boolean testnet, String method, String path, JSONObject params) throws Exception {
        TreeMap<String, String> query = new TreeMap<>();
        Iterator<String> it = params.keys();
        while (it.hasNext()) {
            String name = it.next();
            Object value = params.opt(name);
            if (value == null || value == JSONObject.NULL) continue;
            query.put(name, String.valueOf(value));
        }
        String queryString = encodeParams(query);
        String body = method.equals("POST") ? canonicalJson(params) : "";
        String timestamp = String.valueOf(System.currentTimeMillis());
        String key = credentials.getString("apiKey");
        String secret = credentials.getString("secret");
        String payload = method.equals("GET") ? queryString : body;
        String signature = hmacHex(secret, timestamp + key + RECV_WINDOW + payload);
        TreeMap<String, String> headers = new TreeMap<>();
        headers.put("X-BAPI-API-KEY", key);
        headers.put("X-BAPI-SIGN", signature);
        headers.put("X-BAPI-SIGN-TYPE", "2");
        headers.put("X-BAPI-TIMESTAMP", timestamp);
        headers.put("X-BAPI-RECV-WINDOW", RECV_WINDOW);
        String base = testnet ? "https://api-testnet.bybit.com" : "https://api.bybit.com";
        URL url = new URL(base + path + (method.equals("GET") && !queryString.isEmpty() ? "?" + queryString : ""));
        return exchangeRequest(url, method, method.equals("POST") ? body : null, headers, "application/json; charset=utf-8");
    }

    private String publicRequest(String method, String address, String body, String headersJson) {
        try {
            URL url = new URL(address);
            if (!"https".equalsIgnoreCase(url.getProtocol()) || !isAllowedHost(url.getHost(), method.equals("GET"))) return error("Network host is not allowlisted");
            JSONObject headerObject = headersJson == null || headersJson.trim().isEmpty() ? new JSONObject() : new JSONObject(headersJson);
            TreeMap<String, String> headers = new TreeMap<>(String.CASE_INSENSITIVE_ORDER);
            Iterator<String> names = headerObject.keys();
            while (names.hasNext()) {
                String name = names.next();
                if (name.equalsIgnoreCase("host") || name.equalsIgnoreCase("content-length") || name.equalsIgnoreCase("connection")) continue;
                headers.put(name, headerObject.optString(name, ""));
            }
            return exchangeRequest(url, method, method.equals("POST") ? body : null, headers,
                headers.getOrDefault("Content-Type", "application/json; charset=utf-8"));
        } catch (Exception e) { return error(safeMessage(e)); }
    }

    private boolean isAllowedHost(String host, boolean marketDataRequest) {
        String h = host == null ? "" : host.toLowerCase(Locale.US);
        boolean exchangeHost = h.equals("api.binance.com") || h.equals("testnet.binance.vision") || h.equals("api.bybit.com")
            || h.equals("api-testnet.bybit.com") || h.equals("www.okx.com");
        boolean aiHost = h.equals("openrouter.ai") || h.equals("api.openai.com") || h.equals("api.arena.ai") || h.equals("api-inference.huggingface.co")
            || h.equals("router.huggingface.co");
        return exchangeHost || (!marketDataRequest && aiHost);
    }

    private String exchangeRequest(URL url, String method, String body, java.util.Map<String, String> headers, String contentType) throws Exception {
        if (!"https".equalsIgnoreCase(url.getProtocol())) return error("HTTPS is required");
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
        connection.setReadTimeout(READ_TIMEOUT_MS);
        connection.setRequestMethod(method);
        connection.setRequestProperty("Accept", "application/json");
        if (headers != null) for (java.util.Map.Entry<String, String> entry : headers.entrySet()) connection.setRequestProperty(entry.getKey(), entry.getValue());
        if (body != null) {
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", contentType);
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream output = connection.getOutputStream()) { output.write(bytes); }
        }
        int code = connection.getResponseCode();
        InputStream input = code >= 200 && code < 400 ? connection.getInputStream() : connection.getErrorStream();
        String response = input == null ? "{}" : readLimited(input, 1_500_000);
        connection.disconnect();
        if (code < 200 || code >= 300) return error("HTTP " + code + ": " + response.substring(0, Math.min(response.length(), 500)));
        return response;
    }

    private String readLimited(InputStream stream, int maxBytes) throws Exception {
        try (InputStream input = stream; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192]; int total = 0, count;
            while ((count = input.read(buffer)) != -1) {
                total += count;
                if (total > maxBytes) throw new IllegalArgumentException("Response too large");
                output.write(buffer, 0, count);
            }
            return output.toString("UTF-8");
        }
    }

    private String jsonValueString(Object value) throws Exception {
        String wrapped = new JSONObject().put("value", value).toString();
        int colon = wrapped.indexOf(':');
        if (colon < 0 || wrapped.length() < colon + 2 || wrapped.charAt(wrapped.length() - 1) != '}') throw new IllegalArgumentException("Cannot encode JSON value");
        return wrapped.substring(colon + 1, wrapped.length() - 1);
    }

    private String canonicalJson(JSONObject object) throws Exception {
        List<String> keys = new ArrayList<>();
        Iterator<String> it = object.keys();
        while (it.hasNext()) keys.add(it.next());
        Collections.sort(keys);
        StringBuilder out = new StringBuilder("{");
        boolean first = true;
        for (String key : keys) {
            if (!first) out.append(',');
            first = false;
            out.append(JSONObject.quote(key)).append(':').append(jsonValueString(object.get(key)));
        }
        return out.append('}').toString();
    }

    private String encodeParams(TreeMap<String, String> params) throws Exception {
        StringBuilder out = new StringBuilder();
        for (java.util.Map.Entry<String, String> item : params.entrySet()) {
            if (out.length() > 0) out.append('&');
            out.append(urlEncode(item.getKey())).append('=').append(urlEncode(item.getValue()));
        }
        return out.toString();
    }

    private String urlEncode(String value) throws Exception {
        return URLEncoder.encode(value, "UTF-8").replace("+", "%20").replace("%7E", "~");
    }

    private String hmacHex(String secret, String message) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        byte[] bytes = mac.doFinal(message.getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) hex.append(String.format(Locale.US, "%02x", b & 0xff));
        return hex.toString();
    }

    private String safeMessage(Exception e) {
        String message = e.getMessage();
        if (message == null || message.trim().isEmpty()) return "Exchange request failed";
        // Never leak signed URLs, request bodies, API secrets, or response headers to the UI.
        return message.length() > 240 ? message.substring(0, 240) : message;
    }

    private String error(String message) {
        try { return new JSONObject().put("error", true).put("msg", message == null ? "Request failed" : message).toString(); }
        catch (Exception ignored) { return "{\"error\":true,\"msg\":\"Request failed\"}"; }
    }
}
