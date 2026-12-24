import 'package:flutter/widgets.dart';
import 'package:intl/intl.dart';

import '../../l10n/generated/app_localizations.dart';

/// Centralized date formatting utilities.
///
/// All date display in the app should use these helpers so formatting is
/// consistent across views.
///
/// Everything here delegates to `intl`, which resolves the pattern from the
/// locale's CLDR data. The locale comes from [locale], which `FitCheckApp` sets
/// on every build from the same value `MaterialApp` renders with — so these
/// helpers are correct in every locale without a `BuildContext`.
class AppDateUtils {
  AppDateUtils._();

  /// The locale dates render in. Set by the app root; English until then.
  static Locale locale = const Locale('en');

  static String get _tag => locale.toLanguageTag();

  /// Standard display format, e.g. "7/28/2026" (en-US) or "28/07/2026" (en-GB).
  static String formatDate(DateTime date) {
    // Server timestamps are UTC (see serverTimestamp); show the device's day,
    // or dates near midnight land on the wrong one.
    return DateFormat.yMd(_tag).format(date.toLocal());
  }

  /// How many calendar days ago [date] was: "Today", "Yesterday",
  /// "3 days ago", "2 weeks ago", "1 month ago", "2 years ago". A future date
  /// (e.g. a purchase date the user typed) reads as today.
  ///
  /// The counts go through ICU plurals from the generated localizations, so
  /// languages with more than two plural forms get the right one.
  static String formatRelativeTime(
    AppLocalizations l10n,
    DateTime date, {
    DateTime? now,
  }) {
    // UTC midnights of the two local days: always whole days apart, where
    // local midnights are 23 or 25 hours apart across a DST change.
    DateTime day(DateTime d) {
      final local = d.toLocal();
      return DateTime.utc(local.year, local.month, local.day);
    }

    final days = day(now ?? DateTime.now()).difference(day(date)).inDays;
    if (days <= 0) return l10n.dateToday;
    if (days == 1) return l10n.dateYesterday;
    if (days < 7) return l10n.dateDaysAgo(days);
    if (days < 30) return l10n.dateWeeksAgo(days ~/ 7);
    if (days < 365) return l10n.dateMonthsAgo(days ~/ 30);
    return l10n.dateYearsAgo(days ~/ 365);
  }

  /// Format a month+year string like "July 2026".
  static String formatMonthYear(DateTime date) =>
      DateFormat.yMMMM(_tag).format(date.toLocal());

  /// Format like "Jul 28, 2026" (short month name + day + year).
  static String formatMonthDayYear(DateTime date) =>
      DateFormat.yMMMd(_tag).format(date.toLocal());

  /// Format time only. 12- or 24-hour follows the locale.
  static String formatTimeOnly(DateTime time) =>
      DateFormat.jm(_tag).format(time.toLocal());
}
