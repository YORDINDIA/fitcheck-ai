import 'package:dio/dio.dart';

/// One request that uploads photos and is answered with a job id.
///
/// The user can stop, start again, leave or sign out while it runs. The owner
/// then calls [abandon]: the upload is aborted, or, when the server may already
/// have created the job, the job is cancelled as soon as its id arrives.
class JobStart {
  final CancelToken cancelToken = CancelToken();
  bool _abandoned = false;
  bool _sent = false;

  bool get abandoned => _abandoned;

  void onSendProgress(int sent, int total) => _sent = sent >= total;

  /// Aborts only an unfinished upload. Past that point an abort would lose the
  /// job id, and the job would run (and use up quota) with nobody watching.
  void abandon() {
    _abandoned = true;
    if (!_sent) cancelToken.cancel();
  }

  /// Runs [request] and returns its job, or null when it was abandoned
  /// meanwhile; the job then goes to [cancel], best effort.
  Future<T?> run<T>(
    Future<T> Function() request, {
    required Future<void> Function(T job) cancel,
  }) async {
    final job = await request();
    if (!_abandoned) return job;
    try {
      await cancel(job);
    } catch (_) {
      // Nobody is watching this job any more.
    }
    return null;
  }
}
