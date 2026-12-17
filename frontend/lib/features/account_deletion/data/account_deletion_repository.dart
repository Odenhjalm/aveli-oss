import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/core/errors/app_failure.dart';

enum AccountDeletionPreflightStatus { eligible, blocked }

enum AccountDeletionResultStatus {
  completed,
  executing,
  recoveryRequired,
  blocked,
}

@immutable
class AccountDeletionBlocker {
  const AccountDeletionBlocker({
    required this.code,
    required this.surface,
    required this.severity,
    required this.authority,
    required this.resolution,
    required this.message,
    this.rowCount,
    this.action,
  });

  factory AccountDeletionBlocker.fromJson(Map<String, dynamic> json) {
    return AccountDeletionBlocker(
      code: _readString(json, 'code'),
      surface: _readString(json, 'surface'),
      severity: _readString(json, 'severity'),
      authority: _readString(json, 'authority'),
      resolution: _readString(json, 'resolution'),
      message: _readString(json, 'message'),
      rowCount: _readOptionalInt(json, 'row_count'),
      action: _readOptionalString(json, 'action'),
    );
  }

  final String code;
  final String surface;
  final String severity;
  final String authority;
  final String resolution;
  final String message;
  final int? rowCount;
  final String? action;
}

@immutable
class AccountDeletionPreflight {
  const AccountDeletionPreflight({
    required this.status,
    required this.canExecute,
    required this.preflightDigest,
    required this.generatedAt,
    required this.subjectState,
    required this.blockers,
    required this.hardBlockers,
    required this.temporaryBlockers,
    required this.archivalNotices,
    required this.informationalNotices,
    required this.requiresPremiumAccessRelinquishAcknowledgement,
    required this.executionEnabled,
    required this.executionBlockers,
    this.requiresReauthentication = false,
  });

  factory AccountDeletionPreflight.fromJson(Map<String, dynamic> json) {
    List<AccountDeletionBlocker> readItems(String key) {
      return _readList(json, key)
          .map(
            (item) => AccountDeletionBlocker.fromJson(
              Map<String, dynamic>.from(item as Map),
            ),
          )
          .toList(growable: false);
    }

    final blockers = readItems('blockers');
    return AccountDeletionPreflight(
      status: _parsePreflightStatus(_readString(json, 'status')),
      canExecute: _readBool(json, 'can_execute'),
      preflightDigest: _readString(json, 'preflight_digest'),
      generatedAt: DateTime.parse(_readString(json, 'generated_at')),
      subjectState: _readString(json, 'subject_state'),
      blockers: blockers,
      hardBlockers: json.containsKey('hard_blockers')
          ? readItems('hard_blockers')
          : blockers,
      temporaryBlockers: readItems('temporary_blockers'),
      archivalNotices: readItems('archival_notices'),
      informationalNotices: readItems('informational_notices'),
      requiresPremiumAccessRelinquishAcknowledgement: _readBool(
        json,
        'requires_premium_access_relinquish_acknowledgement',
        defaultValue: false,
      ),
      executionEnabled: _readBool(json, 'execution_enabled'),
      requiresReauthentication: _readBool(
        json,
        'requires_reauthentication',
        defaultValue: false,
      ),
      executionBlockers: _readList(
        json,
        'execution_blockers',
      ).map((item) => item.toString()).toList(growable: false),
    );
  }

  final AccountDeletionPreflightStatus status;
  final bool canExecute;
  final String preflightDigest;
  final DateTime generatedAt;
  final String subjectState;
  final List<AccountDeletionBlocker> blockers;
  final List<AccountDeletionBlocker> hardBlockers;
  final List<AccountDeletionBlocker> temporaryBlockers;
  final List<AccountDeletionBlocker> archivalNotices;
  final List<AccountDeletionBlocker> informationalNotices;
  final bool requiresPremiumAccessRelinquishAcknowledgement;
  final bool executionEnabled;
  final bool requiresReauthentication;
  final List<String> executionBlockers;

  bool get isBlocked => status == AccountDeletionPreflightStatus.blocked;
}

@immutable
class AccountDeletionExecuteResult {
  const AccountDeletionExecuteResult({
    required this.status,
    required this.requestId,
    required this.targetUserId,
    required this.clearAuth,
    required this.route,
    required this.replay,
  });

  factory AccountDeletionExecuteResult.fromJson(Map<String, dynamic> json) {
    return AccountDeletionExecuteResult(
      status: _parseResultStatus(_readString(json, 'status')),
      requestId: _readOptionalString(json, 'request_id'),
      targetUserId: _readString(json, 'target_user_id'),
      clearAuth: _readBool(json, 'clear_auth'),
      route: _readString(json, 'route'),
      replay: _readBool(json, 'replay', defaultValue: false),
    );
  }

  final AccountDeletionResultStatus status;
  final String? requestId;
  final String targetUserId;
  final bool clearAuth;
  final String route;
  final bool replay;

  bool get isCompleted => status == AccountDeletionResultStatus.completed;
  bool get needsSupport =>
      status == AccountDeletionResultStatus.recoveryRequired;
}

class AccountDeletionRepository {
  const AccountDeletionRepository(this._client);

  final ApiClient _client;

  Future<AccountDeletionPreflight> preflight() async {
    try {
      final data = await _client.post<Map<String, dynamic>>(
        ApiPaths.accountDeletionPreflight,
      );
      return AccountDeletionPreflight.fromJson(data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<AccountDeletionExecuteResult> execute({
    required String preflightDigest,
    required bool premiumAccessRelinquishAcknowledged,
    String? password,
  }) async {
    try {
      final data = await _client.post<Map<String, dynamic>>(
        ApiPaths.accountDeletionExecute,
        body: {
          if (password != null) 'password': password,
          'preflight_digest': preflightDigest,
          'premium_access_relinquish_acknowledged':
              premiumAccessRelinquishAcknowledged,
        },
      );
      return AccountDeletionExecuteResult.fromJson(data);
    } catch (error, stackTrace) {
      throw _blockedExecuteFailure(error, stackTrace) ??
          AppFailure.from(error, stackTrace);
    }
  }
}

AppFailure? _blockedExecuteFailure(Object error, StackTrace stackTrace) {
  if (error is! DioException || error.response?.statusCode != 409) return null;
  final data = error.response?.data;
  if (data is! Map) return null;
  final detail = data['detail'];
  if (detail is! Map) return null;
  final message = detail['message'];
  final code = detail['code'];
  if (message is! String || message.trim().isEmpty) return null;
  return ValidationFailure(
    message: message.trim(),
    code: code is String && code.trim().isNotEmpty ? code.trim() : null,
    original: error,
    stackTrace: stackTrace,
  );
}

final accountDeletionRepositoryProvider = Provider<AccountDeletionRepository>((
  ref,
) {
  final client = ref.watch(apiClientProvider);
  return AccountDeletionRepository(client);
});

AccountDeletionPreflightStatus _parsePreflightStatus(String value) {
  switch (value) {
    case 'eligible':
      return AccountDeletionPreflightStatus.eligible;
    case 'blocked':
      return AccountDeletionPreflightStatus.blocked;
  }
  throw FormatException('account_deletion.preflight.status invalid: $value');
}

AccountDeletionResultStatus _parseResultStatus(String value) {
  switch (value) {
    case 'completed':
      return AccountDeletionResultStatus.completed;
    case 'executing':
      return AccountDeletionResultStatus.executing;
    case 'recovery_required':
      return AccountDeletionResultStatus.recoveryRequired;
    case 'blocked':
      return AccountDeletionResultStatus.blocked;
  }
  throw FormatException('account_deletion.execute.status invalid: $value');
}

bool _readBool(Map<String, dynamic> json, String key, {bool? defaultValue}) {
  final value = json[key];
  if (value == null && defaultValue != null) return defaultValue;
  if (value is bool) return value;
  throw FormatException('account_deletion.$key must be a bool');
}

String _readString(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value is String && value.trim().isNotEmpty) return value.trim();
  throw FormatException('account_deletion.$key must be a string');
}

String? _readOptionalString(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value == null) return null;
  if (value is String) return value.trim().isEmpty ? null : value.trim();
  throw FormatException('account_deletion.$key must be a string');
}

int? _readOptionalInt(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value == null) return null;
  if (value is int) return value;
  if (value is num) return value.toInt();
  throw FormatException('account_deletion.$key must be an int');
}

List<dynamic> _readList(Map<String, dynamic> json, String key) {
  final value = json[key];
  if (value == null) return const [];
  if (value is List) return value;
  throw FormatException('account_deletion.$key must be a list');
}
