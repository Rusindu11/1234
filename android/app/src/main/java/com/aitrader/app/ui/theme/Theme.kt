package com.aitrader.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily

private val TradingDarkColors = darkColorScheme(
    primary = Color(0xFF00C896),
    secondary = Color(0xFF38BDF8),
    error = Color(0xFFEF4444),
    background = Color(0xFF0B1120),
    surface = Color(0xFF111827),
    onPrimary = Color(0xFF052E16),
    onBackground = Color(0xFFF8FAFC),
    onSurface = Color(0xFFE2E8F0)
)

/** Uses system SansSerif fallback chain which renders Android Noto Sans Sinhala glyphs natively without clipping. */
private val TraderTypography = Typography().let { base ->
    base.copy(
        headlineSmall = base.headlineSmall.copy(fontFamily = FontFamily.SansSerif),
        titleMedium = base.titleMedium.copy(fontFamily = FontFamily.SansSerif),
        bodyMedium = base.bodyMedium.copy(fontFamily = FontFamily.SansSerif),
        labelLarge = base.labelLarge.copy(fontFamily = FontFamily.SansSerif)
    )
}

@Composable
fun TraderTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = TradingDarkColors,
        typography = TraderTypography,
        content = content
    )
}
