package com.aitrader.app.data

import android.content.Context
import android.net.Uri
import com.aitrader.app.BuildConfig
import com.aitrader.app.security.SecurityGuard
import okhttp3.CertificatePinner
import okhttp3.OkHttpClient
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming
import java.util.concurrent.TimeUnit

/**
 * Retrofit interface talking ONLY to our FastAPI backend over HTTPS.
 * The Android APK NEVER talks to Binance directly and NEVER stores Binance keys.
 */
interface TraderBackendApi {
    @POST("/api/v1/auth/login")
    suspend fun login(@Body req: LoginRequest): Response<TokenResponse>

    @POST("/api/v1/auth/refresh")
    suspend fun refresh(@Body req: Map<String, String>): Response<TokenResponse>

    @GET("/api/v1/dashboard")
    suspend fun dashboard(): Response<DashboardSnapshotDto>

    @POST("/api/v1/auto-trading/start")
    suspend fun startAutoTrading(@Body body: Map<String, Any?> = emptyMap()): Response<Map<String, Any>>

    @POST("/api/v1/auto-trading/stop")
    suspend fun stopAutoTrading(): Response<Map<String, Any>>

    @POST("/api/v1/mode")
    suspend fun switchMode(@Body body: Map<String, Any?>): Response<Map<String, Any>>

    @GET("/api/v1/approvals")
    suspend fun approvals(): Response<Map<String, Any>>

    @POST("/api/v1/approvals/{id}/approve")
    suspend fun approveSignal(@Path("id") approvalId: String): Response<Map<String, Any>>

    @POST("/api/v1/approvals/{id}/reject")
    suspend fun rejectSignal(
        @Path("id") approvalId: String,
        @Body body: Map<String, String>
    ): Response<Map<String, Any>>

    @GET("/api/v1/trades")
    suspend fun trades(): Response<Map<String, Any>>

    @POST("/api/v1/trades/export")
    suspend fun exportTrades(@Query("fmt") fmt: String = "csv"): Response<Map<String, Any>>

    @GET("/api/v1/reports/weekly")
    suspend fun weeklyReport(@Query("period_days") days: Int = 7): Response<Map<String, Any>>

    @GET("/api/v1/agents")
    suspend fun agents(): Response<Map<String, Any>>

    @POST("/api/v1/agents/{name}/override")
    suspend fun overrideAgent(
        @Path("name") name: String,
        @Body body: Map<String, Any?>
    ): Response<Map<String, Any>>

    @GET("/api/v1/ml/status")
    suspend fun mlStatus(): Response<Map<String, Any>>

    @POST("/api/v1/ml/train")
    suspend fun trainMl(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @POST("/api/v1/ml/promote")
    suspend fun promoteMl(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @POST("/api/v1/ml/rollback")
    suspend fun rollbackMl(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @GET("/api/v1/news")
    suspend fun newsOverview(): Response<Map<String, Any>>

    @POST("/api/v1/news/poll")
    suspend fun pollNews(): Response<Map<String, Any>>

    @GET("/api/v1/market")
    suspend fun market(): Response<Map<String, Any>>

    @GET("/api/v1/config")
    suspend fun config(): Response<Map<String, Any>>

    @POST("/api/v1/config")
    suspend fun updateConfig(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @POST("/api/v1/config/rollback")
    suspend fun rollbackConfig(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @POST("/api/v1/backtest/run")
    suspend fun runBacktest(@Body body: Map<String, Any>): Response<Map<String, Any>>

    @GET("/api/v1/logs")
    suspend fun logs(): Response<Map<String, Any>>

    @POST("/api/v1/emergency/cancel-all")
    suspend fun emergencyCancelAll(@Body req: EmergencyActionRequest): Response<Map<String, Any>>

    @POST("/api/v1/emergency/flatten-all")
    suspend fun emergencyFlattenAll(@Body req: EmergencyActionRequest): Response<Map<String, Any>>

    @POST("/api/v1/emergency/kill-switch")
    suspend fun emergencyKillSwitch(@Body req: EmergencyActionRequest): Response<Map<String, Any>>

    @POST("/api/v1/emergency/rearm")
    suspend fun emergencyRearm(@Body req: EmergencyActionRequest): Response<Map<String, Any>>

    @GET("/api/v1/apk/latest")
    suspend fun latestApk(): Response<ApkManifestDto>

    @Streaming
    @GET("/api/v1/apk/download/{filename}")
    suspend fun downloadApk(@Path("filename") filename: String): Response<ResponseBody>
}

object ApiClient {

    fun buildOkHttpClient(context: Context): OkHttpClient {
        val host = Uri.parse(BuildConfig.API_BASE_URL).host ?: "trader.yourdomain.com"
        val builder = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(25, TimeUnit.SECONDS)
            .pingInterval(15, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val token = SecurityGuard.getAccessToken(context)
                val reqBuilder = chain.request().newBuilder()
                if (!token.isNullOrBlank()) {
                    reqBuilder.addHeader("Authorization", "Bearer $token")
                }
                chain.proceed(reqBuilder.build())
            }

        // Apply TLS SPKI certificate pinning when configured for production domain
        if (!BuildConfig.CERT_PIN_SHA256.contains("REPLACE_WITH")) {
            val pinner = CertificatePinner.Builder()
                .add(host, BuildConfig.CERT_PIN_SHA256)
                .build()
            builder.certificatePinner(pinner)
        }
        return builder.build()
    }

    fun create(context: Context): TraderBackendApi {
        val retrofit = Retrofit.Builder()
            .baseUrl(BuildConfig.API_BASE_URL)
            .client(buildOkHttpClient(context))
            .addConverterFactory(GsonConverterFactory.create())
            .build()
        return retrofit.create(TraderBackendApi::class.java)
    }
}
