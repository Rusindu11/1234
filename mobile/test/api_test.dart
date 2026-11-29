import 'package:flutter_test/flutter_test.dart';
import 'package:rs_ai/api.dart';

void main() {
  test('tokens only go to an explicit TLS origin', () {
    expect(
      validatedOrigin('https://studio.example.com/'),
      'https://studio.example.com',
    );
    for (final v in [
      'http://a.com',
      'https://name@host',
      'https://host/path',
      'not a URL',
    ]) {
      expect(() => validatedOrigin(v), throwsFormatException);
    }
  });
  test('client generates fresh idempotency keys', () {
    expect(requestKey(), isNot(requestKey()));
    expect(requestKey().length, greaterThan(20));
  });
}
