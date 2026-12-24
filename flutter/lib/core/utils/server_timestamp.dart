/// Reads a timestamp the server sent, or null when it is absent or unreadable.
///
/// Many columns are Postgres `TIMESTAMP`: a UTC wall clock that arrives without
/// `Z`. `DateTime.parse` takes such a string for local time and moves it by the
/// device's UTC offset. A string that does name its offset (`TIMESTAMPTZ`) is
/// already the right instant and stays as it is.
///
/// Never use this for a `DATE` (purchase date, birth date, last planned day):
/// a calendar day has no zone, and reading it as UTC shows the day before to
/// everyone west of Greenwich.
DateTime? serverTimestamp(Object? value) {
  final parsed = DateTime.tryParse(value?.toString() ?? '');
  if (parsed == null || parsed.isUtc) return parsed;
  return DateTime.utc(
    parsed.year,
    parsed.month,
    parsed.day,
    parsed.hour,
    parsed.minute,
    parsed.second,
    parsed.millisecond,
    parsed.microsecond,
  );
}

/// [serverTimestamp] for a field a model cannot do without.
DateTime requiredServerTimestamp(Object? value) =>
    serverTimestamp(value) ??
    (throw FormatException('Not a server timestamp', value));
