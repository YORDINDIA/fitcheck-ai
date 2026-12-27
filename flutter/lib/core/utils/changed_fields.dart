import 'package:flutter/foundation.dart' show listEquals;

/// Body of a partial update: the fields of [after] that differ from [before].
///
/// The API keeps a field that is absent and stores one that is present, null
/// included. An edit form must therefore send only what the user changed: a
/// null for a field it does not show would erase the stored value.
///
/// [unconfirmed] names fields an earlier save sent without a clear answer. The
/// server may hold either value, so they are sent whether they differ or not.
Map<String, Object?> changedFields(
  Map<String, Object?> before,
  Map<String, Object?> after, {
  Set<String> unconfirmed = const {},
}) => {
  for (final MapEntry(:key, :value) in after.entries)
    if (unconfirmed.contains(key) || !_same(before[key], value)) key: value,
};

bool _same(Object? a, Object? b) =>
    a is List && b is List ? listEquals(a, b) : a == b;

/// What a text field holds, or null when it is empty.
String? textOrNull(String? text) {
  final trimmed = text?.trim() ?? '';
  return trimmed.isEmpty ? null : trimmed;
}
