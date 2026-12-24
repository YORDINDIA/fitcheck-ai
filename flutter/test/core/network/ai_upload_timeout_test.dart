import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/constants/api_constants.dart';
import 'package:fitcheck_ai/core/exceptions/app_exceptions.dart';
import 'package:fitcheck_ai/core/network/api_client.dart';
import 'package:fitcheck_ai/core/network/job_start.dart';
import 'package:fitcheck_ai/features/photoshoot/models/photoshoot_models.dart';
import 'package:fitcheck_ai/features/photoshoot/repositories/photoshoot_repository.dart';
import 'package:fitcheck_ai/features/wardrobe/models/batch_extraction_models.dart';
import 'package:fitcheck_ai/features/wardrobe/repositories/batch_extraction_repository.dart';
import 'package:fitcheck_ai/features/wardrobe/repositories/item_repository.dart';
import 'package:flutter_test/flutter_test.dart';

/// Records each request and answers with a started job.
class _RecordingAdapter implements HttpClientAdapter {
  final List<RequestOptions> requests = [];

  /// Plays the network: reads the body at its own pace. Null reads nothing.
  Future<void> Function(Stream<Uint8List> body)? onBody;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    if (onBody case final read? when requestStream != null) {
      await read(requestStream);
    }
    return ResponseBody.fromString(
      '{"job_id":"j","session_id":"s","status":"pending","total_images":1,"sse_url":"/e"}',
      202,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late List<Interceptor> savedInterceptors;
  late HttpClientAdapter savedAdapter;
  final adapter = _RecordingAdapter();

  setUp(() {
    final dio = ApiClient.instance.dio;
    savedInterceptors = List<Interceptor>.of(dio.interceptors);
    savedAdapter = dio.httpClientAdapter;
    // Drop auth and refresh interceptors so the test never reads stored tokens.
    dio.interceptors.clear();
    dio.httpClientAdapter = adapter;
    adapter
      ..requests.clear()
      ..onBody = null;
  });

  tearDown(() {
    ApiClient.instance.dio
      ..interceptors.clear()
      ..interceptors.addAll(savedInterceptors)
      ..httpClientAdapter = savedAdapter;
  });

  final photo = File('${Directory.systemTemp.path}/ai_upload_timeout.jpg');
  setUpAll(() => photo.writeAsBytesSync([1, 2, 3]));
  tearDownAll(() => photo.deleteSync());

  final starts = <String, Future<Object?> Function()>{
    'batch extraction': () => BatchExtractionRepository().startBatchExtraction(
      images: const [BatchImageInput(imageId: 'a', imageBase64: 'QUJD')],
    ),
    'single extraction': () =>
        ItemRepository().extractItemsFromImageAsync(photo),
    'photoshoot': () => PhotoshootRepository().startGeneration(
      photos: const ['QUJD'],
      useCase: PhotoshootUseCase.values.first,
    ),
  };
  for (final MapEntry(key: name, value: start) in starts.entries) {
    test('$name gets a long upload but a normal wait for its job id', () async {
      await start();

      final request = adapter.requests.single;
      expect(request.sendTimeout, ApiConstants.aiSendTimeout);
      expect(request.receiveTimeout, ApiConstants.receiveTimeout);
    });
  }

  test('a synchronous photoshoot keeps the long wait for its images', () async {
    await PhotoshootRepository().generateSync(
      photos: const ['QUJD'],
      useCase: PhotoshootUseCase.values.first,
    );

    final request = adapter.requests.single;
    expect(request.sendTimeout, ApiConstants.aiSendTimeout);
    expect(request.receiveTimeout, ApiConstants.aiReceiveTimeout);
  });

  group('an abandoned start', () {
    Future<Object?> begin(JobStart start) =>
        BatchExtractionRepository().startBatchExtraction(
          images: [BatchImageInput(imageId: 'a', imageBase64: 'QUJD' * 2000)],
          start: start,
        );

    test('aborts an upload that is still on its way', () async {
      final halfway = Completer<void>();
      adapter.onBody = (body) async {
        await body.first;
        halfway.complete();
        await Completer<void>().future; // the rest never gets through
      };
      final start = JobStart();
      final request = begin(start);
      final refused = expectLater(
        request,
        throwsA(
          isA<NetworkException>().having(
            (e) => e.errorCode,
            'errorCode',
            'REQUEST_CANCELLED',
          ),
        ),
      );
      await halfway.future;

      start.abandon();
      await refused;
    });

    test('still reads the job id once the photos are in', () async {
      final sent = Completer<void>();
      final answer = Completer<void>();
      adapter.onBody = (body) async {
        await body.drain<void>();
        sent.complete();
        await answer.future;
      };
      final start = JobStart();
      final cancelled = <Object?>[];
      final job = start.run(
        () => begin(start),
        cancel: (job) async => cancelled.add(job),
      );
      await sent.future;

      start.abandon();
      answer.complete();

      expect(await job, isNull);
      expect((cancelled.single! as BatchExtractionResponse).jobId, 'j');
    });
  });
}
