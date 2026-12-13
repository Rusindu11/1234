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
      !Binance.params("SELL", id, 1).equals(
        "symbol=BTCUSDT&side=SELL&type=MARKET&quoteOrderQty=10&newClientOrderId=" +
          id +
          "&recvWindow=5000&timestamp=1"
      )
    ) throw new AssertionError();
    try {
      Binance.params("HOLD", id, 1);
      throw new AssertionError();
    } catch (IllegalArgumentException expected) {}
  }
}
