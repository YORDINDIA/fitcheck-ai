import 'package:fitcheck_ai/core/i18n/l10n.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/core/services/notification_service.dart'
    show scaffoldMessengerKey;
import 'package:fitcheck_ai/features/auth/models/user_model.dart';
import 'package:fitcheck_ai/features/auth/providers/auth_provider.dart';
import 'package:fitcheck_ai/features/profile/views/profile_edit_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/recording_api.dart';

/// Signed in from the session alone: it knows no birth details.
class _Auth extends AuthNotifier {
  @override
  AuthState build() => const AuthState(
    user: UserModel(id: 'u', email: 'maya@example.com', fullName: 'Maya'),
  );

  @override
  Future<void> refreshUser() async {}
}

const _profile = <String, Object?>{
  'full_name': 'Maya Rao',
  'birth_date': '1995-02-03',
  'birth_time': '09:30:15',
  'birth_place': 'Pune',
  'avatar_url': 'https://cdn.example.com/a.png?signed',
};

void main() {
  final en = lookupAppLocalizations(const Locale('en'));

  Future<List<Object?>> save(
    WidgetTester tester,
    Future<void> Function() edit, {
    bool loads = true,
    Map<String, Object?> profile = _profile,
    bool Function()? putFails,
    Future<void> Function()? whileLoading,
    Size size = const Size(1170, 3000),
    List<String>? skipped,
  }) async {
    final api = RecordingApi.install(
      (request) =>
          (request.method == 'PUT' ? !(putFails?.call() ?? false) : loads)
          ? profile
          : throw Exception('down'),
    );
    if (skipped != null) api.meta = {'skipped_fields': skipped};
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        retry: noRetry,
        overrides: [authProvider.overrideWith(_Auth.new)],
        child: MaterialApp(
          scaffoldMessengerKey: scaffoldMessengerKey,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          locale: const Locale('en'),
          home: const MediaQuery(
            data: MediaQueryData(disableAnimations: true),
            child: ProfileEditPage(),
          ),
        ),
      ),
    );
    await whileLoading?.call();
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    await edit();
    await tester.tap(find.text(en.actionSave));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    return api.putBodies;
  }

  Finder field(String label) => find.widgetWithText(TextFormField, label);

  testWidgets('an untouched form sends nothing', (tester) async {
    expect(await save(tester, () async {}), [<String, Object?>{}]);
  });

  testWidgets('birth details that never loaded are not cleared', (
    tester,
  ) async {
    final bodies = await save(
      tester,
      () => tester.enterText(field(en.authName), 'Maya R'),
      loads: false,
    );
    expect(bodies, [
      {'full_name': 'Maya R'},
    ]);
  });

  testWidgets('clearing the birth place sends only a null', (tester) async {
    final bodies = await save(
      tester,
      () => tester.enterText(field(en.profileBirthPlaceLabel), ''),
    );
    expect(bodies, [
      {'birth_place': null},
    ]);
  });

  testWidgets('changing the birth place sends only that', (tester) async {
    final bodies = await save(
      tester,
      () => tester.enterText(field(en.profileBirthPlaceLabel), ' Goa '),
    );
    expect(bodies, [
      {'birth_place': 'Goa'},
    ]);
  });

  testWidgets('text typed while the profile loads is kept', (tester) async {
    final bodies = await save(
      tester,
      () async => expect(find.text('Maya Rao'), findsOneWidget),
      whileLoading: () =>
          tester.enterText(field(en.profileBirthPlaceLabel), 'Goa'),
    );
    expect(bodies, [
      {'birth_place': 'Goa'},
    ]);
  });

  testWidgets('a picked birth time is sent with seconds', (tester) async {
    final bodies = await save(tester, () async {
      await tester.tap(field(en.profileBirthTimeLabel));
      await tester.pumpAndSettle();
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
    }, profile: {..._profile, 'birth_time': null});
    expect(bodies, [
      {'birth_time': '09:00:00'},
    ]);
  });

  testWidgets('a field changed back after a save that seemed to fail is sent', (
    tester,
  ) async {
    final place = field(en.profileBirthPlaceLabel);
    var lost = true;
    final bodies = await save(
      tester,
      () => tester.enterText(place, 'Goa'),
      putFails: () => lost,
    );
    lost = false;
    await tester.enterText(place, 'Pune');
    await tester.tap(find.text(en.actionSave));
    await tester.pump(const Duration(milliseconds: 100));
    expect(bodies, [
      {'birth_place': 'Goa'},
      {'birth_place': 'Pune'},
    ]);
  });

  testWidgets('an empty name off screen stops the save and is shown', (
    tester,
  ) async {
    final bodies = await save(tester, () async {
      await tester.enterText(field(en.authName), '');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      await tester.drag(
        find.byType(SingleChildScrollView),
        const Offset(0, -2000),
      );
      await tester.pumpAndSettle();
      expect(field(en.authName).hitTestable(), findsNothing);
    }, size: const Size(1170, 900));
    await tester.pumpAndSettle();
    expect(bodies, isEmpty);
    expect(find.text(en.authEnterName).hitTestable(), findsOneWidget);
  });

  testWidgets('after a partial save only the skipped field is sent again', (
    tester,
  ) async {
    final bodies = await save(tester, () async {
      await tester.enterText(field(en.authName), 'Maya R');
      await tester.enterText(field(en.profileBirthPlaceLabel), 'Goa');
    }, skipped: ['birth_place']);
    await tester.tap(find.text(en.actionSave));
    await tester.pump(const Duration(milliseconds: 100));
    expect(bodies, [
      {'full_name': 'Maya R', 'birth_place': 'Goa'},
      {'birth_place': 'Goa'},
    ]);

    // The server never stored it, so the old text is no change.
    await tester.enterText(field(en.profileBirthPlaceLabel), 'Pune');
    await tester.tap(find.text(en.actionSave));
    await tester.pump(const Duration(milliseconds: 100));
    expect(bodies.last, <String, Object?>{});
  });
}
