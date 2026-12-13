package lk.pulse.spot;

public class Check {

  public static void main(String[] args) throws Exception {
    if (
      !Binance.sign(
        "The quick brown fox jumps over the lazy dog",
        "key"
      ).equals(
        "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
      )
    ) throw new AssertionError();
    String id = "12345678901234567890123456789012";
    if (
      !Binance.params("ETHUSDT", "10", "SELL", id, 1).equals(
        "symbol=ETHUSDT&side=SELL&type=MARKET&quoteOrderQty=10&newClientOrderId=" +
          id +
          "&recvWindow=5000&timestamp=1"
      )
    ) throw new AssertionError();
    if (
      !Binance.budget("60000", false, 8).equals("0.00016666") ||
      !Binance.budget("300", true, 2).equals("3000")
    ) throw new AssertionError();
    if (
      !Binance.encoded("币USDT").equals("%E5%B8%81USDT")
    ) throw new AssertionError();
    try {
      Binance.encoded("BTC&side=BUY");
      throw new AssertionError();
    } catch (IllegalArgumentException expected) {}
    try {
      Binance.params("ETHUSDT", "10", "HOLD", id, 1);
      throw new AssertionError();
    } catch (IllegalArgumentException expected) {}
  }
}
