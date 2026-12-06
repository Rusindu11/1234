package com.cryptoai.pro

import android.content.Context
import android.speech.tts.TextToSpeech
import java.util.Locale

/**
 * Shared TextToSpeech engine. Initialised lazily; if the engine is missing or
 * not ready yet, speak() drops the utterance instead of crashing the page.
 */
object Speaker {

    @Volatile private var tts: TextToSpeech? = null
    @Volatile private var ready = false

    fun init(ctx: Context) {
        if (tts != null) return
        synchronized(this) {
            if (tts != null) return
            try {
                TextToSpeech(ctx.applicationContext) { status ->
                    if (status == TextToSpeech.SUCCESS) {
                        tts?.apply {
                            language = Locale.getDefault()
                            setSpeechRate(1.0f)
                        }
                        ready = true
                    }
                }.also { tts = it }
            } catch (e: Exception) {
                android.util.Log.e("CryptoAISpeaker", "TTS unavailable", e)
            }
        }
    }

    fun speak(text: String) {
        val engine = tts ?: return
        if (!ready || text.isBlank()) return
        try {
            engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "cryptoai_${System.nanoTime()}")
        } catch (_: Exception) {
            /* speech is best-effort */
        }
    }
}
