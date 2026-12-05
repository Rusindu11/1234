package com.aitrader.app.i18n

import android.content.Context
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import com.aitrader.app.security.SecurityGuard
import java.text.NumberFormat
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

/** Sinhala (si) / English (en) locale toggle + locale-aware number, currency, and date formatting. */
object LocaleManager {

    fun applyLanguage(context: Context, langTag: String) {
        val normalized = if (langTag == "si") "si" else "en"
        SecurityGuard.saveLanguage(context, normalized)
        val locales = LocaleListCompat.forLanguageTags(normalized)
        AppCompatDelegate.setApplicationLocales(locales)
    }

    fun currentLocale(context: Context): Locale {
        val tag = SecurityGuard.getLanguage(context)
        return if (tag == "si") Locale("si", "LK") else Locale.US
    }

    fun formatUsdt(context: Context, amount: Double): String {
        val nf = NumberFormat.getNumberInstance(currentLocale(context)).apply {
            minimumFractionDigits = 2
            maximumFractionDigits = 2
        }
        return "${nf.format(amount)} USDT"
    }

    fun formatPercent(context: Context, ratio: Double): String {
        val nf = NumberFormat.getPercentInstance(currentLocale(context)).apply {
            minimumFractionDigits = 1
            maximumFractionDigits = 2
        }
        return nf.format(ratio)
    }

    fun formatIsoTimestamp(context: Context, iso: String): String {
        return try {
            val inst = Instant.parse(iso)
            val fmt = DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT)
                .withLocale(currentLocale(context))
                .withZone(ZoneId.systemDefault())
            fmt.format(inst)
        } catch (_: Exception) {
            iso
        }
    }
}
