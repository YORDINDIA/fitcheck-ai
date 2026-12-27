import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/i18n/l10n.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/core/services/notification_service.dart'
    show scaffoldMessengerKey;
import 'package:fitcheck_ai/domain/enums/category.dart';
import 'package:fitcheck_ai/domain/enums/condition.dart';
import 'package:fitcheck_ai/features/wardrobe/models/item_model.dart';
import 'package:fitcheck_ai/features/wardrobe/providers/wardrobe_providers.dart';
import 'package:fitcheck_ai/features/wardrobe/views/item_edit_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../../support/recording_api.dart';

const _full = <String, Object?>{
  'id': 'item-1',
  'user_id': 'user-1',
  'name': 'Shirt',
  'category': 'tops',
  'condition': 'clean',
  'notes': 'Soft',
  'brand': 'Acme',
  'size': 'M',
  'material': 'Cotton',
  'pattern': 'Plain',
  'price': 12.5,
  'purchase_date': '2026-01-02',
  'purchase_location': 'Hall',
  // The server stores tag lists in lower case.
  'colors': ['black'],
  'tags': ['holiday', 'gift'],
  'occasion_tags': ['party'],
};

const _bare = <String, Object?>{
  'id': 'item-1',
  'user_id': 'user-1',
  'name': 'Shirt',
  'category': 'tops',
  'condition': 'clean',
};

Finder _field(String label) => find.widgetWithText(TextFormField, label);

void main() {
  final en = lookupAppLocalizations(const Locale('en'));

  /// Opens the edit page on [item], runs [edit], saves, and returns the bodies
  /// of the PUT requests.
  Future<List<Object?>> save(
    WidgetTester tester,
    Map<String, Object?> item,
    Future<void> Function() edit, {
    Size size = const Size(1170, 6000),
    Object? Function(RequestOptions request)? respond,
    ProviderContainer? container,
  }) async {
    final api = RecordingApi.install(respond ?? (_) => item);
    container ??= ProviderContainer(retry: noRetry);
    addTearDown(container.dispose);
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          scaffoldMessengerKey: scaffoldMessengerKey,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          locale: const Locale('en'),
          home: const MediaQuery(
            data: MediaQueryData(disableAnimations: true),
            child: ItemEditPage(itemId: 'item-1'),
          ),
        ),
      ),
    );
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(_field(en.authName), findsOneWidget);
    await edit();
    await tester.pump();
    await tester.tap(find.text(en.actionSave));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    return api.putBodies;
  }

  testWidgets('an untouched form sends nothing', (tester) async {
    expect(await save(tester, _full, () async {}), [<String, Object?>{}]);
  });

  testWidgets('values the form cannot show are not overwritten', (
    tester,
  ) async {
    final item = {
      ..._full,
      'name': ' Shirt ',
      'category': 'capes',
      'condition': 'moth-eaten',
      'occasion_tags': ['Party ', 'party'],
      'colors': ['Black', 'black'],
      'notes': '',
    };
    expect(await save(tester, item, () async {}), [<String, Object?>{}]);
  });

  final texts = <String, (String label, String typed, Object sent)>{
    'notes': (en.itemEditDescriptionLabel, ' Warm ', 'Warm'),
    'brand': (en.itemManualBrand, 'Other', 'Other'),
    'size': (en.itemManualSize, 'XL', 'XL'),
    'material': (en.itemMaterial, 'Wool', 'Wool'),
    'pattern': (en.itemPattern, 'Dots', 'Dots'),
    'price': (en.itemPrice, '20,5', 20.5),
    'purchase_location': (en.itemKeptIn, 'Attic', 'Attic'),
  };

  for (final MapEntry(:key, value: (label, typed, sent)) in texts.entries) {
    testWidgets('clearing $key sends only a null $key', (tester) async {
      final bodies = await save(
        tester,
        _full,
        () => tester.enterText(_field(label), ' '),
      );
      expect(bodies, [
        {key: null},
      ]);
    });

    for (final (name, item) in [('changing', _full), ('filling', _bare)]) {
      testWidgets('$name $key sends only $key', (tester) async {
        final bodies = await save(
          tester,
          item,
          () => tester.enterText(_field(label), typed),
        );
        expect(bodies, [
          {key: sent},
        ]);
      });
    }
  }

  testWidgets('renaming sends only the name', (tester) async {
    final bodies = await save(
      tester,
      _full,
      () => tester.enterText(_field(en.authName), ' Blouse '),
    );
    expect(bodies, [
      {'name': 'Blouse'},
    ]);
  });

  final chips = <String, (String current, String other, List<String> both)>{
    'colors': (en.colorBlack, en.colorWhite, ['black', 'white']),
    'occasion_tags': (en.occasionParty, en.useCaseDinner, ['party', 'dinner']),
  };
  for (final MapEntry(:key, value: (current, other, both)) in chips.entries) {
    testWidgets('clearing $key sends an empty list', (tester) async {
      final bodies = await save(
        tester,
        _full,
        () => tester.tap(find.widgetWithText(FilterChip, current)),
      );
      expect(bodies, [
        {key: <String>[]},
      ]);
    });

    testWidgets('adding to $key sends the whole list', (tester) async {
      final bodies = await save(
        tester,
        _full,
        () => tester.tap(find.widgetWithText(FilterChip, other)),
      );
      expect(bodies, [
        {key: both},
      ]);
    });
  }

  testWidgets('category and condition are sent when picked', (tester) async {
    Future<void> pick(String from, String to) async {
      await tester.tap(find.text(from));
      await tester.pumpAndSettle();
      await tester.tap(find.text(to).last);
      await tester.pumpAndSettle();
    }

    final bodies = await save(tester, _full, () async {
      await pick(en.categoryTops, en.categoryShoes);
      await pick(en.conditionClean, en.conditionLaundry);
    });
    expect(bodies, [
      {'category': 'shoes', 'condition': 'laundry'},
    ]);
  });

  test('tag lists are compared as the server stores them', () {
    final fields = itemEditFields(
      name: 'Shirt',
      description: null,
      category: Category.tops,
      colors: [' Black', 'black', 'Red'],
      brand: null,
      size: null,
      material: null,
      pattern: null,
      condition: Condition.clean,
      price: null,
      location: null,
      occasionTags: ['Party ', 'party'],
    );
    expect(fields['colors'], ['black', 'red']);
    expect(fields['occasion_tags'], ['party']);
  });

  testWidgets('a stored colour is one chip, and it is selected', (
    tester,
  ) async {
    await save(tester, _full, () async {
      final chip = find.widgetWithText(FilterChip, en.colorBlack);
      expect(chip, findsOneWidget);
      expect(tester.widget<FilterChip>(chip).selected, isTrue);
    });
  });

  testWidgets('an invalid field off screen stops the save and is shown', (
    tester,
  ) async {
    final bodies = await save(tester, _full, () async {
      final list = find.byType(Scrollable).first;
      await tester.scrollUntilVisible(
        _field(en.itemPrice),
        200,
        scrollable: list,
      );
      await tester.enterText(_field(en.itemPrice), '1,234');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      await tester.drag(list, const Offset(0, 5000));
      await tester.pumpAndSettle();
      expect(_field(en.itemPrice).hitTestable(), findsNothing);
    }, size: const Size(1170, 1500));
    await tester.pumpAndSettle();
    expect(bodies, isEmpty);
    expect(find.text(en.itemManualEnterNumber).hitTestable(), findsOneWidget);
  });

  testWidgets('a field changed back after a save that seemed to fail is sent', (
    tester,
  ) async {
    var lost = true;
    final bodies = await save(
      tester,
      _full,
      () => tester.enterText(_field(en.itemManualBrand), 'Other'),
      respond: (request) =>
          request.method == 'PUT' && lost ? throw Exception('lost') : _full,
    );
    expect(bodies, [
      {'brand': 'Other'},
    ]);

    lost = false;
    await tester.enterText(_field(en.itemManualBrand), 'Acme');
    await tester.tap(find.text(en.actionSave));
    await tester.pump(const Duration(milliseconds: 100));
    expect(bodies.last, {'brand': 'Acme'});
  });

  testWidgets('the saved item is cached even when the refetch fails', (
    tester,
  ) async {
    final container = ProviderContainer(retry: noRetry);
    var saved = false;
    Object? respond(RequestOptions request) {
      if (request.method == 'PUT') {
        saved = true;
        return {..._full, 'brand': 'Other'};
      }
      if (request.path.endsWith('/item-1')) {
        return saved ? throw Exception('down') : _full;
      }
      return {
        'items': [_full],
        'total': 1,
      };
    }

    container.listen(wardrobeProvider, (_, _) {});
    await save(
      tester,
      _full,
      () async {
        expect(
          container.read(wardrobeProvider.notifier).cached('item-1')?.brand,
          'Acme',
        );
        await tester.enterText(_field(en.itemManualBrand), 'Other');
      },
      respond: respond,
      container: container,
    );
    expect(
      container.read(wardrobeProvider.notifier).cached('item-1')?.brand,
      'Other',
    );
  });

  testWidgets('a photo that is already gone does not stop the save', (
    tester,
  ) async {
    final item = {
      ..._full,
      'item_images': [
        {'id': 'p1', 'image_url': 'https://cdn.example.com/1.png'},
        {'id': 'p2', 'image_url': 'https://cdn.example.com/2.png'},
      ],
    };
    final deleted = <String>[];
    await save(
      tester,
      item,
      () async {
        for (var i = 0; i < 2; i++) {
          await tester.tap(find.byTooltip(en.itemRemovePhoto).first);
          await tester.pump();
        }
      },
      respond: (request) {
        if (request.method == 'DELETE') {
          deleted.add(request.path.split('/').last);
          if (deleted.last == 'p1') throw refused(request, 404);
        }
        return item;
      },
    );
    expect(deleted, ['p1', 'p2']);
  });

  testWidgets("the piece's own colour is a chip that can be removed", (
    tester,
  ) async {
    final teal = find.widgetWithText(FilterChip, 'Teal');
    final bodies = await save(
      tester,
      {
        ..._full,
        'colors': ['black', 'teal'],
      },
      () async {
        expect(tester.widget<FilterChip>(teal).selected, isTrue);
        await tester.tap(teal);
      },
    );
    expect(bodies, [
      {
        'colors': ['black'],
      },
    ]);
  });

  testWidgets('the first of two invalid fields is shown', (tester) async {
    final bodies = await save(tester, _full, () async {
      final list = find.byType(Scrollable).first;
      await tester.enterText(_field(en.authName), ' ');
      await tester.scrollUntilVisible(
        _field(en.itemPrice),
        200,
        scrollable: list,
      );
      await tester.enterText(_field(en.itemPrice), '1,234');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      await tester.drag(list, const Offset(0, -5000));
      await tester.pumpAndSettle();
      expect(_field(en.authName).hitTestable(), findsNothing);
    }, size: const Size(1170, 1500));
    await tester.pumpAndSettle();
    expect(bodies, isEmpty);
    expect(find.text(en.itemManualEnterName).hitTestable(), findsOneWidget);
    expect(find.text(en.itemManualEnterNumber).hitTestable(), findsNothing);
  });
}
