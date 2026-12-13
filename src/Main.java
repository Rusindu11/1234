package lk.pulse.spot;

import android.app.*;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.util.UUID;
import java.util.concurrent.*;
import org.json.*;

public class Main extends Activity {

  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private WebView web;
  private String key, secret;
  private boolean active, busy;
  private AlertDialog dialog;
  private long close;
  private double price;
  private SharedPreferences prefs;

  @Override
  public void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    getWindow().setStatusBarColor(0xff101315);
    prefs = getSharedPreferences("orders", MODE_PRIVATE);
    web = new WebView(this);
    setContentView(web);
    web.setWebChromeClient(new WebChromeClient());
    WebSettings s = web.getSettings();
    s.setJavaScriptEnabled(true);
    s.setDomStorageEnabled(true);
    s.setAllowFileAccess(false);
    s.setAllowContentAccess(false);
    web.setWebViewClient(
      new WebViewClient() {
        @Override
        public boolean shouldOverrideUrlLoading(
          WebView w,
          WebResourceRequest r
        ) {
          return true;
        }

        @Override
        public WebResourceResponse shouldInterceptRequest(
          WebView w,
          WebResourceRequest r
        ) {
          String root = "https://app.invalid/",
            url = r.getUrl().toString();
          if (url.startsWith(root)) {
            String name = url.substring(root.length());
            if (
              name.matches("index\\.html|style\\.css|app\\.js|model\\.js")
            ) try {
              String type = name.endsWith("js")
                ? "application/javascript"
                : name.endsWith("css")
                  ? "text/css"
                  : "text/html";
              return new WebResourceResponse(
                type,
                "UTF-8",
                getAssets().open(name)
              );
            } catch (Exception ignored) {}
          }
          return new WebResourceResponse("text/plain", "UTF-8", null);
        }
      }
    );
    web.addJavascriptInterface(new Bridge(), "Spot");
    web.loadUrl("https://app.invalid/index.html");
  }

  @Override
  protected void onResume() {
    super.onResume();
    active = true;
    web.onResume();
  }

  @Override
  protected void onPause() {
    active = false;
    web.onPause();
    super.onPause();
  }

  @Override
  protected void onStop() {
    if (dialog != null) dialog.dismiss();
    disconnect();
    super.onStop();
  }

  @Override
  protected void onDestroy() {
    worker.shutdownNow();
    web.destroy();
    super.onDestroy();
  }

  private void disconnect() {
    key = null;
    secret = null;
    web.evaluateJavascript(
      "window.sessionChanged && sessionChanged(false)",
      null
    );
  }

  private void message(String title, String body) {
    if (active) dialog = new AlertDialog.Builder(this)
      .setTitle(title)
      .setMessage(body)
      .setPositiveButton("OK", null)
      .show();
  }

  private EditText field(String hint) {
    EditText e = new EditText(this);
    e.setHint(hint);
    e.setSingleLine();
    e.setSaveEnabled(false);
    e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
    e.setInputType(
      InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD
    );
    return e;
  }

  private void connect() {
    LinearLayout box = new LinearLayout(this);
    box.setOrientation(LinearLayout.VERTICAL);
    box.setPadding(48, 12, 48, 12);
    EditText a = field("HMAC API key"),
      b = field("API secret");
    box.addView(a);
    box.addView(b);
    dialog = new AlertDialog.Builder(this)
      .setTitle("Binance · Live mode")
      .setMessage(
        "Real funds at risk. Do not enable withdrawals. Keys are cleared when the app goes into the background. Credentials are checked only when reviewing an order."
      )
      .setView(box)
      .setNegativeButton("Cancel", null)
      .setPositiveButton("Enable live", (d, i) -> {
        String k = a.getText().toString().trim(),
          v = b.getText().toString().trim();
        if (
          !k.matches("[a-zA-Z0-9]{32,128}") || !v.matches("[a-zA-Z0-9]{32,128}")
        ) {
          message("Invalid format", "Use a Binance HMAC key and secret.");
          return;
        }
        key = k;
        secret = v;
        web.evaluateJavascript("sessionChanged(true)", null);
      })
      .create();
    dialog.setOnDismissListener(d -> {
      a.setText("");
      b.setText("");
    });
    dialog.show();
  }

  public final class Bridge {

    @JavascriptInterface
    public void session(boolean on) {
      runOnUiThread(() -> {
        if (!on) disconnect();
        else if (active && !busy) connect();
      });
    }

    @JavascriptInterface
    public void refresh() {
      worker.execute(() -> {
        try {
          JSONArray rows = new JSONArray(Binance.candles()),
            clean = new JSONArray();
          for (int i = 0; i < rows.length(); i++) {
            JSONArray row = rows.getJSONArray(i);
            long end = row.getLong(6);
            if (end < System.currentTimeMillis()) clean.put(
              new JSONArray().put(4, row.getDouble(4)).put(6, end)
            );
          }
          JSONArray last = clean.getJSONArray(clean.length() - 1);
          long time = last.getLong(6);
          double value = last.getDouble(4);
          runOnUiThread(() -> {
            if (!isDestroyed()) {
              close = time;
              price = value;
              web.evaluateJavascript("candles(" + clean + ")", null);
            }
          });
        } catch (Exception ex) {
          runOnUiThread(() -> {
            if (!isDestroyed()) {
              close = 0;
              web.evaluateJavascript("candles(null)", null);
            }
          });
        }
      });
    }

    @JavascriptInterface
    public void review(String side, long stamp) {
      runOnUiThread(() -> {
        if (
          !active ||
          busy ||
          key == null ||
          !("BUY".equals(side) || "SELL".equals(side))
        ) return;
        if (prefs.contains("pending")) {
          dialog = new AlertDialog.Builder(Main.this)
            .setTitle("Verify previous order")
            .setMessage(
              "Check Binance order history before continuing. Client ID: " +
                prefs.getString("pending", "")
            )
            .setPositiveButton("I checked Binance", (d, i) ->
              prefs.edit().remove("pending").apply()
            )
            .setNegativeButton("Cancel", null)
            .show();
          return;
        }
        if (!valid(stamp)) {
          message(
            "Order locked",
            "Refresh data or wait for the next closed candle. One live attempt per candle."
          );
          return;
        }
        submit(
          true,
          side,
          stamp,
          UUID.randomUUID().toString().replace("-", "")
        );
      });
    }
  }

  private boolean valid(long stamp) {
    long age = System.currentTimeMillis() - stamp;
    return (
      active &&
      key != null &&
      stamp == close &&
      age >= 0 &&
      age < 300000 &&
      stamp > prefs.getLong("last", 0)
    );
  }

  private void submit(boolean test, String side, long stamp, String id) {
    if (!valid(stamp) || busy) return;
    if (
      !test &&
      !prefs.edit().putLong("last", stamp).putString("pending", id).commit()
    ) {
      message("Storage error", "Order not sent.");
      return;
    }
    busy = true;
    String k = key,
      v = secret;
    Toast.makeText(
      this,
      test ? "Checking test order…" : "Sending live order…",
      Toast.LENGTH_SHORT
    ).show();
    worker.execute(() -> {
      try {
        JSONObject response = new JSONObject(
          Binance.order(test, side, id, k, v)
        );
        if (test) runOnUiThread(() -> {
          busy = false;
          if (k != key || !valid(stamp)) return;
          dialog = new AlertDialog.Builder(this)
            .setTitle("REAL MONEY · " + side + " BTC")
            .setMessage(
              "BTC/USDT · MARKET\n" +
                (side.equals("BUY")
                  ? "Spend 10 USDT to buy BTC."
                  : "Sell BTC to receive about 10 USDT.") +
                "\nLast close: " +
                price +
                " USDT\nActual price may differ. Fees apply. This cannot be undone."
            )
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Confirm " + side, (d, i) -> {
              if (valid(stamp) && k == key) submit(false, side, stamp, id);
              else message("Expired", "Order not sent.");
            })
            .show();
        });
        else {
          String result =
            "Order " +
            response.getLong("orderId") +
            " · " +
            response.getString("status") +
            "\nBTC executed: " +
            response.getString("executedQty") +
            "\nVerify final fills and fees in Binance.";
          runOnUiThread(() -> {
            busy = false;
            if (active) {
              prefs.edit().remove("pending").apply();
              message("Binance response", result);
            }
          });
        }
      } catch (Exception ex) {
        runOnUiThread(() -> {
          busy = false;
          message(
            test ? "Validation failed" : "Order status unknown",
            test
              ? "No live order sent. Check key permissions, balance, device clock, network and Binance restrictions."
              : "Do not retry. Check Binance history. Client ID: " + id
          );
        });
      }
    });
  }
}
