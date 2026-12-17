import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';

enum AccountDeletionViewPhase {
  idle,
  loadingPreflight,
  eligible,
  blocked,
  unavailable,
  executing,
  completed,
  recoveryRequired,
  sessionExpired,
  error,
}

@immutable
class AccountDeletionViewState {
  const AccountDeletionViewState({
    required this.phase,
    this.preflight,
    this.result,
    this.message,
  });

  const AccountDeletionViewState.idle()
    : phase = AccountDeletionViewPhase.idle,
      preflight = null,
      result = null,
      message = null;

  final AccountDeletionViewPhase phase;
  final AccountDeletionPreflight? preflight;
  final AccountDeletionExecuteResult? result;
  final String? message;

  bool get isBusy =>
      phase == AccountDeletionViewPhase.loadingPreflight ||
      phase == AccountDeletionViewPhase.executing;
}

class AccountDeletionController
    extends StateNotifier<AccountDeletionViewState> {
  AccountDeletionController(this._repository)
    : super(const AccountDeletionViewState.idle());

  final AccountDeletionRepository _repository;

  Future<void> loadPreflight() async {
    state = const AccountDeletionViewState(
      phase: AccountDeletionViewPhase.loadingPreflight,
    );
    _log('preflight_started');
    try {
      final preflight = await _repository.preflight();
      final phase = _phaseForPreflight(preflight);
      state = AccountDeletionViewState(phase: phase, preflight: preflight);
      _log('preflight_${phase.name}');
    } catch (error, stackTrace) {
      final failure = AppFailure.from(error, stackTrace);
      state = AccountDeletionViewState(
        phase: failure.kind == AppFailureKind.unauthorized
            ? AccountDeletionViewPhase.sessionExpired
            : AccountDeletionViewPhase.error,
        message: failure.kind == AppFailureKind.unauthorized
            ? 'Sessionen har gått ut. Logga in igen för att fortsätta.'
            : failure.message,
      );
      _log('preflight_failed');
    }
  }

  Future<AccountDeletionExecuteResult?> executeConfirmed({
    required bool premiumAccessRelinquishAcknowledged,
    String? password,
  }) async {
    final preflight = state.preflight;
    if (preflight == null || !preflight.canExecute) {
      return null;
    }
    if (preflight.requiresPremiumAccessRelinquishAcknowledgement &&
        !premiumAccessRelinquishAcknowledged) {
      state = AccountDeletionViewState(
        phase: AccountDeletionViewPhase.error,
        preflight: preflight,
        message:
            'Du behöver bekräfta att premiumåtkomsten avslutas innan raderingen kan fortsätta.',
      );
      _log('execute_missing_premium_relinquish_acknowledgement');
      return null;
    }
    state = AccountDeletionViewState(
      phase: AccountDeletionViewPhase.executing,
      preflight: preflight,
    );
    _log('execute_started');
    try {
      final result = password == null
          ? await _repository.execute(
              preflightDigest: preflight.preflightDigest,
              premiumAccessRelinquishAcknowledged:
                  premiumAccessRelinquishAcknowledged,
            )
          : await _repository.execute(
              preflightDigest: preflight.preflightDigest,
              premiumAccessRelinquishAcknowledged:
                  premiumAccessRelinquishAcknowledged,
              password: password,
            );
      final phase = switch (result.status) {
        AccountDeletionResultStatus.completed =>
          AccountDeletionViewPhase.completed,
        AccountDeletionResultStatus.recoveryRequired =>
          AccountDeletionViewPhase.recoveryRequired,
        AccountDeletionResultStatus.blocked => AccountDeletionViewPhase.blocked,
        AccountDeletionResultStatus.executing =>
          AccountDeletionViewPhase.executing,
      };
      state = AccountDeletionViewState(
        phase: phase,
        preflight: preflight,
        result: result,
      );
      _log('execute_${phase.name}');
      return result;
    } catch (error, stackTrace) {
      final failure = AppFailure.from(error, stackTrace);
      if (preflight.requiresReauthentication &&
          const {
            'account_deletion_reauthentication_required',
            'account_deletion_reauthentication_failed',
            'account_deletion_reauthentication_unavailable',
            'rate_limited',
          }.contains(failure.code)) {
        state = AccountDeletionViewState(
          phase: AccountDeletionViewPhase.eligible,
          preflight: preflight,
          message:
              'Raderingen kunde inte bekräftas. Kontrollera ditt lösenord och försök igen. Om problemet kvarstår, kontakta support.',
        );
        _log('execute_confirmation_failed');
        return null;
      }
      state = AccountDeletionViewState(
        phase: failure.kind == AppFailureKind.unauthorized
            ? AccountDeletionViewPhase.sessionExpired
            : AccountDeletionViewPhase.error,
        preflight: preflight,
        message: failure.kind == AppFailureKind.unauthorized
            ? 'Sessionen har gått ut. Logga in igen för att fortsätta.'
            : failure.message,
      );
      _log('execute_failed');
      return null;
    }
  }

  void _log(String event) {
    if (!kDebugMode) return;
    debugPrint('[AccountDeletion] event=$event');
  }
}

AccountDeletionViewPhase _phaseForPreflight(
  AccountDeletionPreflight preflight,
) {
  final hasHardBlockers = preflight.hardBlockers.isNotEmpty;
  final hasActionableRelinquishFlow =
      preflight.requiresPremiumAccessRelinquishAcknowledgement &&
      !hasHardBlockers &&
      preflight.canExecute;
  if (hasHardBlockers) {
    return AccountDeletionViewPhase.blocked;
  }
  if (hasActionableRelinquishFlow || preflight.canExecute) {
    return AccountDeletionViewPhase.eligible;
  }
  if (preflight.isBlocked) {
    return AccountDeletionViewPhase.blocked;
  }
  return AccountDeletionViewPhase.unavailable;
}

final accountDeletionControllerProvider =
    StateNotifierProvider.autoDispose<
      AccountDeletionController,
      AccountDeletionViewState
    >((ref) {
      final repository = ref.watch(accountDeletionRepositoryProvider);
      return AccountDeletionController(repository);
    });
