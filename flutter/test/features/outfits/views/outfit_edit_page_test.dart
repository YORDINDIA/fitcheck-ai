import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/i18n/l10n.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/core/services/notification_service.dart'
    show scaffoldMessengerKey;
import 'package:fitcheck_ai/features/outfits/views/outfit_edit_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../../support/recording_api.dart';

const _full = <String, Object?>{
  'id': 'outfit-1',
  'user_id': 'user-1',
  'name': 'Monday',
  'description': 'Layers',
  'item_ids': ['a', 'b'],
  'style': 'casual',
  'season': 'all-season',
  'occasion': 'casual',
  'tags': ['work', 'rain'],
  'is_favorite': true,
  'is_draft': false,
  'is_public': true,
};

const _withPhotos = <String, Object?>{
  ..._full,
  'images': [
    {'id': 'p1', 'url': 'https://cdn.example.com/1.png'},
    {'id': 'p2', 'url': 'https://cdn.example.com/2.png'},
  ],
};

const _bare = <String, Object?>{
  'id': 'outfit-1',
  'user_id': 'user-1',
  'name': 'Monday',
  'item_ids': ['a', 'b'],
};

void main() {
  final en = lookupAppLocalizations(const Locale('en'));

  Future<List<Object?>> save(
    WidgetTester tester,
    Map<String, Object?> outfit,
    Future<void> Function() edit, {
    bool Function()? putFails,
    void Function(RequestOptions request)? onDelete,
  }) async {
    var stored = outfit;
    final api = RecordingApi.install((request) {
      if (request.method == 'DELETE') {
        onDelete?.call(request);
        return null;
      }
      if (request.method == 'PUT') {
        if (putFails?.call() ?? false) throw Exception('lost');
        stored = {...stored, ...request.data as Map<String, Object?>};
      }
      return request.path.endsWith('/outfit-1')
          ? stored
          : {'outfits': <Object>[], 'total': 0};
    });
    tester.view.physicalSize = const Size(1170, 5000);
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
            child: OutfitEditPage(outfitId: 'outfit-1'),
          ),
        ),
      ),
    );
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.widgetWithText(TextFormField, en.authName), findsOneWidget);
    await edit();
    await tester.pump();
    await tester.tap(find.text(en.actionSave));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    return api.putBodies;
  }

  Future<void> pick(WidgetTester tester, Finder dropdown, String to) async {
    await tester.tap(dropdown);
    await tester.pumpAndSettle();
    await tester.tap(find.text(to).last);
    await tester.pumpAndSettle();
  }

  testWidgets('an untouched form sends nothing', (tester) async {
    expect(await save(tester, _full, () async {}), [<String, Object?>{}]);
  });

  testWidgets('a style and season from the web survive a rename', (
    tester,
  ) async {
    final bodies = await save(
      tester,
      {..._full, 'style': 'Old Money', 'season': 'monsoon'},
      () => tester.enterText(
        find.widgetWithText(TextFormField, en.authName),
        ' Tuesday ',
      ),
    );
    expect(bodies, [
      {'name': 'Tuesday'},
    ]);
  });

  final texts =
      <String, (String label, String typed, Object sent, Object? cleared)>{
        'description': (en.itemEditDescriptionLabel, ' Warm ', 'Warm', null),
        'tags': (en.itemTags, 'gym, , sun', ['gym', 'sun'], <String>[]),
      };
  for (final MapEntry(:key, value: (label, typed, sent, cleared))
      in texts.entries) {
    for (final (name, outfit, text, value) in [
      ('clearing', _full, ' ', cleared),
      ('changing', _full, typed, sent),
      ('filling', _bare, typed, sent),
    ]) {
      testWidgets('$name $key sends only $key', (tester) async {
        final bodies = await save(
          tester,
          outfit,
          () =>
              tester.enterText(find.widgetWithText(TextFormField, label), text),
        );
        expect(bodies, [
          {key: value},
        ]);
      });
    }
  }

  testWidgets('clearing the occasion sends only a null occasion', (
    tester,
  ) async {
    final bodies = await save(
      tester,
      _full,
      () => pick(
        tester,
        find.byType(DropdownButtonFormField<String?>),
        en.outfitOccasionNone,
      ),
    );
    expect(bodies, [
      {'occasion': null},
    ]);
  });

  testWidgets('picked values and switches are sent', (tester) async {
    final bodies = await save(tester, _full, () async {
      final dropdowns = find.byWidgetPredicate(
        (w) => w is DropdownButtonFormField,
      );
      await pick(tester, dropdowns.at(0), en.styleFormal);
      await pick(tester, dropdowns.at(1), en.seasonWinter);
      await pick(tester, dropdowns.at(2), en.occasionParty);
      for (final label in [
        en.closetFavourite,
        en.outfitDraft,
        en.outfitPublic,
      ]) {
        await tester.tap(find.widgetWithText(SwitchListTile, label));
      }
    });
    expect(bodies, [
      {
        'style': 'formal',
        'season': 'winter',
        'occasion': 'party',
        'is_favorite': false,
        'is_draft': true,
        'is_public': false,
      },
    ]);
  });

  testWidgets('an empty occasion from the server is left alone', (
    tester,
  ) async {
    expect(await save(tester, {..._full, 'occasion': ''}, () async {}), [
      <String, Object?>{},
    ]);
  });

  testWidgets('all-season is sent in the API spelling', (tester) async {
    final bodies = await save(
      tester,
      _bare,
      () => pick(
        tester,
        find.byWidgetPredicate((w) => w is DropdownButtonFormField).at(1),
        en.seasonAll,
      ),
    );
    expect(bodies, [
      {'season': 'all-season'},
    ]);
  });

  testWidgets('a field changed back after a save that seemed to fail is sent', (
    tester,
  ) async {
    final field = find.widgetWithText(
      TextFormField,
      en.itemEditDescriptionLabel,
    );
    var lost = true;
    final bodies = await save(
      tester,
      _full,
      () => tester.enterText(field, 'Warm'),
      putFails: () => lost,
    );
    lost = false;
    await tester.enterText(field, 'Layers');
    await tester.tap(find.text(en.actionSave));
    await tester.pump(const Duration(milliseconds: 100));
    expect(bodies, [
      {'description': 'Warm'},
      {'description': 'Layers'},
    ]);
  });

  testWidgets('an invalid field off screen stops the save and is shown', (
    tester,
  ) async {
    final bodies = await save(tester, _full, () async {
      tester.view.physicalSize = const Size(1170, 900);
      await tester.pump();
      await tester.enterText(
        find.widgetWithText(TextFormField, en.authName),
        ' ',
      );
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      await tester.drag(find.byType(Scrollable).first, const Offset(0, -5000));
      await tester.pumpAndSettle();
    });
    await tester.pumpAndSettle();
    expect(bodies, isEmpty);
    expect(find.text(en.itemManualEnterName).hitTestable(), findsOneWidget);
  });

  Future<void> removePhotos(WidgetTester tester, int count) async {
    for (var i = 0; i < count; i++) {
      await tester.tap(find.byTooltip(en.itemRemovePhoto).first);
      await tester.pump();
    }
  }

  Future<void> saveAgain(WidgetTester tester) async {
    await tester.tap(find.text(en.actionSave));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  testWidgets('a failed photo step does not send saved fields again', (
    tester,
  ) async {
    final bodies = await save(tester, _withPhotos, () async {
      await tester.enterText(
        find.widgetWithText(TextFormField, en.authName),
        'Tuesday',
      );
      await removePhotos(tester, 1);
    }, onDelete: (request) => throw refused(request, 500));
    await saveAgain(tester);
    expect(bodies, [
      {'name': 'Tuesday'},
      <String, Object?>{},
    ]);
  });

  testWidgets('a retry deletes only the photos that are left', (tester) async {
    final deleted = <String>[];
    var down = true;
    await save(
      tester,
      _withPhotos,
      () => removePhotos(tester, 2),
      onDelete: (request) {
        deleted.add(request.path.split('/').last);
        if (deleted.last == 'p2' && down) throw refused(request, 500);
      },
    );
    down = false;
    await saveAgain(tester);
    expect(deleted, ['p1', 'p2', 'p2']);
  });

  testWidgets('a photo that is already gone counts as deleted', (tester) async {
    final deleted = <String>[];
    await save(
      tester,
      _withPhotos,
      () => removePhotos(tester, 2),
      onDelete: (request) {
        deleted.add(request.path.split('/').last);
        if (deleted.last == 'p1') throw refused(request, 404);
      },
    );
    expect(deleted, ['p1', 'p2']);
  });
}
