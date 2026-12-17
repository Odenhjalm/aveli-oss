import 'dart:async';

import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';

class _Storage extends ConsentStorage {
  final choices = <String?, String>{};
  final journal = <String, String>{};
  bool withdrawal = false;
  Completer<void>? slowGrant;
  final slowReads = <String?, Completer<void>>{};
  Completer<void>? slowJournalRead;
  Completer<void>? slowClear;
  @override
  Future<String?> readChoice({String? accountId}) async {
    final value = choices[accountId];
    await slowReads[accountId]?.future;
    return value;
  }

  @override
  Future<String?> readVersion({String? accountId}) async =>
      '${ConsentService.consentVersion}';
  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    if (choice == 'granted' && slowGrant != null) await slowGrant!.future;
    choices[accountId] = choice;
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    await slowClear?.future;
    choices.remove(accountId);
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      null;
  @override
  Future<String?> readPendingDecision({required String accountId}) async {
    final value = journal[accountId];
    await slowJournalRead?.future;
    return value;
  }

  @override
  Future<void> writePendingDecision({
    required String accountId,
    required String value,
  }) async {
    journal[accountId] = value;
  }

  @override
  Future<void> clearPendingDecision({required String accountId}) async {
    journal.remove(accountId);
  }

  @override
  Future<bool> readPendingWithdrawal() async => withdrawal;
  @override
  Future<void> writePendingWithdrawal(bool pending) async {
    withdrawal = pending;
  }
}

class _Bridge implements MetaPixelBridge {
  bool loaded = false;
  @override
  void load(String pixelId) {
    loaded = true;
  }

  @override
  bool get isLoaded => loaded;
  @override
  void revoke() {
    loaded = false;
  }

  @override
  void flush() {}
  @override
  Map<String, String?>? clickIds() => null;
  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.dropped;
}

void main() {
  test(
    'anonymous decision never writes an account ledger',
    () async {
      final accounts = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: _Storage(),
        pixelId: 'test',
        consentDecisionRecorder: (_, _, account, _) async {
          accounts.add(account);
        },
      );
      addTearDown(service.dispose);
      await service.hydrate();
      await service.declineMarketing();
      expect(accounts, isEmpty);
      await service.adoptAccount('synthetic-account');
      expect(accounts, ['synthetic-account']);
    },
  );
  test(
    'initial hydration cannot restore a withdrawn grant',
    () async {
      final storage = _Storage()..choices[null] = 'granted';
      final bridge = _Bridge();
      final service = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'test',
      );
      addTearDown(service.dispose);
      storage.slowReads[null] = Completer<void>();
      final hydration = service.hydrate();
      await Future<void>.delayed(Duration.zero);
      await service.declineMarketing();
      storage.slowReads[null]!.complete();
      await hydration;
      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(bridge.isLoaded, isFalse);
    },
  );

  test(
    'slow logout cannot overwrite a new visitor choice',
    () async {
      final storage = _Storage();
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
      );
      addTearDown(service.dispose);
      await service.adoptAccount('a');
      await service.grantMarketing();
      storage.slowClear = Completer<void>();
      final logout = service.releaseAccount();
      final decline = service.declineMarketing();
      storage.slowClear!.complete();
      await Future.wait([logout, decline]);
      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(storage.choices[null], 'declined');
    },
  );

  test(
    'a device grant during sign-in cannot erase an account refusal',
    () async {
      final storage = _Storage()..choices['a'] = 'declined';
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
      );
      addTearDown(service.dispose);
      storage.slowReads[null] = Completer<void>();
      final binding = service.adoptAccount('a');
      await Future<void>.delayed(Duration.zero);
      await service.grantMarketing();
      storage.slowReads[null]!.complete();
      await binding;
      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(storage.choices['a'], 'declined');
    },
  );

  test(
    'sign-in cannot revive a refusal made during storage read',
    () async {
      final storage = _Storage()
        ..choices.addAll({null: 'granted', 'a': 'granted'});
      final bridge = _Bridge();
      final service = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'test',
      );
      addTearDown(service.dispose);
      await service.hydrate();
      storage.slowReads[null] = Completer<void>();
      final binding = service.adoptAccount('a');
      await Future<void>.delayed(Duration.zero);
      await service.declineMarketing();
      storage.slowReads[null]!.complete();
      await binding;
      expect(service.state.choice, MarketingConsentChoice.declined);
      expect(bridge.isLoaded, isFalse);
      expect(storage.choices['a'], 'declined');
    },
  );

  test(
    'a new grant during journal recovery stays the latest decision',
    () async {
      final storage = _Storage();
      final calls = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          calls.add(choice);
        },
      );
      addTearDown(service.dispose);
      await service.declineMarketing();
      storage.slowJournalRead = Completer<void>();
      final binding = service.adoptAccount('a');
      await Future<void>.delayed(Duration.zero);
      await service.grantMarketing();
      storage.slowJournalRead!.complete();
      await binding;
      expect(calls.last, 'granted');
      expect(service.state.choice, MarketingConsentChoice.granted);
      expect(storage.withdrawal, isFalse);
      expect(storage.journal, isEmpty);
    },
  );

  test(
    'logout stops tracking before slow storage completes',
    () async {
      final storage = _Storage();
      final bridge = _Bridge();
      final service = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'test',
      );
      addTearDown(service.dispose);
      await service.adoptAccount('a');
      await service.grantMarketing();
      storage.slowClear = Completer<void>();
      final logout = service.releaseAccount();
      final duringLogout = service.state.choice;
      final loadedDuringLogout = bridge.isLoaded;
      storage.slowClear!.complete();
      await logout;
      expect(duringLogout, MarketingConsentChoice.unset);
      expect(loadedDuringLogout, isFalse);
    },
  );

  test(
    'visitor refusal attaches only to the first account while offline',
    () async {
      final storage = _Storage();
      final gate = Completer<void>();
      final accounts = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (_, _, account, _) async {
          accounts.add(account);
          await gate.future;
        },
      );
      addTearDown(service.dispose);
      await service.declineMarketing();
      final binding = service.adoptAccount('a');
      await Future<void>.delayed(Duration.zero);
      expect(accounts, ['a']);
      await service.releaseAccount();
      await service.adoptAccount('b');
      gate.complete();
      await binding;
      expect(accounts, ['a']);
      expect(storage.withdrawal, isFalse);
    },
  );

  test(
    'slow local storage cannot reorder a later refusal',
    () async {
      final storage = _Storage();
      final calls = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          calls.add(choice);
        },
      );
      addTearDown(service.dispose);
      await service.adoptAccount('a');
      storage.slowGrant = Completer<void>();
      final granting = service.grantMarketing();
      await Future<void>.delayed(Duration.zero);
      final declining = service.declineMarketing();
      await Future<void>.delayed(Duration.zero);
      storage.slowGrant!.complete();
      await Future.wait([granting, declining]);
      expect(calls.last, 'declined');
      expect(storage.choices['a'], 'declined');
      expect(storage.choices[null], 'declined');
      expect(service.state.choice, MarketingConsentChoice.declined);
    },
  );

  test(
    'logout cancels retry until the same account returns',
    () {
      fakeAsync((clock) {
        var attempts = 0;
        final service = ConsentService(
          bridge: _Bridge(),
          storage: _Storage(),
          pixelId: 'test',
          consentDecisionRecorder: (_, _, account, _) async {
            expect(account, 'a');
            attempts++;
            throw StateError('offline');
          },
        );
        service.adoptAccount('a');
        clock.flushMicrotasks();
        service.declineMarketing();
        clock.flushMicrotasks();
        service.releaseAccount();
        clock.flushMicrotasks();
        service.adoptAccount('b');
        clock.flushMicrotasks();
        clock.elapse(const Duration(minutes: 5));
        clock.flushMicrotasks();
        expect(attempts, 1);
        service.releaseAccount();
        clock.flushMicrotasks();
        service.adoptAccount('a');
        clock.flushMicrotasks();
        expect(attempts, 2);
        service.dispose();
      });
    },
  );

  test(
    'visitor refusal reaches account at login once',
    () async {
      final storage = _Storage()..choices['a'] = 'granted';
      final calls = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder:
            (choice, version, [String? account, DateTime? at]) async {
              calls.add(choice);
            },
      );
      addTearDown(service.dispose);
      await service.hydrate();
      await service.declineMarketing();
      expect(calls, isEmpty);
      await service.adoptAccount('a');
      expect(calls, ['declined']);
      await service.adoptAccount('a');
      await service.releaseAccount();
      await service.adoptAccount('a');
      expect(calls, ['declined']);
    },
  );

  test('failed ledger write retries automatically', () {
    fakeAsync((clock) {
      var attempts = 0;
      final service = ConsentService(
        bridge: _Bridge(),
        storage: _Storage(),
        pixelId: 'test',
        consentDecisionRecorder:
            (choice, version, [String? account, DateTime? at]) async {
              if (++attempts == 1) throw StateError('offline');
            },
      );
      service.adoptAccount('a');
      clock.flushMicrotasks();
      service.declineMarketing();
      clock.flushMicrotasks();
      expect(attempts, 1);
      expect(service.state.choice, MarketingConsentChoice.declined);
      clock.elapse(const Duration(seconds: 2));
      clock.flushMicrotasks();
      expect(attempts, 2);
      service.dispose();
    });
  });

  test(
    'refusal survives restart and retains original time',
    () async {
      final storage = _Storage();
      final at = DateTime.utc(2026, 10, 9);
      final first = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        now: () => at,
        consentDecisionRecorder: (_, _, _, _) async {
          throw StateError('offline');
        },
      );
      await first.adoptAccount('a');
      await first.declineMarketing();
      first.dispose();
      final calls = <(String, String, DateTime)>[];
      final second = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (choice, version, account, time) async {
          calls.add((choice, account, time));
        },
      );
      addTearDown(second.dispose);
      await second.adoptAccount('a');
      expect(calls, [('declined', 'a', at)]);
      expect(storage.journal, isEmpty);
    },
  );

  test('a later refusal replaces an unsent grant', () {
    fakeAsync((clock) {
      var online = false;
      final delivered = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: _Storage(),
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          if (!online) throw StateError('offline');
          delivered.add(choice);
        },
      );
      service.adoptAccount('a');
      clock.flushMicrotasks();
      service.grantMarketing();
      clock.flushMicrotasks();
      service.declineMarketing();
      clock.flushMicrotasks();
      online = true;
      clock.elapse(const Duration(seconds: 2));
      clock.flushMicrotasks();
      expect(delivered, ['declined']);
      service.dispose();
    });
  });

  test(
    'an in-flight grant finishes before a newer refusal',
    () async {
      final gate = Completer<void>();
      final delivered = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: _Storage(),
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          if (choice == 'granted') await gate.future;
          delivered.add(choice);
        },
      );
      addTearDown(service.dispose);
      await service.adoptAccount('a');
      final granting = service.grantMarketing();
      await Future<void>.delayed(Duration.zero);
      await service.declineMarketing();
      expect(service.state.choice, MarketingConsentChoice.declined);
      gate.complete();
      await granting;
      expect(delivered, ['granted', 'declined']);
    },
  );

  test(
    'account switch keeps old refusal and cleanup scoped',
    () async {
      final gate = Completer<void>();
      final storage = _Storage();
      final revoked = <String>[];
      var writes = 0;
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (_, _, _, _) async {
          writes++;
          await gate.future;
        },
        marketingSignalRevoker: (account) async {
          revoked.add(account);
        },
      );
      addTearDown(service.dispose);
      await service.adoptAccount('a');
      final declining = service.declineMarketing();
      await Future<void>.delayed(Duration.zero);
      await service.releaseAccount();
      await service.adoptAccount('b');
      gate.complete();
      await declining;
      expect(revoked, isEmpty);
      expect(storage.journal.keys, ['a']);
      await service.releaseAccount();
      await service.adoptAccount('a');
      expect(writes, 1);
      expect(revoked, ['a']);
      expect(storage.journal, isEmpty);
    },
  );

  test(
    'cleanup retry does not repeat acknowledged ledger write',
    () {
      fakeAsync((clock) {
        var writes = 0;
        var cleanups = 0;
        final service = ConsentService(
          bridge: _Bridge(),
          storage: _Storage(),
          pixelId: 'test',
          consentDecisionRecorder: (_, _, _, _) async {
            writes++;
          },
          marketingSignalRevoker: (_) async {
            if (++cleanups == 1) throw StateError('offline');
          },
        );
        service.adoptAccount('a');
        clock.flushMicrotasks();
        service.declineMarketing();
        clock.flushMicrotasks();
        clock.elapse(const Duration(seconds: 2));
        clock.flushMicrotasks();
        expect(writes, 1);
        expect(cleanups, 2);
        service.dispose();
        clock.elapse(const Duration(minutes: 5));
        clock.flushMicrotasks();
        expect(cleanups, 2);
      });
    },
  );

  test(
    'visitor settings withdrawal survives restart',
    () async {
      final storage = _Storage();
      final first = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
      );
      await first.grantMarketing();
      await first.reopenChoice();
      first.dispose();
      final choices = <String>[];
      final second = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          choices.add(choice);
        },
      );
      addTearDown(second.dispose);
      await second.adoptAccount('a');
      expect(choices, ['declined']);
    },
  );

  test(
    'newer visitor grant clears pending visitor refusal',
    () async {
      final storage = _Storage();
      final choices = <String>[];
      final service = ConsentService(
        bridge: _Bridge(),
        storage: storage,
        pixelId: 'test',
        consentDecisionRecorder: (choice, _, _, _) async {
          choices.add(choice);
        },
      );
      addTearDown(service.dispose);
      await service.declineMarketing();
      await service.grantMarketing();
      await service.adoptAccount('a');
      expect(choices, isEmpty);
      expect(storage.withdrawal, isFalse);
    },
  );
}
