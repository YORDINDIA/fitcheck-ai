import 'package:fitcheck_ai/core/utils/date_utils.dart';
import 'package:fitcheck_ai/core/utils/server_timestamp.dart';
import 'package:fitcheck_ai/features/auth/models/user_model.dart';
import 'package:fitcheck_ai/features/calendar/models/calendar_connection_model.dart';
import 'package:fitcheck_ai/features/calendar/models/calendar_event_model.dart';
import 'package:fitcheck_ai/features/dashboard/models/dashboard_models.dart';
import 'package:fitcheck_ai/features/feedback/models/feedback_model.dart';
import 'package:fitcheck_ai/features/onboarding/setup_gate.dart';
import 'package:fitcheck_ai/features/outfits/models/outfit_model.dart';
import 'package:fitcheck_ai/features/profile/models/body_profile_model.dart';
import 'package:fitcheck_ai/features/subscription/models/subscription_model.dart';
import 'package:fitcheck_ai/features/wardrobe/models/item_model.dart';
import 'package:fitcheck_ai/l10n/generated/app_localizations.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

/// These assert absolute instants, so they hold in every zone; the ones that
/// use the device calendar only bite away from UTC. Run them with e.g.
/// `TZ=Australia/Sydney flutter test test/core/utils/server_timestamp_test.dart`.
void main() {
  final en = lookupAppLocalizations(const Locale('en'));

  Map<String, dynamic> item(Map<String, dynamic> extra) => {
    'id': 'i',
    'user_id': 'u',
    'name': 'Shirt',
    'category': 'tops',
    'condition': 'clean',
    ...extra,
  };

  /// A Postgres `TIMESTAMP` as it comes over the wire: UTC, without saying so.
  String wire(DateTime instant) =>
      instant.toUtc().toIso8601String().replaceFirst('Z', '');

  final readers = <String, DateTime? Function(String raw)>{
    'item.last_worn_at': (r) =>
        ItemModel.fromJson(item({'last_worn_at': r})).lastWornAt,
    'item.created_at': (r) =>
        ItemModel.fromJson(item({'created_at': r})).createdAt,
    'item.updated_at': (r) =>
        ItemModel.fromJson(item({'updated_at': r})).updatedAt,
    for (final key in ['last_worn_at', 'created_at', 'updated_at'])
      'outfit.$key': (r) {
        final outfit = OutfitModel.fromJson({
          'id': 'o',
          'user_id': 'u',
          'name': 'Look',
          'item_ids': <String>[],
          key: r,
        });
        return switch (key) {
          'last_worn_at' => outfit.lastWornAt,
          'created_at' => outfit.createdAt,
          _ => outfit.updatedAt,
        };
      },
    'shared_outfit.created_at': (r) => SharedOutfitModel.fromJson({
      'id': 'o',
      'name': 'Look',
      'item_images': <String>[],
      'created_at': r,
    }).createdAt,
    'wear_history.worn_at': (r) => WearHistoryEntry.fromJson({
      'id': 'w',
      'outfit_id': 'o',
      'worn_at': r,
    }).wornAt,
    'user.created_at': (r) => UserModel.fromJson({
      'id': 'u',
      'email': 'a@example.com',
      'created_at': r,
    }).createdAt,
    'body_profile.created_at': (r) => BodyProfileModel.fromJson({
      'id': 'b',
      'user_id': 'u',
      'name': 'Me',
      'height_cm': 170,
      'weight_kg': 60,
      'body_shape': 'oval',
      'skin_tone': 'light',
      'created_at': r,
    }).createdAt,
    'feedback.created_at': (r) => TicketListItem.fromJson({
      'id': 't',
      'category': 'bug_report',
      'subject': 's',
      'status': 'open',
      'created_at': r,
    }).createdAt,
    'subscription.current_period_end': (r) => SubscriptionModel.fromJson({
      'id': 's',
      'user_id': 'u',
      'current_period_end': r,
    }).currentPeriodEnd,
    'calendar_event.start_time': (r) => CalendarEventModel.fromJson({
      'id': 'e',
      'title': 't',
      'start_time': r,
      'end_time': r,
      'is_all_day': false,
    }).startTime,
    'calendar_event.created_at': (r) => CalendarEventModel.fromJson({
      'id': 'e',
      'title': 't',
      'start_time': r,
      'end_time': r,
      'is_all_day': false,
      'created_at': r,
    }).createdAt,
    'calendar_connection.last_sync_at': (r) =>
        CalendarConnectionModel.fromJson({
          'id': 'c',
          'provider': 'google',
          'email': 'a@example.com',
          'is_connected': true,
          'is_sync_enabled': true,
          'last_sync_at': r,
        }).lastSyncAt,
    'activity.timestamp': (r) =>
        DashboardActivity.fromJson({'timestamp': r}).timestamp,
  };

  for (final MapEntry(key: name, value: read) in readers.entries) {
    test('$name is one instant however the server spells it', () {
      final instant = DateTime.utc(2026, 12, 23, 21, 0, 0, 123, 456);
      for (final raw in [
        '2026-12-23T21:00:00.123456',
        '2026-12-23 21:00:00.123456',
        '2026-12-23T21:00:00.123456Z',
        '2026-12-23T21:00:00.123456+00:00',
        '2026-12-24T08:00:00.123456+11:00',
        '2026-12-23T13:00:00.123456-08:00',
      ]) {
        expect(read(raw), instant, reason: raw);
      }
    });
  }

  test('a time the device clock skips in spring is read as it is', () {
    // Local parsing moves 02:30 to 03:30 where the clock jumps on that day:
    // New York, London and Sydney. Only bites with TZ set, as said above.
    for (final (month, day, hour) in [(3, 8, 2), (3, 29, 1), (10, 4, 2)]) {
      final instant = DateTime.utc(2026, month, day, hour, 30);
      expect(serverTimestamp(wire(instant)), instant);
      expect(
        serverTimestamp(wire(instant).replaceFirst('T', ' ')),
        instant,
      );
    }
    expect(serverTimestamp('2026-12-24'), DateTime.utc(2026, 12, 24));
    expect(
      serverTimestamp('2026-12-24T10:00:00+05:30'),
      DateTime.utc(2026, 12, 24, 4, 30),
    );
    expect(serverTimestamp('soon'), isNull);
  });

  test('worn a moment ago says Today at any hour of the device day', () {
    // 08:00 in Sydney is still the previous day in UTC.
    for (var hour = 0; hour < 24; hour++) {
      final now = DateTime(2026, 12, 24, hour, 5);
      final worn = ItemModel.fromJson(
        item({'last_worn_at': wire(now.subtract(const Duration(minutes: 5)))}),
      ).lastWornAt!;
      expect(
        AppDateUtils.formatRelativeTime(en, worn, now: now),
        'Today',
        reason: 'device hour $hour',
      );
    }
  });

  test('an account created a moment ago is new in every zone', () {
    final now = DateTime(2026, 12, 24, 8);
    final user = UserModel.fromJson({
      'id': 'u',
      'email': 'a@example.com',
      'created_at': wire(now.subtract(const Duration(minutes: 1))),
    });
    expect(
      isNewAccountForSetup(createdAt: user.createdAt, done: false, now: now),
      isTrue,
    );
  });

  test('a date-only purchase date keeps its calendar day', () {
    final bought = ItemModel.fromJson(
      item({'purchase_date': '2026-12-24'}),
    ).purchaseDate!;
    expect(bought, DateTime(2026, 12, 24));
  });
}
