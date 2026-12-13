package lk.pulse.spot;

import android.app.*;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

public class Main extends Activity {

  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private WebView web;
  private volatile String key;
  private String secret;
  private volatile boolean active;
  private boolean busy;
  private AlertDialog dialog;
  private final ExecutorService feeds = Executors.newFixedThreadPool(6);
  private final Feed[] slots = new Feed[10];
  private volatile int focused = -1;

  private static final class Feed {

    final String symbol;
    final int token;
    long close, trade;
    double price;

    Feed(String symbol, int token) {
      this.symbol = symbol;
      this.token = token;
    }
  }

  private static JSONObject latest(String symbol) throws Exception {
    JSONObject tick = new JSONArray(Binance.latest(symbol)).getJSONObject(0);
    long age = System.currentTimeMillis() - tick.getLong("T");
    double price = tick.getDouble("p");
    if (
      age < 0 || age >= 15000 || !Double.isFinite(price) || price <= 0
    ) throw new IllegalArgumentException();
    return tick;
  }

  private Map<String, Market> markets = Collections.emptyMap();

  private static class Market {

    final String base, quote, symbol;
    final int precision;
    final boolean allowed;

    Market(JSONObject info) throws Exception {
      base = info.getString("baseAsset");
      quote = info.getString("quoteAsset");
      symbol = info.getString("symbol");
      if (!symbol.equals(base + quote)) throw new IllegalArgumentException();
      Binance.encoded(symbol);
      precision = info.getInt("quoteAssetPrecision");
      allowed =
        info.optBoolean("quoteOrderQtyMarketAllowed") &&
        info.getJSONArray("orderTypes").toString().contains("\"MARKET\"");
    }

    String budget(Map<String, Market> book) throws Exception {
      if (quote.equals("USDT")) return "10";
      Market rate = book.get(quote + "USDT");
      boolean inverse = rate == null;
      if (inverse) rate = book.get("USDT" + quote);
      if (
        rate == null || !(inverse ? rate.quote : rate.base).equals(quote)
      ) throw new IllegalArgumentException();
      return Binance.budget(
        latest(rate.symbol).getString("p"),
        inverse,
        precision
      );
    }
  }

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
              name.matches(
                "index\\.html|style\\.css|app\\.js|monitor\\.js|model\\.js"
              )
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
    for (Feed f : slots) if (f != null) f.trade = 0;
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
    feeds.shutdownNow();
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
    public void prices(long requestId) {
      feeds.execute(() -> {
        JSONArray prices = new JSONArray();
        try {
          JSONArray rows = new JSONArray(Binance.prices());
          for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            String symbol = row.getString("symbol");
            double value = row.getDouble("price");
            if (value > 0 && Double.isFinite(value)) prices.put(
              new JSONArray().put(symbol).put(value)
            );
          }
        } catch (Exception ex) {
          prices = new JSONArray();
        }
        String callback = "pricesLoaded(" + requestId + "," + prices + ")";
        runOnUiThread(() -> {
          if (!isDestroyed()) web.evaluateJavascript(callback, null);
        });
      });
    }

    @JavascriptInterface
    public void catalog() {
      worker.execute(() -> {
        try {
          JSONArray rows = new JSONObject(Binance.markets()).getJSONArray(
              "symbols"
            ),
            pairs = new JSONArray();
          Map<String, Market> book = new HashMap<>();
          for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            if (
              !row.optBoolean("isSpotTradingAllowed") ||
              !"TRADING".equals(row.optString("status"))
            ) continue;
            try {
              Market m = new Market(row);
              book.put(m.symbol, m);
            } catch (Exception ignored) {}
          }
          for (Market m : book.values())
            pairs.put(
              new JSONArray()
                .put(m.base)
                .put(m.quote)
                .put(
                  m.allowed &&
                    (m.quote.equals("USDT") ||
                      book.containsKey(m.quote + "USDT") ||
                      book.containsKey("USDT" + m.quote))
                )
            );
          runOnUiThread(() -> {
            if (!isDestroyed()) {
              markets = book;
              web.evaluateJavascript("catalogLoaded(" + pairs + ")", null);
            }
          });
        } catch (Exception e) {
          runOnUiThread(() -> {
            if (!isDestroyed()) web.evaluateJavascript(
              "catalogLoaded(null)",
              null
            );
          });
        }
      });
    }

    @JavascriptInterface
    public void focus(int token) {
      runOnUiThread(() -> focused = token);
    }

    @JavascriptInterface
    public void refresh(String symbol, int token, boolean history) {
      if (token < 0) return;
      runOnUiThread(() -> {
        if (isDestroyed()) return;
        int index = token % slots.length;
        Feed old = slots[index];
        if (
          old == null || token != old.token || !old.symbol.equals(symbol)
        ) slots[index] = new Feed(symbol, token);
        Feed f = slots[index];
        feeds.execute(() -> {
          try {
            JSONArray clean = new JSONArray();
            if (history) {
              JSONArray rows = new JSONArray(Binance.candles(symbol));
              for (int i = 0; i < rows.length(); i++) {
                JSONArray row = rows.getJSONArray(i);
                long end = row.getLong(6);
                if (end < System.currentTimeMillis()) clean.put(
                  new JSONArray().put(4, row.getDouble(4)).put(6, end)
                );
              }
            }
            long end = history
              ? clean.getJSONArray(clean.length() - 1).getLong(6)
              : 0;
            JSONObject tick = latest(symbol);
            long time = tick.getLong("T");
            double value = tick.getDouble("p");
            runOnUiThread(() -> {
              if (isDestroyed() || slots[index] != f) return;
              if (history) f.close = clean.length() >= 200 ? end : 0;
              f.trade = active ? time : 0;
              f.price = value;
              web.evaluateJavascript(
                "snapshot(" +
                  token +
                  "," +
                  f.trade +
                  "," +
                  value +
                  "," +
                  (history ? clean.toString() : "null") +
                  ")",
                null
              );
            });
          } catch (Exception ex) {
            runOnUiThread(() -> {
              if (isDestroyed() || slots[index] != f) return;
              f.trade = 0;
              web.evaluateJavascript("snapshot(" + token + ",0,0,null)", null);
            });
          }
        });
      });
    }

    @JavascriptInterface
    public void review(String symbol, int token, String side, long stamp) {
      runOnUiThread(() -> {
        if (
          !active ||
          busy ||
          key == null ||
          !("BUY".equals(side) || "SELL".equals(side))
        ) return;
        Market market = markets.get(symbol);
        if (token != focused || market == null || !market.allowed) return;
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
        if (!valid(market, token, stamp)) {
          message(
            "Order locked",
            "Refresh data or wait for the next closed candle. One live attempt per pair per candle."
          );
          return;
        }
        submit(
          true,
          market,
          token,
          null,
          side,
          stamp,
          UUID.randomUUID().toString().replace("-", "")
        );
      });
    }
  }

  private boolean valid(Market market, int token, long stamp) {
    if (
      token < 0 || token != focused || market != markets.get(market.symbol)
    ) return false;
    Feed feed = slots[token % slots.length];
    if (
      feed == null || feed.token != token || !feed.symbol.equals(market.symbol)
    ) return false;
    long tickAge = System.currentTimeMillis() - feed.trade;
    long age = System.currentTimeMillis() - stamp;
    return (
      active &&
      key != null &&
      stamp == feed.close &&
      tickAge >= 0 &&
      tickAge < 15000 &&
      feed.trade > stamp &&
      age >= 0 &&
      age < 300000 &&
      stamp > prefs.getLong("last:" + market.symbol, 0) &&
      stamp > prefs.getLong("last", 0)
    );
  }

  private void submit(
    boolean test,
    Market market,
    int token,
    String fixedAmount,
    String side,
    long stamp,
    String id
  ) {
    if (!valid(market, token, stamp) || busy) return;
    if (
      !test &&
      !prefs
        .edit()
        .putLong("last:" + market.symbol, stamp)
        .putString("pending", id)
        .commit()
    ) {
      message("Storage error", "Order not sent.");
      return;
    }
    Map<String, Market> book = markets;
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
        String amount = test ? market.budget(book) : fixedAmount;
        if (!test) {
          // Never send an order after waiting in the queue on an expired quote.
          try {
            if (!market.quote.equals("USDT")) {
              // Check the conversion again without changing the approved quantity.
              java.math.BigDecimal now = new java.math.BigDecimal(
                market.budget(book)
              );
              if (
                new java.math.BigDecimal(amount).compareTo(
                  now.multiply(new java.math.BigDecimal("1.01"))
                ) > 0
              ) throw new IllegalStateException();
            }
            long trade = latest(market.symbol).getLong("T");
            if (
              !active ||
              k != key ||
              token != focused ||
              trade <= stamp ||
              System.currentTimeMillis() - stamp >= 300000
            ) throw new IllegalStateException();
          } catch (Exception expired) {
            runOnUiThread(() -> {
              busy = false;
              prefs.edit().remove("pending").apply();
              message(
                "Quote or session expired",
                "Order not sent. Wait for a new signal."
              );
            });
            return;
          }
        }
        String target = amount + " " + market.quote;
        JSONObject response = new JSONObject(
          Binance.order(test, market.symbol, amount, side, id, k, v)
        );
        if (test) runOnUiThread(() -> {
          busy = false;
          if (k != key || !valid(market, token, stamp)) return;
          long deadline = android.os.SystemClock.elapsedRealtime() + 30000;
          dialog = new AlertDialog.Builder(this)
            .setTitle("REAL MONEY · " + side + " " + market.base)
            .setMessage(
              market.base +
                "/" +
                market.quote +
                " · MARKET\n" +
                (side.equals("BUY")
                  ? "Spend " + target + " to buy " + market.base + "."
                  : "Sell " +
                    market.base +
                    " to receive about " +
                    target +
                    ".") +
                "\nLatest trade: " +
                slots[token % slots.length].price +
                " " +
                market.quote +
                "\nActual price may differ. Fees apply. This cannot be undone."
            )
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Confirm " + side, (d, i) -> {
              if (
                valid(market, token, stamp) &&
                k == key &&
                android.os.SystemClock.elapsedRealtime() < deadline
              ) submit(false, market, token, amount, side, stamp, id);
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
            "\n" +
            market.base +
            " executed: " +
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
              : "Do not retry. Check Binance history for " +
                  market.symbol +
                  ". Client ID: " +
                  id
          );
        });
      }
    });
  }
}
