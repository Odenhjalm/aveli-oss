import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/domain/models/entry_state.dart';

class EntryStateRepository {
  const EntryStateRepository(this._client);

  final ApiClient _client;

  Future<EntryState> fetchEntryState() async {
    final startedAt = DateTime.now();
    BootLog.event(
      'boot.entry_state_request_start',
      {
        'endpoint_id': 'entry_state',
        'path': ApiPaths.entryState,
        'outcome': 'start',
      },
      phase: BootPhase.securityBootstrap,
      owner: 'entry_state_repository',
      outcome: 'start',
    );
    try {
      final response = await _client.getWithMetadata<Map<String, dynamic>>(
        ApiPaths.entryState,
      );
      final entryState = EntryState.fromJson(response.data);
      BootLog.event(
        'boot.entry_state_request_complete',
        {
          'endpoint_id': 'entry_state',
          'path': ApiPaths.entryState,
          'status': 'success',
          'status_class': AveliObservability.httpStatusClass(
            response.statusCode,
          ),
          'backend_request_id': response.backendRequestId,
          'backend_duration_ms': response.backendDurationMs,
          'client_elapsed_ms': response.dioRoundTripMs,
          'can_enter_app': entryState.canEnterApp,
          'outcome': 'complete',
          'elapsed_ms': response.dioRoundTripMs,
        },
        phase: BootPhase.securityBootstrap,
        owner: 'entry_state_repository',
        outcome: 'complete',
      );
      return entryState;
    } catch (error) {
      final response = error is DioException ? error.response : null;
      final clientElapsedMs = DateTime.now()
          .difference(startedAt)
          .inMilliseconds;
      BootLog.event(
        'boot.entry_state_request_complete',
        {
          'endpoint_id': 'entry_state',
          'path': ApiPaths.entryState,
          'status': 'error',
          'status_class': AveliObservability.httpStatusClass(
            response?.statusCode,
          ),
          'backend_request_id': response?.headers.value(
            AveliObservability.requestIdHeader,
          ),
          'backend_duration_ms': _parseBackendDurationMs(response?.headers),
          'client_elapsed_ms': clientElapsedMs,
          'can_enter_app': null,
          'outcome': 'failed',
          'failure_class': AveliObservability.failureClass(error),
          'elapsed_ms': clientElapsedMs,
        },
        level: 900,
        phase: BootPhase.securityBootstrap,
        owner: 'entry_state_repository',
        outcome: 'failed',
      );
      rethrow;
    }
  }
}

double? _parseBackendDurationMs(Headers? headers) {
  final value = headers?.value(AveliObservability.backendDurationHeader);
  if (value == null) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return double.tryParse(normalized);
}

final entryStateRepositoryProvider = Provider<EntryStateRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return EntryStateRepository(client);
});
