import 'dart:math';

import 'package:fitcheck_ai/core/utils/changed_fields.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('null, empty and equal lists', () {
    final before = <String, Object?>{
      'kept': ['a', 'b'],
      'emptied': ['a'],
      'cleared': 'x',
      'absent': null,
    };
    final after = <String, Object?>{
      'kept': ['a', 'b'],
      'emptied': <String>[],
      'cleared': null,
      'absent': null,
    };
    expect(changedFields(before, after), {
      'emptied': <String>[],
      'cleared': null,
    });
  });

  test('an unconfirmed field is sent even when it looks unchanged', () {
    final fields = <String, Object?>{'a': 'x', 'b': 'y'};
    expect(changedFields(fields, fields, unconfirmed: {'a'}), {'a': 'x'});
  });

  test('applying the change to the stored fields gives the form, and nothing '
      'unchanged is sent', () {
    final random = Random(7);
    const values = <Object?>[
      null,
      '',
      'x',
      1.5,
      true,
      <String>[],
      <String>['a'],
      <String>['a', 'b'],
      <String>['b', 'a'],
    ];
    // Fresh lists, so identity cannot stand in for equality.
    Object? pick() {
      final value = values[random.nextInt(values.length)];
      return value is List<String> ? [...value] : value;
    }

    for (var run = 0; run < 2000; run++) {
      final keys = [for (var i = 0; i < random.nextInt(6); i++) 'k$i'];
      final before = {for (final k in keys) k: pick(), 'other': pick()};
      final after = {for (final k in keys) k: pick()};

      final changes = changedFields(before, after);

      expect({...before, ...changes}, {'other': before['other'], ...after});
      expect(changes.containsKey('other'), isFalse);
      for (final MapEntry(:key, :value) in changes.entries) {
        expect(value, isNot(equals(before[key])));
      }
    }
  });
}
