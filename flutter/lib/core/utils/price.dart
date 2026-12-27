/// Digits with at most two decimals after a point or a comma, within the
/// server's DECIMAL(10,2).
final _price = RegExp(r'^(\d{1,8}([.,]\d{0,2})?|[.,]\d{1,2})$');

/// Reads a price a person typed, or null when it is not one.
///
/// Languages disagree on which mark groups thousands, so "1,234" may be one or
/// a thousand. Anything but a plain decimal is refused instead of guessed.
double? tryParsePrice(String text) {
  final value = text.trim();
  return _price.hasMatch(value)
      ? double.parse(value.replaceFirst(',', '.'))
      : null;
}
