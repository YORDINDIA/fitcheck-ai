import 'dart:math';

import 'package:fitcheck_ai/features/wardrobe/models/batch_extraction_models.dart';
import 'package:fitcheck_ai/features/wardrobe/models/extraction_events.dart';
import 'package:fitcheck_ai/features/wardrobe/models/item_model.dart';
import 'package:flutter_test/flutter_test.dart';

typedef Piece = ({String id, int version});

List<Piece> merge(
  List<Piece> current,
  List<Piece> incoming, {
  bool complete = false,
}) => mergeById(
  current,
  incoming,
  idOf: (p) => p.id,
  merge: (_, next) => next,
  complete: complete,
);

void main() {
  const url = 'https://cdn.example.com/p1.png';

  test('every URL and base64 combination picks one source, in both models', () {
    for (final u in [null, '', url]) {
      for (final b in [null, '', 'QUJD']) {
        final expected = u == url
            ? url
            : (b == 'QUJD' ? 'data:image/png;base64,QUJD' : null);
        final json = {
          'temp_id': 'p1',
          'image_id': 'a',
          'category': 'tops',
          'generated_image_url': u,
          'generated_image_base64': b,
        };
        final reason = 'url=$u base64=$b';
        expect(generatedImageSource(json), expected, reason: reason);
        expect(
          BatchExtractedItem.fromJson(json).generatedImageUrl,
          expected,
          reason: reason,
        );
        expect(
          DetectedItemDataWithImage.fromJson(json).generatedImageUrl,
          expected,
          reason: reason,
        );
        final poll = BatchJobStatusResponse.fromJson({
          'job_id': 'j',
          'status': 'completed',
          'total_images': 1,
          'items': [json],
        });
        expect(
          poll.detectedItems!.single.generatedImageUrl,
          expected,
          reason: 'status poll, $reason',
        );
      }
    }
  });

  test('replaying any part of a history changes nothing', () {
    final random = Random(67);
    for (var run = 0; run < 500; run++) {
      // Disjoint payloads, like one image_extraction_complete per photo.
      final payloads = [
        for (var photo = 0; photo < random.nextInt(5); photo++)
          [
            for (var n = 0; n < random.nextInt(4); n++)
              (id: 'p$photo-$n', version: 0),
          ],
      ];
      final once = payloads.fold(<Piece>[], merge);
      expect(once, payloads.expand((p) => p));

      var replayed = once;
      for (var i = 0; i < 6 && payloads.isNotEmpty; i++) {
        replayed = merge(replayed, payloads[random.nextInt(payloads.length)]);
      }
      expect(replayed, once, reason: 'run $run');
    }
  });

  test('a partial payload keeps order; a complete one takes the server\'s', () {
    final random = Random(68);
    for (var run = 0; run < 500; run++) {
      List<Piece> pick(int version) => [
        for (var n = 0; n < 8; n++)
          if (random.nextBool()) (id: 'p$n', version: version),
      ]..shuffle(random);
      final current = pick(0);
      final incoming = pick(1);
      final currentIds = [for (final p in current) p.id];
      final incomingIds = [for (final p in incoming) p.id];

      final partial = merge(current, incoming);
      expect(partial.map((p) => p.id), [
        ...currentIds,
        ...incomingIds.where((id) => !currentIds.contains(id)),
      ]);
      for (final p in partial) {
        expect(p.version, incomingIds.contains(p.id) ? 1 : 0);
      }

      expect(merge(current, incoming, complete: true), incoming);
    }
  });

  test('pieces that share an id inside one payload both stay', () {
    const pair = [(id: 'unknown', version: 1), (id: 'unknown', version: 2)];
    expect(merge(const [], pair), pair);
    expect(merge(pair, pair, complete: true), pair);
  });
}
