import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show visibleForTesting;

import 'package:aveli/api/api_client.dart';

abstract interface class LiveClassroomTransportAuthoritySource {
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  );
}

enum LiveClassroomTransportAuthorityRole { host, participant }

final class LiveClassroomTransportCredentials {
  const LiveClassroomTransportCredentials({
    required this.endpoint,
    required this.authorization,
    required this.expiresAt,
    required this.role,
  });

  factory LiveClassroomTransportCredentials.fromJson(
    Map<String, dynamic> json, {
    DateTime? now,
  }) {
    final provider = _requiredString(json['provider'], 'provider');
    final authorityType = _requiredString(json['token_type'], 'token_type');
    final authorization = _requiredString(json['token'], 'token');
    final endpoint = _requiredString(json['ws_url'], 'ws_url');
    final expiresAt = DateTime.tryParse(
      _requiredString(json['expires_at'], 'expires_at'),
    );
    final role = _parseRole(_requiredString(json['role'], 'role'));

    if (provider != 'livekit' || authorityType != 'provider_transport') {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.invalid_authority',
      );
    }
    if (!endpoint.startsWith('wss://')) {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.invalid_endpoint',
      );
    }
    if (expiresAt == null) {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.invalid_expiry',
      );
    }
    final clock = (now ?? DateTime.now()).toUtc();
    if (!expiresAt.toUtc().isAfter(clock)) {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_expired',
      );
    }

    return LiveClassroomTransportCredentials(
      endpoint: endpoint,
      authorization: authorization,
      expiresAt: expiresAt.toUtc(),
      role: role,
    );
  }

  final String endpoint;
  final String authorization;
  final DateTime expiresAt;
  final LiveClassroomTransportAuthorityRole role;

  bool isExpired(DateTime now) => !expiresAt.toUtc().isAfter(now.toUtc());
}

final class LiveClassroomTransportAuthorityException implements Exception {
  const LiveClassroomTransportAuthorityException(
    this.reasonCode, {
    this.httpStatusClass,
  });

  final String reasonCode;

  final String? httpStatusClass;

  @override
  String toString() => reasonCode;
}

String? liveClassroomTransportHttpStatusClass(int? statusCode) {
  if (statusCode == null) return null;
  final statusClass = statusCode ~/ 100;
  if (statusClass < 2 || statusClass > 5) return null;
  return '${statusClass}xx';
}

final class LiveClassroomTransportAuthorityRepository
    implements LiveClassroomTransportAuthoritySource {
  LiveClassroomTransportAuthorityRepository(this._client, {this.invitation});
  final ClassroomInvitation? invitation;

  final ApiClient _client;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    final normalized = classroomId.trim();
    if (normalized.isEmpty) {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.invalid_classroom',
      );
    }
    try {
      final response = await _client.raw.post<Object?>(
        invitation.endpoint(normalized, 'live/token', 'token'),
        data: const <String, Object?>{},
        options: Options(
          extra: const {kApiHandleForbiddenLocallyExtraKey: true},
        ),
      );
      return LiveClassroomTransportCredentials.fromJson(
        _requiredMap(response.data, 'transport_authority'),
      );
    } on LiveClassroomTransportAuthorityException catch (error) {
      if (error.httpStatusClass != null) rethrow;
      throw LiveClassroomTransportAuthorityException(
        error.reasonCode,
        httpStatusClass: '2xx',
      );
    } on DioException catch (error) {
      throw LiveClassroomTransportAuthorityException(
        _authorityReasonForResponse(
          statusCode: error.response?.statusCode,
          detail: _backendDetail(error.response?.data),
        ),
        httpStatusClass: liveClassroomTransportHttpStatusClass(
          error.response?.statusCode,
        ),
      );
    } catch (_) {
      throw const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.invalid_authority',
      );
    }
  }
}

const liveClassroomTransportLiveNotReadyReason =
    'live_classroom_transport.live_not_ready';

const liveClassroomTransportLiveEndedReason =
    'live_classroom_transport.live_ended';

const liveClassroomTransportUpgradeRequiredReason =
    'live_classroom_transport.membership_upgrade_required';

const _backendLiveNotEligibleDetail = 'live_lifecycle_not_token_eligible';

const _backendLiveTerminalNotEligibleDetail =
    'live_lifecycle_terminal_not_token_eligible';

const liveClassroomTransportLiveClosingReason =
    'live_classroom_transport.live_closing';

const _backendLiveClosingNotEligibleDetail =
    'live_lifecycle_closing_not_token_eligible';

const _backendRoomMappingMissingDetail = 'provider_room_mapping_missing';

String _authorityReasonForResponse({
  required int? statusCode,
  required String? detail,
}) {
  if (statusCode == 403 && detail == 'free_live_lesson_upgrade_required') {
    return liveClassroomTransportUpgradeRequiredReason;
  }
  if (statusCode == 403 && detail == _backendLiveTerminalNotEligibleDetail) {
    return liveClassroomTransportLiveEndedReason;
  }
  if (statusCode == 403 && detail == _backendLiveClosingNotEligibleDetail) {
    return liveClassroomTransportLiveClosingReason;
  }
  if (statusCode == 403 && detail == _backendLiveNotEligibleDetail) {
    return liveClassroomTransportLiveNotReadyReason;
  }
  if (statusCode == 403 && detail == _backendRoomMappingMissingDetail) {
    return liveClassroomTransportLiveNotReadyReason;
  }
  return switch (statusCode) {
    403 => 'live_classroom_transport.authority_denied',
    404 => 'live_classroom_transport.classroom_not_found',
    409 => 'live_classroom_transport.authority_unavailable',
    503 => 'live_classroom_transport.authority_unavailable',
    _ => 'live_classroom_transport.authority_request_failed',
  };
}

@visibleForTesting
String authorityReasonForResponseForTest({
  required int? statusCode,
  required String? detail,
}) {
  return _authorityReasonForResponse(statusCode: statusCode, detail: detail);
}

String? _backendDetail(Object? data) {
  if (data is Map) {
    final detail = data['detail'];
    if (detail is String) return detail.trim();
  }
  return null;
}

Map<String, dynamic> _requiredMap(Object? value, String field) {
  if (value is Map<String, dynamic>) return value;
  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }
  throw LiveClassroomTransportAuthorityException(
    'live_classroom_transport.invalid_$field',
  );
}

String _requiredString(Object? value, String field) {
  final normalized = value?.toString().trim();
  if (normalized == null || normalized.isEmpty) {
    throw LiveClassroomTransportAuthorityException(
      'live_classroom_transport.invalid_$field',
    );
  }
  return normalized;
}

LiveClassroomTransportAuthorityRole _parseRole(String value) {
  return switch (value) {
    'host' => LiveClassroomTransportAuthorityRole.host,
    'participant' => LiveClassroomTransportAuthorityRole.participant,
    _ => throw const LiveClassroomTransportAuthorityException(
      'live_classroom_transport.invalid_role',
    ),
  };
}
