package com.aitrader.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

val ObsidianBg = Color(0xFF060913)
val CardSlate = Color(0xFF0F172A)
val CardBorder = Color(0xFF1E293B)
val EmeraldAccent = Color(0xFF10B981)
val EmeraldSoft = Color(0x2610B981)
val RoseAccent = Color(0xFFF43F5E)
val RoseSoft = Color(0x26F43F5E)
val AmberAccent = Color(0xFFF59E0B)
val SkyAccent = Color(0xFF38BDF8)
val MutedSlate = Color(0xFF94A3B8)

private val TradingDarkColors = darkColorScheme(
    primary = EmeraldAccent,
    secondary = SkyAccent,
    error = RoseAccent,
    background = ObsidianBg,
    surface = CardSlate,
    surfaceVariant = Color(0xFF162033),
    onPrimary = Color(0xFF022C22),
    onBackground = Color(0xFFF8FAFC),
    onSurface = Color(0xFFF1F5F9),
    onSurfaceVariant = MutedSlate
)

/** Uses system SansSerif fallback chain which renders Android Noto Sans Sinhala glyphs natively without clipping. */
private val TraderTypography = Typography().let { base ->
    base.copy(
        headlineMedium = base.headlineMedium.copy(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.ExtraBold, fontSize = 32.sp),
        headlineSmall = base.headlineSmall.copy(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Bold),
        titleMedium = base.titleMedium.copy(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold),
        bodyMedium = base.bodyMedium.copy(fontFamily = FontFamily.SansSerif),
        labelLarge = base.labelLarge.copy(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Bold)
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
