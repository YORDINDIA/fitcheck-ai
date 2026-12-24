import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:fitcheck_ai/core/services/sse_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// Runs the real [SSEService.connect] over a response body delivered in the
/// given [chunks].
Future<List<String>> parse(List<List<int>> chunks) async {
  final events = await http.runWithClient(
    // Quiet: every connect logs that Supabase is not initialised here.
    () => runZoned(
      () => SSEService.instance.connect('/events', maxRetries: 1).toList(),
      zoneSpecification: ZoneSpecification(print: (_, _, _, _) {}),
    ),
    () => MockClient.streaming(
      (_, _) async => http.StreamedResponse(Stream.fromIterable(chunks), 200),
    ),
  );
  return [for (final e in events) '${e.type}|${e.id}|${jsonEncode(e.data)}'];
}

/// Multi-line data, a comment ping, 2-, 3- and 4-byte UTF-8, and a terminal
/// event, with the given line ending.
String stream(String eol) => [
  ': ping',
  '',
  'id: 1',
  'event: image_extraction_complete',
  'data: {"name":"Été कमीज़ 👗"}',
  '',
  'id: 2',
  'event: note',
  'data: first',
  'data: second',
  '',
  '',
  'id: 3',
  'event: job_complete',
  'data: {"items":[{"temp_id":"p1"}]}',
  '',
  '',
].join(eol);

void main() {
  const expected = [
    'image_extraction_complete|1|{"name":"Été कमीज़ 👗"}',
    'note|2|{"message":"first\\nsecond"}',
    'job_complete|3|{"items":[{"temp_id":"p1"}]}',
  ];

  test('a CRLF split across two chunks keeps the event and its data', () async {
    expect(
      await parse([
        utf8.encode('event: job_complete\r'),
        utf8.encode('\ndata: {"items":[]}\r\n\r\n'),
      ]),
      ['job_complete|null|{"items":[]}'],
    );
  });

  for (final (name, eol) in [('LF', '\n'), ('CRLF', '\r\n'), ('CR', '\r')]) {
    final bytes = utf8.encode(stream(eol));

    test('$name: every two-way split parses like the whole stream', () async {
      expect(await parse([bytes]), expected);
      for (var i = 0; i <= bytes.length; i++) {
        expect(
          await parse([bytes.sublist(0, i), bytes.sublist(i)]),
          expected,
          reason: 'split at byte $i',
        );
      }
    });

    test('$name: any chunking parses like the whole stream', () async {
      expect(await parse([for (final b in bytes) [b]]), expected);
      final random = Random(12);
      for (var run = 0; run < 150; run++) {
        final maxChunk = 1 + random.nextInt(40);
        final chunks = <List<int>>[];
        for (var at = 0; at < bytes.length;) {
          // Zero-length chunks included.
          final end = min(bytes.length, at + random.nextInt(maxChunk + 1));
          chunks.add(bytes.sublist(at, end));
          at = end;
        }
        expect(
          await parse(chunks),
          expected,
          reason: 'run $run, chunk sizes ${chunks.map((c) => c.length)}',
        );
      }
    });
  }

  test('the size cap applies per event, however the bytes arrive', () async {
    // Three 2 MB events in one read: 6 MB buffered, none over the 4 MB cap.
    final big = 'x' * (2 * 1024 * 1024);
    final body = utf8.encode(
      '${'event: note\ndata: $big\n\n' * 3}event: job_complete\ndata: {}\n\n',
    );
    expect(await parse([body]), hasLength(4));

    final tooBig = utf8.encode('event: job_complete\ndata: $big$big$big\n\n');
    for (final chunks in [
      [tooBig],
      [tooBig.sublist(0, 100), tooBig.sublist(100)],
      [tooBig.sublist(0, tooBig.length - 1), tooBig.sublist(tooBig.length - 1)],
    ]) {
      expect(await parse(chunks), [startsWith('error|')]);
    }
  });
}
