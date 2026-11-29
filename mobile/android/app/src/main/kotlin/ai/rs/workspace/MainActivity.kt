package ai.rs.workspace

import android.content.Intent
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var channel: MethodChannel? = null
    private fun origin(intent: Intent?): String? = intent?.data?.takeIf {
        it.scheme == "rsai" && it.host == "connect"
    }?.getQueryParameter("origin")

    override fun configureFlutterEngine(engine: FlutterEngine) {
        super.configureFlutterEngine(engine)
        channel = MethodChannel(engine.dartExecutor.binaryMessenger, "ai.rs.workspace/link")
        channel?.setMethodCallHandler { call, result ->
            if (call.method == "initialOrigin") result.success(origin(intent)) else result.notImplemented()
        }
    }
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        origin(intent)?.let { channel?.invokeMethod("connect", it) }
    }
}
