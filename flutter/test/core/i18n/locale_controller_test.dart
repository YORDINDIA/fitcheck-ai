import 'package:dio/dio.dart';
import 'package:fitcheck_ai/core/i18n/locale_controller.dart';
import 'package:fitcheck_ai/core/network/api_client.dart';
import 'package:fitcheck_ai/features/settings/providers/settings_provider.dart';
import 'package:fitcheck_ai/features/settings/repositories/settings_repository.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/intl.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeSettingsRepository extends SettingsRepository {
  final List<Map<String, dynamic>> updates = [];

  @override
  Future<Map<String, dynamic>> updateSettings(
    Map<String, dynamic> settings,
  ) async {
    updates.add(settings);
    return settings;
  }
}

void main() {
  test('a picked language is sent as such, "follow the device" as null',
      () async {
    SharedPreferences.setMockInitialValues({});
    final repository = _FakeSettingsRepository();
    final container = ProviderContainer(
      overrides: [settingsRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final controller = container.read(localeControllerProvider.notifier);

    await controller.setLocale('hi');
    await controller.setLocale(null);

    expect(repository.updates, [
      {'language': 'hi'},
      {'language': null},
    ]);
    expect(container.read(localeControllerProvider).followsDevice, isTrue);
  });

  test('every request carries the language the app renders in', () async {
    final previous = Intl.defaultLocale;
    addTearDown(() => Intl.defaultLocale = previous);
    final dio = ApiClient.instance.dio;
    // Runs after the client's own interceptors and answers without a network.
    final answer = InterceptorsWrapper(
      onRequest: (options, handler) =>
          handler.resolve(Response(requestOptions: options, statusCode: 200)),
    );
    dio.interceptors.add(answer);
    addTearDown(() => dio.interceptors.remove(answer));

    // A public path, so no session token is looked up.
    Future<Object?> sent() async => (await ApiClient.instance.get(
      '/api/v1/waitlist',
    )).requestOptions.headers['Accept-Language'];

    for (final tag in ['hi', 'pt-BR', 'en-GB']) {
      Intl.defaultLocale = tag;
      expect(await sent(), tag);
    }
    Intl.defaultLocale = null;
    expect(await sent(), isNull, reason: 'unknown before the first frame');
  });
}
