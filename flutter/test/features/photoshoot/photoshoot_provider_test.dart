import 'dart:async';
import 'dart:io';

import 'package:fitcheck_ai/core/exceptions/app_exceptions.dart';
import 'package:fitcheck_ai/core/network/job_start.dart';
import 'package:fitcheck_ai/core/providers.dart' show noRetry;
import 'package:fitcheck_ai/core/services/ai_consent_service.dart';
import 'package:fitcheck_ai/core/services/sse_service.dart';
import 'package:fitcheck_ai/features/photoshoot/models/photoshoot_models.dart';
import 'package:fitcheck_ai/features/photoshoot/photoshoot_l10n.dart';
import 'package:fitcheck_ai/features/photoshoot/providers/photoshoot_provider.dart';
import 'package:fitcheck_ai/features/photoshoot/repositories/photoshoot_repository.dart';
import 'package:fitcheck_ai/features/photoshoot/views/photoshoot_configure_step.dart';
import 'package:fitcheck_ai/features/photoshoot/views/photoshoot_generating_step.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:fitcheck_ai/l10n/generated/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:fitcheck_ai/core/services/notification_service.dart'
    show scaffoldMessengerKey;

class FakeAiConsentService extends AiConsentService {
  @override
  Future<bool> ensureConsent({required String featureLabel}) async => true;
}

class FakePhotoshootRepository extends PhotoshootRepository {
  final events = StreamController<ServerSentEvent>.broadcast();

  PhotoshootJobResponse jobResponse = const PhotoshootJobResponse(
    jobId: 'job-1',
    status: 'pending',
  );
  late final retryStarted = Completer<void>();
  late final retryResult = Completer<PhotoshootResult>();
  Object? startError;

  /// Holds a start request "on the wire" until completed.
  Completer<void>? startGate;
  final cancelled = <String>[];
  Object? cancelError;
  Object? usageError;
  PhotoshootJobStatusResponse? statusToReturn;

  /// Holds status fetches in flight so races are deterministic.
  Completer<void>? statusGate;

  /// Job id of every status fetch.
  final statusCalls = <String>[];

  @override
  Future<PhotoshootUsage> getUsage() async {
    if (usageError != null) throw usageError!;
    return const PhotoshootUsage(remaining: 10);
  }

  @override
  Future<PhotoshootJobResponse> startGeneration({
    required List<String> photos,
    required PhotoshootUseCase useCase,
    String? customPrompt,
    int numImages = 10,
    int batchSize = 10,
    PhotoshootAspectRatio aspectRatio = PhotoshootAspectRatio.square,
    JobStart? start,
  }) async {
    final response = jobResponse;
    await startGate?.future;
    if (startError != null) throw startError!;
    return response;
  }

  @override
  Stream<ServerSentEvent> subscribeToEvents(String jobId) => events.stream;

  @override
  Future<PhotoshootResult> generateSync({
    required List<String> photos,
    required PhotoshootUseCase useCase,
    String? customPrompt,
    int numImages = 1,
    PhotoshootAspectRatio aspectRatio = PhotoshootAspectRatio.square,
  }) {
    retryStarted.complete();
    return retryResult.future;
  }

  @override
  Future<void> cancelJob(String jobId) async {
    if (cancelError != null) throw cancelError!;
    cancelled.add(jobId);
  }

  @override
  Future<PhotoshootJobStatusResponse> getJobStatus(String jobId) async {
    statusCalls.add(jobId);
    final gate = statusGate;
    if (gate != null) await gate.future;
    return statusToReturn!;
  }
}

const _twoImages = [
  GeneratedImage(id: 'img_1', index: 0, imageUrl: 'https://cdn.example/1.png'),
  GeneratedImage(id: 'img_2', index: 1, imageUrl: 'https://cdn.example/2.png'),
];

ServerSentEvent _jobComplete(String jobId) => ServerSentEvent(
  type: 'job_complete',
  data: {
    'job_id': jobId,
    'session_id': 'ps_1',
    'generated_count': 2,
    'failed_count': 0,
    'failed_indices': <int>[],
    'partial_success': false,
  },
);

Future<void> _settle([int ms = 50]) =>
    Future<void>.delayed(Duration(milliseconds: ms));

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late FakePhotoshootRepository repo;
  late ProviderContainer container;
  late File photo;

  setUp(() async {
    PhotoshootNotifier.pollInterval = const Duration(milliseconds: 20);
    final dir = await Directory.systemTemp.createTemp('photoshoot_test');
    addTearDown(() => dir.deleteSync(recursive: true));
    photo = File('${dir.path}/photo.jpg')
      ..writeAsBytesSync(const [0xFF, 0xD8, 0xFF, 0xE0]);

    repo = FakePhotoshootRepository();
    container = ProviderContainer(
      retry: noRetry,
      overrides: [
        aiConsentServiceProvider.overrideWithValue(FakeAiConsentService()),
        photoshootRepositoryProvider.overrideWithValue(repo),
      ],
    );
    // The tab keeps the autoDispose state alive by watching it.
    container.listen(photoshootProvider, (_, _) {});
    await _settle(10);
  });

  tearDown(() {
    container.dispose();
  });

  PhotoshootNotifier notifier() => container.read(photoshootProvider.notifier);
  PhotoshootState state() => container.read(photoshootProvider);

  Future<void> startJob({int numImages = 2}) async {
    notifier()
      ..addPhotos([photo])
      ..goToConfigure()
      ..setNumImages(numImages);
    expect(await notifier().generate(), PhotoshootStart.started);
  }

  test('job_complete fills the gallery from the job status', () async {
    await startJob();
    repo.events.add(
      const ServerSentEvent(
        type: 'image_complete',
        data: {
          'id': 'img_1',
          'index': 0,
          'image_url': 'https://cdn.example/1.png',
          'total_count': 2,
        },
      ),
    );
    await _settle();
    expect(state().images, hasLength(1));
    expect(state().progress, 55);

    repo.statusToReturn = const PhotoshootJobStatusResponse(
      jobId: 'job-1',
      status: 'complete',
      generatedCount: 2,
      totalCount: 2,
      images: _twoImages,
    );
    repo.events.add(_jobComplete('job-1'));
    await _settle(150);

    expect(state().step, PhotoshootStep.results);
    expect(state().images, hasLength(2));
    expect(state().sessionId, 'ps_1');
  });

  test(
    'a job that reports completed reaches results through the poll fallback',
    () async {
      await startJob();
      repo.statusToReturn = const PhotoshootJobStatusResponse(
        jobId: 'job-1',
        status: 'completed',
        generatedCount: 2,
        totalCount: 2,
        images: _twoImages,
      );
      repo.events.add(const ServerSentEvent(type: 'error'));
      await _settle(150);

      expect(state().step, PhotoshootStep.results);
      expect(state().images, hasLength(2));
    },
  );

  test('a second completion signal after job_complete is ignored', () async {
    await startJob();
    repo.statusToReturn = const PhotoshootJobStatusResponse(
      jobId: 'job-1',
      status: 'complete',
      generatedCount: 2,
      totalCount: 2,
      images: _twoImages,
    );
    repo.statusGate = Completer<void>();

    // SSE error -> the poll fallback starts a status fetch (call 1).
    repo.events.add(const ServerSentEvent(type: 'error'));
    await _settle(20);
    // job_complete while the poll fetch waits: the completion reconcile
    // fetches too (call 2).
    repo.events.add(_jobComplete('job-1'));
    await _settle(20);

    // Both fetches resolve 'complete'; the poll's completion re-entry must be
    // swallowed (no third fetch, no second snackbar or analytics event).
    repo.statusGate!.complete();
    repo.statusGate = null;
    await _settle(150);

    expect(state().step, PhotoshootStep.results);
    expect(state().images, hasLength(2));
    expect(repo.statusCalls, hasLength(2));
  });

  test('a stale job poll stops after the job id changes', () async {
    await startJob();
    repo.statusToReturn = const PhotoshootJobStatusResponse(
      jobId: 'job-1',
      status: 'processing',
      generatedCount: 1,
      totalCount: 2,
      images: [
        GeneratedImage(id: 'old', index: 0, imageUrl: 'https://cdn/old.png'),
      ],
    );
    repo.statusGate = Completer<void>();
    repo.events.add(const ServerSentEvent(type: 'error'));
    await _settle(20);
    expect(repo.statusCalls, ['job-1']);

    // Cancel, then start again while job-1's poll fetch is still in flight.
    expect(await notifier().cancel(), isTrue);
    repo.jobResponse = const PhotoshootJobResponse(
      jobId: 'job-2',
      status: 'pending',
    );
    expect(await notifier().generate(), PhotoshootStart.started);
    expect(state().jobId, 'job-2');

    repo.statusGate!.complete();
    repo.statusGate = null;
    await _settle(150);

    // job-1's images never reach job-2, and job-1 is never polled again.
    expect(state().images, isEmpty);
    expect(state().isGenerating, isTrue);
    expect(repo.statusCalls, ['job-1']);
  });

  for (final reset in [false, true]) {
    testWidgets(
      'retry failure reports only in its original flow (reset: $reset)',
      (tester) async {
        await tester.pumpWidget(
          MaterialApp(
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            locale: const Locale('en'),
            scaffoldMessengerKey: scaffoldMessengerKey,
            home: const Scaffold(body: SizedBox()),
          ),
        );
        await tester.runAsync(() async {
          await startJob();
          repo.statusToReturn = const PhotoshootJobStatusResponse(
            jobId: 'job-1',
            status: 'complete',
            generatedCount: 1,
            totalCount: 2,
            images: [
              GeneratedImage(
                id: 'img_1',
                index: 0,
                imageUrl: 'https://cdn.example/1.png',
              ),
            ],
            failedIndices: [1],
            failedCount: 1,
            partialSuccess: true,
          );
          repo.events.add(
            const ServerSentEvent(
              type: 'job_complete',
              data: {
                'session_id': 'ps_1',
                'failed_count': 1,
                'failed_indices': [1],
                'partial_success': true,
              },
            ),
          );
          await _settle(150);
          expect(state().failedIndices, [1]);
        });
        // Let the partial-success snackbar appear before retrying, so the
        // failure must wait for its dismissal animation.
        await tester.pumpAndSettle();
        expect(find.text('Partly done'), findsOneWidget);
        final retry = notifier().retryFailedSlot(1);
        await repo.retryStarted.future;
        if (reset) notifier().reset();
        repo.retryResult.completeError(Exception('late retry failure'));
        await retry;
        await tester.pumpAndSettle();
        expect(
          find.text('Retry failed'),
          reset ? findsNothing : findsOneWidget,
        );
        expect(state().retryingIndex, isNull);
        if (reset) expect(state().step, PhotoshootStep.upload);
        await tester.pumpWidget(const SizedBox());
      },
    );
  }

  test('a failed cancel keeps the running job on screen', () async {
    await startJob();
    repo.cancelError = const ServerException(message: 'boom', statusCode: 500);

    expect(await notifier().cancel(), isFalse);

    expect(state().step, PhotoshootStep.generating);
    expect(state().jobId, 'job-1');
    expect(state().cancelling, isFalse);
    // The job still reports progress.
    repo.events.add(
      const ServerSentEvent(
        type: 'image_complete',
        data: {'id': 'a', 'index': 0, 'image_url': 'https://cdn/a.png'},
      ),
    );
    await _settle();
    expect(state().images, hasLength(1));
  });

  test('a 429 plan limit asks for the referral dialog', () async {
    repo.startError = RateLimitException.defaultError();
    notifier()
      ..addPhotos([photo])
      ..goToConfigure();

    expect(await notifier().generate(), PhotoshootStart.limitReached);
    expect(state().step, PhotoshootStep.configure);
    expect(state().error, isNull);
  });

  test('server busy is an error, not a limit', () async {
    repo.startError = const RateLimitException(
      message: 'Busy',
      errorCode: 'SERVER_BUSY',
    );
    notifier()
      ..addPhotos([photo])
      ..goToConfigure();

    expect(await notifier().generate(), PhotoshootStart.notStarted);
    expect(state().step, PhotoshootStep.generating);
    expect(state().error, isA<RateLimitException>());
  });

  test('a failed usage fetch does not block generation', () async {
    repo.usageError = const NetworkException(message: 'offline');
    await notifier().fetchUsage();

    expect(state().usage, isNull);
    expect(state().usageError, isNotNull);
    expect(state().remainingToday, PhotoshootNotifier.maxImages);
  });

  test(
    'a failed start stays on generating with the error, not running',
    () async {
      repo.startError = const NetworkException(message: 'offline');
      notifier()
        ..addPhotos([photo])
        ..goToConfigure();

      expect(await notifier().generate(), PhotoshootStart.notStarted);
      expect(state().step, PhotoshootStep.generating);
      expect(state().isGenerating, isFalse);
      expect(state().error, isA<NetworkException>());
    },
  );

  test('a failed job stays on generating with the error', () async {
    await startJob();
    repo.events.add(
      ServerSentEvent(type: 'job_failed', data: {'error': 'Provider down'}),
    );
    await _settle();

    expect(state().step, PhotoshootStep.generating);
    expect(state().isGenerating, isFalse);
    expect(state().error, isNotNull);
  });

  group('while the photos upload', () {
    late Completer<void> wire;
    late Future<PhotoshootStart> start;

    setUp(() async {
      wire = Completer<void>();
      repo.startGate = wire;
      notifier()
        ..addPhotos([photo])
        ..goToConfigure()
        ..setNumImages(2);
      start = notifier().generate();
      await _settle();
      expect(state().isGenerating, isTrue);
      expect(state().jobId, isEmpty);
    });

    test('cancel returns to the options and cancels the late job', () async {
      expect(await notifier().cancel(), isTrue);
      expect(state().step, PhotoshootStep.configure);
      expect(state().isGenerating, isFalse);

      wire.complete();
      expect(await start, PhotoshootStart.notStarted);
      expect(repo.cancelled, ['job-1']);
      expect(state().step, PhotoshootStep.configure);
      expect(state().jobId, isEmpty);
    });

    test('a new run after cancel is not taken over by the old one', () async {
      await notifier().cancel();
      repo
        ..startGate = null
        ..jobResponse = const PhotoshootJobResponse(
          jobId: 'job-2',
          status: 'pending',
        );
      expect(await notifier().generate(), PhotoshootStart.started);

      wire.complete();
      await start;
      expect(state().jobId, 'job-2');
      expect(repo.cancelled, ['job-1']);
    });

    test('a cancelled start that then fails shows no error', () async {
      await notifier().cancel();
      repo.startError = Exception('connection closed');
      wire.complete();

      expect(await start, PhotoshootStart.notStarted);
      expect(state().error, isNull);
      expect(state().step, PhotoshootStep.configure);
    });

    // Signing out redirects away from the page, which disposes the session
    // the same way as leaving it.
    test('leaving the tab or signing out cancels the late job', () async {
      container.invalidate(photoshootProvider);
      await _settle();
      wire.complete();
      await start;
      expect(repo.cancelled, ['job-1']);
    });
  });

  test('a second start is rejected while a run is in flight', () async {
    await startJob();

    expect(await notifier().generate(), PhotoshootStart.notStarted);
    expect(state().step, PhotoshootStep.generating);
    expect(state().isGenerating, isTrue);
  });

  test('back to options is rejected while a run is in flight', () async {
    await startJob();

    notifier().backToOptions();

    expect(state().step, PhotoshootStep.generating);
    expect(state().isGenerating, isTrue);
  });

  test('back to options after a failed run returns to configure', () async {
    repo.startError = const NetworkException(message: 'offline');
    notifier()
      ..addPhotos([photo])
      ..goToConfigure();
    await notifier().generate();

    notifier().backToOptions();

    expect(state().step, PhotoshootStep.configure);
    expect(state().error, isNull);
  });

  Future<void> pumpGenerating(WidgetTester tester) => tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: const MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: Scaffold(
          body: SingleChildScrollView(child: PhotoshootGeneratingStep()),
        ),
      ),
    ),
  );

  testWidgets('photo formats are read aloud in the app language', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    tester.view.physicalSize = const Size(1170, 4000);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => _settle());
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(
          locale: Locale('de'),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: Scaffold(
            body: SingleChildScrollView(child: PhotoshootConfigureStep()),
          ),
        ),
      ),
    );

    final de = lookupAppLocalizations(const Locale('de'));
    expect(de.aspectSquare, isNot('Square'));
    // The selected state is a flag, which the platform reads in its language.
    // A label ends with the text drawn on the card.
    void expectChoice(String label, {required bool selected}) => expect(
      tester.getSemantics(find.bySemanticsLabel(RegExp('^$label\n'))),
      isSemantics(isButton: true, isSelected: selected),
      reason: label,
    );
    final format = container.read(photoshootProvider).aspectRatio;
    for (final ratio in PhotoshootAspectRatio.values) {
      final label = '${ratio.localizedLabel(de)}, ${ratio.ratio}';
      expect(
        tester
            .getSemantics(find.bySemanticsLabel(RegExp('^$label')))
            .label,
        '$label\n${ratio.ratio}',
      );
      expectChoice(label, selected: ratio == format);
    }
    final useCase = container.read(photoshootProvider).useCase;
    for (final option in PhotoshootUseCase.values) {
      expectChoice(option.localizedLabel(de), selected: option == useCase);
    }
    semantics.dispose();
  });

  testWidgets('Cancel works while the photos upload', (tester) async {
    tester.view.physicalSize = const Size(1170, 2532);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.runAsync(() async {
      repo.startGate = Completer<void>();
      notifier()
        ..addPhotos([photo])
        ..goToConfigure();
      unawaited(notifier().generate());
      await _settle();
    });
    await pumpGenerating(tester);

    await tester.tap(find.text('Cancel'));

    expect(state().step, PhotoshootStep.configure);
  });

  testWidgets('a failed run shows the whole message', (tester) async {
    const message =
        'This photoshoot was interrupted by a server restart and cannot '
        'resume. Please start a new one.';
    tester.view.physicalSize = const Size(1170, 2532);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.runAsync(() async {
      await startJob();
      repo.events.add(
        const ServerSentEvent(type: 'job_failed', data: {'error': message}),
      );
      await _settle();
    });
    await pumpGenerating(tester);

    final paragraph = tester.renderObject<RenderParagraph>(find.text(message));
    expect(paragraph.didExceedMaxLines, isFalse);
  });
}
