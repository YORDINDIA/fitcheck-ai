import 'package:fitcheck_ai/core/utils/price.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('a point and a comma both mark the decimals', () {
    for (var cents = 0; cents < 100000; cents++) {
      final whole = cents ~/ 100;
      final rest = '${cents % 100}'.padLeft(2, '0');
      for (final mark in ['.', ',']) {
        expect(tryParsePrice(' $whole$mark$rest '), cents / 100);
      }
    }
  });

  test('a stored price is read back unchanged', () {
    for (final price in [0.0, 0.1, 12.5, 1234.5, 99999999.99]) {
      expect(tryParsePrice(price.toString()), price);
    }
  });

  test('short forms', () {
    expect(tryParsePrice('20'), 20);
    expect(tryParsePrice('12.'), 12);
    expect(tryParsePrice('12,'), 12);
    expect(tryParsePrice(',5'), 0.5);
    expect(tryParsePrice('.75'), 0.75);
  });

  test('anything ambiguous or not a price is refused', () {
    for (final text in [
      '', ' ', '1,234', '1.234', '12,345', '1,234.50', '1.234,50', '1 234', //
      ',', '.', '-5', '+5', '1e3', 'NaN', 'Infinity', r'$5', '5 €', //
      '0x10', '12.5.1', '123456789',
    ]) {
      expect(tryParsePrice(text), isNull, reason: text);
    }
  });
}
