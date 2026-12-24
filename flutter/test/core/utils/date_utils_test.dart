import 'dart:math';

import 'package:fitcheck_ai/core/utils/date_utils.dart';
import 'package:fitcheck_ai/l10n/generated/app_localizations.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final en = lookupAppLocalizations(const Locale('en'));
  String relative(DateTime date, DateTime now, [AppLocalizations? l10n]) =>
      AppDateUtils.formatRelativeTime(l10n ?? en, date, now: now);

  test('counts calendar days, not 24-hour periods', () {
    final justAfterMidnight = DateTime(2026, 7, 28, 0, 5);
    expect(
      relative(DateTime(2026, 7, 27, 23, 55), justAfterMidnight),
      'Yesterday',
    );
    expect(
      relative(DateTime(2026, 7, 26, 23, 55), justAfterMidnight),
      '2 days ago',
    );
    expect(
      relative(DateTime(2026, 7, 28), DateTime(2026, 7, 28, 23, 59)),
      'Today',
    );
  });

  test('a UTC timestamp is read on the device calendar', () {
    final local = DateTime(2026, 7, 27, 23, 55);
    expect(relative(local.toUtc(), DateTime(2026, 7, 28, 0, 5)), 'Yesterday');
  });

  test('every unit has its singular, and a future date reads as today', () {
    final now = DateTime(2026, 7, 28, 12);
    String ago(int days) =>
        relative(DateTime(now.year, now.month, now.day - days, 18), now);
    expect(ago(-3), 'Today');
    expect(ago(6), '6 days ago');
    expect(ago(7), '1 week ago');
    expect(ago(8), '1 week ago');
    expect(ago(14), '2 weeks ago');
    expect(ago(35), '1 month ago');
    expect(ago(60), '2 months ago');
    expect(ago(400), '1 year ago');
    expect(ago(730), '2 years ago');
  });

  test('uses the plural forms of the language', () {
    final now = DateTime(2026, 7, 28, 12);
    final ru = lookupAppLocalizations(const Locale('ru'));
    String ago(int days) =>
        relative(DateTime(now.year, now.month, now.day - days), now, ru);
    expect(ago(1), 'Вчера');
    expect(ago(3), '3 дня назад');
    expect(ago(5), '5 дней назад');
  });

  test('the time of day never changes the result', () {
    // Dates cross DST changes in every zone that has them.
    final random = Random(26);
    for (var run = 0; run < 2000; run++) {
      final days = random.nextInt(800);
      final day = DateTime(2026, 1, 1 + random.nextInt(365));
      DateTime at(DateTime d) =>
          DateTime(d.year, d.month, d.day, random.nextInt(24), random.nextInt(60));
      final date = DateTime(day.year, day.month, day.day - days);
      final expected = days == 0
          ? 'Today'
          : days == 1
          ? 'Yesterday'
          : days < 7
          ? en.dateDaysAgo(days)
          : days < 30
          ? en.dateWeeksAgo(days ~/ 7)
          : days < 365
          ? en.dateMonthsAgo(days ~/ 30)
          : en.dateYearsAgo(days ~/ 365);
      expect(relative(at(date), at(day)), expected, reason: '$date, $day');
    }
  });
}
