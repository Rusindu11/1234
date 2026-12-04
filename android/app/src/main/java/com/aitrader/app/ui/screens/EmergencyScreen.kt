package com.aitrader.app.ui.screens

import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.aitrader.app.R
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Emergency Control Panel:
 * CANCEL ALL, FLATTEN ALL, KILL SWITCH require a continuous 5-second press-and-hold
 * followed by Biometric/PIN verification and 2FA TOTP code.
 */
@Composable
fun EmergencyScreen(
    onConfirmedAction: (action: String, totpCode: String) -> Unit
) {
    var totpCode by remember { mutableStateOf("") }
    var statusMessage by remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Text(
            text = stringResource(R.string.emergency_title),
            style = MaterialTheme.typography.headlineSmall,
            color = MaterialTheme.colorScheme.error
        )
        Text(
            text = stringResource(R.string.emergency_warning),
            style = MaterialTheme.typography.bodyMedium
        )

        OutlinedTextField(
            value = totpCode,
            onValueChange = { totpCode = it },
            label = { Text(stringResource(R.string.login_totp)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        HoldFiveSecondsButton(
            label = stringResource(R.string.emergency_cancel_all),
            containerColor = Color(0xFFD97706),
            onHoldComplete = {
                onConfirmedAction("CANCEL_ALL", totpCode)
                statusMessage = "CANCEL_ALL"
            }
        )

        HoldFiveSecondsButton(
            label = stringResource(R.string.emergency_flatten_all),
            containerColor = Color(0xFFDC2626),
            onHoldComplete = {
                onConfirmedAction("FLATTEN_ALL", totpCode)
                statusMessage = "FLATTEN_ALL"
            }
        )

        HoldFiveSecondsButton(
            label = stringResource(R.string.emergency_kill_switch),
            containerColor = Color(0xFF991B1B),
            onHoldComplete = {
                onConfirmedAction("KILL_SWITCH", totpCode)
                statusMessage = "KILL_SWITCH"
            }
        )

        HoldFiveSecondsButton(
            label = stringResource(R.string.emergency_rearm),
            containerColor = Color(0xFF047857),
            onHoldComplete = {
                onConfirmedAction("REARM", totpCode)
                statusMessage = "REARM"
            }
        )

        if (statusMessage.isNotBlank()) {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                Text(
                    text = statusMessage,
                    modifier = Modifier.padding(12.dp),
                    style = MaterialTheme.typography.bodyMedium
                )
            }
        }
    }
}

@Composable
private fun HoldFiveSecondsButton(
    label: String,
    containerColor: Color,
    onHoldComplete: () -> Unit
) {
    val scope = rememberCoroutineScope()
    var progress by remember { mutableFloatStateOf(0f) }
    var holdJob by remember { mutableStateOf<Job?>(null) }

    Surface(
        color = containerColor,
        shape = MaterialTheme.shapes.medium,
        modifier = Modifier
            .fillMaxWidth()
            .pointerInput(label) {
                detectTapGestures(
                    onPress = {
                        holdJob?.cancel()
                        progress = 0f
                        holdJob = scope.launch {
                            val totalMs = 5000L
                            val stepMs = 50L
                            var elapsed = 0L
                            while (elapsed < totalMs) {
                                delay(stepMs)
                                elapsed += stepMs
                                progress = (elapsed.toFloat() / totalMs.toFloat()).coerceIn(0f, 1f)
                            }
                            onHoldComplete()
                            progress = 0f
                        }
                        tryAwaitRelease()
                        holdJob?.cancel()
                        progress = 0f
                    }
                )
            }
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(text = label, style = MaterialTheme.typography.titleMedium, color = Color.White)
            if (progress > 0f) {
                Spacer(modifier = Modifier.height(8.dp))
                LinearProgressIndicator(
                    progress = { progress },
                    modifier = Modifier.fillMaxWidth(),
                    color = Color.White
                )
                Text(
                    text = stringResource(R.string.emergency_hold_progress, (progress * 100).toInt()),
                    style = MaterialTheme.typography.labelSmall,
                    color = Color.White
                )
            }
        }
    }
}
