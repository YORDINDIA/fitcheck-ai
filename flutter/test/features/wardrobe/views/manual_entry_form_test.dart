import 'package:fitcheck_ai/core/i18n/l10n.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/core/services/notification_service.dart'
    show scaffoldMessengerKey;
import 'package:fitcheck_ai/features/wardrobe/widgets/manual_entry_form.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../../support/recording_api.dart';

void main() {
  final en = lookupAppLocalizations(const Locale('en'));

  /// Fills in a name and [price], scrolls the price off screen and saves.
  /// Returns the bodies of the create requests.
  Future<List<Object?>> save(
    WidgetTester tester,
    String price, {
    List<String>? colours,
  }) async {
    final api = RecordingApi.install(
      (_) => {
        'id': 'item-1',
        'user_id': 'user-1',
        'name': 'Shirt',
        'category': 'tops',
        'condition': 'clean',
      },
    );
    tester.view.physicalSize = const Size(1170, 1500);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        retry: noRetry,
        child: MaterialApp(
          scaffoldMessengerKey: scaffoldMessengerKey,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          locale: const Locale('en'),
          home: const MediaQuery(
            data: MediaQueryData(disableAnimations: true),
            child: Scaffold(body: ManualEntryForm()),
          ),
        ),
      ),
    );
    final list = find.byType(Scrollable).first;
    Finder field(String label) => find.widgetWithText(TextFormField, label);
    Future<void> show(Finder finder) =>
        tester.scrollUntilVisible(finder, 150, scrollable: list);

    await show(field(en.authName));
    await tester.enterText(field(en.authName), 'Shirt');
    for (final colour in colours ?? [en.colorBlack]) {
      final chip = find.widgetWithText(FilterChip, colour);
      await show(chip);
      await tester.ensureVisible(chip);
      await tester.pumpAndSettle();
      await tester.tap(chip);
      await tester.pump();
    }
    await show(field(en.itemPrice));
    await tester.enterText(field(en.itemPrice), price);
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pump();
    await tester.drag(list, const Offset(0, 5000));
    await tester.pumpAndSettle();
    await tester.tap(find.text(en.itemManualSavePiece));
    await tester.pumpAndSettle();
    return api.postBodies;
  }

  testWidgets('a price that cannot be read stops the save and is shown', (
    tester,
  ) async {
    expect(await save(tester, '1,234'), isEmpty);
    expect(find.text(en.itemManualEnterNumber).hitTestable(), findsOneWidget);
  });

  for (final (typed, sent) in [('12,50', 12.5), ('12.50', 12.5)]) {
    testWidgets('the price $typed is saved', (tester) async {
      final body = (await save(tester, typed)).single! as Map<String, Object?>;
      expect(body['price'], sent);
      expect(body['colors'], ['black']);
    });
  }

  testWidgets('no price is fine', (tester) async {
    final body = (await save(tester, ' ')).single! as Map<String, Object?>;
    expect(body, isNot(contains('price')));
  });

  testWidgets('a colour tapped twice is not saved', (tester) async {
    final body =
        (await save(
              tester,
              '',
              colours: [en.colorBlack, en.colorWhite, en.colorBlack],
            )).single!
            as Map<String, Object?>;
    expect(body['colors'], ['white']);
  });
}
