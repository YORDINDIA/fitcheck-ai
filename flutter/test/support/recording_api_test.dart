import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/network/api_client.dart';
import 'package:flutter_test/flutter_test.dart';

import 'recording_api.dart';

void main() {
  final dio = ApiClient.instance.dio;
  final interceptors = List<Interceptor>.of(dio.interceptors);
  final adapter = dio.httpClientAdapter;

  // Dio keeps its built-in interceptor on a plain clear(), so putting the
  // saved list back doubled it in every test.
  for (final run in [1, 2]) {
    test('the client is left as it was found, run $run', () {
      expect(dio.interceptors, interceptors);
      expect(dio.httpClientAdapter, same(adapter));
      replaceNetwork(RecordingApi((_) => null));
      expect(dio.interceptors.length, lessThan(interceptors.length));
    });
  }
}
