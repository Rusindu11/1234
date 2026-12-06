package com.cryptoai.pro

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.webkit.WebViewAssetLoader
import androidx.webkit.WebViewAssetLoader.AssetsPathHandler

/**
 * Single-screen host for the CryptoAI PRO web app.
 *
 * The HTML/CSS/JS bundle lives in assets/ and is served over the secure local
 * origin https://appassets.androidplatform.net/ (via WebViewAssetLoader) so
 * DOM storage, fetch/CORS and WebSockets all behave like a real HTTPS site.
 * The Kotlin bridge is exposed as window.AndroidBridge.
 */
class MainActivity : Activity() {

    private lateinit var webView: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        window.statusBarColor = Color.parseColor("#0a0e17")
        window.navigationBarColor = Color.parseColor("#0a0e17")

        val loader = WebViewAssetLoader.Builder()
            .setDomain("appassets.androidplatform.net")
            .addPathHandler("/", AssetsPathHandler(this))
            .build()

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0a0e17"))
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true          // localStorage persistence
                databaseEnabled = true
                loadWithOverviewMode = true
                useWideViewPort = true
                textZoom = 100
                cacheMode = WebSettings.LOAD_DEFAULT
                mediaPlaybackRequiresUserGesture = true
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                allowFileAccess = false
                allowContentAccess = false
                setSupportZoom(false)
                builtInZoomControls = false
                userAgentString = (userAgentString ?: "CryptoAI-PRO/1.0") + " CryptoAI-PRO/1.0"
            }
            addJavascriptInterface(AndroidBridge(this@MainActivity, applicationContext), "AndroidBridge")
            webViewClient = CryptoWebViewClient(loader)
            webChromeClient = android.webkit.WebChromeClient()
        }
        setContentView(webView)

        requestNotificationPermission()

        if (savedInstanceState == null) {
            webView.loadUrl("https://appassets.androidplatform.net/index.html")
        }
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
    }

    override fun onPause() {
        super.onPause()
        webView.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    override fun onDestroy() {
        webView.removeJavascriptInterface("AndroidBridge")
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT < 33) return
        val granted = ContextCompat.checkSelfPermission(
            this, android.Manifest.permission.POST_NOTIFICATIONS
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            ActivityCompat.requestPermissions(
                this, arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFICATIONS
            )
        }
    }

    private fun loadErrorPage(failingUrl: String?) {
        val safeUrl = (failingUrl ?: "").take(200)
        val html = """
            <!DOCTYPE html><html><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <style>
              body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
                   background:#0a0e17;color:#f0b90b;font-family:system-ui,sans-serif;text-align:center;padding:24px}
              h1{font-size:20px;margin:0 0 8px}
              p{color:#8b93a7;font-size:13px;max-width:320px;word-break:break-all}
              button{margin-top:18px;background:#f0b90b;border:0;border-radius:10px;padding:12px 28px;
                     font-weight:700;font-size:15px;color:#0a0e17}
            </style></head><body>
              <h1>CryptoAI PRO</h1>
              <p>Could not open $safeUrl</p>
              <button onclick="location.href='https://appassets.androidplatform.net/index.html'">Retry</button>
            </body></html>
        """.trimIndent()
        webView.loadDataWithBaseURL(
            "https://appassets.androidplatform.net/", html, "text/html", "utf-8", null
        )
    }

    private inner class CryptoWebViewClient(private val loader: WebViewAssetLoader) : WebViewClient() {

        override fun shouldInterceptRequest(
            view: WebView,
            request: WebResourceRequest
        ): android.webkit.WebResourceResponse? = loader.shouldInterceptRequest(request.url)

        @Suppress("DEPRECATION")
        override fun shouldInterceptRequest(
            view: WebView?,
            url: String?
        ): android.webkit.WebResourceResponse? = url?.let { loader.shouldInterceptRequest(Uri.parse(it)) }

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val host = request.url?.host ?: return false
            // Stay inside the app; open everything else in the browser.
            if (host == "appassets.androidplatform.net") return false
            return try {
                startActivity(Intent(Intent.ACTION_VIEW, request.url))
                true
            } catch (e: Exception) {
                true
            }
        }

        override fun onReceivedError(
            view: WebView,
            request: WebResourceRequest,
            error: WebResourceError
        ) {
            // Only the main frame deserves the error page.
            if (request.isForMainFrame) {
                loadErrorPage(request.url?.toString())
            }
        }

        @Suppress("DEPRECATION")
        override fun onReceivedError(view: WebView?, errorCode: Int, description: String?, failingUrl: String?) {
            loadErrorPage(failingUrl)
        }
    }

    companion object {
        private const val REQ_NOTIFICATIONS = 7001
    }
}
