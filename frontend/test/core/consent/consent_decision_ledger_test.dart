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

void main() {
  late List<(String, int)> recorded;
  late _MemoryConsentStorage storage;

  ConsentService build() => ConsentService(
    bridge: _SilentBridge(),
    storage: storage,
    pixelId: 'px-test',
    consentDecisionRecorder: (choice, version, accountId, decidedAt) async {
      recorded.add((choice, version));
    },
  );

  setUp(() {
    recorded = <(String, int)>[];
    storage = _MemoryConsentStorage();
  });

  test('An authenticated acceptance enters the ledger', () async {
    final service = build();
    await service.hydrate();
    await service.adoptAccount('account-1');
    recorded.clear();

    await service.grantMarketing();

    expect(recorded, [('granted', ConsentService.consentVersion)]);
  });

  test('An authenticated refusal also enters the ledger', () async {
    final service = build();
    await service.hydrate();
    await service.adoptAccount('account-1');
    recorded.clear();

    await service.declineMarketing();

    expect(recorded, [('declined', ConsentService.consentVersion)]);
  });

  test('An inherited choice adds no ledger entry at sign-in', () async {
    storage.seed(
      accountId: null,
      choice: 'granted',
      version: ConsentService.consentVersion,
    );
    final service = build();
    await service.hydrate();

    await service.adoptAccount('account-1');

    expect(
      recorded,
      isEmpty,
      reason: 'Moving a choice to an account must preserve the evidence timestamp and grant rate',
    );
  });

  test('A visitor without an account adds no ledger entry', () async {
    final service = build();
    await service.hydrate();

    await service.grantMarketing();

    expect(
      recorded,
      isEmpty,
      reason: 'A visitor may decline without receiving an artificial ledger identity',
    );
  });

  test('Changing cookie settings while signed in records a refusal', () async {
    final service = build();
    await service.hydrate();
    await service.adoptAccount('account-1');
    await service.grantMarketing();
    recorded.clear();

    await service.reopenChoice();

    expect(recorded, [('declined', ConsentService.consentVersion)]);
    expect(service.shouldShowBanner, isTrue);
    await service.grantMarketing();
    expect(recorded.map((e) => e.$1).toList(), ['declined', 'granted']);
  });

  test(
    'Changing cookie settings while signed out adds no ledger entry',
    () async {
      final service = build();
      await service.hydrate();
      await service.grantMarketing();

      await service.reopenChoice();

      expect(recorded, isEmpty);
      expect(service.shouldShowBanner, isTrue);
    },
  );

  test('The ledger retains all three decisions', () async {
    final service = build();
    await service.hydrate();
    await service.adoptAccount('account-1');
    recorded.clear();

    await service.grantMarketing();
    await service.declineMarketing();
    await service.grantMarketing();

    expect(recorded.map((e) => e.$1).toList(), [
      'granted',
      'declined',
      'granted',
    ]);
  });
}
