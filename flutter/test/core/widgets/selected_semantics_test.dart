import 'package:fitcheck_ai/core/i18n/l10n.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/domain/enums/category.dart';
import 'package:fitcheck_ai/domain/enums/condition.dart' as domain;
import 'package:fitcheck_ai/features/outfits/providers/outfit_builder_provider.dart';
import 'package:fitcheck_ai/features/outfits/views/outfit_builder_page.dart';
import 'package:fitcheck_ai/features/subscription/views/widgets/plan_card.dart';
import 'package:fitcheck_ai/features/wardrobe/models/batch_extraction_models.dart';
import 'package:fitcheck_ai/features/wardrobe/models/item_model.dart';
import 'package:fitcheck_ai/features/wardrobe/providers/item_add_provider.dart';
import 'package:fitcheck_ai/features/wardrobe/widgets/ai_extraction_widget.dart';
import 'package:fitcheck_ai/features/wardrobe/widgets/extracted_item_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

/// A card that can be picked says so with the selected flag, which the
/// platform reads in its own language, never with an English word.
void main() {
  Future<ProviderContainer> pump(WidgetTester tester, Widget child) async {
    tester.view.physicalSize = const Size(1200, 3000);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.reset);
    final container = ProviderContainer(
      retry: noRetry,
      overrides: [
        builderPickerItemsProvider.overrideWith(
          (ref) async => [
            for (final name in ['Hemd', 'Hose'])
              ItemModel(
                id: name,
                userId: 'u1',
                name: name,
                category: Category.tops,
                condition: domain.Condition.clean,
              ),
          ],
        ),
      ],
    );
    addTearDown(container.dispose);
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          locale: const Locale('de'),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: MediaQuery(
            data: const MediaQueryData(disableAnimations: true),
            child: Scaffold(body: child),
          ),
        ),
      ),
    );
    await tester.pump();
    return container;
  }

  /// The card's node: the one button whose first line is [label].
  void expectCard(
    WidgetTester tester,
    String label, {
    required bool selected,
  }) {
    final node = tester.getSemantics(
      find.bySemanticsLabel(RegExp('^${RegExp.escape(label)}(\\n|\$)')).first,
    );
    expect(node, isSemantics(isButton: true, isSelected: selected));
  }

  /// The checkbox on a review card: its state is the checked flag.
  void expectCheckbox(WidgetTester tester, {required bool checked}) => expect(
    tester.getSemantics(find.byType(Checkbox)),
    isSemantics(label: 'Hemd', hasCheckedState: true, isChecked: checked),
  );

  testWidgets('plan sheets', (tester) async {
    final semantics = tester.ensureSemantics();
    await pump(
      tester,
      SizedBox(
        height: 400,
        child: PlanOptions(
          options: [
            for (final id in ['plus', 'pro'])
              PlanOption(
                id: id,
                title: id,
                price: r'$5',
                period: '/month',
                note: '',
                features: const ['A', 'B'],
              ),
          ],
          selectedId: 'pro',
          onSelect: (_) {},
        ),
      ),
    );
    expectCard(tester, r'plus, $5 a month. A, B.', selected: false);
    expectCard(tester, r'pro, $5 a month. A, B.', selected: true);
    semantics.dispose();
  });

  testWidgets('outfit builder tiles', (tester) async {
    final semantics = tester.ensureSemantics();
    final container = await pump(tester, const OutfitBuilderPage());
    await tester.pump();
    final piece = (await container.read(
      builderPickerItemsProvider.future,
    )).first;
    container.read(outfitBuilderProvider.notifier).toggle(piece);
    await tester.pump();
    expectCard(tester, 'Hose', selected: false);
    expect(
      find.semantics.byPredicate(
        (node) =>
            node.label.startsWith('Hemd\n') &&
            node.flagsCollection.isSelected.toBoolOrNull() == true,
      ),
      findsOne,
    );
    semantics.dispose();
  });

  for (final included in [true, false]) {
    testWidgets('batch review card, included: $included', (tester) async {
      final semantics = tester.ensureSemantics();
      await pump(
        tester,
        SizedBox(
          width: 200,
          height: 300,
          child: ExtractedItemCard(
            item: BatchExtractedItem(
              id: 't',
              sourceImageId: 's',
              name: 'Hemd',
              category: Category.tops,
              includeInWardrobe: included,
            ),
            sourceImagePath: '',
            onToggleSelection: () {},
          ),
        ),
      );
      expectCard(tester, 'Hemd', selected: included);
      expectCheckbox(tester, checked: included);
      semantics.dispose();
    });

    testWidgets('single review card, included: $included', (tester) async {
      final semantics = tester.ensureSemantics();
      final container = await pump(
        tester,
        const ExtractionResultsView(session: 0),
      );
      container
          .read(itemAddProvider(0).notifier)
          .debugSetState(
            ItemAddState(
              items: [
                DetectedItemDataWithImage(
                  tempId: 't',
                  category: 'tops',
                  name: 'Hemd',
                  confidence: 1,
                  includeInWardrobe: included,
                ),
              ],
            ),
          );
      await tester.pump();
      expectCard(tester, 'Hemd', selected: included);
      expectCheckbox(tester, checked: included);
      semantics.dispose();
    });
  }
}
