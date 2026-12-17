import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';

final classroomEntryViewRepositoryProvider =
    Provider<ClassroomEntryViewRepository>((ref) {
      final client = ref.watch(apiClientProvider);
      return ClassroomEntryViewRepository(client, invitation: ref.watch(classroomInvitationProvider));
    });

final classroomEntryViewProvider = FutureProvider.autoDispose
    .family<ClassroomEntryViewPayload, String>((ref, classroomId) async {
      final repository = ref.watch(classroomEntryViewRepositoryProvider);
      return repository.fetchEntryView(classroomId);
    });

final classroomConversationProvider = FutureProvider.autoDispose
    .family<ClassroomConversationProjection, String>((ref, classroomId) async {
      final repository = ref.watch(classroomEntryViewRepositoryProvider);
      return repository.fetchConversation(classroomId);
    });

class ClassroomStateDeliveryAuthSignal extends Equatable {
  const ClassroomStateDeliveryAuthSignal({
    required this.eligible,
    this.hasStoredToken = false,
    required this.sessionGeneration,
    required this.recoveryStatus,
  });

  final bool eligible;
  final bool hasStoredToken;
  final int sessionGeneration;
  final AuthRecoveryStatus recoveryStatus;

  @override
  List<Object?> get props => [eligible, hasStoredToken, sessionGeneration, recoveryStatus];
}

final classroomStateDeliveryAuthSignalProvider =
    Provider<ClassroomStateDeliveryAuthSignal>((ref) {
      final auth = ref.watch(authControllerProvider);
      return ClassroomStateDeliveryAuthSignal(
        eligible: auth.isAuthenticated,
        hasStoredToken: auth.hasStoredToken,
        sessionGeneration: auth.sessionGeneration,
        recoveryStatus: auth.recoveryStatus,
      );
    });

abstract interface class ClassroomStateDeliveryNetworkMonitor {
  Future<bool> readEligibility();

  Stream<bool> get eligibilityChanges;
}

class ConnectivityClassroomStateDeliveryNetworkMonitor
    implements ClassroomStateDeliveryNetworkMonitor {
  ConnectivityClassroomStateDeliveryNetworkMonitor([Connectivity? connectivity])
    : _connectivity = connectivity ?? Connectivity();

  final Connectivity _connectivity;

  @override
  Future<bool> readEligibility() async {
    return _isEligible(await _connectivity.checkConnectivity());
  }

  @override
  Stream<bool> get eligibilityChanges =>
      _connectivity.onConnectivityChanged.map(_isEligible).distinct();

  static bool _isEligible(List<ConnectivityResult> results) {
    return results.isNotEmpty && !results.contains(ConnectivityResult.none);
  }
}

final classroomStateDeliveryNetworkMonitorProvider =
    Provider<ClassroomStateDeliveryNetworkMonitor>((ref) {
      return ConnectivityClassroomStateDeliveryNetworkMonitor();
    });

const _lc01PollIntervalMs = String.fromEnvironment(
  'AVELI_LC01_POLL_INTERVAL_MS',
);
const _lc01RetryBaseMs = String.fromEnvironment('AVELI_LC01_RETRY_BASE_MS');
const _lc01MaxRetryMs = String.fromEnvironment('AVELI_LC01_MAX_RETRY_MS');
const _lc01FreshnessTimeoutMs = String.fromEnvironment(
  'AVELI_LC01_FRESHNESS_TIMEOUT_MS',
);

final classroomStateDeliveryJitterProvider =
    Provider<ClassroomStateDeliveryJitter>((ref) => randomRecomposeJitter);

final classroomStateDeliveryPolicyProvider =
    Provider<ClassroomStateDeliveryPolicy>((ref) {
      return ClassroomStateDeliveryPolicy(
        pollInterval: Duration(
          milliseconds: _positiveMilliseconds(_lc01PollIntervalMs, 5000),
        ),
        retryBaseDelay: Duration(
          milliseconds: _positiveMilliseconds(_lc01RetryBaseMs, 1000),
        ),
        maxRetryDelay: Duration(
          milliseconds: _positiveMilliseconds(_lc01MaxRetryMs, 30000),
        ),
        freshnessTimeout: Duration(
          milliseconds: _positiveMilliseconds(_lc01FreshnessTimeoutMs, 20000),
        ),
      );
    });

final classroomStateDeliveryControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      ClassroomStateDeliveryController,
      ClassroomStateDeliveryState,
      String
    >((ref, classroomId) {
      final repository = ref.watch(classroomEntryViewRepositoryProvider);
      final policy = ref.watch(classroomStateDeliveryPolicyProvider);
      final networkMonitor = ref.watch(
        classroomStateDeliveryNetworkMonitorProvider,
      );
      final controller = ClassroomStateDeliveryController(
        classroomId: classroomId,
        fetchLiveState: () => repository.fetchLiveState(classroomId),
        reconcileEntryView: () async {
          ref.invalidate(classroomEntryViewProvider(classroomId));
          final entryView = await ref.read(
            classroomEntryViewProvider(classroomId).future,
          );
          return entryView.liveState.deliverySignature;
        },
        policy: policy,
        recomposeJitter: ref.watch(classroomStateDeliveryJitterProvider),
      );

      final invited = ref.watch(classroomInvitationProvider.select((scope) => scope.lessonFor(classroomId) != null));
      ref.listen<ClassroomStateDeliveryAuthSignal>(
        classroomStateDeliveryAuthSignalProvider,
        (previous, next) {
          final eligible = next.eligible || (invited && next.hasStoredToken);
          final recovered =
              eligible &&
              (previous?.sessionGeneration != next.sessionGeneration ||
                  (previous?.recoveryStatus == AuthRecoveryStatus.recovering &&
                      next.recoveryStatus == AuthRecoveryStatus.authenticated));
          controller.setAuthenticated(eligible, recovered: recovered);
        },
        fireImmediately: true,
      );

      final subscription = networkMonitor.eligibilityChanges.listen(
        controller.setNetworkEligible,
      );
      ref.onDispose(subscription.cancel);
      unawaited(
        networkMonitor.readEligibility().then(
          controller.setNetworkEligible,
          onError: (_) => controller.setNetworkEligible(false),
        ),
      );
      return controller;
    });

int _positiveMilliseconds(String raw, int fallback) {
  final parsed = int.tryParse(raw.trim());
  if (parsed == null || parsed <= 0) return fallback;
  return parsed;
}
