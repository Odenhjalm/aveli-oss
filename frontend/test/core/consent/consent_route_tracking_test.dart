import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';

class _RecordedTrack {
  _RecordedTrack(this.eventName, this.params);

  final String eventName;
  final Map<String, Object?> params;
}

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  final List<_RecordedTrack> tracks = <_RecordedTrack>[];

  @override
  void load(String pixelId) => loads.add(pixelId);

  int flushes = 0;

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    tracks.add(_RecordedTrack(eventName, Map.of(params)));
    return MetaPixelDispatch.sent;
  }

  @override
  void flush() => flushes++;

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() {}
}

class _MemoryConsentStorage extends ConsentStorage {
  _MemoryConsentStorage();

  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};
  final Map<String, String> registrationEventIds = <String, String>{};
  Set<String> trackedOrders = <String>{};

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  String? get choice => choices[''];

  set choice(String? value) {
    if (value == null) {
      choices.remove('');
    } else {
      choices[''] = value;
    }
  }

  String? get version => versions[''];

  set version(String? value) {
    if (value == null) {
      versions.remove('');
    } else {
      versions[''] = value;
    }
  }

  @override
  Future<String?> readChoice({String? accountId}) async =>
      choices[_scope(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      versions[_scope(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    choices[_scope(accountId)] = choice;
    versions[_scope(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choices.remove(_scope(accountId));
    versions.remove(_scope(accountId));
  }

  @override
  Future<Set<String>> readTrackedOrders() async => Set.of(trackedOrders);

  @override
  Future<void> writeTrackedOrders(Set<String> orderIds) async {
    trackedOrders = Set.of(orderIds);
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      registrationEventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    registrationEventIds[accountId] = eventId;
  }
}

const _completedEntry = RouteSessionSnapshot(
  entryState: EntryState(
    canEnterApp: true,
    onboardingState: EntryOnboardingState.completed,
    onboardingCompleted: true,
    membershipActive: true,
    needsOnboarding: false,
    needsPayment: false,
    role: 'learner',
  ),
  isEntryStateLoading: false,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'the production router observation point reports the committed path — '
    'and only the path — to trackPageView',
    () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final consentService = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'px-test',
      );
      await consentService.hydrate();
      expect(bridge.loads, ['px-test']);

      final container = ProviderContainer(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://example.test',
              subscriptionsEnabled: true,
            ),
          ),
          routeSessionSnapshotProvider.overrideWithValue(_completedEntry),
          consentServiceProvider.overrideWith((ref) => consentService),
        ],
      );
      addTearDown(container.dispose);

      final router = container.read(appRouterProvider);
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      final pageViews = bridge.tracks
          .where((t) => t.eventName == 'PageView')
          .toList();
      expect(pageViews, hasLength(1));
      expect(pageViews.single.params, isEmpty);
    },
  );
}
