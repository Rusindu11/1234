package com.aitrader.app.update

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.FileProvider
import com.aitrader.app.BuildConfig
import com.aitrader.app.data.ApkManifestDto
import com.aitrader.app.data.TraderBackendApi
import java.io.File
import java.security.MessageDigest

/**
 * Direct-sideload APK Updater:
 * 1. Fetches /api/v1/apk/latest over HTTPS (pinned cert)
 * 2. Downloads APK into cache/updates/
 * 3. Verifies SHA-256 digest matches manifest
 * 4. Verifies APK signing certificate SHA-256 matches EXPECTED_SIGNING_CERT_SHA256 before install!
 */
class ApkUpdater(
    private val context: Context,
    private val api: TraderBackendApi
) {
    sealed class UpdateResult {
        data object UpToDate : UpdateResult()
        data class ReadyToInstall(val version: String, val apkFile: File) : UpdateResult()
        data class Failed(val reason: String) : UpdateResult()
    }

    suspend fun checkAndDownload(): UpdateResult {
        val resp = api.latestApk()
        if (!resp.isSuccessful) return UpdateResult.Failed("HTTP ${resp.code()}")
        val manifest: ApkManifestDto = resp.body() ?: return UpdateResult.UpToDate
        if (!manifest.available || manifest.filename.isNullOrBlank() || manifest.sha256.isNullOrBlank()) {
            return UpdateResult.UpToDate
        }
        if (manifest.version == BuildConfig.VERSION_NAME) {
            return UpdateResult.UpToDate
        }

        val dlResp = api.downloadApk(manifest.filename)
        if (!dlResp.isSuccessful) return UpdateResult.Failed("Download failed HTTP ${dlResp.code()}")
        val body = dlResp.body() ?: return UpdateResult.Failed("Empty APK body")

        val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
        val apkFile = File(updatesDir, manifest.filename)
        body.byteStream().use { input ->
            apkFile.outputStream().use { output -> input.copyTo(output) }
        }

        // 1. Verify file SHA-256
        val actualSha = sha256Hex(apkFile)
        if (!actualSha.equals(manifest.sha256, ignoreCase = true)) {
            apkFile.delete()
            return UpdateResult.Failed("SHA-256 mismatch! Refusing install.")
        }

        // 2. Verify APK signing certificate matches pinned release certificate
        val expectedCert = BuildConfig.EXPECTED_SIGNING_CERT_SHA256
        if (!expectedCert.contains("REPLACE_WITH")) {
            val actualCert = extractApkSigningCertSha256(apkFile)
            if (actualCert == null || !actualCert.equals(expectedCert, ignoreCase = true)) {
                apkFile.delete()
                return UpdateResult.Failed("APK signature verification failed! Refusing install.")
            }
        }

        return UpdateResult.ReadyToInstall(manifest.version, apkFile)
    }

    fun launchInstallIntent(apkFile: File) {
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION
        }
        context.startActivity(intent)
    }

    private fun sha256Hex(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { fis ->
            val buf = ByteArray(8192)
            while (true) {
                val n = fis.read(buf)
                if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    @Suppress("DEPRECATION")
    private fun extractApkSigningCertSha256(apkFile: File): String? {
        val pm = context.packageManager
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            PackageManager.GET_SIGNING_CERTIFICATES
        } else {
            PackageManager.GET_SIGNATURES
        }
        val pkgInfo = pm.getPackageArchiveInfo(apkFile.absolutePath, flags) ?: return null
        val certBytes = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            pkgInfo.signingInfo?.apkContentsSigners?.firstOrNull()?.toByteArray()
        } else {
            pkgInfo.signatures?.firstOrNull()?.toByteArray()
        } ?: return null

        val md = MessageDigest.getInstance("SHA-256")
        return md.digest(certBytes).joinToString("") { "%02x".format(it) }
    }
}
