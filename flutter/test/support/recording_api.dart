import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/network/api_client.dart';
import 'package:flutter_test/flutter_test.dart';

/// Routes [ApiClient] to [adapter] until the test ends. Interceptors are
/// dropped so no stored token is read.
void replaceNetwork(HttpClientAdapter adapter) {
  final dio = ApiClient.instance.dio;
  final interceptors = List<Interceptor>.of(dio.interceptors);
  final saved = dio.httpClientAdapter;
  dio.interceptors.clear();
  dio.httpClientAdapter = adapter;
  addTearDown(() {
    dio.interceptors
      // The saved list has Dio's built-in interceptor too.
      ..clear(keepImplyContentTypeInterceptor: false)
      ..addAll(interceptors);
    dio.httpClientAdapter = saved;
  });
}

/// The failure Dio reports for an answer with [status].
DioException refused(RequestOptions request, int status) =>
    DioException.badResponse(
      statusCode: status,
      requestOptions: request,
      response: Response(requestOptions: request, statusCode: status),
    );

/// Stands in for the server behind the real repositories, so a test can assert
/// the JSON that leaves the app.
class RecordingApi implements HttpClientAdapter {
  RecordingApi(this.respond);

  /// The `data` payload for a request. Throw to fail it.
  final Object? Function(RequestOptions request) respond;

  /// The `meta` of every answer, when set.
  Map<String, Object?>? meta;

  final List<Object?> putBodies = [];
  final List<Object?> postBodies = [];

  /// Answers [ApiClient] with [respond] until the test ends.
  static RecordingApi install(Object? Function(RequestOptions) respond) {
    final api = RecordingApi(respond);
    replaceNetwork(api);
    return api;
  }

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (options.method case 'PUT' || 'POST') {
      (options.method == 'PUT' ? putBodies : postBodies).add(
        jsonDecode(jsonEncode(options.data)),
      );
    }
    return ResponseBody.fromString(
      jsonEncode({'data': respond(options), 'meta': ?meta}),
      200,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
