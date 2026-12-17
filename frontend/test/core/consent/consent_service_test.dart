import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/campaign_attribution.dart';
import 'package:aveli/core/consent/campaign_attribution_bridge.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';

class _RecordedTrack {
  _RecordedTrack(this.eventName, this.params, this.eventId);

  final String eventName;
  final Map<String, Object?> params;
  final String? eventId;
}

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  final List<_RecordedTrack> tracks = <_RecordedTrack>[];
  int revokes = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  MetaPixelDispatch dispatch = MetaPixelDispatch.sent;

  int flushes = 0;

  final List<_RecordedTrack> attempts = <_RecordedTrack>[];

  final List<String> journal = <String>[];

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    final recorded = _RecordedTrack(eventName, Map.of(params), eventId);
    attempts.add(recorded);
    journal.add('track:$eventName');
    if (dispatch == MetaPixelDispatch.sent) tracks.add(recorded);
    return dispatch;
  }

  @override
  void flush() {
    flushes++;
    journal.add('flush');
  }

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() => revokes++;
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

ConsentService _service({
  required _CountingBridge bridge,
  required _MemoryConsentStorage storage,
  String pixelId = 'px-test',
  RegistrationSignalSink? registrationSignalSink,
  MarketingSignalRevoker? marketingSignalRevoker,
  ConsentDecisionRecorder? consentDecisionRecorder,
  AnonymousConsentCounter? anonymousConsentCounter,
  CampaignAttribution? campaignAttribution,
  DateTime Function()? now,
}) => ConsentService(
  bridge: bridge,
  storage: storage,
  pixelId: pixelId,
  registrationSignalSink: registrationSignalSink,
  marketingSignalRevoker: marketingSignalRevoker,
  consentDecisionRecorder: consentDecisionRecorder,
  anonymousConsentCounter: anonymousConsentCounter,
  campaignAttribution: campaignAttribution,
  now: now,
);

final RegExp _uuidV4 = RegExp(
  r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
);

List<_RecordedTrack> _registrationAttempts(_CountingBridge bridge) => bridge
    .attempts
    .where((track) => track.eventName == 'CompleteRegistration')
    .toList();

class _TaggedAttributionBridge extends CampaignAttributionBridge {
  @override
  Map<String, Object?>? grant() => <String, Object?>{
    'token': 'a' * 64,
    'consent_version': ConsentService.consentVersion,
    'campaign_id': '100000000000000011',
    'adset_id': '100000000000000012',
    'ad_id': '100000000000000013',
  };

  @override
  String? clear() => null;
}

void main() {
  group('ConsentService banner state', () {
    test('unset after hydration shows the banner', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      expect(service.shouldShowBanner, isFalse);

      await service.hydrate();

      expect(service.shouldShowBanner, isTrue);
      expect(bridge.loads, isEmpty);
      expect(bridge.tracks, isEmpty);
    });

    test('persisted declined never shows the banner again', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'declined'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);

      await service.hydrate();

      expect(service.shouldShowBanner, isFalse);
      expect(
        service.state.choice,
        MarketingConsentChoice.declined,
      );
      service.trackPageView('/home');
      await service.trackPurchase(orderId: 'order-1');
      expect(bridge.loads, isEmpty);
      expect(bridge.tracks, isEmpty);
      expect(bridge.revokes, isZero);
    });

    test('a stored choice for an older consent version reads as unset',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '0';
      final service = _service(bridge: bridge, storage: storage);

      await service.hydrate();

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.loads, isEmpty);
    });

    test('a version 3 grant is asked again under version 4, in both scopes',
        () async {
      expect(ConsentService.consentVersion, 4);
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '3';
      storage.choices['account-1'] = 'granted';
      storage.versions['account-1'] = '3';
      final service = _service(bridge: bridge, storage: storage);

      await service.hydrate();

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.loads, isEmpty);

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.loads, isEmpty);
      expect(service.marketingSignal(), isNull);
    });

    for (final older in <String>['1', '2', '3']) {
      test('a no to version $older stays a no under version 4, in both '
          'scopes', () async {
        final bridge = _CountingBridge();
        final storage = _MemoryConsentStorage()
          ..choice = 'declined'
          ..version = older;
        storage.choices['account-1'] = 'declined';
        storage.versions['account-1'] = older;
        final recorded = <String>[];
        final service = _service(
          bridge: bridge,
          storage: storage,
          consentDecisionRecorder: (choice, version, accountId, decidedAt) async =>
              recorded.add('$choice:$version'),
        );

        await service.hydrate();

        expect(service.state.choice, MarketingConsentChoice.declined);
        expect(service.shouldShowBanner, isFalse);
        expect(bridge.loads, isEmpty);

        await service.adoptAccount('account-1');

        expect(service.state.choice, MarketingConsentChoice.declined);
        expect(service.shouldShowBanner, isFalse);
        expect(bridge.loads, isEmpty);
        expect(service.marketingSignal(), isNull);
        expect(storage.choices['account-1'], 'declined');
        expect(
          storage.versions['account-1'],
          '${ConsentService.consentVersion}',
        );
        expect(recorded, isEmpty);
        service.dispose();
      });
    }

    test("an account's version 3 no outweighs a version 4 yes on the device",
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      storage.choices['account-1'] = 'declined';
      storage.versions['account-1'] = '3';
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      expect(service.state.choice, MarketingConsentChoice.granted);

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(storage.choice, 'declined');
      expect(service.marketingSignal(), isNull);
      service.dispose();
    });

    test('a stored version newer than the app, or unreadable, reads as unset',
        () async {
      for (final version in <String>['${ConsentService.consentVersion + 1}',
          'x']) {
        final bridge = _CountingBridge();
        final storage = _MemoryConsentStorage()
          ..choice = 'declined'
          ..version = version;
        final service = _service(bridge: bridge, storage: storage);

        await service.hydrate();

        expect(service.state.choice, MarketingConsentChoice.unset,
            reason: 'version $version');
        expect(bridge.loads, isEmpty);
        service.dispose();
      }
    });
  });

  group('ConsentService pixel-ID gate', () {
    test('empty pixel ID disables the whole surface even when granted',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage, pixelId: '');

      await service.hydrate();
      expect(service.shouldShowBanner, isFalse);
      await service.grantMarketing();
      service.trackPageView('/home');
      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.loads, isEmpty);
      expect(bridge.tracks, isEmpty);
    });

    test('granting with a configured pixel ID loads exactly once', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      await service.grantMarketing();

      expect(bridge.loads, ['px-test']);
      expect(storage.choice, 'granted');
      expect(storage.version, '${ConsentService.consentVersion}');
    });

    test('app start with persisted granted loads the pixel', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);

      await service.hydrate();

      expect(service.shouldShowBanner, isFalse);
      expect(bridge.loads, ['px-test']);
    });
  });

  group('ConsentService tracking gate', () {
    test('trackPageView and trackPurchase before consent never reach the '
        'bridge', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      service.trackPageView('/home');
      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.loads, isEmpty);
      expect(bridge.tracks, isEmpty);
    });

    test('declining after granting revokes and silences further calls',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      service.trackPageView('/home');
      expect(bridge.tracks, hasLength(1));

      await service.declineMarketing();

      expect(bridge.revokes, 1);
      expect(storage.choice, 'declined');
      service.trackPageView('/courses');
      await service.trackPurchase(orderId: 'order-2');
      expect(bridge.tracks, hasLength(1));
    });
  });

  group('ConsentService PageView rules', () {
    test('public offer visits report only PageView and dedup repeated paths', () async {
      final bridge = _CountingBridge();
      final service = _service(bridge: bridge, storage: _MemoryConsentStorage());
      addTearDown(service.dispose);
      await service.hydrate();
      service.trackPageView('/offers/offer-1');
      expect(bridge.attempts, isEmpty);
      await service.grantMarketing();
      service.trackPageView('/offers/offer-1');
      service.trackPageView('/offers/offer-1');
      service.trackPageView('/offers/offer-2');
      service.trackPageView('/offers/offer-1');
      expect(bridge.tracks, hasLength(3));
      expect(bridge.tracks.every((t) => t.eventName == 'PageView' && t.params.isEmpty), isTrue);
      expect(bridge.flushes, 4);
      await service.declineMarketing();
      service.trackPageView('/offers/offer-2');
      expect(bridge.tracks, hasLength(3));
    });

    test('two different routes give two PageViews, a repeated route one',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/home');
      service.trackPageView('/home');
      service.trackPageView('/courses');

      expect(bridge.tracks, hasLength(2));
      expect(bridge.tracks.every((t) => t.eventName == 'PageView'), isTrue);
    });

    test('query and fragment tails never influence tracking and are never '
        'sent', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/checkout/return?session_id=cs_secret');
      service.trackPageView('/checkout/return#token=abc');
      service.trackPageView('/checkout/return');

      expect(bridge.tracks, hasLength(1));
      final track = bridge.tracks.single;
      expect(track.eventName, 'PageView');
      expect(track.params, isEmpty);
      expect(track.eventId, isNull);
    });

    test('a route that carries a person id, a token or a staff surface is '
        'neither reported nor flushed', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      for (final path in <String>[
        '/messages/user-123',
        '/invite/secret-token',
        '/teacher/learners/learner-9/courses/course-1',
        '/teacher/profile/teacher-4',
        '/teacher',
        '/studio/profile',
        '/admin/users',
        '/profile',
        '/lesson/lesson-1',
      ]) {
        service.trackPageView(path);
      }

      expect(bridge.journal, isEmpty);
    });

    test('the marketing routes are reported, a course page by its slug',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/');
      service.trackPageView('/signup');
      service.trackPageView('/course/tarot-basics');
      service.trackPageView('/checkout/membership');
      service.trackPageView('/checkout/return?session_id=cs_secret');

      expect(bridge.tracks, hasLength(5));
      expect(bridge.flushes, 5);
    });

    test('coming back from an untracked route is a new page view', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/home');
      service.trackPageView('/messages/user-123');
      service.trackPageView('/home');

      expect(bridge.journal, [
        'flush',
        'track:PageView',
        'flush',
        'track:PageView',
      ]);
    });
  });

  group('ConsentService Purchase rules', () {
    test('fires once per order with value, currency and eventId', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );
      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.tracks, hasLength(1));
      final track = bridge.tracks.single;
      expect(track.eventName, 'Purchase');
      expect(track.params, {'value': 99.0, 'currency': 'sek'});
      expect(track.eventId, 'order-1');
      expect(storage.trackedOrders, {'order-1'});
    });

    test('the once-per-order guard survives a new service instance', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}'
        ..trackedOrders = {'order-1'};
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.tracks, isEmpty);
    });

    test('a missing amount fires Purchase without value or currency',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackPurchase(orderId: 'order-2');

      final track = bridge.tracks.single;
      expect(track.eventName, 'Purchase');
      expect(track.params, isEmpty);
      expect(track.eventId, 'order-2');
    });
  });

  group('ConsentService CompleteRegistration (DP-MPI-123a)', () {
    test('fires once per account, fieldless, with a random uuid eventID',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, hasLength(1));
      final track = bridge.tracks.single;
      expect(track.eventName, 'CompleteRegistration');
      expect(track.params, isEmpty);
      final eventId = track.eventId;
      expect(eventId, isNotNull);
      expect(eventId, isNot('account-1'));
      expect(
        RegExp(
          r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-'
          r'[0-9a-f]{12}$',
        ).hasMatch(eventId!),
        isTrue,
        reason: 'the eventID must be a random v4 uuid: $eventId',
      );
      expect(storage.registrationEventIds['account-1'], eventId);
    });

    test('a reload does not fire a second event for the same account',
        () async {
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final first = _service(bridge: _CountingBridge(), storage: storage);
      await first.hydrate();
      await first.trackCompleteRegistration(accountId: 'account-1');

      final reloadBridge = _CountingBridge();
      final reloaded = _service(bridge: reloadBridge, storage: storage);
      await reloaded.hydrate();
      await reloaded.trackCompleteRegistration(accountId: 'account-1');

      expect(reloadBridge.tracks, isEmpty);
    });

    test('without consent nothing fires and nothing is stored; a later grant '
        'by the same account sends it once', () async {
      final bridge = _CountingBridge()
        ..clickIdsValue = const <String, String?>{
          'fbp': 'fb.1.1757700000000.1234567890',
          'fbc': null,
        };
      final storage = _MemoryConsentStorage();
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.adoptAccount('account-1');

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.attempts, isEmpty);
      expect(bridge.loads, isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      expect(storage.choices, isEmpty);
      expect(sunk, isEmpty);

      await service.grantMarketing();
      await pumpEventQueue();

      final registrations = _registrationAttempts(bridge);
      expect(registrations, hasLength(1));
      expect(bridge.tracks, hasLength(1));
      final eventId = registrations.single.eventId!;
      expect(registrations.single.params, isEmpty);
      expect(
        _uuidV4.hasMatch(eventId),
        isTrue,
        reason: 'the eventID must be a random v4 uuid: $eventId',
      );
      expect(storage.registrationEventIds['account-1'], eventId);
      expect(sunk, [eventId]);

      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), hasLength(1));
      expect(sunk, [eventId]);
      service.dispose();
    });

    test('a declined learner never fires it, before or after the account '
        'exists', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.declineMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, isEmpty);
      expect(storage.registrationEventIds, isEmpty);

      await service.adoptAccount('account-1');
      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);
    });

    test('two accounts get two different event ids', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');
      await service.trackCompleteRegistration(accountId: 'account-2');

      expect(bridge.tracks, hasLength(2));
      expect(bridge.tracks[0].eventId, isNot(bridge.tracks[1].eventId));
    });
  });

  group('ConsentService late grant after signup (2026-09-25)', () {
    const ids = <String, String?>{
      'fbp': 'fb.1.1757700000000.1234567890',
      'fbc': 'fb.1.1757700000001.IwAR2abc',
    };

    test('the window is 48 hours', () {
      expect(ConsentService.heldRegistrationWindow, const Duration(hours: 48));
    });

    for (final (age, released) in <(Duration, bool)>[
      (const Duration(hours: 47), true),
      (ConsentService.heldRegistrationWindow, true),
      (
        ConsentService.heldRegistrationWindow + const Duration(minutes: 1),
        false,
      ),
    ]) {
      test('a grant ${age.inMinutes} minutes after the signup '
          '${released ? 'sends it' : 'sends nothing'}', () async {
        var now = DateTime.utc(2026, 9, 25, 20);
        final bridge = _CountingBridge()..clickIdsValue = ids;
        final storage = _MemoryConsentStorage();
        final sunk = <String>[];
        final service = _service(
          bridge: bridge,
          storage: storage,
          registrationSignalSink: (eventId, _) async => sunk.add(eventId),
          now: () => now,
        );
        await service.hydrate();
        await service.adoptAccount('account-1');
        await service.trackCompleteRegistration(accountId: 'account-1');

        now = now.add(age);
        await service.grantMarketing();
        await pumpEventQueue();

        expect(_registrationAttempts(bridge), hasLength(released ? 1 : 0));
        expect(storage.registrationEventIds.containsKey('account-1'), released);
        expect(sunk, hasLength(released ? 1 : 0));
        service.dispose();
      });
    }

    test('a grant in a new app session sends nothing: the hold is never on '
        'the device', () async {
      final storage = _MemoryConsentStorage();
      final first = _service(bridge: _CountingBridge(), storage: storage);
      await first.hydrate();
      await first.adoptAccount('account-1');
      await first.trackCompleteRegistration(accountId: 'account-1');
      first.dispose();

      final bridge = _CountingBridge()..clickIdsValue = ids;
      final sunk = <String>[];
      final reloaded = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await reloaded.hydrate();
      await reloaded.adoptAccount('account-1');
      await reloaded.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      expect(sunk, isEmpty);
      reloaded.dispose();
    });

    for (final interruption in <String>[
      'decline',
      'sign-out',
      'account switch',
      'dispose',
    ]) {
      test('the hold does not survive $interruption', () {
        fakeAsync((clock) {
          final bridge = _CountingBridge()..clickIdsValue = ids;
          final storage = _MemoryConsentStorage();
          final sunk = <String>[];
          final service = _service(
            bridge: bridge,
            storage: storage,
            registrationSignalSink: (eventId, _) async => sunk.add(eventId),
          );
          service.hydrate();
          clock.flushMicrotasks();
          service.adoptAccount('account-1');
          clock.flushMicrotasks();
          service.trackCompleteRegistration(accountId: 'account-1');
          clock.flushMicrotasks();

          switch (interruption) {
            case 'decline':
              service.declineMarketing();
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'sign-out':
              service.releaseAccount();
              clock.flushMicrotasks();
              service.adoptAccount('account-1');
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'account switch':
              service.adoptAccount('account-2');
              clock.flushMicrotasks();
              service.adoptAccount('account-1');
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'dispose':
              service.dispose();
          }
          clock.flushMicrotasks();
          clock.elapse(const Duration(seconds: 15));

          expect(_registrationAttempts(bridge), isEmpty);
          expect(storage.registrationEventIds, isEmpty);
          expect(sunk, isEmpty);
          expect(clock.pendingTimers, isEmpty);
          if (interruption != 'dispose') service.dispose();
        });
      });
    }

    test('a hold for one account is not released by another account '
        'granting', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.adoptAccount('account-2');
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      expect(sunk, isEmpty);
      service.dispose();
    });

    test('an id already stored for the account means the grant sends '
        'nothing', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage()
        ..registrationEventIds['account-1'] = 'already-reported';
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds['account-1'], 'already-reported');
      expect(sunk, isEmpty);
      service.dispose();
    });

    test('two registrations without consent and one grant give one event',
        () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.grantMarketing();
      await pumpEventQueue();
      await service.trackCompleteRegistration(accountId: 'account-1');
      await pumpEventQueue();

      final registrations = _registrationAttempts(bridge);
      expect(registrations, hasLength(1));
      expect(storage.registrationEventIds['account-1'],
          registrations.single.eventId);
      expect(sunk, [registrations.single.eventId]);
      service.dispose();
    });

    test('a released registration the bridge drops is not recorded', () async {
      final bridge = _CountingBridge()
        ..clickIdsValue = ids
        ..dispatch = MetaPixelDispatch.dropped;
      final storage = _MemoryConsentStorage();
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), hasLength(1));
      expect(bridge.tracks, isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      expect(sunk, isEmpty);
      service.dispose();
    });

    test('a late grant binds the ad visit: the registration follows the '
        'arrival and the ledger row', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final order = <String>[];
      final bodies = <String, Map<String, Object?>>{};
      final attribution = CampaignAttribution(
        bridge: _TaggedAttributionBridge(),
        post: (path, body) async {
          order.add(path);
          bodies[path] = body;
        },
        delete: (path, body) async => order.add('DELETE $path'),
      );
      final service = _service(
        bridge: bridge,
        storage: storage,
        campaignAttribution: attribution,
        consentDecisionRecorder: (choice, version, accountId, decidedAt) async =>
            order.add('ledger:$choice:$version'),
        registrationSignalSink: (eventId, _) async => order.add('capi'),
      );
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.trackCompleteRegistration(accountId: 'account-1');
      expect(order, isEmpty, reason: 'no attribution before consent');

      await service.grantMarketing();
      await pumpEventQueue();

      expect(order, <String>[
        '/api/marketing/attribution-visit',
        'ledger:granted:${ConsentService.consentVersion}',
        '/api/marketing/attribution-registration',
        'capi',
      ]);
      expect(
        bodies['/api/marketing/attribution-registration'],
        <String, Object?>{
          'token': 'a' * 64,
          'consent_version': ConsentService.consentVersion,
        },
      );
      expect(_registrationAttempts(bridge), hasLength(1));
      service.dispose();
    });

    test('a grant before the sign-in has bound the account waits for it',
        () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final sunk = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, _) async => sunk.add(eventId),
      );
      await service.hydrate();
      await service.trackCompleteRegistration(accountId: 'account-1');
      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);

      await service.adoptAccount('account-1');
      await pumpEventQueue();

      final registrations = _registrationAttempts(bridge);
      expect(registrations, hasLength(1));
      expect(storage.registrationEventIds['account-1'],
          registrations.single.eventId);
      expect(sunk, [registrations.single.eventId]);
      service.dispose();
    });

    test('a registration made after a no is not held, even for the signed-in '
        'account', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.declineMarketing();
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      service.dispose();
    });

    test('a stored decline met at sign-in clears the hold', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      storage.choices['account-1'] = 'declined';
      storage.versions['account-1'] = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.trackCompleteRegistration(accountId: 'account-1');

      await service.adoptAccount('account-1');
      expect(service.state.choice, MarketingConsentChoice.declined);
      await service.grantMarketing();
      await pumpEventQueue();

      expect(_registrationAttempts(bridge), isEmpty);
      expect(storage.registrationEventIds, isEmpty);
      service.dispose();
    });
  });

  group('ConsentService marketing signal (MPI-F / DP-MPI-111)', () {
    const ids = <String, String?>{
      'fbp': 'fb.1.1757700000000.1234567890',
      'fbc': 'fb.1.1757700000001.IwAR2abc',
    };

    test('is null before consent, even when the fake tag has cookies',
        () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      expect(service.marketingSignal(), isNull);
    });

    test('carries exactly fbp, fbc and the consent version after a grant',
        () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      final signal = service.marketingSignal();
      expect(signal, isNotNull);
      expect(signal!.fbp, 'fb.1.1757700000000.1234567890');
      expect(signal.fbc, 'fb.1.1757700000001.IwAR2abc');
      expect(signal.consentVersion, ConsentService.consentVersion);
      expect(
        signal.toJson().keys,
        unorderedEquals(<String>['fbp', 'fbc', 'consent_version']),
      );
    });

    test('is null when the tag minted no _fbp (blocked tag) — DP-MPI-111 '
        'sends nothing without it', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      expect(service.marketingSignal(), isNull);
      bridge.clickIdsValue = <String, String?>{'fbp': '', 'fbc': null};
      expect(service.marketingSignal(), isNull);
    });

    test('declining makes the signal null again', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      expect(service.marketingSignal(), isNotNull);
      await service.declineMarketing();
      expect(service.marketingSignal(), isNull);
    });

    test('the registration sink receives the same event id as the pixel',
        () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final sunk = <(String, MarketingConversionSignal)>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, signal) async {
          sunk.add((eventId, signal));
        },
      );
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, hasLength(1));
      expect(sunk, hasLength(1));
      expect(sunk.single.$1, bridge.tracks.single.eventId);
      expect(sunk.single.$2.fbp, ids['fbp']);
    });

    test('late registration cookie retries without navigation or pixel replay', () {
      fakeAsync((clock) {
        final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.held;
        final storage = _MemoryConsentStorage();
        final received = <String>[];
        final service = _service(
          bridge: bridge,
          storage: storage,
          now: () => DateTime.utc(2026, 10, 13).add(clock.elapsed),
          registrationSignalSink: (id, _) async => received.add(id),
        );
        service.grantMarketing();
        clock.flushMicrotasks();
        service.trackCompleteRegistration(accountId: 'account-1');
        clock.flushMicrotasks();
        final originalId = _registrationAttempts(bridge).single.eventId;
        clock.elapse(const Duration(seconds: 25));
        expect(received, isEmpty);
        bridge.clickIdsValue = ids;
        clock.elapse(const Duration(seconds: 6));
        expect(received, [originalId]);
        service.trackCompleteRegistration(accountId: 'account-1');
        service.trackPageView('/offers/offer-1');
        clock.elapse(const Duration(minutes: 2));
        expect(received, [originalId]);
        expect(_registrationAttempts(bridge), hasLength(1));
        expect(storage.registrationEventIds['account-1'], originalId);
        expect(clock.pendingTimers, isEmpty);
        service.dispose();
      });
    });

    test('repeated registration retries a pending cookie under its claimed id', () {
      fakeAsync((clock) {
        final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.held;
        final storage = _MemoryConsentStorage();
        final received = <String>[];
        final service = _service(
          bridge: bridge,
          storage: storage,
          now: () => DateTime.utc(2026, 10, 13).add(clock.elapsed),
          registrationSignalSink: (id, _) async => received.add(id),
        );
        service.grantMarketing();
        clock.flushMicrotasks();
        service.trackCompleteRegistration(accountId: 'account-1');
        clock.flushMicrotasks();
        final originalId = _registrationAttempts(bridge).single.eventId;
        clock.elapse(const Duration(minutes: 2));
        expect(received, isEmpty);
        expect(clock.pendingTimers, isEmpty, reason: 'automatic cookie polling is bounded');
        bridge.clickIdsValue = ids;
        service.trackCompleteRegistration(accountId: 'account-1');
        service.trackCompleteRegistration(accountId: 'account-1');
        clock.flushMicrotasks();
        expect(received, [originalId]);
        expect(_registrationAttempts(bridge), hasLength(1));
        expect(storage.registrationEventIds['account-1'], originalId);
        expect(clock.pendingTimers, isEmpty);
        service.dispose();
      });
    });

    test('automatic cookie retries stop even if the wall clock stands still', () {
      fakeAsync((clock) {
        final bridge = _CountingBridge();
        final received = <String>[];
        final service = _service(
          bridge: bridge,
          storage: _MemoryConsentStorage(),
          now: () => DateTime.utc(2026, 10, 13),
          registrationSignalSink: (id, _) async => received.add(id),
        );
        service.grantMarketing();
        clock.flushMicrotasks();
        service.trackCompleteRegistration(accountId: 'account-1');
        clock.elapse(const Duration(minutes: 2));
        expect(received, isEmpty);
        expect(clock.pendingTimers, isEmpty);
        service.dispose();
      });
    });

    test('binding an account with a stored no cancels the visitor cookie wait', () {
      fakeAsync((clock) {
        final bridge = _CountingBridge();
        final storage = _MemoryConsentStorage();
        final received = <String>[];
        final service = _service(
          bridge: bridge,
          storage: storage,
          registrationSignalSink: (id, _) async => received.add(id),
        );
        service.grantMarketing();
        clock.flushMicrotasks();
        service.trackCompleteRegistration(accountId: 'account-1');
        clock.elapse(const Duration(seconds: 12));
        storage.choices['account-1'] = 'declined';
        storage.versions['account-1'] = '${ConsentService.consentVersion}';
        service.adoptAccount('account-1');
        clock.flushMicrotasks();
        expect(service.state.choice, MarketingConsentChoice.declined);
        service.grantMarketing();
        clock.flushMicrotasks();
        bridge.clickIdsValue = ids;
        clock.elapse(const Duration(seconds: 20));
        expect(received, isEmpty);
        expect(clock.pendingTimers, isEmpty);
        expect(_registrationAttempts(bridge), hasLength(1));
        service.dispose();
      });
    });

    for (final delay in [2, 25]) {
      test(
        'a cookie delayed $delay seconds delivers the original registration id',
        () {
          fakeAsync((clock) {
            final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.held;
            final storage = _MemoryConsentStorage();
            final received = <String>[];
            final service = _service(
              bridge: bridge,
              storage: storage,
              registrationSignalSink: (id, _) async => received.add(id),
            );
            service.grantMarketing();
            clock.flushMicrotasks();
            service.trackCompleteRegistration(accountId: 'account-1');
            clock.flushMicrotasks();
            final originalId = bridge.attempts.single.eventId;
            expect(received, isEmpty);

            clock.elapse(Duration(seconds: delay));
            bridge.clickIdsValue = ids;
            if (delay > 10) {
              service.trackPageView('/membership/tier-election');
              service.trackPageView('/membership/tier-election');
            }
            clock.elapse(const Duration(seconds: 1));

            expect(received, [originalId]);
            expect(storage.registrationEventIds['account-1'], originalId);
            service.trackCompleteRegistration(accountId: 'account-1');
            clock.elapse(const Duration(seconds: 15));
            expect(received, [originalId]);
            expect(
              bridge.attempts.where(
                (event) => event.eventName == 'CompleteRegistration',
              ),
              hasLength(1),
            );
            service.dispose();
          });
        },
      );
    }

    test('the sink is not called when the pixel event did not leave',
        () async {
      final bridge = _CountingBridge()
        ..clickIdsValue = ids
        ..dispatch = MetaPixelDispatch.dropped;
      final storage = _MemoryConsentStorage();
      var calls = 0;
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (_, _) async => calls++,
      );
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(calls, 0);
      expect(storage.registrationEventIds, isEmpty);
    });

    test('the sink is not called without _fbp, and never before consent', () {
      fakeAsync((clock) {
        final bridge = _CountingBridge();
        final storage = _MemoryConsentStorage();
        var calls = 0;
        var finished = false;
        final service = _service(
          bridge: bridge,
          storage: storage,
          registrationSignalSink: (_, _) async => calls++,
          now: () => DateTime.utc(2026, 10, 13).add(clock.elapsed),
        );
        service.trackCompleteRegistration(accountId: 'account-0');
        clock.flushMicrotasks();
        expect(calls, 0);

        service.grantMarketing();
        clock.flushMicrotasks();
        service
            .trackCompleteRegistration(accountId: 'account-1')
            .then((_) => finished = true);
        clock.flushMicrotasks();
        expect(finished, isFalse);
        clock.elapse(const Duration(seconds: 10));
        expect(finished, isTrue);
        clock.elapse(const Duration(minutes: 2));
        expect(clock.pendingTimers, isEmpty);
        bridge.clickIdsValue = ids;
        clock.elapse(const Duration(seconds: 1));
        expect(bridge.tracks, hasLength(1));
        expect(calls, 0);
        service.dispose();
      });
    });

    for (final interruption in [
      'withdrawal',
      'Cookieinställningar',
      'logout',
      'account change',
      'dispose',
    ]) {
      test('a late cookie cannot revive registration after $interruption', () {
        fakeAsync((clock) {
          final bridge = _CountingBridge();
          final storage = _MemoryConsentStorage();
          var calls = 0;
          final service = _service(
            bridge: bridge,
            storage: storage,
            registrationSignalSink: (_, _) async => calls++,
          );
          service.grantMarketing();
          clock.flushMicrotasks();
          service.adoptAccount('account-1');
          clock.flushMicrotasks();
          service.trackCompleteRegistration(accountId: 'account-1');
          clock.flushMicrotasks();

          clock.elapse(const Duration(seconds: 12));
          switch (interruption) {
            case 'withdrawal':
              service.declineMarketing();
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'Cookieinställningar':
              service.reopenChoice();
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'logout':
              service.releaseAccount();
              clock.flushMicrotasks();
              service.grantMarketing();
            case 'account change':
              service.adoptAccount('account-2');
            case 'dispose':
              service.dispose();
          }
          clock.flushMicrotasks();
          bridge.clickIdsValue = ids;
          clock.elapse(const Duration(seconds: 15));
          if (interruption != 'dispose') {
            service.trackPageView('/home');
            clock.elapse(const Duration(seconds: 1));
          }
          expect(calls, 0);
          expect(clock.pendingTimers, isEmpty);
          if (interruption != 'dispose') service.dispose();
        });
      });
    }

    test('declining while signed in revokes the server signals', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      var revokes = 0;
      final service = _service(
        bridge: bridge,
        storage: storage,
        marketingSignalRevoker: (accountId) async => revokes++,
      );
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');

      await service.declineMarketing();

      expect(revokes, 1);
      expect(bridge.revokes, 1);
    });

    test('a no given while signed out is sent to the server at the next '
        'sign-in', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      var revokes = 0;
      final service = _service(
        bridge: bridge,
        storage: storage,
        marketingSignalRevoker: (accountId) async => revokes++,
      );
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');
      await service.releaseAccount();

      await service.declineMarketing();
      expect(revokes, 0);

      await service.adoptAccount('account-1');
      await Future<void>.delayed(Duration.zero);
      expect(revokes, 1);
      expect(service.state.choice, MarketingConsentChoice.declined);
    });

    test('a visitor declining has nothing on the server to revoke', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      var revokes = 0;
      final service = _service(
        bridge: bridge,
        storage: storage,
        marketingSignalRevoker: (accountId) async => revokes++,
      );
      await service.hydrate();
      await service.grantMarketing();

      await service.declineMarketing();

      expect(revokes, 0);
    });

    test('a throwing revoker never reaches the caller', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(
        bridge: bridge,
        storage: storage,
        marketingSignalRevoker: (accountId) async => throw StateError('offline'),
      );
      addTearDown(service.dispose);
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');

      await service.declineMarketing();

      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(storage.choices['account-1'], 'declined');
    });

    test('a throwing sink never reaches the caller', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (_, _) async => throw StateError('offline'),
      );
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, hasLength(1));
      expect(storage.registrationEventIds['account-1'], isNotNull);
    });
  });

  group('ConsentService revoke (DP-MPI-122.2)', () {
    test('declining revokes even when the pixel never loaded this session',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      await service.declineMarketing();

      expect(bridge.loads, isEmpty);
      expect(bridge.revokes, 1);
      expect(storage.choice, 'declined');
    });

    test('the profile toggle works in both directions', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      await service.grantMarketing();
      expect(bridge.loads, ['px-test']);
      await service.declineMarketing();
      expect(bridge.revokes, 1);
      expect(storage.choice, 'declined');
      await service.grantMarketing();

      expect(storage.choice, 'granted');
      expect(service.state.choice, MarketingConsentChoice.granted);
      expect(bridge.loads, ['px-test', 'px-test']);
    });
  });

  group('ConsentService reopens cookie settings with reopenChoice', () {
    const ids = <String, String?>{
      'fbp': 'fb.1.1757700000000.1234567890',
      'fbc': 'fb.1.1757700000001.IwAR2abc',
    };

    test("a visitor's yes is withdrawn the way a no withdraws it, and the "
        'banner opens again', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final calls = <String>[];
      final attribution = CampaignAttribution(
        bridge: _TaggedAttributionBridge(),
        post: (path, body) async => calls.add(path),
        delete: (path, body) async =>
            calls.add('DELETE $path ${body['token']}'),
      );
      final recorded = <String>[];
      final counted = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        campaignAttribution: attribution,
        consentDecisionRecorder: (choice, version, accountId, decidedAt) async =>
            recorded.add(choice),
        anonymousConsentCounter: (choice, version) => counted.add(choice),
      );
      await service.hydrate();
      expect(service.state.choice, MarketingConsentChoice.granted);
      expect(calls, ['/api/marketing/attribution-visit']);

      await service.reopenChoice();

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.revokes, 1);
      expect(calls.last, 'DELETE /api/marketing/attribution ${'a' * 64}');
      expect(service.marketingSignal(), isNull);
      expect(storage.choice, isNull);
      expect(storage.version, isNull);
      expect(recorded, isEmpty);
      expect(counted, isEmpty);
      service.trackPageView('/landing');
      expect(bridge.tracks, isEmpty);

      final restartBridge = _CountingBridge();
      final restarted = _service(bridge: restartBridge, storage: storage);
      await restarted.hydrate();
      expect(restarted.shouldShowBanner, isTrue);
      expect(restartBridge.loads, isEmpty);
      restarted.dispose();
      service.dispose();
    });

    test('signed in: the server signals are revoked and neither scope keeps '
        'the yes', () async {
      final bridge = _CountingBridge()..clickIdsValue = ids;
      final storage = _MemoryConsentStorage();
      var serverRevocations = 0;
      final recorded = <String>[];
      final counted = <String>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        marketingSignalRevoker: (accountId) async => serverRevocations++,
        consentDecisionRecorder: (choice, version, accountId, decidedAt) async =>
            recorded.add('$choice@$version'),
        anonymousConsentCounter: (choice, version) => counted.add(choice),
      );
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');
      expect(storage.choices['account-1'], 'granted');
      expect(recorded, isEmpty, reason: 'the yes was given as a visitor');
      expect(counted, ['granted']);

      await service.reopenChoice();

      expect(recorded, ['declined@${ConsentService.consentVersion}']);
      expect(counted, ['granted']);
      expect(serverRevocations, 1);
      expect(bridge.revokes, 1);
      expect(service.shouldShowBanner, isTrue);
      expect(storage.choices, isEmpty);
      expect(storage.versions, isEmpty);

      final restartBridge = _CountingBridge();
      final restarted = _service(bridge: restartBridge, storage: storage);
      await restarted.hydrate();
      await restarted.adoptAccount('account-1');
      expect(restarted.state.choice, MarketingConsentChoice.unset);
      expect(restarted.shouldShowBanner, isTrue);
      expect(restartBridge.loads, isEmpty);
      restarted.dispose();
      service.dispose();
    });

    test('a no can be reopened as well', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'declined'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      expect(service.shouldShowBanner, isFalse);

      await service.reopenChoice();

      expect(service.shouldShowBanner, isTrue);
      expect(storage.choice, isNull);
      expect(bridge.loads, isEmpty);

      await service.grantMarketing();
      expect(bridge.loads, ['px-test']);
      expect(storage.choice, 'granted');
      service.dispose();
    });

    test('before hydration it reads the stored answer first, without loading '
        'the pixel', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);

      await service.reopenChoice();

      expect(service.shouldShowBanner, isTrue);
      expect(storage.choice, isNull);
      expect(bridge.revokes, 1);
      expect(bridge.loads, isEmpty);
      await service.hydrate();
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.loads, isEmpty);
      service.dispose();
    });

    test('with no answer recorded the banner is already open: nothing is '
        'withdrawn and a pending ad landing is kept', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final calls = <String>[];
      final attribution = CampaignAttribution(
        bridge: _TaggedAttributionBridge(),
        post: (path, body) async => calls.add(path),
        delete: (path, body) async => calls.add('DELETE $path'),
      );
      final service = _service(
        bridge: bridge,
        storage: storage,
        campaignAttribution: attribution,
      );
      await service.hydrate();

      await service.reopenChoice();

      expect(service.shouldShowBanner, isTrue);
      expect(bridge.revokes, 0);
      expect(calls, isEmpty);
      service.dispose();
    });

    test('without a pixel ID it does nothing', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage, pixelId: '');

      await service.reopenChoice();

      expect(bridge.revokes, 0);
      expect(storage.choice, 'granted');
      service.dispose();
    });
  });

  group('ConsentService account scope (DP-MPI-122.3)', () {
    test('signing in migrates the visitor choice onto the account', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.granted);
      expect(storage.choices['account-1'], 'granted');
      expect(
        storage.versions['account-1'],
        '${ConsentService.consentVersion}',
      );
    });

    test('logging out clears the device choice and brings the banner back',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');

      await service.releaseAccount();

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(storage.choice, isNull);
      expect(storage.version, isNull);
      expect(storage.choices['account-1'], 'granted');
    });

    test('the next learner in the same browser does not inherit the answer',
        () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');
      await service.releaseAccount();

      await service.adoptAccount('account-2');

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(storage.choices.containsKey('account-2'), isFalse);
    });

    test('signing back in restores that account own answer', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      await service.adoptAccount('account-1');
      await service.releaseAccount();

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.granted);
    });

    test('a collision resolves to the most restrictive answer: stored '
        'declined beats a device grant', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      storage.choices['account-1'] = 'declined';
      storage.versions['account-1'] = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(bridge.revokes, 1);
    });

    test('a collision the other way round resolves the same: a device '
        'decline beats a stored grant', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      storage.choices['account-1'] = 'granted';
      storage.versions['account-1'] = '${ConsentService.consentVersion}';
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.declineMarketing();

      await service.adoptAccount('account-1');

      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(storage.choices['account-1'], 'declined');
      expect(bridge.loads, isEmpty);
    });

    test('after logout no event can reach the bridge', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();
      service.trackPageView('/home');
      expect(bridge.tracks, hasLength(1));

      await service.releaseAccount();

      service.trackPageView('/courses');
      await service.trackPurchase(orderId: 'order-9');
      await service.trackCompleteRegistration(accountId: 'account-9');
      expect(bridge.tracks, hasLength(1));
    });
  });

  group('ConsentService delivery-aware guards', () {
    test('a dropped CompleteRegistration does not burn the once-per-account '
        'guard', () async {
      final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.dropped;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, isEmpty);
      expect(storage.registrationEventIds, isEmpty);

      bridge.dispatch = MetaPixelDispatch.sent;
      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, hasLength(1));
      expect(bridge.tracks.single.eventName, 'CompleteRegistration');
      expect(
        storage.registrationEventIds['account-1'],
        bridge.tracks.single.eventId,
      );
    });

    test('a dropped Purchase does not burn the once-per-order guard',
        () async {
      final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.dropped;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.tracks, isEmpty);
      expect(storage.trackedOrders, isEmpty);

      bridge.dispatch = MetaPixelDispatch.sent;
      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.tracks, hasLength(1));
      expect(storage.trackedOrders, {'order-1'});
    });
  });

  group('ConsentService held events - the measurement chain (A4)', () {
    const ids = <String, String?>{
      'fbp': 'fb.1.1757700000000.1234567890',
      'fbc': 'fb.1.1757700000001.IwZXh0bgNhZW0',
    };

    test('a held CompleteRegistration keeps the id it was handed', () async {
      final bridge = _CountingBridge()
        ..clickIdsValue = ids
        ..dispatch = MetaPixelDispatch.held;
      final storage = _MemoryConsentStorage();
      final sunk = <(String, MarketingConversionSignal)>[];
      final service = _service(
        bridge: bridge,
        storage: storage,
        registrationSignalSink: (eventId, signal) async {
          sunk.add((eventId, signal));
        },
      );
      await service.hydrate();
      await service.grantMarketing();

      await service.trackCompleteRegistration(accountId: 'account-1');

      expect(bridge.tracks, isEmpty, reason: 'nothing has reached fbq yet');
      expect(bridge.attempts, hasLength(1));
      final held = bridge.attempts.single;
      expect(held.eventName, 'CompleteRegistration');
      expect(held.eventId, isNotNull);
      expect(storage.registrationEventIds['account-1'], held.eventId);
      expect(sunk, hasLength(1));
      expect(sunk.single.$1, held.eventId);
      expect(sunk.single.$2.fbc, ids['fbc']);
    });

    test('a held CompleteRegistration is never given a second id, not even '
        'across a reload', () async {
      final storage = _MemoryConsentStorage();
      final firstBridge = _CountingBridge()..dispatch = MetaPixelDispatch.held;
      final first = _service(bridge: firstBridge, storage: storage);
      await first.hydrate();
      await first.grantMarketing();
      await first.trackCompleteRegistration(accountId: 'account-1');
      final heldId = storage.registrationEventIds['account-1'];
      expect(heldId, isNotNull);

      final secondBridge = _CountingBridge();
      final second = _service(bridge: secondBridge, storage: storage);
      await second.hydrate();
      await second.trackCompleteRegistration(accountId: 'account-1');

      expect(secondBridge.tracks, isEmpty);
      expect(storage.registrationEventIds['account-1'], heldId);
    });

    test('a held Purchase records the order', () async {
      final bridge = _CountingBridge()..dispatch = MetaPixelDispatch.held;
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      await service.trackPurchase(
        orderId: 'order-1',
        amountMinorUnits: 9900,
        currency: 'sek',
      );

      expect(bridge.tracks, isEmpty);
      expect(bridge.attempts.single.eventId, 'order-1');
      expect(storage.trackedOrders, {'order-1'});
    });

    test('every committed route change asks the bridge to retry', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/home');
      service.trackPageView('/courses');
      expect(bridge.flushes, 2);

      service.trackPageView('/courses');
      expect(bridge.flushes, 3);
      expect(bridge.tracks, hasLength(2));
    });

    test('the retry runs before the page view it travels with', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();
      await service.grantMarketing();

      service.trackPageView('/home');

      expect(bridge.journal, ['flush', 'track:PageView']);
    });

    test('without consent the bridge is not even asked to retry', () async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final service = _service(bridge: bridge, storage: storage);
      await service.hydrate();

      service.trackPageView('/home');

      expect(bridge.flushes, 0);
      expect(bridge.journal, isEmpty);
    });
  });

  group('ConsentService device-scope mirroring', () {
    test('a decline made while signed in survives the next cold start',
        () async {
      final storage = _MemoryConsentStorage();
      final first = _service(bridge: _CountingBridge(), storage: storage);
      await first.hydrate();
      await first.grantMarketing();
      await first.adoptAccount('account-1');
      expect(storage.choice, 'granted');

      await first.declineMarketing();

      final bootBridge = _CountingBridge();
      final booted = _service(bridge: bootBridge, storage: storage);
      await booted.hydrate();

      expect(storage.choice, 'declined');
      expect(booted.state.choice, MarketingConsentChoice.declined);
      expect(bootBridge.loads, isEmpty);
    });

    test('a later grant is not reverted by the answer the visitor gave first',
        () async {
      final storage = _MemoryConsentStorage();
      final first = _service(bridge: _CountingBridge(), storage: storage);
      await first.hydrate();
      await first.declineMarketing();
      await first.adoptAccount('account-1');
      await first.grantMarketing();

      final bridge = _CountingBridge();
      final second = _service(bridge: bridge, storage: storage);
      await second.hydrate();
      await second.adoptAccount('account-1');

      expect(second.state.choice, MarketingConsentChoice.granted);
      expect(storage.choices['account-1'], 'granted');
    });
  });
}
