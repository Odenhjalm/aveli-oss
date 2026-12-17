import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class ConsentStorage {
  const ConsentStorage({FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  static const String _choiceKey = 'marketing_consent_choice';
  static const String _versionKey = 'marketing_consent_version';
  static const String _trackedOrdersKey = 'marketing_purchase_tracked_orders';
  static const String _registrationEventIdKey =
      'marketing_registration_event_id';
  static const String _pendingDecisionKey =
      'marketing_consent_pending_decision';
  static const String _pendingWithdrawalKey =
      'marketing_consent_pending_withdrawal';

  Future<String?> readPendingDecision({required String accountId}) =>
      _storage.read(key: _scopedKey(_pendingDecisionKey, accountId));

  Future<void> writePendingDecision({
    required String accountId,
    required String value,
  }) => _storage.write(
    key: _scopedKey(_pendingDecisionKey, accountId),
    value: value,
  );

  Future<void> clearPendingDecision({required String accountId}) =>
      _storage.delete(key: _scopedKey(_pendingDecisionKey, accountId));

  Future<bool> readPendingWithdrawal() async =>
      await _storage.read(key: _pendingWithdrawalKey) == 'true';

  Future<void> writePendingWithdrawal(bool pending) => pending
      ? _storage.write(key: _pendingWithdrawalKey, value: 'true')
      : _storage.delete(key: _pendingWithdrawalKey);

  static const String _accountScopeInfix = '__account_';

  static String _scopedKey(String base, String? accountId) {
    final normalized = accountId?.trim();
    if (normalized == null || normalized.isEmpty) return base;
    return '$base$_accountScopeInfix$normalized';
  }

  Future<String?> readChoice({String? accountId}) =>
      _storage.read(key: _scopedKey(_choiceKey, accountId));

  Future<String?> readVersion({String? accountId}) =>
      _storage.read(key: _scopedKey(_versionKey, accountId));

  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    await _storage.write(key: _scopedKey(_choiceKey, accountId), value: choice);
    await _storage.write(
      key: _scopedKey(_versionKey, accountId),
      value: '$version',
    );
  }

  Future<void> clearChoice({String? accountId}) async {
    await _storage.delete(key: _scopedKey(_choiceKey, accountId));
    await _storage.delete(key: _scopedKey(_versionKey, accountId));
  }

  Future<Set<String>> readTrackedOrders() async {
    final raw = await _storage.read(key: _trackedOrdersKey);
    if (raw == null || raw.isEmpty) return <String>{};
    try {
      final decoded = jsonDecode(raw);
      if (decoded is List) {
        return decoded.whereType<String>().toSet();
      }
    } catch (_) {}
    return <String>{};
  }

  Future<void> writeTrackedOrders(Set<String> orderIds) async {
    await _storage.write(
      key: _trackedOrdersKey,
      value: jsonEncode(orderIds.toList()),
    );
  }

  Future<String?> readRegistrationEventId({required String accountId}) =>
      _storage.read(key: _scopedKey(_registrationEventIdKey, accountId));

  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) => _storage.write(
    key: _scopedKey(_registrationEventIdKey, accountId),
    value: eventId,
  );
}
