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
  final text = value?.toString() ?? '';
  final parsed = DateTime.tryParse(text);
  if (parsed == null || parsed.isUtc) return parsed;
  // Read as UTC from the start: local parsing moves a time that the device
  // clock skips in spring.
  final utc = DateTime.tryParse('${text}Z');
  if (utc != null) return utc;
  // A date alone takes no `Z`.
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
