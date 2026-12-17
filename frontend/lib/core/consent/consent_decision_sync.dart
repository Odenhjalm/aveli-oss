import 'dart:async';
import 'dart:convert';

import 'package:aveli/core/consent/consent_storage.dart';

typedef ConsentDecisionRecorder =
    Future<void> Function(
      String choice,
      int version,
      String accountId,
      DateTime decidedAt,
    );
typedef MarketingSignalRevoker = Future<void> Function(String accountId);

class _Decision {
  _Decision(this.choice, this.version, this.at);

  final String choice;
  final int version;
  final DateTime at;
  bool recorded = false;

  String encode() => jsonEncode({
    'choice': choice,
    'version': version,
    'at': at.toUtc().toIso8601String(),
    'recorded': recorded,
  });

  static _Decision? decode(String? value) {
    if (value == null) return null;
    try {
      final data = jsonDecode(value) as Map<String, dynamic>;
      if (!{'granted', 'declined'}.contains(data['choice']) ||
          data['version'] is! int ||
          (data['version'] as int) < 1) {
        return null;
      }
      return _Decision(
        data['choice'] as String,
        data['version'] as int,
        DateTime.parse(data['at'] as String),
      )..recorded = data['recorded'] == true;
    } catch (_) {
      return null;
    }
  }
}

class ConsentDecisionSync {
  ConsentDecisionSync({
    required this.storage,
    required this.version,
    required this.now,
    this.recorder,
    this.revoker,
  });

  final ConsentStorage storage;
  final int version;
  final DateTime Function() now;
  final ConsentDecisionRecorder? recorder;
  final MarketingSignalRevoker? revoker;
  final Map<String, _Decision> _pending = {};
  String? _account;
  int _binding = 0;
  int _decisionRevision = 0;
  int _failures = 0;
  bool _disposed = false;
  bool _busy = false;
  bool _deviceWithdrawal = false;
  Timer? _retry;
  Future<void> _writes = Future<void>.value();

  bool get pending => _account != null && _pending.containsKey(_account);

  Future<void> _write(Future<void> Function() operation) {
    return _writes = _writes.then((_) async {
      try {
        await operation();
      } catch (_) {
        /* memory still retains the no */
      }
    });
  }

  Future<void> record(
    String choice,
    String? accountId, {
    bool consumeWithdrawal = false,
  }) async {
    if (_disposed) return;
    _decisionRevision++;
    if (accountId == null) {
      _deviceWithdrawal = choice == 'declined';
      final value = _deviceWithdrawal;
      await _write(() => storage.writePendingWithdrawal(value));
      return;
    }
    final decision = _Decision(choice, version, now().toUtc());
    _pending[accountId] = decision;
    consumeWithdrawal = consumeWithdrawal || _account == accountId;
    if (consumeWithdrawal) _deviceWithdrawal = false;
    _failures = 0;
    _retry?.cancel();
    await _write(() async {
      await storage.writePendingDecision(
        accountId: accountId,
        value: decision.encode(),
      );
      if (consumeWithdrawal) await storage.writePendingWithdrawal(false);
    });
    await flush();
  }

  Future<void> bind(
    String accountId, {
    required bool migrateDecline,
    required bool locallyDeclined,
  }) async {
    final binding = ++_binding;
    final revision = _decisionRevision;
    _account = accountId;
    _retry?.cancel();
    _failures = 0;
    try {
      await _writes;
      final saved = _Decision.decode(
        await storage.readPendingDecision(accountId: accountId),
      );
      final withdrawal = await storage.readPendingWithdrawal();
      if (_disposed || binding != _binding) return;
      if (revision != _decisionRevision) {
        await flush();
        return;
      }
      _deviceWithdrawal = _deviceWithdrawal || withdrawal;
      if (saved != null) _pending.putIfAbsent(accountId, () => saved);
    } catch (_) {}
    if (_disposed || binding != _binding) return;
    if (revision != _decisionRevision) {
      await flush();
      return;
    }
    final waiting = _pending[accountId];
    if (_deviceWithdrawal ||
        migrateDecline ||
        (locallyDeclined && waiting?.choice == 'granted')) {
      await record('declined', accountId, consumeWithdrawal: true);
    } else {
      await flush();
    }
  }

  void unbind() {
    _binding++;
    _account = null;
    _retry?.cancel();
  }

  Future<void> flush() async {
    if (_disposed || _busy || _account == null) return;
    _retry?.cancel();
    _busy = true;
    try {
      while (!_disposed && _account != null) {
        final account = _account!;
        final decision = _pending[account];
        if (decision == null) break;
        var failed = false;
        try {
          if (!decision.recorded && recorder != null) {
            await recorder!(
              decision.choice,
              decision.version,
              account,
              decision.at,
            );
          }
          decision.recorded = true;
        } catch (_) {
          failed = true;
        }
        if (_disposed || _account != account) {
          if (identical(_pending[account], decision)) {
            await _write(
              () => storage.writePendingDecision(
                accountId: account,
                value: decision.encode(),
              ),
            );
          }
          continue;
        }
        if (!_disposed &&
            _account == account &&
            identical(_pending[account], decision) &&
            decision.choice == 'declined') {
          try {
            await revoker?.call(account);
          } catch (_) {
            failed = true;
          }
        }
        if (!identical(_pending[account], decision)) continue;
        if (failed) {
          await _write(
            () => storage.writePendingDecision(
              accountId: account,
              value: decision.encode(),
            ),
          );
          break;
        }
        _pending.remove(account);
        await _write(() => storage.clearPendingDecision(accountId: account));
        _failures = 0;
      }
    } finally {
      _busy = false;
      if (!_disposed && pending) {
        const delays = [2, 5, 15, 60];
        final seconds = delays[_failures.clamp(0, delays.length - 1)];
        _failures++;
        _retry = Timer(Duration(seconds: seconds), () => unawaited(flush()));
      }
    }
  }

  void dispose() {
    _disposed = true;
    unbind();
  }
}
