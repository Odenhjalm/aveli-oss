import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';

class _SilentBridge implements MetaPixelBridge {
  bool _loaded = false;

  @override
  void load(String pixelId) => _loaded = true;

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.dropped;

  @override
  void flush() {}

  @override
  bool get isLoaded => _loaded;

  @override
  void revoke() => _loaded = false;

  @override
  Map<String, String?>? clickIds() => null;
}

class _MemoryConsentStorage extends ConsentStorage {
  _MemoryConsentStorage();

  final Map<String, String> _choices = <String, String>{};
  final Map<String, String> _versions = <String, String>{};
  final Map<String, String> _eventIds = <String, String>{};

  String _key(String? accountId) => accountId ?? '__device__';

  void seed({
    required String? accountId,
    required String choice,
    required int version,
  }) {
    _choices[_key(accountId)] = choice;
    _versions[_key(accountId)] = '$version';
  }

  @override
  Future<String?> readChoice({String? accountId}) async =>
      _choices[_key(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      _versions[_key(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    _choices[_key(accountId)] = choice;
    _versions[_key(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    _choices.remove(_key(accountId));
    _versions.remove(_key(accountId));
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      _eventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    _eventIds[accountId] = eventId;
  }
}

const String _markedAccountId = 'MARKED-ACCOUNT-4aa34d1d-d433-5509-b5a2-986b472dcbea';

void main() {
  late List<(String, int)> ledger;
  late List<(String, int)> counted;
  late _MemoryConsentStorage storage;

  ConsentService build({
    bool withLedger = true,
    bool withCounter = true,
    AnonymousConsentCounter? counter,
  }) => ConsentService(
    bridge: _SilentBridge(),
    storage: storage,
    pixelId: 'px-test',
    consentDecisionRecorder: withLedger
        ? (choice, version, accountId, decidedAt) async {
            ledger.add((choice, version));
          }
        : null,
    anonymousConsentCounter: withCounter
        ? (counter ??
              (choice, version) {
                counted.add((choice, version));
              })
        : null,
  );

  setUp(() {
    ledger = <(String, int)>[];
    counted = <(String, int)>[];
    storage = _MemoryConsentStorage();
  });

  group('Visitor without an account', () {
    test('Accepting counts once and sends only the choice and version', () async {
      final service = build();
      await service.hydrate();

      await service.grantMarketing();

      expect(counted, [('granted', ConsentService.consentVersion)]);
    });

    test('Declining also contributes to the response count', () async {
      final service = build();
      await service.hydrate();

      await service.declineMarketing();

      expect(counted, [('declined', ConsentService.consentVersion)]);
    });

    test('Visitor decisions never enter the consent ledger', () async {
      final service = build();
      await service.hydrate();

      await service.grantMarketing();
      await service.declineMarketing();

      expect(
        ledger,
        isEmpty,
        reason: 'A visitor may decline without receiving an artificial ledger identity',
      );
    });

    test('Three choices produce three counts, including repeated decisions', () async {
      final service = build();
      await service.hydrate();

      await service.grantMarketing();
      await service.declineMarketing();
      await service.grantMarketing();

      expect(counted.map((e) => e.$1).toList(), [
        'granted',
        'declined',
        'granted',
      ]);
    });
  });

  group('Signed-in member', () {
    test('Member decisions go to the ledger and bypass the anonymous counter', () async {
      final service = build();
      await service.hydrate();
      await service.adoptAccount(_markedAccountId);
      ledger.clear();
      counted.clear();

      await service.grantMarketing();
      await service.declineMarketing();

      expect(ledger.map((e) => e.$1).toList(), ['granted', 'declined']);
      expect(
        counted,
        isEmpty,
        reason: 'Record an authenticated decision only in the ledger to prevent double counting',
      );
    });

    test('The authenticated flow preserves the request and its payload', () async {
      final service = build();
      await service.hydrate();
      await service.adoptAccount('account-1');
      ledger.clear();

      await service.grantMarketing();

      expect(ledger, [('granted', ConsentService.consentVersion)]);
    });

    test('Sign-in that inherits a prior choice generates no new count', () async {
      storage.seed(
        accountId: null,
        choice: 'granted',
        version: ConsentService.consentVersion,
      );
      final service = build();
      await service.hydrate();
      ledger.clear();
      counted.clear();

      await service.adoptAccount(_markedAccountId);

      expect(
        ledger,
        isEmpty,
        reason: 'Account adoption transfers an existing choice without making a new decision',
      );
      expect(
        counted,
        isEmpty,
        reason: 'Sign-in cannot count the original visitor response twice',
      );
    });

    test('Signing out restores the visitor flow', () async {
      final service = build();
      await service.hydrate();
      await service.adoptAccount('account-1');
      await service.releaseAccount();
      ledger.clear();
      counted.clear();

      await service.declineMarketing();

      expect(counted, [('declined', ConsentService.consentVersion)]);
      expect(ledger, isEmpty);
    });
  });

  group('The counter carries no identifying information', () {
    test('The counter receives no account identifier or trace of it', () async {
      final received = <Object?>[];
      final service = build(
        counter: (choice, version) {
          counted.add((choice, version));
          received.addAll(<Object?>[choice, version]);
        },
      );
      await service.hydrate();
      await service.adoptAccount(_markedAccountId);
      await service.releaseAccount();

      await service.grantMarketing();

      final everything = received.join('|');
      expect(everything, isNot(contains(_markedAccountId)));
      expect(everything, isNot(contains('MARKED-ACCOUNT')));
      expect(
        everything,
        isNot(
          matches(
            RegExp(
              r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
              caseSensitive: false,
            ),
          ),
        ),
      );
      expect(received, ['granted', ConsentService.consentVersion]);
    });

    test('Every counter call carries exactly two values', () async {
      final shapes = <int>[];
      final service = build(
        counter: (choice, version) {
          counted.add((choice, version));
          shapes.add(2);
        },
      );
      await service.hydrate();

      await service.grantMarketing();
      await service.declineMarketing();

      expect(shapes, [2, 2]);
      for (final call in counted) {
        expect(call.$1, anyOf('granted', 'declined'));
        expect(call.$2, ConsentService.consentVersion);
      }
    });

    test('The edge function assigns the day without a client timestamp', () async {
      final service = build();
      await service.hydrate();

      await service.declineMarketing();

      expect(counted.single.$1, 'declined');
      expect(counted.single.$2, isA<int>());
      expect(counted.single.$2, ConsentService.consentVersion);
    });
  });

  group('Counter failures cannot interrupt the user', () {
    test('A failed request preserves the choice and the interaction', () async {
      final service = build(
        counter: (choice, version) {
          throw StateError('Network unavailable');
        },
      );
      await service.hydrate();

      await service.declineMarketing();

      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(service.state.hydrated, isTrue);
    });

    test('The UI applies the choice before calling the counter', () async {
      var choiceWhenCounted = MarketingConsentChoice.unset;
      late ConsentService service;
      service = build(
        counter: (choice, version) {
          choiceWhenCounted = service.state.choice;
        },
      );
      await service.hydrate();

      await service.grantMarketing();

      expect(
        choiceWhenCounted,
        MarketingConsentChoice.granted,
        reason: 'A stalled metric must never delay applying a choice to local state',
      );
    });

    test('The flow works with no counter attached', () async {
      final service = build(withCounter: false);
      await service.hydrate();

      await service.grantMarketing();
      await service.declineMarketing();

      expect(counted, isEmpty);
      expect(ledger, isEmpty);
      expect(service.state.choice, MarketingConsentChoice.declined);
    });

    test('No pixel configuration means no banner or response count', () async {
      final service = ConsentService(
        bridge: _SilentBridge(),
        storage: storage,
        pixelId: '',
        anonymousConsentCounter: (choice, version) {
          counted.add((choice, version));
        },
      );
      await service.hydrate();

      await service.grantMarketing();
      await service.declineMarketing();

      expect(counted, isEmpty);
    });
  });
}
