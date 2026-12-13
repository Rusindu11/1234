package lk.pulse.spot;

import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HttpsURLConnection;

final class Binance {

  static String sign(String query, String secret) throws Exception {
    Mac mac = Mac.getInstance("HmacSHA256");
    mac.init(
      new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256")
    );
    StringBuilder hex = new StringBuilder();
    for (byte b : mac.doFinal(query.getBytes(StandardCharsets.UTF_8)))
      hex.append(String.format("%02x", b & 255));
    return hex.toString();
  }

  static String params(String side, String id, long time) {
    if (
      !("BUY".equals(side) || "SELL".equals(side)) ||
      !id.matches("[a-z0-9]{32}")
    ) throw new IllegalArgumentException();
    return (
      "symbol=BTCUSDT&side=" +
      side +
      "&type=MARKET&quoteOrderQty=10&newClientOrderId=" +
      id +
      "&recvWindow=5000&timestamp=" +
      time
    );
  }

  static String order(
    boolean test,
    String side,
    String id,
    String key,
    String secret
  ) throws Exception {
    String query = params(side, id, System.currentTimeMillis());
    return request(
      test ? "order/test" : "order",
      key,
      query + "&signature=" + sign(query, secret)
    );
  }

  static String candles() throws Exception {
    return request("klines?symbol=BTCUSDT&interval=5m&limit=500", null, null);
  }

  private static String request(
    String path,
    String key,
    String body
  ) throws Exception {
    HttpsURLConnection c = (HttpsURLConnection) new URL(
      "https://api.binance.com/api/v3/" + path
    ).openConnection();
    try {
      c.setInstanceFollowRedirects(false);
      c.setConnectTimeout(8000);
      c.setReadTimeout(10000);
      c.setUseCaches(false);
      if (body != null) {
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty(
          "Content-Type",
          "application/x-www-form-urlencoded"
        );
        c.setRequestProperty("X-MBX-APIKEY", key);
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(bytes.length);
        try (OutputStream out = c.getOutputStream()) {
          out.write(bytes);
        }
      }
      if (c.getResponseCode() != 200) throw new IOException();
      try (
        InputStream in = c.getInputStream();
        ByteArrayOutputStream out = new ByteArrayOutputStream()
      ) {
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) != -1) {
          out.write(buf, 0, n);
          if (out.size() > 500000) throw new IOException();
        }
        return out.toString("UTF-8");
      }
    } finally {
      c.disconnect();
    }
  }
}
